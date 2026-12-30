"""California Form 100S — S corporation franchise tax.

Compute lives here; emit now exists too (``tenforty/mappings/pdf_f100s.py``,
``orchestrator._emit_ca_scorp_pdfs_internal``, and the public
``run_full_california_scorp_return``).

v1 scope (see spec §1): 100% CA apportionment (gated at load), no Sch L/M-2
analogues, penalties/interest out of scope. CA net income starts from the
federal 1120-S ordinary business income (upstream), plus the explicit
state-tax addback and depreciation adjustment inputs.
"""
from tenforty.params import ca_scorp
from tenforty.rounding import irs_round


# Schedule F compute key -> federal 1120-S compute key (page 1 line mirror).
_SCHEDULE_F_FROM_FEDERAL: dict[str, str] = {
    "f100s_sch_f_gross_receipts": "f1120s_gross_receipts",              # 1a
    "f100s_sch_f_returns_allowances": "f1120s_returns_and_allowances",  # 1b
    "f100s_sch_f_net_receipts": "f1120s_net_receipts",                  # 1c
    "f100s_sch_f_cogs": "f1120s_cost_of_goods_sold",                    # 2
    "f100s_sch_f_gross_profit": "f1120s_gross_profit",                  # 3
    "f100s_sch_f_net_gain_loss": "f1120s_net_gain_loss_4797",           # 4
    "f100s_sch_f_other_income": "f1120s_other_income",                  # 5
    "f100s_sch_f_total_income": "f1120s_total_income",                  # 6
    "f100s_sch_f_officer_comp": "f1120s_compensation_of_officers",      # 7
    "f100s_sch_f_salaries_wages": "f1120s_salaries_wages",              # 8
    "f100s_sch_f_repairs": "f1120s_repairs_maintenance",                # 9
    "f100s_sch_f_bad_debts": "f1120s_bad_debts",                        # 10
    "f100s_sch_f_rents": "f1120s_rents",                                # 11
    "f100s_sch_f_taxes": "f1120s_taxes_licenses",                       # 12
    "f100s_sch_f_interest": "f1120s_interest",                          # 13
    "f100s_sch_f_depreciation_balance": "f1120s_depreciation",          # 14c
    "f100s_sch_f_depletion": "f1120s_depletion",                        # 15
    "f100s_sch_f_advertising": "f1120s_advertising",                    # 16
    "f100s_sch_f_pension": "f1120s_pension_profit_sharing",             # 17
    "f100s_sch_f_employee_benefits": "f1120s_employee_benefits",        # 18
    "f100s_sch_f_other_deductions": "f1120s_other_deductions",          # 20
    "f100s_sch_f_total_deductions": "f1120s_total_deductions",          # 21
    "f100s_sch_f_ordinary_income": "f1120s_ordinary_business_income",   # 22
}


