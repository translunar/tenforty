from tenforty import mortgage_insurance
from tenforty.forms.depreciation.resolver import (
    mid_quarter_applies,
    resolve as resolve_depreciation,
)
from tenforty.forms.f8949 import BOX_KEYS, adjustment_code_and_amount
from tenforty.models import FilingStatus, Scenario

# Both status maps are keyed by FilingStatus member and indexed with [] —
# fail-closed: a status with no workbook checkbox raises KeyError instead of
# silently feeding the oracle a status-less return.
_FILING_STATUS_KEYS: dict[FilingStatus, str] = {
    FilingStatus.SINGLE: "filing_status_single",
    FilingStatus.MARRIED_FILING_JOINTLY: "filing_status_married_filing_jointly",
    FilingStatus.MARRIED_FILING_SEPARATELY:
        "filing_status_married_filing_separately",
    FilingStatus.HEAD_OF_HOUSEHOLD: "filing_status_head_of_household",
    FilingStatus.QUALIFYING_WIDOW: "filing_status_qualifying_widow",
}

# The SALT worksheet has its own filing-status checkboxes (P6/P8/P10/P12/P14)
# NOT linked to the main 1040 named ranges.
_SALT_FILING_STATUS_KEYS: dict[FilingStatus, str] = {
    FilingStatus.SINGLE: "salt_filing_status_single",
    FilingStatus.MARRIED_FILING_JOINTLY: "salt_filing_status_mfj",
    FilingStatus.MARRIED_FILING_SEPARATELY: "salt_filing_status_mfs",
    FilingStatus.HEAD_OF_HOUSEHOLD: "salt_filing_status_hoh",
    FilingStatus.QUALIFYING_WIDOW: "salt_filing_status_qw",
}


def flatten_scenario(scenario: Scenario) -> dict[str, object]:
    """Convert a Scenario into a flat dict of input keys to values."""
    flat: dict[str, object] = {}

    _flatten_config(scenario, flat)
    _flatten_w2s(scenario, flat)
    _flatten_1099_int(scenario, flat)
    _flatten_1099_div(scenario, flat)
    _flatten_1099g(scenario, flat)
    _flatten_1098s(scenario, flat)
    _flatten_rental_properties(scenario, flat)
    _flatten_k1s(scenario, flat)
    _flatten_1099_b(scenario, flat)
    _flatten_form_1095a(scenario, flat)

    return flat


def _flatten_config(scenario: Scenario, flat: dict[str, object]) -> None:
    config = scenario.config

    flat[_FILING_STATUS_KEYS[config.filing_status]] = "X"

    parts = config.birthdate.split("-")
    flat["birthdate_year"] = int(parts[0])
    flat["birthdate_month"] = int(parts[1])
    flat["birthdate_day"] = int(parts[2])

    if config.spouse_birthdate:
        spouse_parts = config.spouse_birthdate.split("-")
        flat["spouse_birthdate_year"] = int(spouse_parts[0])
        flat["spouse_birthdate_month"] = int(spouse_parts[1])
        flat["spouse_birthdate_day"] = int(spouse_parts[2])

    # SALT refund tax-benefit-rule worksheet inputs. Only populate the
    # SALT worksheet cells when a state refund actually exists — setting
    # the filing-status checkboxes when no refund is present can cause
    # formula cascade issues (the worksheet's conditional logic short-
    # circuits differently when the checkboxes are pre-set).
    has_state_refund = any(
        g.state_tax_refund for g in scenario.form1099_g
    )
    if has_state_refund:
        # Prior-year itemized deduction amount (Sch 1, Line 1 (SALT)
        # worksheet cell J45).
        if (config.prior_year_itemized
                and config.prior_year_itemized_deduction_amount):
            flat["prior_year_itemized_deduction"] = (
                config.prior_year_itemized_deduction_amount
            )

        flat[_SALT_FILING_STATUS_KEYS[config.filing_status]] = "X"

    # Estimated tax payments (Form 1040 line 26). Conditional (nonzero-only)
    # emission mirrors the W-2 state-withheld style above: existing scenarios
    # (estimated=0, the dataclass default) produce a BYTE-IDENTICAL flat dict
    # — no new key — protecting the existing parity battery.
    if config.estimated_tax_payments:
        flat["estimated_tax_payments"] = config.estimated_tax_payments

    # 2021 line 12b — emit under the spine's result-key name so workbook parity
    # compares key-to-key. Nonzero-only (existing scenarios stay byte-identical);
    # non-2021 nonzero is impossible — refused at load.
    if config.charitable_cash_nonitemizer:
        flat["charitable_nonitemizer"] = config.charitable_cash_nonitemizer


