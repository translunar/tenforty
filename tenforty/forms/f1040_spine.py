"""Form 1040 native spine assembly.

Replaces the Excel-workbook evaluation path with native Python. Mirrors
the 1040 line flow year-agnostically: every year-specific value comes
from ``params`` (a ``FederalParams`` instance). No ``if year ==`` branches
and no year-specific numeric literals here.

Scoped path: the (year, filing status) pairs declared in
``years.NATIVE_SPINE_STATUSES``. An undeclared pair raises
NotImplementedError at entry.

``compute_spine`` does NOT invoke the schedules itself; the orchestrator
calls each schedule's ``compute`` and passes the results as
``schedule_results: dict[str, dict]``.  Key contract for each schedule's
sub-dict (the orchestrator is responsible for providing these keys):

    schedule_results["sch_1"]  — Schedule 1 Part I / Part II line totals
        "sch_1_line_10_total_additional_income"   — Sch 1 line 10 total
        "sch_1_line_26_total_adjustments"          — Sch 1 line 26 total
        per-line breakdown keys (see OUTPUTS[2025])

    schedule_results["sch_a"]  — Schedule A itemized total
        "schedule_a_total"  — total itemized deductions, every year
        "sch_a_line_5e_salt_capped"

    schedule_results["sch_d"]  — Schedule D cap-gain/loss
        "sch_d_line_15_net_long"  — net long-term capital gain (line 15)
        "sch_d_line_16_total"     — net capital gain/loss (line 16)

    schedule_results["sch_e"]  — Schedule E Part I / Part II totals
        "sch_e_line_26_total"       — Part I rental net total (line 26)
        "sch_e_line_41_total_pte"   — Part II K-1 pass-through total (line 41)

    schedule_results["f8959"]  — Form 8959 additional Medicare
        "f8959_line_18"        — total additional Medicare tax
        "f8959_line_24"        — additional Medicare withheld

    schedule_results["f8995"]  — Form 8995 QBI deduction
        "qbi_deduction"             — final QBI deduction (1040 line 13)

    schedule_results["f8582"]  — Form 8582 passive activity
        "f8582_line_11_allowed_loss"

Output keys match ``F1040.OUTPUTS[2025]`` exactly so PDF mappings and
CA consumers are unaffected.
"""

import datetime
from dataclasses import dataclass

from tenforty import years as year_manifest
from tenforty.attestations import enforce_named_refusal
from tenforty.forms import f8962 as form_f8962
from tenforty.forms.eic import compute_eic
from tenforty.forms.f1040_tax import qdcgt_tax
from tenforty.models import (
    FilingStatus, HohMaritalStatus, K1FanoutData, Scenario,
    SeparationDecreeKind, TaxReturnConfig, parse_filing_status,
)
from tenforty.params import f8962 as params_f8962
from tenforty.params.federal import FederalParams
from tenforty.rounding import irs_round, irs_round_total
from tenforty.tax_exempt_interest import tax_exempt_interest_total
from tenforty.scenario import (
    qp_on_qualifying_child_path, validate_head_of_household)


class AgedParamsPendingError(NotImplementedError):
    """A scalar age param (``aged_born_before``) is pending transcription.

    Subclasses NotImplementedError so the fail-closed refusal handling
    treats it as an unsupported-scope refusal, never a base-deduction
    fallback."""

    def __init__(self, field: str, year: int) -> None:
        self.field = field
        self.year = year
        super().__init__(
            f"Federal params field {field!r} is pending transcription for "
            f"tax year {year}; the Form 1040 aged standard deduction cannot "
            f"be figured, so the return is refused rather than computed "
            f"with the base standard deduction")


def age_box_values(config: TaxReturnConfig,
                   aged_born_before: datetime.date) -> dict[str, bool]:
    """The Form 1040 age checkboxes ("You: Were born before ..." / "Spouse:
    Was born before ..."), as a pure decision over ``config``.

    ``aged_born_before`` is the year's exclusive cutoff date: born strictly
    before it meets the condition. The taxpayer box follows ``birthdate``;
    the spouse box is set only on a joint return and follows
    ``spouse_birthdate``. A joint return without a spouse birthdate is
    refused (the loader requires it; a config built around the loader must
    not count an aged spouse as not aged by default).

    The one implementation of the age test: the checkbox emit
    (``orchestrator.form_1040_age_box_values``) and the deduction count
    (``age_boxes``) both read it.
    """
    def born_before(field: str) -> bool:
        value = getattr(config, field)
        try:
            born = datetime.date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError(
                f"Form 1040 age checkboxes need `{field}` as an ISO "
                f"YYYY-MM-DD date; got {value!r}.") from None
        return born < aged_born_before

    joint = parse_filing_status(config.filing_status) is (
        FilingStatus.MARRIED_FILING_JOINTLY)
    if joint and not config.spouse_birthdate:
        raise ValueError(
            "Form 1040 age checkboxes for a married_filing_jointly return "
            "need `spouse_birthdate` (ISO YYYY-MM-DD), which is blank in the "
            "scenario config.")
    return {
        "age_taxpayer_born_before": born_before("birthdate"),
        "age_spouse_born_before": joint and born_before("spouse_birthdate"),
    }


def age_boxes(config: TaxReturnConfig, params: FederalParams) -> int:
    """Number of Form 1040 "born before" boxes checked: the taxpayer, plus
    the spouse on married filing jointly only, each when born strictly
    before ``params.aged_born_before``. Refuses by name while the cutoff is
    pending."""
    cutoff = params.aged_born_before
    if cutoff is None:
        raise AgedParamsPendingError("aged_born_before", params.year)
    return sum(age_box_values(config, cutoff).values())


def standard_deduction_for(config: TaxReturnConfig,
                           params: FederalParams) -> int:
    """Form 1040 line 12 standard deduction: the filing status's column plus
    ``age_boxes`` x the status's ``additional_standard_deduction``.

    The ONLY reader of the federal ``standard_deduction`` column (pinned by
    tests/test_age_condition.py::StandardDeductionChokepointTests), so no
    consumer can read the base amount for an aged filer. Both age inputs
    are read unconditionally: either one pending refuses by name
    (AgedParamsPendingError / UnsupportedStatusError, both
    NotImplementedError), fail-closed even for a filer who is not aged.
    """
    view = params.for_status(config.filing_status)
    base = view.standard_deduction
    per_box = view.additional_standard_deduction
    return base + age_boxes(config, params) * per_box


