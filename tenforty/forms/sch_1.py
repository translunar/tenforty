"""Schedule 1 — Additional Income and Adjustments to Income.

Native-Python compute. Aggregates additional-income categories from
upstream form results (primarily Sch E rental income) and
adjustment-to-income categories from scenario fields.

V1 scope: line 5 (rental real estate, royalties, partnerships, S corps),
line 3 (Schedule C business income, from upstream["sch_c"]), and line 15
(deductible half of self-employment tax, from upstream["sch_se"]) are the
populated income/adjustment lines from schedule computes. Other Part I
categories (unemployment/1099-G, farm income, etc.) and the remaining Part II
adjustments are zero in v1 — the compute function writes 0 to those keys so
the PDF fills cleanly. With no Schedule C business, upstream["sch_c"] and
upstream["sch_se"] are empty, so lines 3 and 15 default to 0 and AGI is
unchanged. When a future scenario drives one of the still-zero lines,
populate the value here; line 10 and line 26 sums already reference the
variables by name, so the wiring is a one-line edit.
"""

from tenforty.attestations import enforce_named_refusal
from tenforty.params.federal import load as load_federal_params
from tenforty.models import Scenario
from tenforty.rounding import irs_round


# Line 8z "Other income. List type and amount": the Form 1099-G boxes that
# reach it, in box order, each labelled with its box caption verbatim (Form
# 1099-G 2021; Rev. 1-2022; Rev. 3-2024; Rev. 12-2026: identical captions).
_LINE_8Z_TYPES = (
    ("rtaa_payments", "RTAA payments"),            # box 5
    ("taxable_grants", "Taxable grants"),          # box 6
    ("agriculture_payments", "Agriculture payments"),  # box 7
    ("market_gain", "Market gain"),                # box 9
)
SEE_STATEMENT = "See statement"


def line_8z(scenario: Scenario) -> dict:
    """Line 8z and line 9 keys (Juno's 8z ruling; team-lead R1-R3, R7).

    A component is a TYPE: one box summed across every Form 1099-G. Each
    type is rounded on its own and 8z is the sum of the rounded types, so a
    statement listing them foots to the printed line. One nonzero type
    writes its caption into the 8z write-in; two or more write "See
    statement", and the rows are the attached statement (rendered by the
    emitter only when there are two or more). Line 9 ("Add lines 8a through
    8z") equals 8z: 8z is the only modeled 8a-8z line. With no nonzero type
    every key is ABSENT: the write-in and subtotal stay blank (R2)."""
    rows = tuple(
        (label, amount) for field, label in _LINE_8Z_TYPES
        if (amount := irs_round(sum(getattr(g, field)
                                    for g in scenario.form1099_g))))
    if not rows:
        return {}
    total = sum(amount for _, amount in rows)
    return {
        "sch_1_line_8z_other_income": total,
        "sch_1_line_8z_description": (rows[0][0] if len(rows) == 1
                                      else SEE_STATEMENT),
        "sch_1_line_8z_statement_rows": rows,
        "sch_1_line_9_total_other_income": total,
    }


def has_entries(values: dict) -> bool:
    """Whether any line holds an amount, even if the totals come to zero."""
    return any(amount for key, amount in values.items()
               if key.startswith("sch_1_line_"))