def _flatten_w2s(scenario: Scenario, flat: dict[str, object]) -> None:
    """W-2s numbered PER OWNER: the taxpayer's as `w2_<field>_<n>`, a W-2
    with owner "spouse" as `w2_spouse_<field>_<n>` (the workbook's spouse
    employer block). A key the year's F1040.INPUTS does not map is refused
    by the orchestrator, never dropped (see _refuse_unmapped_w2_inputs)."""
    counts = {"": 0, "spouse_": 0}
    for w2 in scenario.w2s:
        prefix = "spouse_" if w2.owner == "spouse" else ""
        counts[prefix] += 1
        n = counts[prefix]
        flat[f"w2_{prefix}wages_{n}"] = w2.wages
        flat[f"w2_{prefix}fed_withheld_{n}"] = w2.federal_tax_withheld
        flat[f"w2_{prefix}ss_wages_{n}"] = w2.ss_wages
        flat[f"w2_{prefix}ss_withheld_{n}"] = w2.ss_tax_withheld
        flat[f"w2_{prefix}medicare_wages_{n}"] = w2.medicare_wages
        flat[f"w2_{prefix}medicare_withheld_{n}"] = w2.medicare_tax_withheld
        if w2.state_wages:
            flat[f"w2_{prefix}state_wages_{n}"] = w2.state_wages
        if w2.state_tax_withheld:
            flat[f"w2_{prefix}state_withheld_{n}"] = w2.state_tax_withheld


def _flatten_1099_int(scenario: Scenario, flat: dict[str, object]) -> None:
    for i, form in enumerate(scenario.form1099_int, start=1):
        flat[f"interest_{i}"] = form.interest


def _flatten_1099_div(scenario: Scenario, flat: dict[str, object]) -> None:
    for i, form in enumerate(scenario.form1099_div, start=1):
        flat[f"ordinary_dividends_{i}"] = form.ordinary_dividends
        flat[f"qualified_dividends_{i}"] = form.qualified_dividends
        if form.capital_gain_distributions:
            flat[f"capital_gain_distributions_{i}"] = form.capital_gain_distributions


def _flatten_1098s(scenario: Scenario, flat: dict[str, object]) -> None:
    total_mortgage = 0.0
    total_property_tax = 0.0
    for form in scenario.form1098s:
        total_mortgage += form.mortgage_interest
        total_property_tax += form.property_tax
    if total_mortgage:
        flat["mortgage_interest"] = total_mortgage
    if total_property_tax:
        flat["property_tax"] = total_property_tax
    premiums = mortgage_insurance.form_1098_premiums(scenario)
    if premiums and mortgage_insurance.deduction_allowed(scenario.config.year):
        flat["mortgage_insurance_premiums"] = premiums


_RENTAL_PROPERTY_LETTERS = "abcdefgh"

_RENTAL_EXPENSE_FIELDS = [
    ("advertising", "sche_advertising"),
    ("auto_and_travel", "sche_auto_and_travel"),
    ("cleaning_and_maintenance", "sche_cleaning_and_maintenance"),
    ("commissions", "sche_commissions"),
    ("insurance", "sche_insurance"),
    ("legal_and_professional_fees", "sche_legal_and_professional_fees"),
    ("management_fees", "sche_management_fees"),
    ("mortgage_interest", "sche_mortgage_interest"),
    ("other_interest", "sche_other_interest"),
    ("repairs", "sche_repairs"),
    ("supplies", "sche_supplies"),
    ("taxes", "sche_taxes"),
    ("utilities", "sche_utilities"),
    ("other_expenses", "sche_other_expenses"),
]
# Depreciation is not in the list above: it is not a raw field read. Both the
# per-property input and the 8582 net block take it from the resolver.
_RENTAL_DEPRECIATION_KEY = "sche_depreciation"


