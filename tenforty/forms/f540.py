"""California Form 540 main-form compute helpers.

Year-parameterized lookups for the standard deduction and the
basic exemption credit (un-phased-out). Year-specific values live
in tenforty/params/california/y{year}.py modules, loaded via the
manifest-gated params.california.load().

The exemption credit returned here is the un-phased-out lookup;
``_exemption_credits`` reduces it when federal AGI is over the year's line.
"""

import datetime
import math
from collections.abc import Mapping, Sequence

from tenforty import voluntary_contributions
from tenforty.attestations import refund_direct_deposit
from tenforty.forms.presentation_dates import mm_dd_yyyy as _mm_dd_yyyy
from tenforty.models import CA540Return, FilingStatus, parse_filing_status
from tenforty.params import california as ca_params
from tenforty.rounding import irs_round


# As each year's form prints it.
_LINE_62_NAME = {
    **dict.fromkeys((2021, 2022, 2023, 2024), "Mental Health Services Tax"),
    2025: "Behavioral Health Services Tax",
}


def _exemption_credits(
        params: ca_params.CaliforniaParams, filing_status: FilingStatus,
        federal_agi: int, num_seniors: int, num_dependents: int) -> int:
    """Form 540 line 32: lines 7, 9 and 10, less the AGI Limitation Worksheet's
    reduction (booklet, line 32 instructions). Line 8 (blind) is not modeled.

    Each full or partial step of AGI over the filing status's line takes a
    fixed amount off per exemption. Lines 7-9 and line 10 are reduced apart,
    each to no less than zero.
    """
    view = params.for_status(filing_status)
    personal = view.exemption_credit
    personal += _senior_exemption_credit(params) * num_seniors
    dependent = params.dependent_exemption_amount * num_dependents
    over = federal_agi - view.agi_phaseout_threshold
    if over <= 0:
        return personal + dependent
    steps = -(-over // view.exemption_credit_reduction_agi_step)
    each = steps * params.exemption_credit_reduction_per_step
    count = _PERSONAL_EXEMPTION_COUNT[filing_status] + num_seniors
    return (max(0, personal - each * count)
            + max(0, dependent - each * num_dependents))


def compute_standard_deduction(year: int, filing_status: FilingStatus) -> int:
    return ca_params.load(year).for_status(filing_status).standard_deduction


def compute_exemption_credit(year: int, filing_status: FilingStatus) -> int:
    return ca_params.load(year).for_status(filing_status).exemption_credit


class CaSeniorParamsPendingError(NotImplementedError):
    """A Form 540 line 9 (senior exemption) param is pending transcription
    (None) for the tax year. Refused by name: an untranscribed cutoff or
    credit must never compute as zero seniors or a zero credit."""

    def __init__(self, field: str, year: int) -> None:
        self.field = field
        self.year = year
        super().__init__(
            f"California params field {field!r} is pending transcription for "
            f"tax year {year}; the Form 540 line 9 senior exemption cannot be "
            "figured, so the return is refused rather than computed without it")


def ca_senior_count(config, params: ca_params.CaliforniaParams) -> int:
    """Form 540 line 9 count: 1 for the taxpayer, plus 1 for the spouse on a
    joint return, each when born strictly before ``params.senior_born_before``.

    The spouse is counted on married filing jointly only. A joint return
    without ``spouse_birthdate`` is refused (as the Form 1040 age boxes are),
    never counted as not-a-senior by default.
    """
    cutoff = params.senior_born_before
    if cutoff is None:
        raise CaSeniorParamsPendingError("senior_born_before", params.year)

    def born_before(value: str) -> bool:
        return datetime.date.fromisoformat(value) < cutoff

    joint = parse_filing_status(config.filing_status) is (
        FilingStatus.MARRIED_FILING_JOINTLY)
    if joint and not config.spouse_birthdate:
        raise ValueError(
            "Form 540 line 9 (senior exemption) for a married_filing_jointly "
            "return needs `spouse_birthdate` (ISO YYYY-MM-DD), which is blank "
            "in the scenario config.")
    count = int(born_before(config.birthdate))
    if joint:
        count += int(born_before(config.spouse_birthdate))
    return count


def _senior_exemption_credit(params: ca_params.CaliforniaParams) -> int:
    """The per-senior line 9 credit; refuses by name while pending."""
    credit = params.senior_exemption_credit
    if credit is None:
        raise CaSeniorParamsPendingError("senior_exemption_credit", params.year)
    return credit


def _walk_rate_schedule(schedule: list[tuple[int, float]], income: float) -> float:
    """Accumulate tax by walking the bracket schedule up to *income*.

    Each entry is (threshold_inclusive, marginal_rate_at_or_above_threshold).
    The bracket starting at threshold[i] ends at threshold[i+1] (exclusive).
    The top bracket has no upper bound.
    """
    tax = 0.0
    for i, (threshold_low, rate) in enumerate(schedule):
        if income <= threshold_low:
            break
        # Upper bound: next bracket's threshold, or infinity for the top bracket
        if i + 1 < len(schedule):
            threshold_high = schedule[i + 1][0]
        else:
            threshold_high = float("inf")
        taxable_in_bracket = min(income, threshold_high) - threshold_low
        tax += taxable_in_bracket * rate
    return tax


def compute_ca_tax(
    year: int,
    filing_status: FilingStatus,
    taxable_income: float | int,
) -> int:
    """California Form 540 line 31 — tax on taxable income.

    For unsupported years raises NotImplementedError (manifest-gated
    params.california.load).

    For taxable_income ≤ 0 returns 0.
    For 0 < taxable_income ≤ 100_000 uses the FTB Tax Table branch
    (see bin enumeration below); for taxable_income > 100_000 uses
    the FTB Rate Schedule branch directly. Returns the computed
    tax rounded to the nearest dollar (FTB convention).
    """
    rate_schedule = ca_params.load(year).for_status(filing_status).rate_schedule

    if taxable_income <= 0:
        return 0

    if taxable_income <= 50:
        # Special first bin: $1–$50 → tax 0 (status/year invariant)
        return 0

    if taxable_income <= 99_950:
        # Why: FTB Tax Table covers $1–$100,000 in fixed bins. Each regular
        # bin is 100 integers wide; the bin's published tax equals
        # round(rate_schedule_walk(bin_midpoint)), where the FTB uses the
        # INTEGER midpoint (bin_high - 50, e.g. 70,700 for the $70,651–$70,750
        # bin). Empirically the integer midpoint reproduces 8,008/8,008
        # published CA cells for 2024–2025 exactly; the half-dollar midpoint
        # (bin_high - 49.5) mismatched 64 of them by +$1 at rounding
        # boundaries (Layer-2 oracle, tests/test_tax_table_oracle.py). The
        # boundary discontinuity at $100,000 (Tax Table) → $100,001 (Rate
        # Schedule) is real (~$3–5 difference per FTB encoding) and is not a
        # bug — the two branches use distinct computation methods by FTB design.
        bin_high = 50 + 100 * math.ceil((taxable_income - 50) / 100)
        midpoint = bin_high - 50
        return irs_round(_walk_rate_schedule(rate_schedule, midpoint))

    if taxable_income <= 100_000:
        # Truncated last bin: $99,951–$100,000, integer midpoint $99,975
        midpoint = 99_975
        return irs_round(_walk_rate_schedule(rate_schedule, midpoint))

    # Rate Schedule branch: income > $100,000 — walk directly on taxable_income
    return irs_round(_walk_rate_schedule(rate_schedule, taxable_income))


def _compute_renters_credit(
    year: int,
    filing_status: FilingStatus,
    ca_agi: int,
) -> int:
    """CA renter's credit. Per oracle Q4: gate uses CA AGI (not federal)."""
    view = ca_params.load(year).for_status(filing_status)
    if ca_agi > view.renter_credit_agi_threshold:
        return 0
    return view.renter_credit_amount


def compute(
    year: int,
    filing_status: FilingStatus,
    federal_agi: int,
    ca_agi: int,
    ca540: CA540Return,
    *,
    num_dependents: int = 0,
    num_seniors: int = 0,
    ca_itemized: int | None = None,
    spouse_itemizes: bool | None = None,
    renter_credit_eligible: bool = False,
    ca_withholding: float = 0,
) -> dict[str, int | FilingStatus | None]:
    """California Form 540 final-liability compute.

    Pipeline: deduction selection → taxable income →
    CA tax → exemption credits (reduced over the AGI line) → renter's credit (CA AGI
    gate per oracle Q4) → voluntary contributions → final liability.

    The ``ca540`` dataclass carries the user-supplied CA-return inputs
    that don't fit on Form 540's per-line schema:
    ``estimated_payments``, ``use_tax``, ``estimated_tax_penalty``,
    ``ptet_credit``, ``voluntary_contributions``. ``num_dependents``
    stays a separate kwarg because it derives from the federal scenario
    (``len(scenario.config.dependents)``), not from CA540Return.
    ``num_seniors`` is the Form 540 line 9 count (``ca_senior_count`` over
    the scenario config, at the orchestrator call-site), a kwarg for the same
    reason ``num_dependents`` is.
    ``ca_itemized`` stays a separate kwarg because it's a scenario-time
    decision (Sch CA-derived), not stored on CA540Return.
    ``spouse_itemizes`` (separate filers) takes the choice away: true uses the
    itemized total even when smaller, false uses the standard deduction.
    ``renter_credit_eligible`` likewise stays a kwarg pending its
    promotion to a CA540Return field (v1 follow-up). ``ca_withholding``
    is Form 540 line 71 — the sum of CA-attributed W-2 box-17 withholding
    (see the orchestrator call-site, which sums ``scenario.w2s`` by
    ``w.state == "CA"``); it stays a separate kwarg for the same reason
    ``num_dependents`` does — it derives from the federal scenario's W-2s,
    not from CA540Return. Rounded once here; never capped.

    Returns flat dict keyed by ``f540_<semantic>``; all values are int
    (post-``irs_round`` where the input is float).

    Raises NotImplementedError when taxable income is high enough to owe the
    line 62 tax, which is not modeled.
    """
    params = ca_params.load(year)

    # Form 540 takes whole dollars, so each line rounds half up here, once,
    # and everything below works from the printed amounts. Withholding, which
    # several W-2s feed, arrives as a sum that still has its cents.
    estimated_payments = irs_round(ca540.estimated_payments)
    use_tax = irs_round(ca540.use_tax)
    estimated_tax_penalty = irs_round(ca540.estimated_tax_penalty)
    withholding = irs_round(ca_withholding)
    # Each fund prints on its own line; line 110 adds the printed lines.
    fund_lines = voluntary_contributions.fund_lines(
        ca540.voluntary_contributions, year, num_seniors,
        params.senior_exemption_credit)
    voluntary_total = sum(fund_lines.values())
    # Line 112: rounded, stays None when unstated (the emit step
    # decides whether unstated is acceptable). Deliberately NOT part of
    # f540_total_liability, which is the tax position.
    interest_and_penalties = (
        None if ca540.interest_and_penalties is None
        else irs_round(ca540.interest_and_penalties))
    ptet_credit = irs_round(ca540.ptet_credit)

    std_ded = compute_standard_deduction(year, filing_status)
    if spouse_itemizes is None:
        deduction = max(std_ded, ca_itemized or 0)
    else:
        deduction = (ca_itemized or 0) if spouse_itemizes else std_ded
    taxable_income = max(0, ca_agi - deduction)
    if taxable_income > params.line_62_income_threshold:
        raise NotImplementedError(
            f"California taxable income of ${taxable_income:,} is over "
            f"${params.line_62_income_threshold:,}, so this return owes the "
            f"{_LINE_62_NAME[year]} (Form 540 line 62), which tenforty "
            f"does not calculate. Prepare this California return outside "
            f"tenforty.")
    ca_tax = compute_ca_tax(year, filing_status, taxable_income)

    # Exemption credits: line 7 (personal) + line 9 (senior) + line 10
    # (dependents), reduced for a high federal AGI.
    exemption = _exemption_credits(
        params, filing_status, irs_round(federal_agi),
        num_seniors, num_dependents)

    # Renter's credit
    renters = _compute_renters_credit(year, filing_status, ca_agi) if renter_credit_eligible else 0

    total_credits = exemption + renters + ptet_credit

    # The credits are NONREFUNDABLE, and the liability follows the form's own
    # two clamps (wording verified identical on all five years' forms and
    # booklets, 2021-2025):
    #   line 33: "Subtract line 32 from line 31. If less than zero, enter 0."
    #   line 48: "Subtract line 47 from line 35. If less than zero, enter 0."
    # Line 35 == line 33 here (line 34 is not modeled); line 47 is the renter
    # credit plus the PTET credit. A single unclamped `tax − credits` let a
    # credit larger than the tax surface as a phantom overpayment in
    # f540_total_liability (which Schedule X reads), while the printed lines —
    # clamped in mappings/pdf_f540 — showed zero.
    line_33 = max(0, ca_tax - exemption)
    line_47 = renters + ptet_credit
    # The exemption and renter credits are use-or-lose, so the clamp is the
    # whole story for them. An unused PTET credit instead CARRIES FORWARD (form
    # FTB 3804-CR), and no credit carryover is modeled: clamping it away would
    # leave next year's return wrong with no warning. Refuse instead.
    #
    # BOUNDARY: "a PTET credit is present AND line 47 exceeds line 35". The
    # order in which the renter and PTET credits are applied (R&TC §17039) has
    # NOT been verified from an authoritative source, so the broad side is
    # chosen. If the renter credit is applied first, this boundary is EXACT:
    # the unused PTET credit, PTET − min(PTET, max(0, line 35 − renter)), is
    # positive precisely when PTET > 0 and renter + PTET > line 35. Only if
    # the PTET credit were applied first would it refuse some returns whose
    # PTET credit is in fact fully used. So it is either exact or safely
    # conservative; narrow it only if the §17039 order is pinned from source.
    if ptet_credit > 0 and line_47 > line_33:
        raise NotImplementedError(
            f"`ptet_credit` ({ptet_credit}) cannot be fully used in {year}: "
            f"line 47 credits ({line_47} = renter's credit {renters} + PTET "
            f"credit {ptet_credit}) exceed the tax they can offset (Form 540 "
            f"line 35, {line_33}). The unused pass-through entity elective tax "
            "credit is a carryover to later years, figured on form FTB "
            "3804-CR, and tenforty does not model credit carryovers — "
            "clamping it to the tax would silently drop the carryover. File "
            "by hand, or enter only the PTET credit used this year and track "
            "the FTB 3804-CR carryover yourself."
        )
    line_48 = max(0, line_33 - line_47)

    final = (
        line_48
        + voluntary_total      # voluntary contributions ADD to liability
        + use_tax
        + estimated_tax_penalty
        - estimated_payments
        # CA 540 line 71 — W-2 box-17 CA withholding. This term was OMITTED
        # entirely until 2026-07-16 (f540 balance had no withholding line;
        # f540_line71_ca_withholding was producer-less), making
        # total_liability wrong by the full withholding for every CA W-2
        # return. Summed upstream from the scenario's W-2s (by
        # state=="CA"), never capped. Reference oracle models it
        # identically (ca_540_reference line 71 → line 78 → balance).
        - withholding
    )

    return {
        # Line 13 — federal AGI carried from federal Form 1040 line 11. The
        # CA return starts from this; it was never emitted, so 540 line 13
        # printed blank on every emit.
        "f540_federal_agi": irs_round(federal_agi),
        "f540_ca_agi": irs_round(ca_agi),
        "f540_deduction": irs_round(deduction),
        "f540_taxable_income": irs_round(taxable_income),
        "f540_ca_tax": ca_tax,
        "f540_exemption_credit": exemption,
        "f540_renter_credit": renters,
        "f540_ptet_credit": ptet_credit,
        "f540_total_credits": irs_round(total_credits),
        **{voluntary_contributions.result_key(code): amount
           for code, amount in fund_lines.items()},
        "f540_voluntary_contributions": voluntary_total,
        "f540_use_tax": use_tax,
        "f540_estimated_tax_penalty": estimated_tax_penalty,
        "f540_interest_and_penalties": interest_and_penalties,
        "f540_estimated_payments": estimated_payments,
        "f540_line71_ca_withholding": withholding,
        "f540_total_liability": irs_round(final),
        "f540_filing_status": filing_status,
    }


# Form 540 line 7 "Personal": enter 1 in the box for filing status 1, 3 or 4
# (Single, MFS, HOH) and 2 for filing status 2 or 5 (MFJ, QSS). Line 6 ("someone
# can claim you") reduces this, but that box is not modeled, so it stays unset.
_PERSONAL_EXEMPTION_COUNT: dict[FilingStatus, int] = {
    FilingStatus.SINGLE: 1,
    FilingStatus.MARRIED_FILING_SEPARATELY: 1,
    FilingStatus.HEAD_OF_HOUSEHOLD: 1,
    FilingStatus.MARRIED_FILING_JOINTLY: 2,
    FilingStatus.QUALIFYING_WIDOW: 2,
}


def presentation_keys(
    config,
    w2s: Sequence,
    year: int,
) -> dict[str, object]:
    """Non-money / presentation values for the Form 540 face, from the scenario.

    Header identity, date of birth, the "address is the same as your principal
    residence" box (only when the scenario states it), the line 92 full-year
    health-care-coverage box (a stated coverage gap raises: FTB 3853 is not
    modeled), the line 7 / line 9 / line 10
    exemption count-and-amount boxes, line 11 and line 12. Values here are
    SCENARIO-derived (not compute outputs); the orchestrator merges them into
    the CA results dict and ``pdf_f540`` places them.

    * Line 7 amount = count x per-person credit, where the per-person credit is
      the year's ``exemption_credit[filing_status]`` split over the count (the
      param table already stores the MFJ/QSS figure as 2 x the single figure).
    * Line 9 = ``ca_senior_count`` x the year's ``senior_exemption_credit``;
      omitted entirely at zero (blank-by-design).
    * Line 10 = number of dependents x the year's dependent exemption amount;
      omitted entirely at zero (blank-by-design). Line 8 (blind) not modeled —
      no input.
    * Line 11 = line 7 + line 9 + line 10, before any reduction for a high
      federal AGI. ``f540_exemption_credit`` (line 32) is after it.
    * Line 12 = the sum of W-2 box 16 (``W2.state_wages``) across all W-2s, per
      the 540 instruction "State wages from your federal Form(s) W-2, box 16".
      Printed only when the return has W-2s. (The CA compute does not aggregate
      box 16 anywhere else — only the test oracle takes it as an input.)
    """
    params = ca_params.load(year)
    fs = config.filing_status
    count = _PERSONAL_EXEMPTION_COUNT[fs]
    personal_total = compute_exemption_credit(year, fs)
    if personal_total % count:
        raise ValueError(
            f"{year} exemption credit {personal_total} for {fs.value} is not a "
            f"multiple of the personal-exemption count {count}")
    seniors = ca_senior_count(config, params)
    senior_total = _senior_exemption_credit(params) * seniors
    dependents = len(config.dependents)
    dependent_total = params.dependent_exemption_amount * dependents

    out: dict[str, object] = {
        "f540_taxpayer_first_name": config.first_name,
        "f540_taxpayer_middle_initial": config.middle_initial,
        "f540_taxpayer_last_name": config.last_name,
        "f540_taxpayer_dob": _mm_dd_yyyy(config.birthdate),
        "f540_address_street": config.address,
        "f540_address_city": config.address_city,
        "f540_address_state": config.address_state,
        "f540_address_zip": config.address_zip,
        "f540_residence_county": config.county,
        "f540_line7_count": count,
        "f540_line7_amount": personal_total,
        "f540_line11_exemption_amount": (
            personal_total + senior_total + dependent_total),
    }
    # The spouse block follows the filing status, never name presence: a
    # joint return always carries it (a blank spouse identity is refused at
    # emit); married filing separately prints it when named, as before; every
    # other status carries none.
    if fs == FilingStatus.MARRIED_FILING_JOINTLY or (
            fs == FilingStatus.MARRIED_FILING_SEPARATELY
            and (config.spouse_first_name or config.spouse_last_name)):
        out["f540_spouse_first_name"] = config.spouse_first_name
        out["f540_spouse_last_name"] = config.spouse_last_name
        out["f540_spouse_ssn"] = config.spouse_ssn
    # Side 1 "Spouse's/RDP's DOB": a joint return only. Its birthdate is
    # already required above (line 9 refuses a joint return without it), so
    # the box always backs the spouse's line 9 senior count.
    if fs == FilingStatus.MARRIED_FILING_JOINTLY:
        out["f540_spouse_dob"] = _mm_dd_yyyy(config.spouse_birthdate)
    if config.full_year_health_care_coverage is False:
        raise NotImplementedError(
            "`full_year_health_care_coverage` is false: the household did not "
            f"have full-year health care coverage in {year}, so the return owes "
            "an Individual Shared Responsibility penalty (Form 540 line 92) or "
            "an exemption from it, both figured on form FTB 3853. tenforty does "
            "not model FTB 3853, and printing line 92 blank would understate "
            "the tax. File by hand, or set the flag to true if every household "
            "member in fact had qualifying coverage for the whole year."
        )
    if config.full_year_health_care_coverage:
        # Line 92 box; its on-state on every year's template (see pdf_f540).
        # Unstated (None) emits nothing here — the orchestrator refuses it at
        # PDF-emit time.
        out["f540_full_year_coverage_checkbox"] = "/Yes"
    if config.address_is_principal_residence:
        # The box's on-state on every year's template (see pdf_f540).
        out["f540_address_is_residence_checkbox"] = "/Yes"
    if seniors:
        out["f540_line9_count"] = seniors
        out["f540_line9_amount"] = senior_total
    if dependents:
        out["f540_line10_count"] = dependents
        out["f540_line10_amount"] = dependent_total
    if w2s:
        out["f540_line12_state_wages"] = irs_round(sum(w.state_wages for w in w2s))
    # Line 116 direct deposit, as stated; `pdf_f540` prints it only when
    # line 115 shows a refund.
    deposit = refund_direct_deposit(config)
    if deposit is not None:
        (out["f540_refund_routing_number"], out["f540_refund_account_number"],
         out["f540_refund_account_type"]) = deposit
    # Drop empty identity strings so a missing field stays blank, never "".
    return {k: v for k, v in out.items() if v != ""}




# --- printed lines (ruling A1: every printed value is a compute key) --------
#
# Form 540 lines that are arithmetic over other lines, computed here from the
# merged CA values (this module's compute + presentation keys + Schedule CA),
# so the PDF mapping only translates keys to cells. One function serves every
# year: the booklet text for these lines is identical 2021-2025, except that
# the 2021 form's total tax is line 65 (it inserts a line 64, Excess APAS
# repayment), so 2021 carries `f540_line_65_total_tax` in place of line 64.
#
# Unmodeled lines enter as explicit 0 TERMS, each named for the line it
# stands for. No key exists for them: absent because unmodeled stays absent;
# a future feature for one of them adds its value to these sums.
#
# Lines 111, 114, 115 and 116 print blank in some cases; their keys are then
# ABSENT (blank = not computed for this return), never 0.

REFUND_DEPOSIT_KEYS = (
    "f540_refund_routing_number", "f540_refund_account_number",
    "f540_refund_account_type")

LINE_15 = "f540_line_15_agi_after_subtractions"
# Line 31 method: True = Tax Table box, False = Tax Rate Schedule box.
LINE_31_TAX_TABLE = "f540_line_31_tax_table"
LINE_33 = "f540_line_33_tax_less_exemption_credits"
LINE_35 = "f540_line_35_tax_before_credits"
# Form 540 line 47 AS PRINTED: lines 40 through 46 (line 40 child and
# dependent care, lines 43-45 credit entries, line 46 renter's credit) plus
# the PTET credit applied there. NOT f540_total_credits, which also holds the
# line 32 exemption credits and feeds this module's total liability: while
# lines 40 and 43-45 are unmodeled, line 47 == f540_total_credits -
# f540_exemption_credit (pinned by tests/test_compute_keys_f540.py).
LINE_47 = "f540_line_47_credits_lines_40_through_46"
LINE_48 = "f540_line_48_tax_after_credits"
LINE_64 = "f540_line_64_total_tax"
LINE_65_2021 = "f540_line_65_total_tax"
LINE_78 = "f540_line_78_total_payments"
LINE_93 = "f540_line_93_payments_balance"
LINE_94 = "f540_line_94_use_tax_balance"
LINE_95 = "f540_line_95_payments_after_isr_penalty"
LINE_96 = "f540_line_96_isr_penalty_balance"
LINE_97 = "f540_line_97_overpaid_tax"
LINE_99 = "f540_line_99_overpaid_tax_available"
LINE_100 = "f540_line_100_tax_due"
LINE_111 = "f540_line_111_amount_you_owe"
LINE_114 = "f540_line_114_total_amount_due"
LINE_115 = "f540_line_115_refund"
LINE_116 = "f540_line_116_direct_deposit_amount"
NO_USE_TAX = "f540_line_91_no_use_tax"
# Third-party designee "No": a modeled-SCOPE constant. tenforty models no
# designee (config `third_party_designee: true` is refused at load), so the
# answer is always No. A designee feature must change this key, not the
# mapping.
DESIGNEE_NO = "f540_designee_no"


# The total tax prints on line 65 in 2021 (line 64 there is Excess APAS
# repayment) and on line 64 from 2022.
_TOTAL_TAX_KEY = {2021: LINE_65_2021, 2022: LINE_64, 2023: LINE_64,
                  2024: LINE_64, 2025: LINE_64}


def total_tax_key(year: int) -> str:
    """The total-tax key for the year's own printed line."""
    return _TOTAL_TAX_KEY[year]


def printed_line_keys(year: int, values: Mapping[str, object]) -> dict:
    """The printed Form 540 lines computed from the merged CA values."""
    v = values
    # Line 15 = line 13 - line 14 (federal AGI less Schedule CA subtractions).
    line_15 = v["f540_federal_agi"] - v["sch_ca_total_subtractions"]
    # Line 33 = max(0, line 31 - line 32).
    line_33 = max(0, v["f540_ca_tax"] - v["f540_exemption_credit"])
    line_34 = 0          # Schedule G-1 / FTB 5870A tax: unmodeled
    line_35 = line_33 + line_34
    line_47 = (
        v["f540_renter_credit"]          # line 46
        + v.get("f540_ptet_credit", 0)   # PTET credit
        + 0                              # line 40 child/dependent care: unmodeled
        + 0                              # line 43 credit: unmodeled
        + 0                              # line 44 credit: unmodeled
        + 0                              # line 45 other credits: unmodeled
    )
    line_48 = max(0, line_35 - line_47)
    total_tax = (
        line_48
        + 0                              # line 61 AMT: unmodeled
        + 0                              # line 62 behavioral health tax: unmodeled
        + 0                              # line 63 other taxes: unmodeled
        + 0                              # 2021 only, line 64 Excess APAS: unmodeled
    )
    line_78 = (
        v.get("f540_line71_ca_withholding", 0)   # line 71
        + v["f540_estimated_payments"]           # line 72
        + 0                              # line 73 592-B/593 withholding: unmodeled
        + 0                              # line 74: unmodeled
        + 0                              # line 75 CalEITC: unmodeled
        + 0                              # line 76 YCTC: unmodeled
        + 0                              # line 77: unmodeled
    )
    use_tax = v["f540_use_tax"]                  # line 91
    line_92 = 0                          # ISR penalty: unmodeled
    line_93 = max(0, line_78 - use_tax)
    line_94 = max(0, use_tax - line_78)
    line_95 = max(0, line_93 - line_92)
    line_96 = max(0, line_92 - line_93)
    line_97 = max(0, line_95 - total_tax)
    line_98 = 0                          # applied to next year's estimate: unmodeled
    line_99 = line_97 - line_98
    line_100 = max(0, total_tax - line_95)
    line_110 = v["f540_voluntary_contributions"]
    line_112 = v.get("f540_interest_and_penalties") or 0
    line_113 = v["f540_estimated_tax_penalty"]
    # Line 111: "If you do not have an amount on line 99, add line 94, line
    # 96, line 100, and line 110 ... If you have an amount on line 99 and the
    # amount on line 110 is more than line 99, subtract line 99 from line
    # 110." Line 113 is not part of line 111.
    if line_99 > 0:
        line_111 = line_110 - line_99 if line_110 > line_99 else None
    else:
        owed = line_94 + line_96 + line_100 + line_110
        line_111 = owed if owed > 0 else None
    # Line 114: an amount on line 111 -> add lines 111, 112 and 113;
    # otherwise the part of lines 110 + 112 + 113 that line 99 does not cover.
    if line_111 is not None:
        line_114 = line_111 + line_112 + line_113
    else:
        excess = line_110 + line_112 + line_113 - line_99
        line_114 = excess if excess > 0 else None
    # Line 115: the refund, blank when an amount is due or nothing is overpaid.
    if line_114 is not None or line_99 <= 0:
        line_115 = None
    else:
        line_115 = line_99 - (line_110 + line_112 + line_113)
    # Line 116: the refund to deposit, when the scenario states direct
    # deposit and line 115 is a positive amount.
    depositing = all(v.get(k) is not None for k in REFUND_DEPOSIT_KEYS)
    line_116 = (line_115 if depositing and line_115 is not None
                and line_115 > 0 else None)
    out = {
        LINE_15: line_15,
        # Line 31: the Tax Table for taxable income (line 19) at or below the
        # year's ceiling (inclusive), the Tax Rate Schedules above it.
        LINE_31_TAX_TABLE: v["f540_taxable_income"]
        <= ca_params.load(year).tax_table_taxable_income_ceiling,
        LINE_33: line_33,
        LINE_35: line_35,
        LINE_47: line_47,
        LINE_48: line_48,
        total_tax_key(year): total_tax,
        LINE_78: line_78,
        LINE_93: line_93,
        LINE_94: line_94,
        LINE_95: line_95,
        LINE_96: line_96,
        LINE_97: line_97,
        LINE_99: line_99,
        LINE_100: line_100,
        NO_USE_TAX: use_tax == 0,
        DESIGNEE_NO: True,
    }
    for key, value in ((LINE_111, line_111), (LINE_114, line_114),
                       (LINE_115, line_115), (LINE_116, line_116)):
        if value is not None:
            out[key] = value
    return out


def interest_and_penalties_must_be_stated(values: Mapping[str, object]) -> bool:
    """Whether line 112 may NOT be left unstated on this return.

    A pure refund return (nothing on lines 110, 112 or 113, no amount on line
    111) takes the line 115 "No" branch and never reads line 112. Any other
    return carries line 112 into line 114 or line 115, so an unstated value
    there would silently count as zero. Reads the computed line 111.
    """
    return (values.get(LINE_111) is not None
            or values["f540_voluntary_contributions"] != 0
            or values["f540_estimated_tax_penalty"] != 0)