def compute(scenario, upstream) -> dict:
    r = scenario.s_corp_return
    ca = r.ca
    p = ca_scorp.load(scenario.config.year)
    fed = upstream["f1120s"]

    federal_income = fed["f1120s_ordinary_business_income"]
    if r.rental_real_estate is not None:
        rental_income = irs_round(fed["f1120s_sch_k_net_rental_real_estate"])
    else:
        rental_income = irs_round(fed.get("f1120s_sch_k_net_rental_real_estate", 0))
    has_rental = r.rental_real_estate is not None or rental_income != 0
    if has_rental:
        if rental_income < 0:
            raise NotImplementedError(
                "California Form 100S with a net rental real estate loss "
                f"({rental_income}) requires corporate-level passive-loss "
                "limitation under FTB 3801, which tenforty does not model."
            )
        if ca.depreciation_adjustment != 0:
            raise NotImplementedError(
                "California Form 100S with both rental_real_estate and "
                "nonzero ca.depreciation_adjustment cannot separate ordinary "
                "vs. rental depreciation adjustments across Schedule K lines "
                "1 and 2."
            )
        if (r.rental_real_estate is not None
                and not r.rental_real_estate.all_properties_in_california):
            raise NotImplementedError(
                "California Form 100S / Schedule K-1 (100S) column (e) "
                "assumes 100% California-source income. Set "
                "s_corp_return.rental_real_estate.all_properties_in_california: "
                "true only when every rental property is located in California."
            )
    ca_ordinary_income = irs_round(
        federal_income
        + ca.state_tax_deducted_federally
        + ca.depreciation_adjustment
    )

    # Form 100S is a two-stage whole-dollar computation: Side 2 line 20 (net
    # income) is entered in whole dollars FIRST, then line 21 tax = 1.5% x the
    # whole-dollar line 20, rounded. Form 8825 net rental real estate income
    # (Schedule K line 2) flows into CA net income via Side 1 line 7 (positive)
    # or Side 2 line 12 (negative).
    net_income_line = ca_ordinary_income + rental_income
    measured = (irs_round(net_income_line * p.franchise_tax_rate)
                if net_income_line > 0 else 0)
    floor_applies = not (ca.first_year and p.first_year_minimum_tax_exempt)
    if floor_applies and measured < p.minimum_franchise_tax:
        tax, minimum_applies = p.minimum_franchise_tax, True
    else:
        tax, minimum_applies = measured, False

    total_payments = (irs_round(ca.estimated_tax_payments)
                      + irs_round(ca.prior_year_overpayment_applied))
    delta = tax - total_payments
    amount_owed = irs_round(max(delta, 0.0))
    overpayment = irs_round(max(-delta, 0.0))
    total_additions = ca_ordinary_income + max(rental_income, 0)
    total_state_deductions = max(-rental_income, 0)
    out = {
        "f100s_federal_ordinary_income": irs_round(federal_income),
        "f100s_state_tax_addback": irs_round(ca.state_tax_deducted_federally),
        "f100s_depreciation_adjustment": irs_round(ca.depreciation_adjustment),
        "f100s_net_income_for_tax": net_income_line,
        "f100s_measured_tax": measured,
        "f100s_minimum_tax_applies": minimum_applies,
        "f100s_franchise_tax": irs_round(tax),
        # v1 pass-through totals so the emitted form is internally consistent
        # with L40/L41: with no credits (L22-25), no other taxes (L27-29), and
        # no use tax (L37), the arithmetic collapses to L26=L30=L21 (the tax)
        # and L38=L36 (total payments).
        "f100s_total_tax": irs_round(tax),                       # Side 2 L26
        "f100s_total_tax_after_other_taxes": irs_round(tax),     # Side 2 L30
        "f100s_estimated_tax_payments": irs_round(ca.estimated_tax_payments),
        "f100s_prior_year_overpayment_applied":
            irs_round(ca.prior_year_overpayment_applied),
        "f100s_total_payments": total_payments,
        "f100s_payments_balance": total_payments,                # Side 2 L38
        "f100s_amount_owed": amount_owed,
        "f100s_overpayment": overpayment,
        # Side 1 L8 (total additions) minus Side 2 L13 (total deductions) =
        # Side 2 L14 = L15 = L20 (net income for tax).
        "f100s_total_additions": total_additions,                # Side 1 L8
        "f100s_total_state_deductions": total_state_deductions,  # Side 2 L13
        "f100s_net_income_after_adjustments": net_income_line,   # Side 2 L14
        "f100s_net_income_for_state_purposes": net_income_line,  # Side 2 L15
    }
    if rental_income > 0:
        out["f100s_other_additions"] = rental_income             # Side 1 L7
    elif rental_income < 0:
        out["f100s_other_deductions"] = -rental_income           # Side 2 L12

    # Side 6 Schedule K: line 1 (ordinary business income), line 2 (net rental
    # real estate when present), and line 19 (reconciliation total). Each row's
    # column (c) adjustment = (d) - (b) so the printed row foots.
    k_federal = irs_round(federal_income)
    k_adjustment = ca_ordinary_income - k_federal
    out["f100s_sch_k_line1_federal"] = k_federal
    out["f100s_sch_k_line1_ca_adjustment"] = k_adjustment
    out["f100s_sch_k_line1_ca_total"] = ca_ordinary_income
    if has_rental:
        out["f100s_sch_k_line2_federal"] = rental_income
        out["f100s_sch_k_line2_ca_adjustment"] = 0
        out["f100s_sch_k_line2_ca_total"] = rental_income
    k19_federal = k_federal + rental_income
    out["f100s_sch_k_line19_federal"] = k19_federal
    out["f100s_sch_k_line19_ca_adjustment"] = net_income_line - k19_federal
    out["f100s_sch_k_line19_ca_total"] = net_income_line
    # Side 4 Schedule F mirrors federal 1120-S page 1: every line is the federal
    # compute's own figure passed through (never recomputed here), so line 22
    # equals Side 1 line 1 by construction. Schedule F lines 14a/14b and 19a/19b
    # have no scenario source and are not emitted.
    # (Present only when the upstream federal dict carries the line: the full
    # federal compute always does; narrow unit-test upstreams may not.)
    for sch_f_key, fed_key in _SCHEDULE_F_FROM_FEDERAL.items():
        if fed_key in fed:
            out[sch_f_key] = irs_round(fed[fed_key])
    # Side 2 L45 = L39 + L40 + L42 + L44a - L41 (L39 use tax, L42 credited
    # forward and L44a penalties are out of v1 scope = 0). A negative result
    # (an overpayment) is NOT emitted: no FTB instruction in the repo says how a
    # negative line 45 is entered, so the cell stays blank (refund = L41-L43).
    if amount_owed - overpayment >= 0:
        out["f100s_total_amount_due"] = amount_owed - overpayment
    return out