def _flatten_rental_properties(scenario: Scenario, flat: dict[str, object]) -> None:
    tax_year = scenario.config.year
    mid_quarter = mid_quarter_applies(scenario)
    for i, prop in enumerate(scenario.rental_properties):
        letter = _RENTAL_PROPERTY_LETTERS[i]
        flat[f"sche_property_type_{letter}"] = prop.property_type
        flat[f"sche_fair_rental_days_{letter}"] = prop.fair_rental_days
        flat[f"sche_personal_use_days_{letter}"] = prop.personal_use_days
        flat[f"sche_rents_{letter}"] = prop.rents_received

        for attr, key_prefix in _RENTAL_EXPENSE_FIELDS:
            value = getattr(prop, attr)
            if value:
                flat[f"{key_prefix}_{letter}"] = value
        depreciation = resolve_depreciation(
            prop, tax_year, mid_quarter=mid_quarter).amount
        if depreciation:
            flat[f"{_RENTAL_DEPRECIATION_KEY}_{letter}"] = depreciation

    # 8582 Part IV slot A: Sch E Part I net income and net loss. The
    # workbook has one slot pair, so it takes every property: the sum of the
    # properties with net income and the sum of those with a net loss, each
    # property rounded on its own. Income and loss are separate
    # positive-amount cells on the form (columns N and R).
    net_income = net_loss = 0
    for prop in scenario.rental_properties:
        total_expenses = sum(
            getattr(prop, attr) for attr, _ in _RENTAL_EXPENSE_FIELDS
        ) + resolve_depreciation(
            prop, tax_year, mid_quarter=mid_quarter).amount
        net = prop.rents_received - total_expenses
        if net > 0:
            net_income += round(net)
        elif net < 0:
            net_loss += round(-net)
    if net_income:
        flat["sche_8582_net_income"] = net_income
    if net_loss:
        flat["sche_8582_net_loss"] = net_loss


_K1_ROW_LETTERS = "abcd"
_K1_FIELD_KEYS = (
    ("entity_name", "entity_name"),
    ("entity_ein", "entity_ein"),
    ("ordinary_business_income", "ordinary_business_income"),
    ("net_rental_real_estate", "net_rental_real_estate"),
    ("other_net_rental", "other_net_rental"),
    ("interest_income", "interest_income"),
    ("ordinary_dividends", "ordinary_dividends"),
    ("qualified_dividends", "qualified_dividends"),
    ("royalties", "royalties"),
    ("net_short_term_capital_gain", "net_short_term_capital_gain"),
    ("net_long_term_capital_gain", "net_long_term_capital_gain"),
    ("other_income", "other_income"),
    ("qbi_amount", "qbi_amount"),
)


def _flatten_k1s(scenario: Scenario, flat: dict[str, object]) -> None:
    for i, k1 in enumerate(scenario.schedule_k1s):
        if i >= len(_K1_ROW_LETTERS):
            # The >4 case is gated by acknowledges_no_more_than_four_k1s.
            # acknowledges_no_more_than_four_k1s=False raises at compute time.
            break
        letter = _K1_ROW_LETTERS[i]
        for attr, key in _K1_FIELD_KEYS:
            value = getattr(k1, attr)
            if value:
                flat[f"k1_{letter}_{key}"] = value
        # Entity-type checkbox (mutually exclusive):
        flat[f"k1_{letter}_entity_type_{k1.entity_type.value}"] = "X"

        # Aggregate K-1 income fields into the passive/nonpassive columns
        # that Sch E Part II expects (columns g-k on the form). Ordinary
        # business income + net rental + royalties + other income are summed
        # per row; the total is routed to passive or nonpassive based on
        # material_participation.
        total_row = round(
            k1.ordinary_business_income
            + k1.net_rental_real_estate + k1.other_net_rental
            + k1.royalties + k1.other_income,
        )
        if k1.material_participation:
            if total_row >= 0:
                flat[f"k1_{letter}_nonpassive_income"] = total_row
            else:
                flat[f"k1_{letter}_nonpassive_loss"] = -total_row
        else:
            if total_row >= 0:
                flat[f"k1_{letter}_passive_income"] = total_row
            else:
                flat[f"k1_{letter}_passive_loss"] = -total_row

        # 8582 Part IV slots B-E: K-1 passive rental real estate income/loss.
        # Only passive K-1s (material_participation=False) with net_rental_real_estate
        # contribute to 8582 Part IV. Income and loss are separate positive-amount
        # cells (columns N and R); prior-year carryforward goes in column V.
        if not k1.material_participation and k1.net_rental_real_estate:
            nre = k1.net_rental_real_estate
            if nre > 0:
                flat[f"k1_{letter}_8582_net_income"] = round(nre)
            else:
                flat[f"k1_{letter}_8582_net_loss"] = round(-nre)
        if not k1.material_participation and k1.prior_year_passive_loss_carryforward:
            flat[f"k1_{letter}_8582_prior_year_loss"] = round(
                k1.prior_year_passive_loss_carryforward
            )