@dataclass(frozen=True)
class IncomePreamble:
    """Form 1040 income/AGI figures derived once from inputs + schedule results.

    Single source of truth for the line 1-15 arithmetic so the orchestrator's
    f8995/f8582 pre-pass stub and ``compute_spine`` cannot drift. The
    orchestrator computes Schedule A first — it depends only on AGI, and QBI
    is below-the-line on 1040 line 13, so there is no circularity — then
    ``resolve_deductions`` feeds f8995/f8582 the ACTUAL (itemized-aware)
    deduction via the stub's ``taxable_income_before_qbi_deduction``.
    ``compute_spine`` takes its deduction-SELECTION fields (std vs.
    itemized, ``total_deductions``) from that same ``resolve_deductions``
    call, but it deliberately RECOMPUTES taxable-income-before-QBI itself,
    UNFLOORED — the helper's ``taxable_income_before_qbi`` field is floored
    at zero (needed for f8995/f8582's income-limit gates), while the
    spine's own 1040 line-15 math requires the unfloored value. Feeding
    the spine the helper's floored field instead of its own unfloored
    local reintroduces the bug the tests in
    ``tests/test_compute_spine_unfloored_taxable_income.py`` guard against.

    Attributes:
        wages:               1040 line 1a (sum of W-2 box 1).
        taxable_interest:    1040 line 2b component from 1099-INT box 1 only.
            NOT the authoritative line 2b — see taxable_interest_total.
        taxable_interest_k1: 1040 line 2b component from the K-1s' interest
            (IRC 1366(b) conduit treatment), consumed from the fanout.
        taxable_interest_total: 1040 line 2b authoritative TOTAL
            (the same amounts added with their cents and rounded once, so the
            two components may not add up to it).
        ordinary_divs:       1040 line 3b component from 1099-DIV box 1a only.
            NOT the authoritative line 3b — see ordinary_divs_total.
        ordinary_divs_k1:    1040 line 3b component from the K-1s' ordinary
            dividends (IRC 1366(b)), consumed from the fanout.
        ordinary_divs_total: 1040 line 3b authoritative TOTAL
            (rounded once, as line 2b is).
        qualified_divs:      1040 line 3a component from 1099-DIV box 1b only.
        qualified_divs_k1:   1040 line 3a component from K-1 box 5b
            (IRC 1366(b) conduit treatment), consumed from the fanout.
        qualified_divs_total: 1040 line 3a authoritative TOTAL
            (rounded once, as line 2b is).
        schd_line16:         Schedule D line 16 net capital gain/loss (TRUE
            uncapped total — this is what Schedule D itself reports; it is
            NOT what reaches 1040 line 7/line 9, see schd_line21_allowed).
        schd_line21_allowed: Schedule D line 21 — the §1211(b)-capped amount
            (net capital loss limited to $3,000 / $1,500 MFS; equals
            schd_line16 whenever there's a gain or the loss is within the
            cap). This is what actually reaches 1040 line 7 and feeds
            total_income/line 9. Line 21 is loss-only: on a gain or zero
            it is schd_line16 itself; on a loss it is read strictly from
            sch_d's line 21 key.
        sch_1_line_10:       Schedule 1 line 10 total additional income.
        sch_1_line_26:       Schedule 1 line 26 total adjustments.
        total_income:        1040 line 9.
        agi:                 1040 line 11.
        magi:                Modified AGI (= AGI in the native-spine scope).
        net_capital_gain:    QDCGT net capital gain =
            max(0, min(Sch D line 15, line 16)). The IRS QDCGT worksheet
            caps the preferential base at line 15 (net LONG-TERM gain) —
            a net SHORT-TERM gain (which inflates line 16 = line 7 + line
            15 above line 15) must stay ORDINARY income, not preferential.
            (Bug #10, found 2026-07-18: this previously used line 16 alone,
            over-including a net ST gain and undertaxing such returns.)
            Equals the workbook's NetCapitalGain named range. Qualified
            dividends are NOT included here — they are added separately,
            downstream, by consumers that each receive the authoritative
            ``qualified_divs_total`` computed by this preamble: qdcgt_tax
            (as the ``qualified_dividends`` argument) and f8995 (via the
            orchestrator's f1040 stub, i.e. ``upstream["f1040"]
            ["qualified_dividends"]`` — NOT ``fanout.qualified_dividends_
            aggregate``, which is only the K-1 component; see the guard
            comment on ``K1FanoutData.qualified_dividends_aggregate`` in
            tenforty/models.py). Keeping qualified dividends separate here
            prevents double-counting when qdcgt_tax computes
            ``preferential = qualified_dividends + net_capital_gain``.
        taxable_income_before_qbi_std:  AGI − standard deduction, floored at 0.
            No longer what feeds f8995/f8582 — the orchestrator's pre-pass
            feeds those forms the ACTUAL (itemized-aware) deduction via
            ``resolve_deductions`` instead (see the deduction-resolution
            step in ``ReturnOrchestrator._compute_native_schedules``). Retained for
            its one remaining consumer, ``tests/test_pdf_1040_mapping.py``;
            removing the field entirely is a separate, out-of-scope proposal.
    """
    wages: int
    taxable_interest: int
    ordinary_divs: int
    qualified_divs: int
    qualified_divs_k1: int
    qualified_divs_total: int
    taxable_interest_k1: int
    taxable_interest_total: int
    ordinary_divs_k1: int
    ordinary_divs_total: int
    schd_line16: int
    schd_line21_allowed: int
    sch_1_line_10: int
    sch_1_line_26: int
    total_income: int
    agi: int
    magi: int
    net_capital_gain: int
    taxable_income_before_qbi_std: int


def compute_income_preamble(
    scenario: Scenario,
    params: FederalParams,
    schedule_results: dict[str, dict],
    k1_fanout: "K1FanoutData | None" = None,
) -> IncomePreamble:
    """Compute the shared 1040 income → AGI preamble (lines 1-11 + helpers).

    Called from both the orchestrator's f8995/f8582 pre-pass (to build the
    upstream f1040 stub) and ``compute_spine`` so the AGI/total-income math has
    a single definition.  ``schedule_results`` need only contain ``sch_1`` and
    ``sch_d`` for this computation; missing keys default to 0.

    Args:
        scenario: The tax scenario (filer inputs).
        params: Year-specific federal parameters.
        schedule_results: Keyed dict of schedule return dicts (sch_1, sch_d, …).

    Returns:
        IncomePreamble with the line 1-11 figures, plus
        ``taxable_income_before_qbi_std`` (a std-deduction-based figure kept
        only for its one remaining test consumer — see that field's
        docstring above; it is not what feeds f8995/f8582).
    """
    sch_1 = schedule_results.get("sch_1", {})
    sch_d = schedule_results.get("sch_d", {})

    wages = irs_round(sum(w.wages for w in scenario.w2s))
    taxable_interest = irs_round(sum(f.interest for f in scenario.form1099_int))
    ordinary_divs = irs_round(
        sum(f.ordinary_dividends for f in scenario.form1099_div)
    )
    qualified_divs = irs_round(
        sum(f.qualified_dividends for f in scenario.form1099_div)
    )
    # 1040 line 3a is the TOTAL of qualified dividends from every source.
    # 1099-DIV box 1b is one component; a K-1's box 5b is another (IRC 1366(b)
    # conduit treatment — S-corp items keep their character in the
    # shareholder's hands). The K-1 component is CONSUMED from the fanout,
    # never re-summed here, so each component is aggregated exactly once.
    _fanout = k1_fanout if k1_fanout is not None else K1FanoutData.empty()
    qualified_divs_k1 = irs_round(_fanout.qualified_dividends_aggregate)
    # 1040 lines 2b and 3b are likewise TOTALS across every source. A 1099-INT
    # / 1099-DIV is one component; a K-1's interest / ordinary dividends is
    # another (IRC 1366(b) conduit treatment — S-corp items keep their
    # character in the shareholder's hands). Both K-1 components are CONSUMED
    # from the fanout, never re-summed here, so each is aggregated exactly
    # once.
    #
    # The totals add every amount with its cents and round once, as Schedule B
    # does (forms/sch_b.py). Line 3a must too, or it could exceed 3b. The
    # rounded components may not add up to the totals.
    taxable_interest_k1 = sum(
        irs_round(pa.amount) for pa in _fanout.sch_b_interest_additions
    )
    ordinary_divs_k1 = sum(
        irs_round(pa.amount) for pa in _fanout.sch_b_dividend_additions
    )
    qualified_divs_total = irs_round_total([
        *(f.qualified_dividends for f in scenario.form1099_div),
        _fanout.qualified_dividends_aggregate])
    taxable_interest_total = irs_round_total([
        *(f.interest for f in scenario.form1099_int),
        *(pa.amount for pa in _fanout.sch_b_interest_additions)])
    ordinary_divs_total = irs_round_total([
        *(f.ordinary_dividends for f in scenario.form1099_div),
        *(pa.amount for pa in _fanout.sch_b_dividend_additions)])
    schd_line15 = sch_d.get("sch_d_line_15_net_long", 0)
    schd_line16 = sch_d.get("sch_d_line_16_total", 0)
    # IRC §1211(b): the net capital LOSS deductible against ordinary income
    # in-year is capped ($3,000 / $1,500 MFS). Schedule D line 21 is the
    # ALLOWED figure post-cap (equals line 16 when there's a gain, or when a
    # loss is within the cap); it is what actually reaches 1040 line 7 / line
    # 9 total income. Line 16 itself stays the true uncapped Schedule D total
    # (see schd_line16 usage below and in compute_spine's output keys) — only
    # this total_income transfer is capped. Line 21 is loss-only (its key is
    # absent on a gain or zero), so a gain year takes line 16 EXPLICITLY and a
    # loss year reads line 21 STRICTLY: a loss with no allowed-loss figure is
    # a producer defect, never silently replaced by the uncapped line 16.
    schd_line21_allowed = (sch_d["sch_d_line_21_allowed_loss"]
                           if schd_line16 < 0 else schd_line16)
    sch_1_line_10 = sch_1.get("sch_1_line_10_total_additional_income", 0)
    sch_1_line_26 = sch_1.get("sch_1_line_26_total_adjustments", 0)

    total_income = irs_round(
        wages
        + taxable_interest_total
        + ordinary_divs_total
        + schd_line21_allowed
        + sch_1_line_10
    )
    agi = irs_round(total_income - sch_1_line_26)
    # MAGI: in the native-spine scope, MAGI = AGI (no foreign income exclusion
    # or other MAGI-specific add-backs apply in the supported scenario set).
    magi = agi

    # Net capital gain for the QDCGT worksheet: max(0, min(line 15, line 16)).
    # Sch D line 16 = line 7 (net SHORT-term) + line 15 (net LONG-term). The
    # IRS QDCGT worksheet's preferential base is capped at line 15 — a net
    # ST gain stays ORDINARY income, it does not get the preferential rate.
    # min(line 15, line 16) enforces that cap: when there's a net ST GAIN,
    # line 16 > line 15, so min() picks line 15 (excludes the ST gain, as
    # required). When there's a net ST LOSS, line 16 < line 15 (the loss
    # drags the total below the LT figure), so min() picks line 16 — which
    # is *also* correct, because a net ST loss legitimately reduces the
    # amount taxed preferentially. Either way min() lands on the right
    # figure; a bare max(0, line 16) (the pre-fix code) got the ST-loss case
    # right by coincidence but over-included a net ST gain, undertaxing such
    # returns (Bug #10, found 2026-07-18).
    # Qualified dividends are NOT added here; they are a separate input to
    # qdcgt_tax and f8995. Adding them here would double-count them because
    # qdcgt_tax's own formula is: preferential = qualified_dividends + net_capital_gain.
    # This matches the workbook's NetCapitalGain named range.
    net_capital_gain = irs_round(max(0, min(schd_line15, schd_line16)))

    # Std-deduction-based pre-QBI taxable income. NOT what feeds f8995/f8582
    # — the orchestrator computes Schedule A first (AGI-only, no circularity
    # with the below-the-line QBI deduction) and feeds those forms the
    # ACTUAL deduction via resolve_deductions. Kept only for its one
    # remaining test consumer (tests/test_pdf_1040_mapping.py).
    std_deduction = standard_deduction_for(scenario.config, params)
    taxable_income_before_qbi_std = max(0, irs_round(agi - std_deduction))

    return IncomePreamble(
        wages=wages,
        taxable_interest=taxable_interest,
        ordinary_divs=ordinary_divs,
        qualified_divs=qualified_divs,
        qualified_divs_k1=qualified_divs_k1,
        qualified_divs_total=qualified_divs_total,
        taxable_interest_k1=taxable_interest_k1,
        taxable_interest_total=taxable_interest_total,
        ordinary_divs_k1=ordinary_divs_k1,
        ordinary_divs_total=ordinary_divs_total,
        schd_line16=schd_line16,
        schd_line21_allowed=schd_line21_allowed,
        sch_1_line_10=sch_1_line_10,
        sch_1_line_26=sch_1_line_26,
        total_income=total_income,
        agi=agi,
        magi=magi,
        net_capital_gain=net_capital_gain,
        taxable_income_before_qbi_std=taxable_income_before_qbi_std,
    )