def compute(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    """Compute Schedule 1 from scenario and upstream form results."""
    params = load_federal_params(scenario.config.year)
    sch_e = upstream.get("sch_e", {})

    # §162(l) self-employed health-insurance refusals (team-lead D4 ruling).
    # §162(l)'s deduction is limited to the EARNED INCOME of the business under
    # which the health plan is established; plan-establishment designation is
    # UNMODELED in v1. So the earned-income limit is lawful only with exactly one
    # Schedule C business, and the multi-business case refuses outright. This
    # guard is also what makes Task 6's QBI single-business attribution TRUE: a
    # nonzero SE-health deduction always attributes to exactly one business,
    # because the multi-business case never reaches QBI. (The SE-health x PTC
    # guard in forms/f1040_spine.py is a DIFFERENT, orthogonal refusal — keep
    # both.)
    businesses = scenario.schedule_c_businesses
    se_health = scenario.config.self_employed_health_insurance_deduction
    if businesses and se_health:
        net = upstream.get("sch_c", {}).get("sch_c_line_31_net_profit_total", 0)
        half_se = upstream.get("sch_se", {}).get(
            "sch_se_line_13_half_deduction", 0
        )
        if len(businesses) >= 2:
            raise NotImplementedError(
                f"Self-employed health-insurance deduction ({se_health:.0f}) is "
                f"claimed with {len(businesses)} Schedule C businesses. The "
                f"§162(l) deduction is limited to the earned income of the "
                f"business under which the plan is ESTABLISHED, and tenforty v1 "
                f"does not model plan-establishment designation across multiple "
                f"businesses. File by hand or use a single Schedule C business."
            )
        limit = max(0, net - half_se)  # §162(l)(2)(A) earned-income limit
        if se_health > limit:
            raise NotImplementedError(
                f"Self-employed health-insurance deduction ({se_health:.0f}) "
                f"exceeds the §162(l) earned-income limit ({limit:.0f} = "
                f"Schedule C net profit {net:.0f} − half-SE-tax deduction "
                f"{half_se:.0f}). tenforty v1 does not model the split: the "
                f"allowed portion is limited to the earned income of the "
                f"business, and the excess moves to Schedule A medical. File by "
                f"hand or reduce the deduction to the limit."
            )

    refund_total = sum(g.state_tax_refund for g in scenario.form1099_g)
    if not scenario.config.prior_year_itemized or refund_total == 0:
        taxable_refunds_line_1 = 0
    else:
        # The compute entry already asked; asked again so that a direct call
        # cannot tax the refund under a cap the filer never had.
        enforce_named_refusal("prior_year_salt_cap_reduced", scenario)
        itemized = float(scenario.config.prior_year_itemized_deduction_amount or 0)
        standard = float(scenario.config.prior_year_standard_deduction_amount or 0)
        recovery_cap = max(0.0, itemized - standard)
        cap = float(params.for_status(
            scenario.config.filing_status).prior_year_salt_cap)
        # prior_year_salt_paid is required at load whenever prior_year_itemized
        # is True, so it is present here; `or 0.0` is belt-and-suspenders.
        salt_paid = float(scenario.config.prior_year_salt_paid or 0.0)
        # Tax-benefit limitation (IRS Pub. 525 worksheet, SALT-cap portion): a
        # state refund is taxable only to the extent it RAISED the prior-year
        # capped SALT deduction — i.e. the difference between the SALT deducted
        # with the refund included and without it, each capped. BOTH clamps
        # matter: the outer max(0,...) and the INNER max(salt_paid - refund, 0)
        # (without the inner clamp, a refund larger than salt_paid inflates the
        # benefit above what was ever deducted). See the refund>salt_paid test.
        # OUT OF SCOPE: the full Pub 525 worksheet also limits the benefit by
        # the sales-tax-alternative (income tax deducted vs. the sales tax that
        # could have been claimed instead); that needs another input and is a
        # known, unimplemented limitation of this compute.
        benefit = max(
            0.0,
            min(salt_paid, cap) - min(max(salt_paid - refund_total, 0.0), cap),
        )
        taxable_refunds_line_1 = irs_round(
            min(refund_total, recovery_cap, benefit)
        )
    alimony_line_2a = 0
    # Line 3: Schedule C aggregate net profit (Σ line 31), from upstream.
    # Empty when no business → defaults to 0 (AGI unchanged).
    business_income_line_3 = upstream.get("sch_c", {}).get(
        "sch_c_line_31_net_profit_total", 0
    )
    capital_gain_line_4 = 0
    # Sch 1 line 5: rental real estate, royalties, partnerships, S corps.
    # Sources from both Sch E parts:
    #   Part I  (rentals/royalties)      → sch_e_line_26_total
    #   Part II (partnerships/S corps)   → sch_e_line_41_total_pte
    # The orchestrator merges both into the "sch_e" upstream slot so both keys
    # are accessible here.
    rental_re_royalty_line_5 = irs_round(
        sch_e.get("sch_e_line_26_total", 0)
        + sch_e.get("sch_e_line_41_total_pte", 0)
    )
    farm_income_line_6 = 0
    unemployment_line_7 = irs_round(
        sum(g.unemployment_compensation for g in scenario.form1099_g),
    )
    other_income = line_8z(scenario)
    other_income_line_8_sum = other_income.get("sch_1_line_8z_other_income", 0)

    total_additional_income_line_10 = (
        taxable_refunds_line_1
        + alimony_line_2a
        + business_income_line_3
        + capital_gain_line_4
        + rental_re_royalty_line_5
        + farm_income_line_6
        + unemployment_line_7
        + other_income_line_8_sum
    )

    educator_expenses_line_11 = 0
    hsa_deduction_line_13 = 0
    # Line 15: deductible half of self-employment tax (Sch SE line 13), from
    # upstream. Empty when no business → defaults to 0 (AGI unchanged).
    self_employment_tax_deduction_line_15 = upstream.get("sch_se", {}).get(
        "sch_se_line_13_half_deduction", 0
    )
    sep_simple_keogh_line_16 = 0
    # Verbatim passthrough of the filer's stated self-employed
    # health-insurance deduction (input channel; no §162(l) limit math is
    # applied here — premium caps and S-corp >2%-shareholder rules are out of
    # scope). Refused at load if negative (see scenario._validate_scenario_config).
    # When this is nonzero WHILE a Form 1095-A is present, the SE-health x PTC
    # guard in forms/f1040_spine.py (at the sch_1_line_17_se_health read) raises
    # NotImplementedError, because the PTC and the SE-health deduction are
    # circularly dependent and the Rev. Proc. 2014-41 iterative reconciliation
    # is unmodeled here.
    self_employed_health_line_17 = (
        scenario.config.self_employed_health_insurance_deduction
    )
    penalty_early_withdrawal_line_18 = 0
    alimony_paid_line_19a = 0
    ira_deduction_line_20 = 0
    student_loan_interest_line_21 = 0
    other_adjustments_line_24_sum = 0

    total_adjustments_line_26 = (
        educator_expenses_line_11
        + hsa_deduction_line_13
        + self_employment_tax_deduction_line_15
        + sep_simple_keogh_line_16
        + self_employed_health_line_17
        + penalty_early_withdrawal_line_18
        + alimony_paid_line_19a
        + ira_deduction_line_20
        + student_loan_interest_line_21
        + other_adjustments_line_24_sum
    )

    return {
        **scenario.config.pdf_header(),
        "sch_1_line_1_taxable_refunds": taxable_refunds_line_1,
        "sch_1_line_3_business_income": business_income_line_3,
        "sch_1_line_4_other_gains": capital_gain_line_4,
        "sch_1_line_5_rental_re_royalty": rental_re_royalty_line_5,
        "sch_1_line_6_farm_income": farm_income_line_6,
        "sch_1_line_7_unemployment": unemployment_line_7,
        **other_income,
        "sch_1_line_10_total_additional_income": total_additional_income_line_10,
        "sch_1_line_11_educator": educator_expenses_line_11,
        "sch_1_line_13_hsa": hsa_deduction_line_13,
        "sch_1_line_15_se_tax": self_employment_tax_deduction_line_15,
        "sch_1_line_17_se_health": self_employed_health_line_17,
        "sch_1_line_20_ira": ira_deduction_line_20,
        "sch_1_line_21_student_loan_interest": student_loan_interest_line_21,
        "sch_1_line_26_total_adjustments": total_adjustments_line_26,
    }