def _flatten_1099_b(scenario: Scenario, flat: dict[str, object]) -> None:
    """Populate per-lot 8949 row slots, enumerated 1..N per subsection box."""
    box_counters: dict[str, int] = {}
    for lot in scenario.form1099_b:
        box = f"box_{BOX_KEYS[(lot.short_term, lot.basis_reported_to_irs)]}"
        if box not in box_counters:
            flat[f"f8949_{box}_checkbox"] = "X"
            box_counters[box] = 0
        box_counters[box] += 1
        idx = box_counters[box]
        prefix = f"f8949_{box}_lot_{idx}"
        flat[f"{prefix}_description"] = lot.description
        flat[f"{prefix}_date_acquired"] = lot.date_acquired
        flat[f"{prefix}_date_sold"] = lot.date_sold
        flat[f"{prefix}_proceeds"] = lot.proceeds
        flat[f"{prefix}_basis"] = lot.cost_basis
        code, amount = adjustment_code_and_amount(lot)
        if code:
            flat[f"{prefix}_adjustment_code"] = code
            flat[f"{prefix}_adjustment_amount"] = amount
        # 28%-rate / §1250 tags propagate for Sch D to aggregate; not
        # separate XLS inputs of their own.
        if lot.is_28_rate_collectible:
            flat[f"{prefix}_is_28_rate"] = "X"
        if lot.is_section_1250:
            flat[f"{prefix}_is_section_1250"] = "X"


def _flatten_form_1095a(scenario: Scenario, flat: dict[str, object]) -> None:
    """Emit the Form 8962 workbook input keys from scenario.form_1095a.

    Always emits all 12 months (uncovered months carry 0.0 — that's the
    correct workbook input, not an omission). The 2021 unemployment-
    compensation checkbox (AI14) is emitted only in 2021 and only when the
    block flags it — the workbook formula checks `AI14<>""`, so any
    non-empty marker is sufficient and the key must otherwise be absent so
    AI14 stays blank.
    """
    block = scenario.form_1095a
    if block is None:
        return

    for n, month in enumerate(block.months, start=1):
        flat[f"f8962_month_{n}_premium"] = month.premium
        flat[f"f8962_month_{n}_slcsp"] = month.slcsp
        flat[f"f8962_month_{n}_aptc"] = month.aptc

    if scenario.config.year == 2021 and block.received_unemployment_2021:
        flat["f8962_ui_checkbox"] = "X"


def _flatten_1099g(scenario: Scenario, flat: dict[str, object]) -> None:
    for i, g in enumerate(scenario.form1099_g, start=1):
        if g.unemployment_compensation:
            flat[f"g_unemployment_{i}"] = g.unemployment_compensation
        if g.state_tax_refund:
            flat[f"g_state_refund_{i}"] = g.state_tax_refund
        if g.federal_tax_withheld:
            flat[f"g_fed_withheld_{i}"] = g.federal_tax_withheld
        if g.rtaa_payments:
            flat[f"g_rtaa_{i}"] = g.rtaa_payments
        if g.taxable_grants:
            flat[f"g_taxable_grants_{i}"] = g.taxable_grants
        if g.agriculture_payments:
            flat[f"g_ag_{i}"] = g.agriculture_payments
        if g.market_gain:
            flat[f"g_market_gain_{i}"] = g.market_gain