@dataclass(frozen=True)
class DeductionResolution:
    """Result of selecting standard vs. itemized deduction and deriving
    taxable income before the QBI deduction. Single source of truth shared
    by the orchestrator's f8995/f8582 pre-pass and ``compute_spine`` so the
    two cannot drift on which deduction was applied."""
    schedule_a_total: int
    standard_deduction_amount: int
    total_deductions: int
    standard_deduction_applied: bool
    charitable_nonitemizer: int
    taxable_income_before_qbi: int
    # 1040 line 11 minus line 12 with NO zero floor (Form 8995 line 11).
    taxable_income_before_qbi_unfloored: int = 0


def _nonitemizer_gift(
    scenario: Scenario, params: FederalParams, agi: int, std_deduction: int,
    schedule_a_total: int,
) -> int:
    """The gift a filer who does not itemize deducts from 2026: Form 1040 line
    12f. Zero in a year without ``nonitemizer_gift_cap``.

    26 U.S.C. 170(p) switches off the floor on gifts and the carryover, but not
    (b)(1)(G)(i), the percentage-of-AGI limit on cash gifts.
    RE-CHECK the limit against the final 2026 Form 1040 instructions, line 12f.

    Refuses when the gift stated here and the gifts stated for Schedule A
    disagree, or when one is missing and could change the deduction."""
    if params.nonitemizer_gift_cap is None:
        return 0
    view = params.for_status(scenario.config.filing_status)
    cap = view.nonitemizer_gift_cap
    limit = max(0, agi) * params.charitable_cash_agi_limit_pct

    def countable(amount: float) -> int:
        return irs_round(min(amount, cap, limit))

    stated = scenario.config.charitable_cash_nonitemizer
    block = scenario.itemized_deductions
    itemized_gifts = block.charitable_contributions if block else 0.0
    if stated is None:
        gift = countable(itemized_gifts)
        if gift and std_deduction + gift > schedule_a_total:
            enforce_named_refusal(
                "nonitemizer_gift_not_stated",
                {"f1040": {"unstated_gift": [itemized_gifts]}})
        return 0

    gift = countable(stated)
    if stated > itemized_gifts:
        # Only the block holds gifts, so without one Schedule A lacks this one.
        # That matters only if itemizing could win or tie with all of it added.
        # Without a Form 1098 Schedule A was not computed at all, so its total
        # also lacks the state tax withheld on W-2s.
        w2_state_tax = min(
            irs_round(sum(w.state_tax_withheld for w in scenario.w2s)),
            view.salt_cap_starting)
        could_itemize = max(schedule_a_total, w2_state_tax) + stated
        if block is not None or could_itemize >= std_deduction + gift:
            enforce_named_refusal(
                "nonitemizer_gift_exceeds_itemized_gifts",
                {"f1040": {"gift_over_itemized_gifts": [
                    (stated, itemized_gifts, block is not None)]}})
    return gift


def resolve_deductions(
    scenario: Scenario,
    params: FederalParams,
    agi: int,
    sch_a: dict,
) -> DeductionResolution:
    """Select std vs. itemized deduction and derive taxable income before QBI.

    Mirrors Form 1040 line 12: the larger of the standard deduction and the
    itemized total, itemizing on a tie. From 2026 a non-itemizer's gift counts
    on the standard side of that comparison (``_nonitemizer_gift``). In 2021
    it does not: the line-12b deduction (CARES §2204 / CAA 2021 §212) refuses
    an itemizer or an amount over its cap. ``total_deductions`` includes the
    gift in both. ``taxable_income_before_qbi`` is floored at 0.
    """
    std_deduction = standard_deduction_for(scenario.config, params)
    schedule_a_total = sch_a["schedule_a_total"] if sch_a else 0

    gift = _nonitemizer_gift(
        scenario, params, agi, std_deduction, schedule_a_total)
    if schedule_a_total >= std_deduction + gift:
        gift = 0
        standard_deduction_amount = 0
        total_deductions = schedule_a_total
        standard_deduction_applied = False
    else:
        standard_deduction_amount = std_deduction
        total_deductions = std_deduction + gift
        standard_deduction_applied = True

    charitable_nonitemizer = gift
    field = scenario.config.charitable_cash_nonitemizer
    if field and params.nonitemizer_gift_cap is None:
        cap = params.nonitemizer_charitable_cap
        if not standard_deduction_applied:
            raise ValueError(
                "charitable_cash_nonitemizer is the 2021 line-12b deduction for "
                "NON-ITEMIZERS only; this return itemizes, so it cannot be claimed."
            )
        if cap is None or field > cap:
            raise ValueError(
                f"charitable_cash_nonitemizer ({field}) exceeds the 2021 "
                f"single-filer non-itemizer cap of ${cap}."
            )
        charitable_nonitemizer = irs_round(field)
        total_deductions += charitable_nonitemizer

    taxable_income_before_qbi_unfloored = irs_round(agi - total_deductions)
    taxable_income_before_qbi = max(0, taxable_income_before_qbi_unfloored)

    return DeductionResolution(
        schedule_a_total=schedule_a_total,
        standard_deduction_amount=standard_deduction_amount,
        total_deductions=total_deductions,
        standard_deduction_applied=standard_deduction_applied,
        charitable_nonitemizer=charitable_nonitemizer,
        taxable_income_before_qbi=taxable_income_before_qbi,
        taxable_income_before_qbi_unfloored=taxable_income_before_qbi_unfloored,
    )


def _ssn_digits(ssn: str) -> str:
    """Digits only. The 1040's SSN cells are 9-character comb fields
    (/MaxLen 9) — a hyphenated "000-00-0000" is silently truncated to its
    first nine characters when printed — whereas the schedules' SSN cells
    take eleven and are fed the hyphenated ``taxpayer_ssn`` instead."""
    return "".join(ch for ch in ssn if ch.isdigit())


def _first_and_middle(first_name: str, middle_initial: str) -> str:
    """The 1040's "first name and middle initial" box: one space between the
    two, the bare first name when there is no initial."""
    return f"{first_name.strip()} {middle_initial.strip()}".strip()


# Statuses whose 1040 header carries the spouse block: a joint return names
# both spouses; married filing separately keeps its long-standing spouse
# cells. Every other status emits no ``spouse_*`` key at all.
_SPOUSE_HEADER_STATUSES = frozenset({
    FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.MARRIED_FILING_SEPARATELY,
})


def header_values(config: TaxReturnConfig) -> dict[str, str]:
    """The Form 1040 header block — name, SSN, spouse, address — as result keys.

    Keys are the ones ``mappings/pdf_1040.py`` already maps (first_name,
    last_name, ssn, spouse_*, address, city, state, zip_code) plus the
    ``taxpayer_name`` / ``taxpayer_ssn`` pair every other form's header uses
    (Form 8962 reads the latter straight off this dict). Shared by the native
    spine and the workbook fallback in the orchestrator so the header cannot
    depend on which pipeline computed the return. ``first_name`` and
    ``spouse_first_name`` carry the middle initial too, as the form's box is
    "first name and middle initial". ``apt_no`` has no config field and stays
    blank. The ``spouse_*`` keys are present only for married filing jointly
    and married filing separately; Single, Head of Household and Qualifying
    Surviving Spouse headers omit them.

    Runs ``validate_head_of_household`` first: compute, emit and the 1040-X
    all build the header here, so a directly built config (which never
    passes the loader) meets the loader's head-of-household contract on the
    federal path too -- the block required on head of household and refused
    on every other status, rules 5 and 10-13.
    """
    validate_head_of_household(config)
    out = {
        **config.pdf_header(),
        "first_name": _first_and_middle(config.first_name, config.middle_initial),
        "last_name": config.last_name,
        "ssn": _ssn_digits(config.ssn),
        "address": config.address,
        "city": config.address_city,
        "state": config.address_state,
        "zip_code": config.address_zip,
    }
    if parse_filing_status(config.filing_status) in _SPOUSE_HEADER_STATUSES:
        out["spouse_first_name"] = _first_and_middle(
            config.spouse_first_name, config.spouse_middle_initial)
        out["spouse_last_name"] = config.spouse_last_name
        out["spouse_ssn"] = _ssn_digits(config.spouse_ssn)
    out.update(_hoh_lines(config))
    return out


# 2025+ Form 1040 page 1: "Check if your filing status is MFS or HOH and you
# lived apart from your spouse for the last 6 months of 2025, or you are
# legally separated according to your state law under a written separation
# agreement or a decree of separate maintenance and you did not live in the
# same household as your spouse at the end of 2025." Which years print it is
# year_manifest.form_1040_prints_lived_apart_box (this module stays
# year-agnostic).
# Prong (a), lived apart for the last six months: 1e (lived apart all year)
# and 1f (FTB 3532 rule 11 guarantees no cohabitation from 07/01 on). Every
# other Part I status is unchecked, except 1d + legal separation, which
# refuses (refuse_ty2025_legal_separation). Ratified R-lived-apart-trigger.
_LIVED_APART_STATUSES = frozenset({
    HohMaritalStatus.MARRIED_LIVED_APART_ALL_YEAR,
    HohMaritalStatus.MARRIED_LIVED_TOGETHER_PART_OF_YEAR,
})


def refuse_ty2025_legal_separation(config: TaxReturnConfig) -> None:
    """Refuse a TY2025+ head-of-household return whose filer is legally
    separated (FTB 3532 line 1d with ``separation_decree_kind:
    legal_separation``).

    The 2025 Form 1040 lived-apart box's legal-separation prong also requires
    that "you did not live in the same household as your spouse at the end of
    2025", and its other prong needs last-six-months facts; the scenario
    captures neither for line 1d, so tenforty cannot say whether the box is
    checked. A capability refusal, not a data error: the same facts are valid
    and emit for 2021-2024, which print no such box."""
    facts = config.head_of_household
    if (not year_manifest.form_1040_prints_lived_apart_box(config.year)
            or parse_filing_status(config.filing_status)
            is not FilingStatus.HEAD_OF_HOUSEHOLD
            or facts is None
            or facts.marital_status
            is not HohMaritalStatus.DIVORCED_OR_LEGALLY_SEPARATED
            or facts.separation_decree_kind
            is not SeparationDecreeKind.LEGAL_SEPARATION):
        return
    raise NotImplementedError(
        f"Form 1040 ({config.year}) has a box for a head-of-household filer "
        "who is legally separated under a written separation agreement or a "
        "decree of separate maintenance AND \"did not live in the same "
        f"household as your spouse at the end of {config.year}\" (or who "
        f"lived apart for the last 6 months of {config.year}). This return "
        "says you are legally separated (FTB 3532 line 1d, "
        "`separation_decree_kind: legal_separation`) but does not record "
        "where your spouse lived at year end, so tenforty cannot tell whether "
        "that box should be checked. There is no acknowledge-and-proceed: "
        "prepare this return by hand.")


def _hoh_lines(config: TaxReturnConfig) -> dict[str, object]:
    """The head-of-household lines on the 1040's filing-status block.

    ``hoh_qualifying_child_name`` answers "If you checked the HOH ... box,
    enter the child's name if the qualifying person is a child but not your
    dependent" (every year): the qualifying person is never a dependent here
    (``config.head_of_household`` is disjoint from ``dependents``), so the
    name prints whenever the person is on the qualifying-child path.
    ``hoh_lived_apart_from_spouse`` is the 2025+ lived-apart box. Both keys
    exist only for head of household with the block present (loading refuses
    head of household without it)."""
    facts = config.head_of_household
    if (parse_filing_status(config.filing_status)
            is not FilingStatus.HEAD_OF_HOUSEHOLD or facts is None):
        return {}
    out: dict[str, object] = {}
    qp = facts.qualifying_person
    if qp_on_qualifying_child_path(qp, config.year):
        out["hoh_qualifying_child_name"] = f"{qp.first_name} {qp.last_name}"
    if year_manifest.form_1040_prints_lived_apart_box(config.year):
        refuse_ty2025_legal_separation(config)
        out["hoh_lived_apart_from_spouse"] = (
            facts.marital_status in _LIVED_APART_STATUSES)
    return out


def compute_spine(
    scenario: Scenario,
    params: FederalParams,
    schedule_results: dict[str, dict],
    k1_fanout: "K1FanoutData | None" = None,
) -> dict:
    """Assemble the 1040 lines from scenario inputs and schedule results.

    Args:
        scenario: The tax scenario (filer inputs).
        params: Year-specific federal parameters (from tenforty.params.federal).
        schedule_results: Keyed dict of pre-computed schedule return dicts.
            Each sub-dict may be absent; missing values default to 0.

    Returns:
        Dict of 1040 output fields using OUTPUTS[2025] production key names.

    Raises:
        NotImplementedError: For a (year, filing status) not declared in
            years.NATIVE_SPINE_STATUSES.
    """
    filing_status = parse_filing_status(scenario.config.filing_status)
    if not year_manifest.native_spine_supports(
            scenario.config.year, filing_status.value):
        raise NotImplementedError(
            f"compute_spine: filing status {filing_status.value!r} is not "
            f"declared for tax year {scenario.config.year} in "
            f"years.NATIVE_SPINE_STATUSES (the native-spine support grid)."
        )

    # Convenience accessors for each schedule sub-dict.
    sch_a = schedule_results.get("sch_a", {})
    sch_e = schedule_results.get("sch_e", {})
    f8959 = schedule_results.get("f8959", {})
    sch_se = schedule_results.get("sch_se", {})
    f8995 = schedule_results.get("f8995", {})
    f8582 = schedule_results.get("f8582", {})
    # Form 8962 (PTC). Present only when the scenario carries a 1095-A; every
    # value defaults to 0 so no-block scenarios are numerically unperturbed.
    f8962 = schedule_results.get("f8962", {})
    f8962_net_ptc = f8962.get("f8962_line_26_net_ptc", 0)
    f8962_repayment = (
        f8962["f8962_repayment_to_schedule_2"] if f8962 else 0)

    # -----------------------------------------------------------------------
    # Page 1 — Income + Adjustments → AGI (shared preamble)
    # -----------------------------------------------------------------------
    # Lines 1-11 are computed by the shared preamble so the orchestrator's
    # f8995/f8582 pre-pass and this spine share one source of truth for AGI.
    preamble = compute_income_preamble(
        scenario, params, schedule_results, k1_fanout=k1_fanout,
    )
    wages = preamble.wages
    # 1040 lines 2b / 3b TOTALS — same reasoning as line 3a below: a K-1's
    # interest / ordinary dividends keep their character in the shareholder's
    # hands (IRC 1366(b)), so the LINE is the 1099 component plus the K-1
    # component. The 1099-only preamble fields (preamble.taxable_interest /
    # .ordinary_divs) are components, not lines, and are deliberately NOT
    # bound here — the emitted Schedule B totals the same K-1 additions, so a
    # spine that published the components would contradict its own Schedule B.
    taxable_interest_total = preamble.taxable_interest_total
    ordinary_divs_total = preamble.ordinary_divs_total
    # 1040 line 3a TOTAL — the QDCGT preferential base must include a K-1's
    # qualified dividends (IRC 1366(b)), not just the 1099-DIV component.
    # Reading the same preamble total that Form 8995 line 12 reads keeps the
    # two consumers structurally unable to disagree.
    qualified_divs = preamble.qualified_divs_total
    schd_line16 = preamble.schd_line16
    schd_line21_allowed = preamble.schd_line21_allowed
    sch_1_line_10 = preamble.sch_1_line_10
    sch_1_line_26 = preamble.sch_1_line_26
    total_income = preamble.total_income
    agi = preamble.agi
    magi = preamble.magi

    # Schedule 1 sub-dict still needed for the per-line breakdown pass-through.
    sch_1 = schedule_results.get("sch_1", {})

    # -----------------------------------------------------------------------
    # Page 2 — Deductions
    # -----------------------------------------------------------------------

    # Deduction selection (std vs itemized) + the 2021 line-12b non-itemizer
    # charitable add-on live in the shared resolve_deductions helper so the
    # orchestrator's f8995/f8582 pre-pass and this spine cannot drift on
    # which deduction was applied.
    _ded = resolve_deductions(scenario, params, agi, sch_a)
    schedule_a_total = _ded.schedule_a_total
    standard_deduction_amount = _ded.standard_deduction_amount
    total_deductions = _ded.total_deductions
    charitable_nonitemizer = _ded.charitable_nonitemizer

    # 1040 line 13 — the final QBI deduction from forms.f8995.compute, which
    # may be the statutory minimum and so above its line 15. Strict read: a
    # Form 8995 result without the key must not become a zero deduction.
    qbi_deduction = f8995["qbi_deduction"] if f8995 else 0

    # 26 U.S.C. 68 reduces itemized deductions once taxable income, with those
    # deductions added back, passes a threshold. That income is AGI less the
    # QBI deduction. (A Schedule 1-A deduction would come off here too, but
    # this spine has none.) The reduction is not modeled.
    if (params.itemized_limitation_threshold is not None
            and not _ded.standard_deduction_applied):
        threshold = params.for_status(
            scenario.config.filing_status).itemized_limitation_threshold
        limitation_income = agi - qbi_deduction
        if limitation_income > threshold:
            enforce_named_refusal(
                "itemized_deduction_limitation",
                {"f1040": {"income_over_itemized_limit": [
                    (limitation_income, threshold)]}})

    # 1040 line 15 — Taxable income before QBI deduction (no named range in XLS;
    # derived here as AGI − deduction).
    # DELIBERATELY UNFLOORED — do NOT substitute _ded.taxable_income_before_qbi
    # (which resolve_deductions floors at 0 for f8995/f8582's income-limit
    # gates). See tests/test_compute_spine_unfloored_taxable_income.py.
    taxable_income_before_qbi = irs_round(agi - total_deductions)

    # 1040 line 15 — Taxable income = taxable_income_before_qbi − QBI deduction.
    taxable_income = max(0, irs_round(taxable_income_before_qbi - qbi_deduction))

    # -----------------------------------------------------------------------
    # Page 2 — Tax and Credits
    # -----------------------------------------------------------------------

    # Net capital gain for QDCGT worksheet (max(0, min(Sch D line 15, line
    # 16)) — a net short-term gain stays ordinary, see compute_income_preamble)
    # comes from the shared preamble.
    net_capital_gain = preamble.net_capital_gain

    # 1040 line 16 — Tax from Qualified Dividends & Capital Gain Tax Worksheet.
    income_tax = qdcgt_tax(
        taxable_income=taxable_income,
        qualified_dividends=qualified_divs,
        net_capital_gain=net_capital_gain,
        params=params,
        filing_status=filing_status,
    )

    # -----------------------------------------------------------------------
    # Other Taxes (Schedule 2)
    # -----------------------------------------------------------------------

    # Form 8959 line 18 — Additional Medicare Tax.
    # Key: "f8959_line_18" from forms.f8959.compute.
    f8959_tax_total = f8959.get("f8959_line_18", 0)

    # Schedule SE line 12 — self-employment tax (Schedule 2 line 4). Defaults
    # to 0 when no Schedule C business is present (empty sch_se), so wages-only
    # scenarios are numerically unperturbed.
    # Key: "sch_se_line_12_se_tax" from forms.sch_se.compute.
    se_tax = sch_se.get("sch_se_line_12_se_tax", 0)

    # 1040 line 23 — "Other taxes, including self-employment tax, from
    # Schedule 2, line 21", i.e. the whole of Schedule 2 PART II. This is a
    # PROVEN-COMPLETE total of the MODELED Part II components and NOTHING else:
    #   - Sch 2 line 4  = `se_tax`          (Schedule SE self-employment tax), and
    #   - Sch 2 line 11 = `f8959_tax_total` (Form 8959 Additional Medicare Tax).
    # These are the only two Schedule 2 Part II components the native spine
    # produces. Every other Part II line is structurally absent here: Form 8960
    # NIIT (Sch 2 line 12) is UNMODELED on the native spine (ticket (s)) — it is
    # zero by ABSENCE, not by computation, and this key must not be read as a
    # claim that Part II is complete. The amendment's reconciliation guard
    # (Task 10) is what catches a filed return whose declared other-taxes
    # exceeds this modeled sum. This is a compute key only: no PDF line-23
    # mapping exists yet (deferred to the follow-on emission unit). It does NOT
    # enter `total_tax` (line 16) or `tax_plus_schedule2` (line 18) — SE tax is
    # line 23, disjoint from Part I; it joins only the FULL-liability
    # subtraction inside `overpaid` below.
    other_taxes = irs_round(f8959_tax_total + se_tax)

    # 1040 line 16 — Tax (income tax from the QDCGT/rate-schedule worksheet).
    #
    # THE INVARIANT: `total_tax` means 1040 LINE 16 on every compute path, by
    # design and by test. It is not a coincidence between two producers that
    # happen to agree; it is a property something is holding.
    #
    # ITS WORKBOOK COUNTERPART IS `Tax_SubTotal`, NOT `Tax`. This comment said
    # "Matches the oracle workbook's `Tax` named range" until this unit, and
    # that was false: `Tax` is LINE 18. In all five shipped workbooks (2021-
    # 2025) the `Tax` cell is `IF(<override>, ..., SUM(Tax_SubTotal, <the
    # line-17 cell>))` and sits on the row captioned "Add lines 16 and 17". So
    # the sentence documenting line 16 named line 18 — the exact conflation
    # this unit exists to remove.
    #
    # DO NOT LOCATE LINE 16 BY COUNTING ROWS FROM `Tax`. The cell DIRECTLY
    # ABOVE `Tax` is the LINE-17 cell in every year (2021 AC58, 2022 AC67,
    # 2023 AD73, 2024 AD76, 2025 AL97), so "the cell above" lands on line 17
    # and re-commits the very conflation described above. Nor is there a fixed
    # offset to substitute: `Tax_SubTotal` is THREE rows above `Tax` in
    # 2021-2024 (AC56, AC65, AD71, AD74) but TWO in 2025 (AL96), because in
    # 2021-2024 the line-16 AMOUNT cell sits one row above LINE 16'S OWN
    # PRINTED ROW. That intervening row is not filler and not caption-only: it
    # carries the printed "16" (E57, E66, F72, F75, and again in the AB/AC
    # columns), the "Tax (see instructions)" caption, the 8814/4972 checkbox
    # band, the manual-override input cell that `Tax_SubTotal`'s own formula
    # READS (AM57, AM66, AN72, AN75) and, in 2021-2023, a live addend it also
    # reads (AO57, AO66, AP72). Resolve BOTH ranges BY NAME. Two successive
    # drafts of this comment asserted a row offset and both were wrong in the
    # direction of the defect, which is why this is spelled out rather than
    # summarized.
    # (So do not expect to confirm line 16 by finding a printed "16" on
    # `Tax_SubTotal`'s OWN row: in 2021-2024 that caption prints one row BELOW
    # the amount cell, and only 2025 puts the two on the same row. Anchor on
    # the line-18 label row and the formula relationship instead.)
    # `mappings/f1040.py` maps `total_tax` -> `Tax_SubTotal` in every year, and
    # `mappings/pdf_1040.py` maps it to the line-16 amount box.
    #
    # Line 16 does NOT include Schedule 2 — neither Form 8959 (Additional
    # Medicare Tax, Part II) NOR the Form 8962 excess-APTC repayment (Part I,
    # Sch 2 line 2). Those are carried by `schedule2_tax` (line 17) and
    # `tax_plus_schedule2` (line 18) just below, and they join the
    # FULL-liability subtraction inside `overpaid` further down.
    #
    # WHAT HOLDS THE INVARIANT: tests/test_total_tax_semantics.py computes one
    # scenario BOTH ways and asserts the two paths name the same 1040 line, on
    # a fixture whose Schedule 2 Part I is nonzero so lines 16 and 18 are
    # different numbers and the two meanings are distinguishable. Consumers
    # rely on this: `forms/f1040x.py` builds 1040-X line 6 as `total_tax +
    # f8962_repayment`, which is right on a line-16 base and double-counts the
    # repayment on a line-18 one.
    total_tax = income_tax

    # 1040 line 17 — "Amount from Schedule 2, line 3", i.e. the whole of
    # Schedule 2 PART I. Part I has exactly two components: line 1 (Form 6251
    # alternative minimum tax) and line 2 (Form 8962 excess-advance-PTC
    # repayment). This assignment carries only the SECOND of them, because
    # there is no Form 6251 module in `tenforty/forms/` and the native spine
    # computes no federal AMT anywhere — AMT is zero here by ABSENCE, not by
    # computation. Do NOT read this line as a claim that Part I is complete.
    # The always-required `acknowledges_no_federal_amt` attestation
    # (`tenforty/attestations.py`, `_ALWAYS_TAIL`) is what makes that gap
    # explicit to the filer instead of silent; the two ship together on
    # purpose, so the key's name stops overclaiming the day it gains a
    # producer.
    #
    # ALWAYS A NUMBER, NEVER None. `f8962_repayment` defaults to 0 when the
    # scenario carries no 1095-A (see its assignment above), and
    # `filing/pdf.py::PdfFiller.resolve_fields` renders 0 but SKIPS None — so
    # line 17 prints a literal "0" rather than going blank. The workbook path
    # reaches the same convention from the other side, by normalizing a blank
    # `Schedule2_Tax` harvest to 0 in `forms/f1040.py::compute`. Matching it
    # here is the point: one key, one printed convention, on both paths.
    schedule2_tax = f8962_repayment

    # 1040 line 18 — "Add lines 16 and 17". Line 16 is `total_tax`; line 17 is
    # `schedule2_tax` above. Inherits line 17's AMT gap, necessarily.
    tax_plus_schedule2 = total_tax + schedule2_tax

    # -----------------------------------------------------------------------
    # Page 2 — Payments
    # -----------------------------------------------------------------------

    # 1040 line 25a — W-2 federal income tax withheld.
    fed_withheld_w2 = irs_round(sum(w.federal_tax_withheld for w in scenario.w2s))

    # 1040 line 25b — 1099 federal tax withheld (INT + DIV + G).
    fed_withheld_1099 = irs_round(
        sum(f.federal_tax_withheld for f in scenario.form1099_int)
        + sum(f.federal_tax_withheld for f in scenario.form1099_div)
        + sum(g.federal_tax_withheld for g in scenario.form1099_g)
    )

    # 1040 line 25c — Additional Medicare withheld (Form 8959 line 24).
    # Key: "f8959_line_24" from forms.f8959.compute.
    # Only include when F8959 is actually filed (line 18 > 0). The oracle
    # workbook returns F8959_WH = None when F8959 is not required; matching
    # that keeps line 25c blank and total_payments consistent with the
    # workbook path for scenarios below the Additional Medicare threshold.
    addl_medicare_withheld = (
        f8959.get("f8959_line_24", 0) if f8959_tax_total else 0
    )

    # 1040 line 25d — Total federal income tax withheld.
    federal_withheld = irs_round(
        fed_withheld_w2 + fed_withheld_1099 + addl_medicare_withheld
    )

    # 1040 line 26 — Estimated tax payments and amount applied from the prior
    # year's return. Verbatim passthrough of the filer's stated total: carried
    # exactly as supplied, never computed or clamped (a negative is refused at
    # scenario load — see scenario._validate_scenario_config).
    estimated_payments = irs_round(scenario.config.estimated_tax_payments)

    # 1040 line 33 — Total payments.
    # v1 scope: withholding + estimated payments + net Premium Tax Credit.
    # Withholding (line 25d) is fed_withheld_w2 + fed_withheld_1099 +
    # addl_medicare_withheld, summed above. Estimated tax payments (line 26)
    # is the verbatim passthrough computed just above. Net PTC (Form 8962
    # line 26) is a refundable credit; the printed 1040 routes it through
    # Schedule 3 line 9 → total other payments (line 31), which rolls into
    # total payments, so it ADDS here. f8962_net_ptc is 0 when no 1095-A is
    # present.
    #
    # 1040 line 27a — earned income credit with zero qualifying children,
    # figured only for a (year, status) declared in years.NATIVE_EIC_STATUSES
    # (forms/eic.py). The `eic` key is set only when the credit is positive:
    # a filer with no credit takes none, so lines 27a and 32 print blank as
    # before; the determination record is kept either way.
    eic_out: dict = {}
    if year_manifest.native_eic_supports(params.year, filing_status.value):
        eic_out = compute_eic(scenario, {
            "wages": wages, "agi": agi,
            "taxable_interest": taxable_interest_total,
            "ordinary_dividends": ordinary_divs_total,
            "capital_gain_loss": schd_line21_allowed,
        }, params, schedule_results)
    eic = eic_out.get("eic") or 0
    if not eic:
        eic_out.pop("eic", None)
    # 1040 line 32 — the sum of the PRINTED line 27-31 components (ruling
    # R-P1): today line 27a alone. The net PTC is line-31 content, which
    # cannot print without Schedule 3 behind it, so it is NOT in line 32;
    # the 1040 footing guard (orchestrator._line_32_unfooted) then refuses a
    # return whose line 33 carries a nonzero net PTC no printed line holds.
    total_other_payments = eic or None
    total_payments = (federal_withheld + estimated_payments + f8962_net_ptc
                      + eic)

    # 1040 line 35a — Amount overpaid.
    # Overpaid is computed against the FULL tax liability including Schedule 2:
    # both f8959 Additional Medicare Tax AND Form 8962 excess-APTC repayment
    # (Sch 2 line 2). f8962_repayment joins the subtraction exactly like
    # f8959_tax_total — it raises the liability that total_payments is measured
    # against, and is 0 when no 1095-A is present. The workbook's own `Overpaid`
    # named range is, in every year (2021's text; the others differ only in
    # their addresses):
    #     =IF(AM84<>"",ROUND(AM84,0),IF(AC83>Tot_Tax,SUM(AC83,-Tot_Tax),0))
    # — quoted VERBATIM, with its manual-override branch and its raw addresses,
    # because a comment that presents a tidied form as the literal formula is
    # how the next reader concludes the sheet does something it does not. Note
    # the asymmetry in the sheet's own style: it writes `Tot_Tax` BY NAME but
    # the payments operand as a bare ADDRESS. That address resolves to the
    # `Tot_Payments` cell in every year (2021 AC83, 2022 AC87, 2023 AD93, 2024
    # AD96, 2025 AL124 — checked per year, not inferred from one). What matters
    # here is the second branch: it measures against 1040 LINE 24, the full
    # liability.
    # The native spine mirrors that: compose the liability from parts here —
    # income_tax + f8959 + f8962 repayment — rather than reaching for
    # `total_tax`, which is line 16 only (see its assignment above).
    #
    # THAT COMPOSITION IS WHY THIS LINE WAS NEVER WRONG while `total_tax` meant
    # two different things on the two paths: it never trusted `total_tax` as a
    # liability in the first place. Form 4868's line-4 composition
    # (`forms/f4868.py::compose_line_24`) was built the same way and for the
    # same reason, so this is a pattern worth naming rather than two
    # coincidences — build a liability out of its parts; do not assume a key
    # whose name sounds like a total is one.
    #
    # NIIT (Form 8960) IS ASYMMETRIC BETWEEN THE PATHS, and this comment used
    # to claim the opposite. The native spine computes no NIIT. THE WORKBOOK
    # DOES: an `8960` sheet plus the named ranges F8960_Tax, F8960_Applicable,
    # File8960 and Form8960_Threshhold exist in all five workbooks, the sheet
    # self-arms off MAGI (`F8960_Applicable = ModAdjGrossInc >
    # Form8960_Threshhold`) with no input tenforty must supply, and
    # `'8960'!N48` flows through a Schedule 2 Part II row into
    # `TotalOtherTaxes`, 1040 line 23 and thence `Tot_Tax` (line 24). So the
    # claim that "the oracle workbook exports no Form 8960 named range" was
    # false in every year. The underlying gap — native NIIT is unmodeled — is
    # tracked as ticket (s), post-package; do NOT fix it here and do not add an
    # attestation for it, both are (s)'s scope. Until then the gap is stated,
    # not silent: orchestrator.unmodeled_niit_ceiling puts what may be missing
    # in the results, and orchestrator.refuse_unmodeled_niit stops the emit.
    #
    # THE PARITY BATTERY STILL PASSES, for two reasons that are worth stating
    # because a green test resting on a false stated reason is one nobody can
    # re-derive when it goes red:
    #   1. `total_tax` compares line-16-only quantities on both sides (native
    #      `total_tax` vs the workbook's `Tax_SubTotal`). NIIT reaches the 1040
    #      at line 23, downstream of both line 16 and line 18, so it cannot
    #      enter the compared number at all.
    #   2. `overpaid` IS also compared, and the workbook's side of it DOES
    #      include NIIT via `Tot_Tax`. It agrees anyway because of the zero
    #      floor: the only battery scenario whose MAGI clears the NIIT
    #      threshold WITH net investment income (qdcgt_15_to_20_boundary, AGI
    #      ~$570k, ~$72k of dividends and long-term gain) computes `overpaid`
    #      as 0 natively in all five years — that filer owes — and adding NIIT
    #      only raises the workbook's liability, so its `Overpaid` is 0 too.
    # Neither reason is "both sides omit NIIT". Ticket (s) should expect the
    # second one to be the fragile one: a scenario that clears the NIIT
    # threshold AND overpays would diverge on `overpaid` today.
    # `settlement_base` is 1040 line 24 (total tax) on the native path:
    # income_tax (line 16) + f8962_repayment (Sch 2 Part I) + f8959_tax_total +
    # se_tax (Sch 2 Part II). overpaid and amount_owed are the two mutually
    # exclusive sides of (total_payments - line 24); emitting BOTH every return
    # (a printed 0 on the inapplicable side) matches the existing overpaid
    # convention and fills 1040 line 37, which had no producer before.
    settlement_base = income_tax + f8959_tax_total + f8962_repayment + se_tax
    overpaid = max(0, irs_round(total_payments - settlement_base))
    amount_owed = max(0, irs_round(settlement_base - total_payments))

    # 1040 line 35a — refund. Full-refund default election: the whole
    # overpayment is refunded (no applied-to-next-year input exists on the
    # scenario config, so line 36 is left unfilled). If such an input is added
    # later, split here (35a = overpaid - applied, line 36 = applied).
    refund = overpaid

    # 1040 lines 19-22 (Tax and Credits chain). The native spine models no
    # nonrefundable credits: no Child Tax Credit / Credit for Other Dependents
    # module (line 19) and no Schedule 3 Part I (line 20), so both are 0.
    # Emitting them (0 where the model computes none) makes the printed chain
    # complete and footing-consistent: line 21 = 19 + 20; line 22 = line 18 -
    # line 21 (floored at 0); and line 22 + line 23 (other_taxes) == line 24
    # (settlement_base). Lines 19/21/22 had no producer before, so line 22
    # printed blank while line 17 printed an explicit 0 — an inconsistent chain.
    child_tax_credit = 0   # line 19 (no CTC/ODC module on the native spine)
    schedule3_credits = 0  # line 20 (no Schedule 3 Part I modeled)
    total_credits = child_tax_credit + schedule3_credits  # line 21
    tax_after_credits = max(0, tax_plus_schedule2 - total_credits)  # line 22

    # -----------------------------------------------------------------------
    # Schedule 1 per-line breakdown keys (pass-through from sch_1 results)
    # -----------------------------------------------------------------------

    sch_1_line_1_taxable_refunds = sch_1.get("sch_1_line_1_taxable_refunds", 0)
    sch_1_line_3_business_income = sch_1.get("sch_1_line_3_business_income", 0)
    sch_1_line_4_other_gains = sch_1.get("sch_1_line_4_other_gains", 0)
    sch_1_line_5_rental_re_royalty = sch_1.get("sch_1_line_5_rental_re_royalty", 0)
    sch_1_line_6_farm_income = sch_1.get("sch_1_line_6_farm_income", 0)
    sch_1_line_7_unemployment = sch_1.get("sch_1_line_7_unemployment", 0)
    sch_1_line_11_educator = sch_1.get("sch_1_line_11_educator", 0)
    sch_1_line_13_hsa = sch_1.get("sch_1_line_13_hsa", 0)
    sch_1_line_15_se_tax = sch_1.get("sch_1_line_15_se_tax", 0)
    sch_1_line_17_se_health = sch_1.get("sch_1_line_17_se_health", 0)
    # SE-HEALTH × PTC GUARD (carve-out: provably non-circular case admitted).
    # The self-employed health-insurance deduction (Schedule 1 line 17) reads
    # the input channel at its source — see forms/sch_1.py. When line 17 is
    # nonzero WHILE a Form 1095-A is present, the Premium Tax Credit and the
    # deduction are mutually dependent (the deduction lowers MAGI, which raises
    # PTC; PTC reduces the premiums the deduction may cover) and must be
    # reconciled by the Rev. Proc. 2014-41 iterative (or simplified) method,
    # which is UNMODELED here.
    #
    # CARVE-OUT. The loop needs PTC to be able to move. PTC is non-increasing
    # in MAGI, and the lowest MAGI the iteration could ever visit is the one
    # reached when the deduction takes its maximum — the FULL annual 1095-A
    # premiums (or line 17 itself if the input exceeds them: the channel
    # carries it verbatim). So we probe Form 8962 at that lowest MAGI. If the
    # probe's total premium tax credit (line 24) is exactly 0, then PTC is 0 at
    # EVERY MAGI at or above it, which covers every point the iteration could
    # visit: the deduction cannot change the credit, nothing feeds back, and the
    # deduction is a plain passthrough with the real 8962 computed as usual.
    # Any nonzero probe PTC keeps the refusal below — fail closed.
    #
    # Income below the poverty line without the exception allows no credit at
    # any of those MAGIs, so nothing feeds back either.
    #
    # LINE 28. A zero credit does not settle the repayment. The Form 8962
    # instructions take the line 28 limit from Pub. 974, not Table 5, when this
    # deduction is claimed, so a return that fills in line 28 refuses. At 400%
    # or more they say there is no limit, and line 28 is blank.
    # Pointer (other direction): the Form 8962 wiring that this guards lives in
    # orchestrator._compute_native_schedules Step 7b, and the f8962_net_ptc /
    # f8962_repayment payment seams are above in this function.
    if (sch_1_line_17_se_health and scenario.form_1095a is not None
            and f8962.get(form_f8962.NOT_ELIGIBLE_KEY) is None):
        _block = scenario.form_1095a
        _total_premiums = sum(m.premium for m in _block.months)
        _probe_magi = (
            agi + tax_exempt_interest_total(scenario)
            - max(0, _total_premiums - sch_1_line_17_se_health)
        )
        _year = scenario.config.year
        # `figures`, not `compute`: this income is a trial value, so it must
        # not pose the eligibility questions.
        _probe = form_f8962.figures(
            block=_block, magi=_probe_magi, year=_year,
            params=params_f8962.load(_year),
            filing_status=scenario.config.filing_status,
            family_size=form_f8962.tax_family_size(scenario.config),
        )
        if _probe["f8962_line_24"] != 0:
            raise NotImplementedError(
                "Self-employed health-insurance deduction (Schedule 1 line 17) "
                "is nonzero together with a Form 1095-A. The Premium Tax Credit "
                "and the SE-health deduction are circularly dependent (Rev. "
                "Proc. 2014-41); that iterative reconciliation is not "
                "implemented."
            )
    if (sch_1_line_17_se_health
            and f8962.get("f8962_line_28_printed") is not None):
        raise NotImplementedError(
            "This return repays advance premium tax credit and takes the "
            "self-employed health insurance deduction (Schedule 1 line 17). "
            "The Form 8962 instructions then take the line 28 repayment "
            "limit from Pub. 974, which tenforty does not calculate. File "
            "this return by hand.")
    sch_1_line_20_ira = sch_1.get("sch_1_line_20_ira", 0)
    sch_1_line_21_student_loan_interest = sch_1.get(
        "sch_1_line_21_student_loan_interest", 0
    )

    # Schedule E line 26 (Part I rental total) — oracle named range SchE1_Line26.
    # Key: "sch_e_line_26_total" from forms.sch_e.compute.
    # Renamed to "other_income" by f1040.py shim.
    sche_line26 = sch_e.get("sch_e_line_26_total", 0)

    # Schedule E line 41 (Part II K-1 pass-through total).
    # Real producer key: "sch_e_line_41_total_pte" from forms.sch_e_part_ii.compute.
    # The orchestrator merges sch_e_part_ii results into the "sch_e" slot.
    sche_line41 = sch_e.get("sch_e_line_41_total_pte", 0)

    # Schedule A line 5e (SALT capped) — pass-through from sch_a.
    sch_a_line_5e_salt_capped = sch_a.get("sch_a_line_5e_salt_capped", 0)

    # Form 8995 line 15 oracle (same value as f8995_line_15 — for cross-check).
    f8995_line_15_oracle = f8995.get("f8995_line_15_qbi_deduction", 0)

    # Form 8582 line 11 oracle — allowed passive loss.
    # Key: "f8582_line_11_allowed_loss" from forms.f8582.compute.
    f8582_line_11_oracle = f8582.get("f8582_line_11_allowed_loss", 0)
    # The current-year net passive loss, for California's minimum tax check. A
    # return with a prior-year loss or a disallowed one is refused earlier.
    f8582_net_passive_loss = max(
        0, f8582.get("f8582_line_1b_activities_with_loss", 0)
        - f8582.get("f8582_line_1a_activities_with_income", 0))

    # Form 8959 required gate: True if any f8959 tax was computed.
    f8959_required = bool(f8959_tax_total)

    # -----------------------------------------------------------------------
    # Assemble output dict — OUTPUTS[2025] production keys exactly.
    # -----------------------------------------------------------------------

    return {
        # Page 1 header block (name, SSN, spouse, address) — config-derived.
        **header_values(scenario.config),
        # Page 1 income lines — oracle/OUTPUTS[2025] key names
        "wages": wages,
        # Line 1z — Total of lines 1a-1h. Equals `wages` because W-2 box-1
        # (line 1a) is the only modeled line-1 component; lines 1b-1h have no
        # scenario inputs and refuse-by-absence (their mapping entries are
        # retired). Feeds line 9.
        "total_w2_income": wages,
        # 1040 lines 2b / 3b are TOTALS across every source, so these publish
        # the authoritative 1099+K-1 figures, not the 1099-only components.
        # Anything reading these keys (PDF line 2b/3b boxes, Sch CA Part I §A
        # lines 2/3, the CLI summary) is asking for the line, not the 1099
        # slice, and the emitted Schedule B totals the same fanout additions --
        # so publishing the 1099-only figure here left the 1040 and its own
        # Schedule B disagreeing on the same return, with tax understated.
        "interest_income": taxable_interest_total,
        "dividend_income": ordinary_divs_total,
        "total_income": total_income,
        # PDF-ready aliases: PDF mapping uses taxable_interest / ordinary_dividends
        # (f1040.compute renamed these in the oracle path).
        "taxable_interest": taxable_interest_total,
        "ordinary_dividends": ordinary_divs_total,
        # 1040 line 3a TOTAL (1099-DIV + K-1). Publishing this from the spine
        # (rather than leaving it only in the orchestrator's compute-time
        # stub) lets the PDF-emit path -- which builds its upstream from this
        # finished results dict -- read the same authoritative total that
        # forms.f8995.compute reads on the compute path. Without this, the
        # emit path's upstream["f1040"] lacked the key entirely, and f8995's
        # `.get(..., 0)` default silently zeroed line 12 on every emitted
        # packet. This also populates pdf_1040's existing "qualified_dividends"
        # -> line 3a mapping, which had nothing to read before.
        "qualified_dividends": qualified_divs,
        # Line 2a: None when zero, so the box prints blank.
        "tax_exempt_interest": tax_exempt_interest_total(scenario) or None,
        # AGI
        "agi": agi,
        "agi_page2": agi,
        # 1040 line 10 (Sch 1 line 26): the pdf_1040 "adjustments" mapping had
        # no producer, so line 10 printed blank between lines 9 and 11.
        "adjustments": sch_1_line_26,
        "magi": magi,
        # Deductions
        "standard_deduction": standard_deduction_amount,
        "schedule_a_total": schedule_a_total,
        "sch_a_line_5e_salt_capped": sch_a_line_5e_salt_capped,
        "total_deductions": total_deductions,
        "charitable_nonitemizer": charitable_nonitemizer,  # line 12b in 2021, 12f in 2026
        **({"charitable_carryforward": sch_a["charitable_carryforward"]}
           if "charitable_carryforward" in sch_a else {}),
        # The election is made on Schedule A, so only an itemizer makes it.
        **({"qualified_contributions_elected":
            sch_a["qualified_contributions_elected"]}
           if "qualified_contributions_elected" in sch_a
           and not _ded.standard_deduction_applied else {}),
        # Form 1040 line 12 — the deduction actually applied (std or itemized),
        # without the gift above. Taken from the route chosen: a gift can make
        # the standard route win although Schedule A's total is larger.
        # `standard_deduction` above is 0 when itemizing, so the line-12 PDF
        # cell reads this instead (see pdf_1040 f2_02).
        "applied_deduction": (
            standard_deduction_amount if _ded.standard_deduction_applied
            else schedule_a_total),
        # Taxable income
        "taxable_income_before_qbi_deduction": taxable_income_before_qbi,
        "_qbi_deduction_1040": qbi_deduction,
        # line 13 QBI box (pdf_1040 keys on the plain name); _qbi_deduction_1040
        # stays for the oracle-translation shim.
        "qbi_deduction": qbi_deduction,
        # 1040 line 14 = line 12(c) deduction + line 13 QBI. `total_deductions`
        # is line 12(c) ONLY (excludes QBI), so line 14 needs its own key.
        "deductions_plus_qbi": total_deductions + qbi_deduction,
        "taxable_income": taxable_income,
        # Tax
        "total_tax": total_tax,
        # 1040 line 17 (Schedule 2 Part I) and line 18 (lines 16 + 17). Both
        # are derived a few dozen lines above `total_tax`'s own assignment;
        # read the comments there for the AMT gap and the print-"0"-not-blank
        # convention. Before these two keys existed, lines 17 and 18 were
        # mapped to PDF boxes in all five year blocks of `mappings/pdf_1040.py`
        # and produced by nothing on the native path, so both printed BLANK on
        # every 1040 the spine emitted — including returns that attach a
        # Schedule 2 for an excess-APTC repayment.
        "schedule2_tax": schedule2_tax,
        "tax_plus_schedule2": tax_plus_schedule2,
        # 1040 lines 19-22 (Tax and Credits chain). Native spine models no
        # nonrefundable credits, so lines 19/20/21 are 0; line 22 = line 18 -
        # line 21. Before these keys existed, lines 19/21/22 had no producer
        # and printed blank, breaking the printed chain (line 17 printed 0
        # while line 22 was blank). Foots: 16+17=18, 18-21=22, 22+23=24.
        "child_tax_credit": child_tax_credit,      # line 19
        "schedule3_credits": schedule3_credits,    # line 20
        "total_credits": total_credits,            # line 21
        "tax_after_credits": tax_after_credits,    # line 22
        # Capital gain — oracle key + PDF alias.
        # schd_line16 is the TRUE, uncapped Schedule D line 16 total — the
        # form itself always reports the real net gain/loss, uncapped.
        # capital_gain_loss maps to 1040 line 7a instead, which is the
        # TRANSFER from Schedule D line 21 — the §1211(b)-capped figure (a
        # net loss is limited to $3,000 / $1,500 MFS; a gain, or a loss
        # within the cap, passes through unchanged). These two keys
        # deliberately diverge whenever the loss exceeds the cap; see
        # schd_line21_allowed's docstring on IncomePreamble.
        # Omit (None) when zero so the PDF field stays blank for W-2-only
        # scenarios — matching the oracle's behavior where a blank Sch D
        # cell propagates as None (not 0) and PdfFiller skips None values.
        "net_capital_gain": net_capital_gain,
        "schd_line16": schd_line16,
        "capital_gain_loss": schd_line21_allowed if schd_line21_allowed else None,
        # Payments — split by source so PDF mapping can route each line
        "federal_withheld_w2": fed_withheld_w2,    # line 25a
        "federal_withheld_1099": fed_withheld_1099, # line 25b
        "federal_withheld_other": addl_medicare_withheld,  # line 25c
        "federal_withheld": federal_withheld,       # line 25d total
        "estimated_tax_payments": estimated_payments,  # line 26
        "additional_medicare_withheld": addl_medicare_withheld,
        "total_payments": total_payments,
        "total_other_payments": total_other_payments,  # line 32 (R-P1)
        **eic_out,                   # line 27a + its determination record
        "overpaid": overpaid,        # line 34
        "refund": refund,            # line 35a (full-refund default election)
        "amount_owed": amount_owed,  # line 37 (had no producer before)
        # Schedule 1 line 10 and 26 totals — both short and long-form keys
        "sch_1_line_10": sch_1_line_10,
        "sch_1_line_10_total_additional_income": sch_1_line_10,  # long-form alias
        "sch_1_line_26": sch_1_line_26,
        "sch_1_line_26_total_adjustments": sch_1_line_26,        # long-form alias
        # Schedule E line 26 (Part I rental total) — oracle key + f1040.py rename
        "sche_line26": sche_line26,
        "other_income": sche_line26,  # f1040.compute rename used by Sch CA consumers
        # Schedule 1 Part I per-line breakdown
        "sch_1_line_1_taxable_refunds": sch_1_line_1_taxable_refunds,
        "sch_1_line_3_business_income": sch_1_line_3_business_income,
        "sch_1_line_4_other_gains": sch_1_line_4_other_gains,
        "sch_1_line_5_rental_re_royalty": sch_1_line_5_rental_re_royalty,
        "sch_1_line_6_farm_income": sch_1_line_6_farm_income,
        "sch_1_line_7_unemployment": sch_1_line_7_unemployment,
        # Schedule 1 Part II per-line breakdown
        "sch_1_line_11_educator": sch_1_line_11_educator,
        "sch_1_line_13_hsa": sch_1_line_13_hsa,
        "sch_1_line_15_se_tax": sch_1_line_15_se_tax,
        "sch_1_line_17_se_health": sch_1_line_17_se_health,
        "sch_1_line_20_ira": sch_1_line_20_ira,
        "sch_1_line_21_student_loan_interest": sch_1_line_21_student_loan_interest,
        # Schedule E line 41
        "sche_line41": sche_line41,
        # Form 8959
        "f8959_tax_total": f8959_tax_total,
        "f8959_required": f8959_required,
        # Schedule SE self-employment tax (Schedule 2 line 4) + the proven-total
        # Schedule 2 Part II figure (1040 line 23). See the `other_taxes`
        # derivation above for the partial-total proof; consumed by the
        # amendment (Task 10). `total_tax` (line 16) deliberately excludes both.
        "sch_se_line_12_se_tax": se_tax,
        "other_taxes": other_taxes,
        # Form 8962 (PTC) — summary keys ALWAYS emitted (0 when no 1095-A),
        # mirroring how f8959_tax_total/f8959_required are always present.
        "f8962_net_ptc": f8962_net_ptc,
        "f8962_repayment": f8962_repayment,
        # Full f8962 detail key family (f8962_line_*, f8962_month_*), passed
        # through for the emit/mapping layer. Present ONLY when a 1095-A was
        # computed; the splat adds nothing when f8962 == {} so the detail keys
        # stay absent from no-block payloads.
        **f8962,
        # Form 8995 oracle
        "f8995_line_15_oracle": f8995_line_15_oracle,
        # Form 8582 oracle
        "f8582_line_11_oracle": f8582_line_11_oracle,
        "f8582_net_passive_loss": f8582_net_passive_loss,
    }
