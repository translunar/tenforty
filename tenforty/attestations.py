"""Data-driven attestation registry.

Each Attestation describes a scope-out gate on TaxReturnConfig with a 3-way
contract:
- `None` at load → raise ValueError with `load_error` at load time.
- `False` + `triggered_when(scenario)` truthy → raise NotImplementedError with
  `compute_error` at compute time.
- `True` → proceed (the scope-out path is accepted by the user).

Single source of truth for all 13 attestations. Both
scenario._validate_scenario_config and sch_e_part_ii._enforce_scope_gates
iterate this tuple rather than hand-coded `if ... is None: raise` blocks.

Fixture/helper defaults are deliberately NOT on this dataclass. They live in
`tests/helpers.scope_out_attestation_defaults()` so that changing what a simple
in-memory test scenario implies (e.g., whether the user is assumed to have
unlimited at-risk amounts when constructing a bare Scenario) is a helper
change, reviewable independently from this registry.

Compute-time ordering note: entries with triggered_when predicates that fire
at sch_e_part_ii compute time appear in the same logical order as the old
per-field checks they replace, so existing tests that assert on which error
fires first for a given scenario remain green."""

import dataclasses
import math
import re
from decimal import Decimal
from dataclasses import dataclass
from typing import Callable, Sequence

from tenforty import mortgage_insurance
from tenforty import voluntary_contributions
from tenforty import years as _years
from tenforty.models import (
    FORM_3115_ASSET_ACCOUNTS, PERSONAL_PROPERTY_CLASSES,
    REAL_PROPERTY_CLASSES, SUPPORTED_RECOVERY_CLASSES, EntityType,
    FilingStatus, Form1095A, Form3115, Form3115Asset, Scenario,
)
from tenforty.rounding import irs_round


@dataclass(frozen=True)
class Attestation:
    field: str
    triggered_when: Callable[[Scenario], bool]
    load_error: str
    compute_error: str  # required — preserve existing signature
    applies_in_years: frozenset[int] | None = None  # None = all years; trailing optional


def _has_any_k1(s: Scenario) -> bool:
    return bool(s.schedule_k1s)


def _has_qbi(s: Scenario) -> bool:
    return any(k1.qbi_amount for k1 in s.schedule_k1s)


def _has_section_1231(s: Scenario) -> bool:
    return any(k1.section_1231_gain for k1 in s.schedule_k1s)


def _has_section_179(s: Scenario) -> bool:
    return any(k1.section_179_deduction for k1 in s.schedule_k1s)


def _has_partnership_se_earnings(s: Scenario) -> bool:
    return any(
        k1.entity_type == EntityType.PARTNERSHIP
        and k1.partnership_self_employment_earnings
        for k1 in s.schedule_k1s
    )


def _more_than_four_k1s(s: Scenario) -> bool:
    return len(s.schedule_k1s) > 4


def k1_part_ii_row_total(k1) -> int:
    """The single Schedule E Part II amount a K-1 prints: its business boxes
    NETTED into one row, IRS-rounded per component (the two rental boxes are
    combined before rounding, matching the form's single rental line).
    Lives here, not in forms/sch_e_part_ii.py (which imports it), so the
    attestation trigger below and the printed row share one definition."""
    return (
        irs_round(k1.ordinary_business_income)
        + irs_round(k1.net_rental_real_estate + k1.other_net_rental)
        + irs_round(k1.royalties)
        + irs_round(k1.other_income)
    )


def scorp_k1_row_is_net_loss(k1) -> bool:
    """True for an S corporation K-1 whose printed Part II row is a NET
    LOSS -- the row Schedule E line 28 column (e) must flag as needing a
    basis computation. Keyed on the printed row, not on box 1 alone: a row
    can report a loss with box 1 at zero or positive, and a box 1 loss
    inside a net-income row prints no loss at all. Public:
    forms/sch_e_part_ii.py uses the SAME predicate to check the box, so the
    gate and the printed box cannot disagree."""
    return (k1.entity_type == EntityType.S_CORP
            and k1_part_ii_row_total(k1) < 0)


def _has_any_scorp_k1_net_loss_row(s: Scenario) -> bool:
    return any(scorp_k1_row_is_net_loss(k1) for k1 in s.schedule_k1s)


def _never(s: Scenario) -> bool:
    """Sentinel `triggered_when` predicate: never fires at compute time.

    An attestation whose `triggered_when` is `_never` is enforced **only at
    load time** — the `None → ValueError` gate in `validate_load_time` runs,
    and `enforce_compute_time` skips the entry entirely.

    Use this for attestations that:
    - Are California questions. `california_answers.refuse_problem_answers`
      refuses the California return on the problem answer; the federal return
      must not, so they cannot fire here.
    - Raise eagerly in a different place (e.g. `has_foreign_accounts=True`
      raises `NotImplementedError` immediately in `_validate_scenario_config`
      because no scenario context makes a foreign account safe).
    - Are user-awareness knobs with no runtime trigger (e.g.
      `prior_year_itemized` configures the Sch 1 state-refund rule; an
      unset value is rejected at load but the value itself does not cause
      compute-time failure).

    The inline comment on each `triggered_when=_never,` row is for quick
    scanning; this docstring is the canonical reference."""
    return False


def _always(s: Scenario) -> bool:
    """Sentinel `triggered_when` predicate: fires for EVERY scenario.

    The mirror image of `_never`. Use this for a scope-out whose subject
    leaves no trace in scenario data, so the attestation itself is the only
    signal available — there is no field to inspect and therefore no
    data-derived trigger to write. With `_always`, `enforce_compute_time`
    raises `NotImplementedError(compute_error)` for any scenario whose
    attestation is False, and proceeds when it is True.

    An `_always` entry MUST carry a non-empty `compute_error`: it is the
    only text the user ever sees for the refusal."""
    return True


def _has_scorp(s: Scenario) -> bool:
    return s.s_corp_return is not None


def _has_scorp_large_balance_sheet(s: Scenario) -> bool:
    if s.s_corp_return is None:
        return False
    r = s.s_corp_return
    return (
        r.total_assets >= 250_000.0
        or r.income.gross_receipts >= 250_000.0
    )


def _has_scorp_section_1375_tax(s: Scenario) -> bool:
    return (
        s.s_corp_return is not None
        and s.s_corp_return.scope_outs.net_passive_income_tax != 0.0
    )


def _has_scorp_section_1374_tax(s: Scenario) -> bool:
    return (
        s.s_corp_return is not None
        and s.s_corp_return.scope_outs.built_in_gains_tax != 0.0
    )


_FEDERAL_ATTESTATIONS: tuple[Attestation, ...] = (
    # --- Load-time-only attestations ---
    Attestation(
        field="has_foreign_accounts",
        triggered_when=_never,  # True-branch raises at load; see scenario._validate_scenario_config.
        load_error=(
            "Scenario config field `has_foreign_accounts` is required and "
            "must be either true or false. Schedule B Part III (Foreign "
            "Accounts and Trusts) is not implemented in tenforty v1; if any "
            "foreign financial account exists, this return will be "
            "INCORRECT and you may be legally required to file FinCEN Form "
            "114 (FBAR). You must answer this question explicitly in every "
            "scenario."
        ),
        compute_error="",  # unused; True-at-load raises NotImplementedError eagerly
    ),
    Attestation(
        field="acknowledges_sch_a_sales_tax_unsupported",
        triggered_when=_never,  # enforced in forms.sch_a
        load_error=(
            "Scenario config field `acknowledges_sch_a_sales_tax_unsupported` "
            "is required and must be either true or false. Schedule A line "
            "5a offers a state-and-local INCOME TAX or GENERAL SALES TAX "
            "election; tenforty v1 implements only the income-tax path. For "
            "filers in no-state-income-tax states (TX, FL, WA, NV, SD, WY, "
            "AK, TN, NH) the sales-tax election is usually the correct "
            "choice and v1 cannot produce it. In one of those states, an "
            "itemized return depends on the answer. Set true to go ahead without it "
            "(line 5a then leaves out sales tax, so your deduction may be too "
            "low and your tax too high). Set false otherwise: Schedule A "
            "compute then refuses. In a state with an income tax, either "
            "answer computes."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_qbi_below_threshold",
        triggered_when=_never,  # enforced in forms.f8995 (threshold + QBI > 0)
        load_error=(
            "Scenario config field `acknowledges_qbi_below_threshold` is "
            "required and must be either true or false. Form 8995-A (full "
            "QBI) is not implemented in tenforty v1; if a K-1 carries QBI "
            "and taxable income exceeds the Rev. Proc. 2024-40 threshold, "
            "compute will raise NotImplementedError."
        ),
        compute_error="",
    ),
    # --- Compute-time K-1 scope gates, in enforcement order ---
    # Order matches _enforce_scope_gates so that tests asserting on which
    # error fires first for a given scenario stay green.
    Attestation(
        field="acknowledges_no_more_than_four_k1s",
        triggered_when=_more_than_four_k1s,
        load_error=(
            "Scenario config field `acknowledges_no_more_than_four_k1s` is "
            "required and must be either true or false. Schedule E Part II "
            "continuation sheets (for more than 4 K-1s) are not implemented "
            "in tenforty v1; compute will raise NotImplementedError if more "
            "than 4 K-1s are present, whatever the answer."
        ),
        compute_error=(
            "`acknowledges_no_more_than_four_k1s`: this return has more than "
            "four Schedule K-1s. Schedule E Part II has room for four, and "
            "tenforty does not print a second copy. Prepare this return "
            "outside tenforty."
        ),
    ),
    Attestation(
        field="acknowledges_unlimited_at_risk",
        triggered_when=_has_any_k1,
        load_error=(
            "Scenario config field `acknowledges_unlimited_at_risk` is "
            "required and must be either true or false. Form 6198 (at-risk "
            "limitations) is not implemented in tenforty v1; compute will "
            "raise NotImplementedError at Sch E Part II time if any K-1 is "
            "present and this attestation is False."
        ),
        compute_error=(
            "K-1 present but `acknowledges_unlimited_at_risk` (at_risk gate) "
            "is false. Form 6198 (at-risk limitation) is not implemented in "
            "tenforty v1; set the attestation to true to affirm all K-1 "
            "activities have unlimited at-risk amounts."
        ),
    ),
    Attestation(
        field="basis_tracked_externally",
        triggered_when=_has_any_k1,
        load_error=(
            "Scenario config field `basis_tracked_externally` is required "
            "and must be either true or false. Shareholder/partner basis "
            "worksheets (Form 7203 for S-corps, partner basis worksheet for "
            "partnerships) are not implemented in tenforty v1; compute will "
            "raise NotImplementedError at Sch E Part II time if any K-1 is "
            "present and this attestation is False."
        ),
        compute_error=(
            "K-1 present but `basis_tracked_externally` is false. tenforty "
            "v1 does not compute stock/debt basis worksheets; set the "
            "attestation to true to affirm basis is tracked outside this "
            "system."
        ),
    ),
    Attestation(
        field="acknowledges_no_section_1231_gain",
        triggered_when=_has_section_1231,
        load_error=(
            "Scenario config field `acknowledges_no_section_1231_gain` is "
            "required and must be either true or false. Form 4797 (sales of "
            "business property) is not implemented in tenforty v1; compute "
            "will raise NotImplementedError if any K-1 carries nonzero "
            "section_1231_gain and this attestation is False."
        ),
        compute_error=(
            "K-1 reports section 1231 gain. Form 4797 is not implemented in "
            "tenforty v1; set `acknowledges_no_section_1231_gain: true` "
            "only if zero gain is correct."
        ),
    ),
    Attestation(
        field="acknowledges_no_section_179",
        triggered_when=_has_section_179,
        load_error=(
            "Scenario config field `acknowledges_no_section_179` is "
            "required and must be either true or false. The Section 179 "
            "deduction (Form 4562 Part I) flowing through from K-1s is not "
            "implemented in tenforty v1; compute will raise "
            "NotImplementedError if any K-1 carries nonzero "
            "section_179_deduction and this attestation is False."
        ),
        compute_error=(
            "`acknowledges_no_section_179` is false and a K-1 reports a "
            "section 179 deduction, which tenforty does not take. If the K-1 "
            "is entered wrong, correct it. Otherwise prepare this return "
            "outside tenforty."
        ),
    ),
    Attestation(
        field="acknowledges_no_partnership_se_earnings",
        triggered_when=_has_partnership_se_earnings,
        load_error=(
            "Scenario config field `acknowledges_no_partnership_se_earnings` "
            "is required and must be either true or false. Schedule SE is "
            "not implemented in tenforty v1; compute will raise "
            "NotImplementedError if a partnership K-1 carries nonzero "
            "partnership_self_employment_earnings and this attestation is "
            "False."
        ),
        compute_error=(
            "`acknowledges_no_partnership_se_earnings` is false and a "
            "partnership K-1 reports SE earnings. tenforty does not work "
            "out the self-employment tax on them. If the K-1 is entered "
            "wrong, correct it. Otherwise prepare this return outside "
            "tenforty."
        ),
    ),
    Attestation(
        field="acknowledges_no_k1_credits",
        triggered_when=_has_any_k1,
        load_error=(
            "Scenario config field `acknowledges_no_k1_credits` is required "
            "and must be either true or false. K-1 box 13 (partnership) and "
            "box 15 (S-corp) credits are not implemented in tenforty v1; "
            "compute will raise NotImplementedError if this attestation is "
            "False and any K-1 is present."
        ),
        compute_error=(
            "K-1 present but `acknowledges_no_k1_credits` is false. K-1 box "
            "13 / 15 credits are not implemented in tenforty v1; set the "
            "attestation to true to affirm no K-1 credits apply."
        ),
    ),
    Attestation(
        field="acknowledges_form_7203_attached_separately",
        triggered_when=_has_any_scorp_k1_net_loss_row,
        load_error=(
            "Scenario config field `acknowledges_form_7203_attached_separately` "
            "is required and must be either true or false. A loss from an S "
            "corporation (a K-1 whose Schedule E Part II row nets to a loss) "
            "requires line 28 column (e) to be checked and the shareholder's basis "
            "computation (Form 7203) to be attached. tenforty checks the box "
            "but does NOT produce Form 7203. Set true to affirm Form 7203 is "
            "prepared by hand and attached to the return; set false "
            "otherwise -- compute will then refuse any S corporation K-1 "
            "net-loss row with NotImplementedError."
        ),
        compute_error=(
            "An S corporation K-1 reports a net loss on Schedule E Part II but "
            "`acknowledges_form_7203_attached_separately` is false. The loss "
            "requires Schedule E line 28 column (e) and an attached basis "
            "computation (Form 7203), which tenforty does not produce. Set "
            "`acknowledges_form_7203_attached_separately: true` to affirm "
            "Form 7203 is prepared by hand and attached to the return."
        ),
    ),
    Attestation(
        field="acknowledges_sch_c_all_investment_at_risk",
        triggered_when=_never,  # enforced in forms.sch_c (line 31 < 0)
        load_error=(
            "Scenario config field `acknowledges_sch_c_all_investment_at_risk` "
            "is required and must be either true or false. A Schedule C "
            "business with a net loss must check line 32a (all investment "
            "is at risk) or 32b (some investment is not at risk, Form 6198). "
            "Form 6198 is not implemented in tenforty v1. Set true to affirm "
            "that ALL investment in every loss-making Schedule C business is "
            "at risk (box 32a is then checked); set false otherwise -- "
            "compute will then refuse any Schedule C net loss with "
            "NotImplementedError."
        ),
        compute_error="",
    ),
    # --- Load-time-only: user-awareness, not a compute trigger ---
    Attestation(
        field="acknowledges_no_estate_trust_k1",
        triggered_when=_never,  # enforced unconditionally in sch_e_part_ii._enforce_scope_gates
        load_error=(
            "Scenario config field `acknowledges_no_estate_trust_k1` is "
            "required and must be either true or false. Schedule E Part III "
            "(estate and trust K-1 income) is not implemented in tenforty "
            "v1; compute will raise NotImplementedError if any K-1 has "
            "entity_type == 'estate_trust'. Declare this attestation even "
            "when no estate/trust K-1 is present."
        ),
        compute_error="",
    ),
    Attestation(
        field="prior_year_itemized",
        triggered_when=_never,
        load_error=(
            "Scenario config field `prior_year_itemized` is required and "
            "must be either true or false. It drives the 1099-G state-tax-"
            "refund tax-benefit-rule on Schedule 1 line 1: if the prior "
            "year used the standard deduction, the refund is not taxable; "
            "if itemized, it is taxable up to the recovery limit."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_wash_sale_adjustments",
        triggered_when=lambda s: any(
            lot.wash_sale_loss_disallowed for lot in s.form1099_b
        ),
        load_error=(
            "`acknowledges_no_wash_sale_adjustments` required: confirm "
            "whether any 1099-B lot has wash-sale-disallowed loss (set "
            "true if none, false if awareness is needed)."
        ),
        compute_error=(
            "A 1099-B lot reports wash_sale_loss_disallowed > 0 but "
            "`acknowledges_no_wash_sale_adjustments` is false. Set the "
            "attestation to true to affirm awareness of IRC §1091 "
            "wash-sale treatment on the affected lot(s)."
        ),
    ),
    Attestation(
        field="acknowledges_no_other_basis_adjustments",
        triggered_when=lambda s: any(
            lot.other_basis_adjustment for lot in s.form1099_b
        ),
        load_error=(
            "`acknowledges_no_other_basis_adjustments` required: confirm "
            "whether any 1099-B lot has a basis adjustment other than "
            "wash sale."
        ),
        compute_error=(
            "A 1099-B lot reports a nonzero other_basis_adjustment but "
            "`acknowledges_no_other_basis_adjustments` is false. Other "
            "basis adjustments (IRS codes B/T/L/N/H/D/O/S/X) are supported "
            "in Form 8949 column (g) only when this attestation is set true."
        ),
    ),
    Attestation(
        field="acknowledges_no_28_rate_gain",
        triggered_when=lambda s: any(
            lot.is_28_rate_collectible for lot in s.form1099_b
        ),
        load_error=(
            "`acknowledges_no_28_rate_gain` required: confirm whether any "
            "1099-B lot is a collectible or §1202 gain subject to the "
            "28%-rate worksheet."
        ),
        compute_error=(
            "A 1099-B lot is flagged is_28_rate_collectible=True but "
            "`acknowledges_no_28_rate_gain` is false. The 28%-rate gain "
            "worksheet feeds Sch D's preferential-rate tax computation. "
            "Set the attestation to true to affirm awareness. A return whose "
            "tax needs that worksheet is refused either way."
        ),
    ),
    Attestation(
        field="acknowledges_no_unrecaptured_section_1250",
        triggered_when=lambda s: any(
            lot.is_section_1250 for lot in s.form1099_b
        ),
        load_error=(
            "`acknowledges_no_unrecaptured_section_1250` required: confirm "
            "whether any 1099-B lot is unrecaptured §1250 gain "
            "(real-property depreciation recapture)."
        ),
        compute_error=(
            "A 1099-B lot is flagged is_section_1250=True but "
            "`acknowledges_no_unrecaptured_section_1250` is false. The "
            "Unrecaptured §1250 Gain Worksheet feeds Sch D line 19; set "
            "the attestation to true to affirm awareness. A return whose tax "
            "needs that worksheet is refused either way."
        ),
    ),
    # --- 1120-S scope-out attestations (Sub-plan 2) ---
    Attestation(
        field="acknowledges_no_1120s_schedule_l_needed",
        triggered_when=_has_scorp_large_balance_sheet,
        load_error=(
            "Scenario config field `acknowledges_no_1120s_schedule_l_needed` "
            "is required and must be either true or false. Schedule L "
            "(balance sheet) is not implemented in tenforty v1; per Form "
            "1120-S Schedule B Q10 it is optional only when both total "
            "receipts and total assets are under $250,000. Compute will "
            "raise NotImplementedError if either "
            "`s_corp_return.income.gross_receipts >= 250_000` or "
            "`s_corp_return.total_assets >= 250_000` and this attestation "
            "is False."
        ),
        compute_error=(
            "`s_corp_return.income.gross_receipts` or "
            "`s_corp_return.total_assets` reached $250,000, triggering the "
            "Schedule L (balance sheet) requirement. Schedule L is required "
            "per Form 1120-S Schedule B Q10 when total receipts and total "
            "assets meet this threshold. Schedule L is not implemented in "
            "tenforty v1; this return cannot be completed automatically. "
            "Reduce the scenario below the threshold."
        ),
    ),
    Attestation(
        field="acknowledges_no_1120s_schedule_m_needed",
        triggered_when=_has_scorp_large_balance_sheet,
        load_error=(
            "Scenario config field `acknowledges_no_1120s_schedule_m_needed` "
            "is required and must be either true or false. Schedule M-1 "
            "(book/tax reconciliation) and Schedule M-2 (AAA) are not "
            "implemented in tenforty v1; per Form 1120-S Schedule B Q10 "
            "they are optional only when both total receipts and total "
            "assets are under $250,000. Compute will raise "
            "NotImplementedError if either "
            "`s_corp_return.income.gross_receipts >= 250_000` or "
            "`s_corp_return.total_assets >= 250_000` and this attestation "
            "is False."
        ),
        compute_error=(
            "`s_corp_return.income.gross_receipts` or "
            "`s_corp_return.total_assets` reached $250,000, triggering the "
            "Schedule M-1 and M-2 requirement. Schedule M-1 (book/tax "
            "reconciliation) and Schedule M-2 (AAA) are required per Form "
            "1120-S Schedule B Q10 when total receipts and total assets "
            "meet this threshold. Neither is implemented in tenforty v1; "
            "this return cannot be completed automatically. Reduce the "
            "scenario below the threshold."
        ),
    ),
    Attestation(
        field="acknowledges_constant_shareholder_ownership",
        triggered_when=_has_scorp,
        load_error=(
            "Scenario config field `acknowledges_constant_shareholder_ownership` "
            "is required and must be either true or false. tenforty v1 "
            "allocates S-corp pass-through items pro rata using shareholder "
            "ownership percentages that are assumed constant for the full "
            "tax year; mid-year ownership changes (per-day allocation under "
            "IRC §1377) are not implemented. Set false if anyone's share "
            "changed: compute will then refuse the 1120-S."
        ),
        compute_error=(
            "`acknowledges_constant_shareholder_ownership` is false: a "
            "shareholder's ownership changed during the year. tenforty "
            "splits the whole year by one set of percentages, so every "
            "Schedule K-1 could be wrong. Prepare this Form 1120-S outside "
            "tenforty."
        ),
    ),
    Attestation(
        field="acknowledges_no_section_1375_tax",
        triggered_when=_has_scorp_section_1375_tax,
        load_error=(
            "Scenario config field `acknowledges_no_section_1375_tax` is "
            "required and must be either true or false. The Excess Net "
            "Passive Income Tax (IRC §1375) is not computed by tenforty "
            "v1; if applicable, supply the amount on "
            "`s_corp_return.scope_outs.net_passive_income_tax`. Compute "
            "will raise NotImplementedError if that scope-out value is "
            "nonzero and this attestation is False."
        ),
        compute_error=(
            "`s_corp_return.scope_outs.net_passive_income_tax` is nonzero "
            "but `acknowledges_no_section_1375_tax` is false. tenforty v1 "
            "does not compute the §1375 Excess Net Passive Income Tax; "
            "set the attestation to true to affirm the scope-out value is "
            "provided externally, or set the scope-out value to zero."
        ),
    ),
    Attestation(
        field="acknowledges_no_section_1374_tax",
        triggered_when=_has_scorp_section_1374_tax,
        load_error=(
            "Scenario config field `acknowledges_no_section_1374_tax` is "
            "required and must be either true or false. The Built-in "
            "Gains Tax (IRC §1374) is not computed by tenforty v1; if "
            "applicable, supply the amount on "
            "`s_corp_return.scope_outs.built_in_gains_tax`. Compute will "
            "raise NotImplementedError if that scope-out value is nonzero "
            "and this attestation is False."
        ),
        compute_error=(
            "`s_corp_return.scope_outs.built_in_gains_tax` is nonzero but "
            "`acknowledges_no_section_1374_tax` is false. tenforty v1 "
            "does not compute the §1374 Built-in Gains Tax; set the "
            "attestation to true to affirm the scope-out value is "
            "provided externally, or set the scope-out value to zero."
        ),
    ),
    Attestation(
        field="acknowledges_cogs_aggregate_only",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_cogs_aggregate_only` is "
            "required and must be either true or false. Form 1125-A (Cost "
            "of Goods Sold line-item detail) is not implemented in "
            "tenforty v1; supply the aggregate on "
            "`s_corp_return.income.cogs_aggregate`. Set true to affirm "
            "awareness that line-item COGS detail is not produced."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_officer_comp_aggregate_only",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_officer_comp_aggregate_only` "
            "is required and must be either true or false. Form 1125-E "
            "(Compensation of Officers line-item detail) is not "
            "implemented in tenforty v1; supply the aggregate on "
            "`s_corp_return.deductions.compensation_of_officers`. Set "
            "true to affirm awareness that line-item officer-compensation "
            "detail is not produced."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_elective_payment_election",
        triggered_when=_has_scorp,
        load_error=(
            "Scenario config field `acknowledges_no_elective_payment_election` "
            "is required and must be either true or false. Form 3800 "
            "elective payment elections (IRC §6417) are not computed by "
            "tenforty v1. From 2023, Form 1120-S line 24d takes an elective "
            "payment amount from `s_corp_return.payments.refundable_credits`; "
            "set true to affirm that there is no election, or that the amount "
            "there comes from a completed Form 3800 you will attach. Set "
            "false otherwise: compute will then refuse the 1120-S."
        ),
        compute_error=(
            "`acknowledges_no_elective_payment_election` is false: this "
            "corporation has an elective payment election, which is worked "
            "out on Form 3800. tenforty does not prepare that form. Prepare "
            "this Form 1120-S outside tenforty."
        ),
    ),
)


# Schedule P (540) lines 7 to 13l, in plain words. Also asked in the `ca540`
# block of a return with a business, rental, K-1 or investment interest. The
# receipts limit is the same in every supported year.
CA_MINIMUM_TAX_ITEMS = """Do not count:
  - Anything from a business, if gross receipts from all your businesses, with your share of any partnership or S corporation, were less than $1,000,000. For most small businesses that settles it.
  - Depreciation tenforty works out from your list of assets, or that you typed in as a total.
Count any of these:
  - Stock options: you exercised an incentive stock option, or left out income from a California qualified stock option.
  - Minimum tax amounts reported to you on a K-1 from a partnership, S corporation, LLC, estate or trust, or by a cooperative.
  - Something you sold whose cost basis is different for the minimum tax.
  - Investment interest that is different for the minimum tax.
  - Losses limited by what you have at risk or invested, passive losses carried from earlier years, or losses from a tax shelter farm.
  - Depletion, or drilling, mining, research, pollution control or newspaper and magazine circulation costs.
  - Long-term contracts, and installment sales of small business stock or from before 1990."""

# CA-specific scope-out attestations (year-aware).
# Membership is meaningful, not just ordering: tests/helpers.py derives
# CA_SCOPE_OUT_FIELDS from this tuple, so every member is enumerated as
# Californian by the test suite. Federal gates do NOT belong here even when
# a desired enforcement order would put them at this point in the registry —
# use _ALWAYS_TAIL below.
_CA_ATTESTATIONS = (
    Attestation(
        field="acknowledges_no_540nr_filing",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_540nr_filing` is required "
            "and must be either true or false. Form 540NR (nonresident or "
            "part-year-resident return) is not implemented in tenforty v1; "
            "v1 supports full-year-resident filing only. Set true to affirm "
            "that you were a full-year California resident for the tax year."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_ca_amt_preferences",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ca_amt_preferences` is "
            "required and must be either true or false. It is about items "
            "that can lead to California's alternative minimum tax. "
            f"{CA_MINIMUM_TAX_ITEMS}\n"
            "Set true if you have none of these. Set false if you have any: "
            "the California return is then refused. The federal return is not "
            "affected."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_ca_nol_carryover",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ca_nol_carryover` is "
            "required. CA Net Operating Loss carryovers (FTB 3805V) are not "
            "tracked across multiple years by tenforty v1; the CA NOL "
            "suspension rules (TY2024-2026 for AGI ≥ $1M) and CA-specific "
            "recomputation are out of scope. Supply any prior-year NOL "
            "deduction directly via worksheet entries on Sch CA Part I §B 9b."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_ca_depreciation_divergence",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ca_depreciation_divergence` "
            "is required. CA depreciation diverges from federal in many forms "
            "(§168(k) bonus disallowed, §179 limit $25k vs federal $1.16M+, "
            "MACRS recovery period differences for residential rental and "
            "commercial property, §280F luxury-auto cap differences). Compute "
            "the federal-vs-CA reconciliation externally (FTB 3885A) and supply "
            "the addback directly via worksheet entries; tenforty v1 does not "
            "re-derive the difference."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_ca_ira_basis_divergence",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ca_ira_basis_divergence` "
            "is required. CA IRA / Roth IRA basis can diverge from federal "
            "due to multi-year residency changes and SE-income deduction "
            "differences (FTB Pub 1005). Multi-year basis tracking is out of "
            "tenforty v1's scope; supply any divergence directly via worksheet "
            "entries on Sch CA Part I §A 4a/4b."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_ca_rdp_status",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ca_rdp_status` is required "
            "and must be either true or false. Registered Domestic Partner (RDP) "
            "filing status is a CA-specific filing status with no federal analog "
            "and is not implemented in tenforty v1. Set true to affirm you are "
            "NOT filing as RDP."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_excess_business_loss_carryover",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_excess_business_loss_carryover` "
            "is required. IRC §461(l) Excess Business Loss carryover (FTB 3461) "
            "involves multi-year carryforward tracking and CA-specific non-"
            "conformity to TCJA/CARES/ARPA/IRA modifications. Multi-year "
            "carryover state is out of tenforty v1's scope; supply current-year "
            "EBL adjustment directly via worksheet entries."
        ),
        compute_error="",
        applies_in_years=frozenset({2021, 2022, 2023, 2024, 2025}),
    ),
    Attestation(
        field="acknowledges_no_1031_personal_property_divergence",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_1031_personal_property_divergence` "
            "is required. Federal §1031 like-kind exchange was limited to real "
            "property by TCJA (post-2017); CA conformed to that limitation only "
            "for taxpayers with AGI ≥ $250,000 (single) / $500,000 (HoH/MFJ). "
            "Below the threshold, CA still allows broader §1031 nonrecognition "
            "(including personal property). tenforty v1 does not model this "
            "below-threshold divergence and takes no adjustment for it. Set "
            "false if it applies: the California return is then refused."
        ),
        compute_error="",
        applies_in_years=frozenset({2021, 2022, 2023, 2024, 2025}),
    ),
    Attestation(
        field="acknowledges_no_ic_worker_reclassification",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_ic_worker_reclassification` "
            "is required and must be either true or false. CA may reclassify "
            "federally-classified independent contractors as employees under "
            "Prop 22 / AB5; this affects multiple Sch CA lines (wages, Sch C "
            "income/deduction, SE tax). tenforty v1 does not model the "
            "reclassification; if any of your federal Sch C income would be "
            "reclassified as wages by CA law, this is out of scope."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_other_state_tax_credit",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_other_state_tax_credit` is "
            "required. CA Schedule S (Other State Tax Credit) is for filers "
            "with income taxed by both California and another state, not "
            "implemented in tenforty v1 (single-state focus). Set true to "
            "affirm you have no out-of-state tax credit to claim."
        ),
        compute_error="",
    ),
    Attestation(
        field="acknowledges_no_railroad_retirement_benefits",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_railroad_retirement_benefits` is "
            "required and must be either true or false. California excludes Railroad "
            "Retirement Board (Tier 1 and Tier 2) benefits from taxation under "
            "R&TC 17087. tenforty v1 does NOT auto-derive an RRB subtraction from "
            "federal data alone because federal compute lumps RRB into "
            "`pensions_taxable` (1040 line 5b) without separating Tier 1/2 from other "
            "pension income. If you received RRB benefits, set "
            "`CA540Return.rrb_tier_1_2_amount` to the RRB portion of your line 5b "
            "amount; the kernel will route it as a §A 5b Col B subtraction. Set true "
            "to affirm you have no RRB benefits."
        ),
        compute_error="",
        applies_in_years=frozenset({2021, 2022, 2023, 2024, 2025}),
    ),
    Attestation(
        field="acknowledges_no_paid_family_leave_benefits",
        triggered_when=_never,
        load_error=(
            "Scenario config field `acknowledges_no_paid_family_leave_benefits` is "
            "required and must be either true or false. California excludes Paid "
            "Family Leave benefits paid by the EDD from CA taxation (FTB Pub 1001 "
            "p.17); PFL is reported on Form 1099-G alongside unemployment but is "
            "not separately surfaced by tenforty v1's federal compute layer (no PFL "
            "field on `Form1099G`; `sch_1.compute` aggregates only UI into line 7). "
            "If you received CA PFL benefits, set `CA540Return.pfl_amount` to the "
            "PFL portion; the kernel will route it as a §B 7 Col B subtraction. Set "
            "true to affirm you have no PFL benefits."
        ),
        compute_error="",
        applies_in_years=frozenset({2021, 2022, 2023, 2024, 2025}),
    ),
)


# Unconditionally-triggered attestations, concatenated LAST (see
# _ATTESTATIONS below). This group exists to make an ordering invariant
# structural instead of positional-by-accident.
#
# `enforce_compute_time` walks _ATTESTATIONS in order and raises on the
# FIRST violated gate, so tuple position IS error precedence. An
# `_always`-triggered gate fires for EVERY scenario, so wherever it sits it
# preempts every data-conditional gate after it — silently changing which
# error a multi-violation scenario reports, and with it the identity of the
# message that error-text assertions match on. That makes "`_always` entries
# sort last" load-bearing behavior, not stylistic tidiness.
#
# Previously the sole `_always` entry got this property by accident: it was
# parked at the physical end of _CA_ATTESTATIONS, with a comment claiming it
# was "LAST in the federal tuple" — which was false, and which also made a
# FEDERAL gate a member of the tuple tests/helpers.py enumerates as the CA
# scope-out set. A separate trailing group gives the invariant a home that
# does not depend on which jurisdiction's tuple happens to be concatenated
# last, and keeps the CA set honest. Add `_always` entries HERE, never to a
# jurisdiction tuple. tests/test_attestations.py::TestAlwaysEntriesSortLast
# enforces this.
_ALWAYS_TAIL: tuple[Attestation, ...] = (
    # --- Schedule D prior-year capital-loss carryover (IRC §1212(b)) ---
    # Federal, not Californian, despite formerly sitting inside
    # _CA_ATTESTATIONS: it applies to every return regardless of state.
    Attestation(
        field="acknowledges_no_capital_loss_carryforward",
        triggered_when=_always,  # no data-derived trigger exists; see _always
        load_error=(
            "Scenario config field `acknowledges_no_capital_loss_carryforward` "
            "is required and must be either true or false. A prior-year "
            "capital-loss carryover enters Schedule D at line 6 (short-term "
            "carryover) and line 14 (long-term carryover), retaining its "
            "character; tenforty v1 models NEITHER line and has no scenario "
            "field to carry either amount. Set true to affirm the filer has "
            "no prior-year capital-loss carryforward. Set false if one "
            "exists — compute will then refuse with NotImplementedError "
            "rather than produce a return that ignores it."
        ),
        compute_error=(
            "`acknowledges_no_capital_loss_carryforward` is false: the filer "
            "has a prior-year capital-loss carryover. Carryovers enter "
            "Schedule D line 6 (short-term) and line 14 (long-term), "
            "retaining their character. tenforty v1 models NEITHER line, so "
            "the carryover would be silently treated as zero and the return "
            "would be WRONG: the carryover's deduction is dropped, so the "
            "computed tax is OVERSTATED, and the §1212(b) carryforward to "
            "next year is UNDERSTATED. No attestation value makes v1 able to "
            "produce this return; supporting it requires modeling the "
            "short-term/long-term carryover split as a feature."
        ),
        # applies_in_years=None (ALL years) is deliberate, not an oversight.
        # Unlike the CA entries above — whose windows track FTB conformity
        # dates that genuinely move year to year — the carryover rules here
        # are statutory constants: IRC §1211(b) (the flat capital-loss
        # deduction cap) and §1212(b) (the character-preserving carryforward
        # to succeeding years) have not been amended since the Tax Reform Act
        # of 1986 (Pub. L. 99-514). There is no year in tenforty's supported
        # range in which a filer with a prior-year carryover is computable,
        # so there is no window to bound and none should be added.
        applies_in_years=None,
    ),
    # --- Federal alternative minimum tax (IRC §55, Form 6251) ---
    # Placed AFTER the carryforward entry on purpose: tuple position is error
    # precedence (see the block comment above), and appending rather than
    # inserting leaves every existing error-text assertion matching the same
    # message it matched before.
    #
    # WHY THE SHAPE IS `_always` — THIS WAS A USER DECISION, NOT A DERIVATION.
    # The alternative considered was a DATA-TRIGGERED attestation: a predicate
    # over scenario inputs that fires only on returns that could plausibly owe
    # AMT. It was rejected for one reason only — writing that predicate means
    # deriving an AMT-exposure trigger from IRS Form 6251 "Who Must File"
    # material, which is not in this repo, and the user declined to have it
    # fetched. Rather than invent a tax-law trigger from memory, the gate asks
    # every filer.
    #
    # READ THAT SCOPE EXACTLY. This entry is NOT a finding that no combination
    # of modeled scenario inputs can produce an AMT-positive return. That
    # question is OPEN and tracked as ticket (q). Because the shape is
    # decision-driven rather than claim-driven, no neutral derivation is owed
    # here: `_always` is the conservative SUPERSET of whatever data trigger (q)
    # eventually justifies, so it cannot be wrong in the dangerous direction —
    # only noisier than necessary. Narrowing it needs (q)'s answer first.
    #
    # THE REAL FIX for (q) is to compute AMT: either port Form 6251 to the
    # native path or harvest the vendor workbook's own 6251 figures. Until one
    # of those lands, this attestation converts a SILENT understatement into an
    # explicit acknowledgment. That is all it does; it computes nothing.
    Attestation(
        field="acknowledges_no_federal_amt",
        triggered_when=_always,  # user decision, not a derived trigger; see above
        load_error=(
            "Scenario config field `acknowledges_no_federal_amt` is required "
            "and must be either true or false. Federal alternative minimum "
            "tax (IRC §55) is reported on Form 6251 and enters the return at "
            "Schedule 2 line 1, which flows to Form 1040 line 17, then line "
            "18, then line 24. tenforty's native compute path implements no "
            "Form 6251 at all, so it treats AMT as zero. Set true to affirm "
            "the filer owes no federal AMT. Set false if AMT may apply — "
            "compute will then refuse rather than emit a return whose tax is "
            "understated by the whole of the AMT."
        ),
        compute_error=(
            "`acknowledges_no_federal_amt` is false: federal alternative "
            "minimum tax may apply to this filer. AMT is computed on Form "
            "6251 and enters the return as Schedule 2 line 1, reaching Form "
            "1040 line 17 (`schedule2_tax`), line 18 (`tax_plus_schedule2`) "
            "and line 24 (total tax). tenforty's NATIVE compute path has no "
            "Form 6251 and no other federal AMT computation, so AMT would be "
            "silently treated as zero. AMT is an ADDITION to tax, so dropping "
            "it makes the computed tax LOWER than the true tax: the return "
            "would be UNDERSTATED — the penalty-and-interest direction, not "
            "the safe one. Note the direction is the OPPOSITE of the "
            "capital-loss-carryforward gate above, which drops a DEDUCTION "
            "and therefore OVERSTATES. Prepare this return another way."
        ),
        # applies_in_years=None (ALL years): IRC §55 imposes AMT on individuals
        # in every year tenforty supports. The exemption amounts and phaseout
        # thresholds move year to year, but there is no supported year in which
        # an AMT-bearing filer is computable on the native path, so there is no
        # window to bound.
        applies_in_years=None,
    ),
)

_ATTESTATIONS: tuple[Attestation, ...] = (
    _FEDERAL_ATTESTATIONS + _CA_ATTESTATIONS + _ALWAYS_TAIL
)


def validate_load_time(cfg) -> None:
    """Raise ValueError for any attestation field that's None when its
    applies_in_years range covers cfg.year."""
    for a in _ATTESTATIONS:
        if a.applies_in_years is not None and cfg.year not in a.applies_in_years:
            continue  # skip year-bounded attestations outside their range
        value = getattr(cfg, a.field, None)
        if value is None:
            raise ValueError(a.load_error)


def enforce_compute_time(scenario: Scenario) -> None:
    """Iterate _ATTESTATIONS and raise NotImplementedError for any field
    whose trigger fires while the attestation is False."""
    cfg = scenario.config
    for a in _ATTESTATIONS:
        if not a.triggered_when(scenario):
            continue
        if getattr(cfg, a.field) is False:
            raise NotImplementedError(a.compute_error)


# ---------------------------------------------------------------------------
# The refusal ledger: field-less, scenario-triggered refusals.
#
# A sibling species to `Attestation` above, which is untouched. An
# `Attestation` is keyed on a `TaxReturnConfig` field that EVERY scenario must
# answer at load. A `ScopedRefusal` has no config field: it taxes no filer, and
# fires only when its own predicate finds offending items. Acknowledgments that
# lift a scoped refusal live on the activity or asset they concern, and the
# predicate reads them there.
#
# U-1 owns these mechanically: tests/test_scoped_refusals.py requires every
# registered name to appear in its FIRING_PROOFS map, naming the test that
# makes the refusal fire. An entry with no proof fails the suite.
# ---------------------------------------------------------------------------

# "parse": the predicate sees the RAW YAML mapping, before any model is built
#          (for shapes the models can no longer represent).
# "load":  the predicate sees the constructed Scenario. Re-checked at compute
#          entry, because a Scenario built in code never passed the loader.
# "compute": the predicate sees the (effective) Scenario at compute entry.
# "emit":  the predicate sees the Scenario when the federal individual forms
#          are prepared for printing. For a return whose NUMBERS tenforty
#          computes but whose printed form it cannot complete.
# "schedules": the predicate sees a dict of schedule results keyed by
#          schedule name (not a Scenario), once Form 8582 has been computed:
#          at the end of the native schedule computes, and again at emit with
#          the Form 8582 about to print. For a refusal that depends on a
#          computed figure rather than on the inputs alone.
SCOPED_REFUSAL_STAGES: tuple[str, ...] = (
    "parse", "load", "compute", "schedules", "emit")


@dataclass(frozen=True)
class ScopedRefusal:
    name: str
    stage: str
    # Returns the offending items; empty means the refusal does not fire.
    offenders: Callable[[object], Sequence]
    # Builds the refusal text from the offending items.
    message: Callable[[Sequence], str]
    exception: type[Exception] = ValueError
    # True for a question that only the WHOLE return can answer (a
    # taxpayer-wide aggregate). Such an entry is skipped when the ledger is
    # run over a single activity, where asking it would give a wrong answer.
    whole_return: bool = False

    def __post_init__(self) -> None:
        if self.stage not in SCOPED_REFUSAL_STAGES:
            raise ValueError(
                f"ScopedRefusal {self.name!r} has unknown stage "
                f"{self.stage!r}; expected one of {SCOPED_REFUSAL_STAGES}.")


# --- Depreciation: the asset model's shape rules ---------------------------

_DEPRECIATION_ACTIVITY_SECTIONS: tuple[tuple[str, str], ...] = (
    ("rental_properties", "rental property"),
    ("schedule_c_businesses", "Schedule C business"),
)


def depreciation_activities(scenario: Scenario):
    """Every activity that can carry depreciation, as
    ``(section, index, label, activity)``. ``label`` is how refusal text names
    the activity."""
    # The resolver runs the ledger over a single activity it was handed
    # directly; that view has no positions to report, so the label omits one.
    unindexed = getattr(scenario, "unindexed_activities", False)
    for i, rp in enumerate(scenario.rental_properties):
        position = "" if unindexed else f" #{i}"
        yield ("rental_properties", i,
               f"rental property{position} ({rp.address!r})", rp)
    for i, biz in enumerate(scenario.schedule_c_businesses):
        position = "" if unindexed else f" #{i}"
        yield ("schedule_c_businesses", i,
               f"Schedule C business{position} ({biz.description!r})", biz)


def _assets(scenario: Scenario):
    """Every nested asset as ``(asset label, asset)``."""
    for _section, _i, label, activity in depreciation_activities(scenario):
        for asset in activity.depreciable_assets:
            yield f"asset {asset.description!r} on {label}", asset


def _raw_top_level_asset_list(raw) -> list:
    return ["depreciable_assets"] if "depreciable_assets" in raw else []


STATED_CONVENTIONS: tuple[str, ...] = ("half-year", "mid-quarter")
_STATED_QUARTERS: tuple[int, ...] = (1, 2, 3, 4)


def _states_a_convention(asset) -> bool:
    return asset.convention is not None or asset.quarter is not None


def _is_prior_year_personal_property(asset, year: int) -> bool:
    """The only kind of asset that states its convention."""
    return (asset.recovery_class in PERSONAL_PROPERTY_CLASSES
            and asset.date_placed_in_service.year < year)


def _assets_stating_a_computed_convention(s: Scenario) -> list[str]:
    """Assets carrying `convention` / `quarter` whose convention is not
    theirs to state: real property, and anything placed in service in the
    return year (or after it). An asset in an unknown class is left to that
    class's own refusal."""
    year = s.config.year
    found = []
    for label, a in _assets(s):
        if not _states_a_convention(a):
            continue
        if a.recovery_class in REAL_PROPERTY_CLASSES:
            found.append(
                f"{label} is {a.recovery_class} real property (mid-month by "
                f"statute)")
        elif (a.recovery_class in PERSONAL_PROPERTY_CLASSES
              and a.date_placed_in_service.year >= year):
            found.append(
                f"{label} was placed in service in "
                f"{a.date_placed_in_service.year}, not before the {year} "
                f"return year (its convention is computed from this year's "
                f"placements)")
    return found


def _prior_year_assets_missing_convention(s: Scenario) -> list[str]:
    year = s.config.year
    return [
        f"{label}, placed in service in {a.date_placed_in_service.year}"
        for label, a in _assets(s)
        if _is_prior_year_personal_property(a, year)
        and a.convention is None]


def stated_convention_problem(asset) -> str | None:
    """What is wrong with a prior-year asset's stated `convention` /
    `quarter`, or None when they are usable. (A missing convention is the
    separate `missing_prior_year_convention` refusal.)"""
    if asset.convention is None:
        return None
    if asset.convention not in STATED_CONVENTIONS:
        return (f"states `convention: {asset.convention}`; it must be one "
                f"of {list(STATED_CONVENTIONS)}")
    if asset.convention == "half-year":
        if asset.quarter is not None:
            return ("states a `quarter` with `convention: half-year`; the "
                    "quarter belongs to the mid-quarter convention only")
        return None
    if asset.quarter is None:
        return ("states `convention: mid-quarter` without the `quarter` "
                "(1-4) it was placed in service in")
    if asset.quarter not in _STATED_QUARTERS:
        return (f"states `quarter: {asset.quarter}`; it must be one of "
                f"{list(_STATED_QUARTERS)}")
    placed = (asset.date_placed_in_service.month - 1) // 3 + 1
    if asset.quarter != placed:
        return (f"states `quarter: {asset.quarter}` but its "
                f"`date_placed_in_service` "
                f"({asset.date_placed_in_service.isoformat()}) is in quarter "
                f"{placed}")
    return None


def _prior_year_assets_with_invalid_convention(s: Scenario) -> list[str]:
    year = s.config.year
    found = []
    for label, a in _assets(s):
        if not _is_prior_year_personal_property(a, year):
            continue
        problem = stated_convention_problem(a)
        if problem is not None:
            found.append(f"{label} {problem}")
    return found


def _unknown_class_assets(s: Scenario) -> list[str]:
    return [f"{label} has recovery_class {a.recovery_class!r}"
            for label, a in _assets(s)
            if a.recovery_class not in SUPPORTED_RECOVERY_CLASSES]


def _disposed_assets(s: Scenario) -> list[str]:
    return [label for label, a in _assets(s) if a.disposed is not None]


def _negative_asset_amounts(s: Scenario) -> list[str]:
    found = []
    for label, a in _assets(s):
        if a.basis < 0:
            found.append(f"{label} has a negative `basis`")
        if a.prior_depreciation is not None and a.prior_depreciation < 0:
            found.append(f"{label} has a negative `prior_depreciation`")
    for _section, _i, label, activity in depreciation_activities(s):
        ov = activity.depreciation_override
        if ov is None:
            continue
        if ov.amount < 0:
            found.append(
                f"{label} has a negative `depreciation_override.amount`")
        if ov.restates_engine_amount < 0:
            found.append(
                f"{label} has a negative "
                f"`depreciation_override.restates_engine_amount`")
    return found


def has_unattested_bonus_history(asset) -> bool:
    """Personal property whose bonus / section 179 history is not attested
    clean (the field is false or absent)."""
    return (asset.recovery_class in PERSONAL_PROPERTY_CLASSES
            and asset.no_bonus_or_section_179_history is not True)


def has_valid_override(activity) -> bool:
    """An acknowledged value-pinned override on the activity."""
    override = activity.depreciation_override
    return override is not None and override.acknowledgment is True


def _negative_stated_depreciation(s: Scenario) -> list[str]:
    return [label for _sec, _i, label, act in depreciation_activities(s)
            if act.depreciation < 0]


def _bonus_history_assets(s: Scenario) -> list[str]:
    # The refusal is per asset but the out is per activity: a valid override
    # pins the figure the return uses, which keeps the activity's other
    # assets in asset mode. The engine's figure for such an asset is kept
    # off every printed form by two other rules, not by this one: a Form
    # 4562 copy is emitted only for an activity that itself places property
    # in service this year (forms/f4562.is_required_for), and an overridden
    # activity is never one (`override_with_current_year_placement` refuses
    # it) -- so its assets are on no copy, whatever the return's other
    # activities place. (The recon carries a note; see
    # forms/depreciation/resolver.recon_keys.)
    return [
        f"asset {a.description!r} on {label} is {a.recovery_class} personal "
        f"property without `no_bonus_or_section_179_history: true`"
        for _sec, _i, label, act in depreciation_activities(s)
        if not has_valid_override(act)
        for a in act.depreciable_assets
        if has_unattested_bonus_history(a)]


def _real_property_with_history_field(s: Scenario) -> list[str]:
    return [
        f"{label} is {a.recovery_class} real property and must not carry "
        f"`no_bonus_or_section_179_history`"
        for label, a in _assets(s)
        if a.recovery_class in REAL_PROPERTY_CLASSES
        and a.no_bonus_or_section_179_history is not None]


def _assets_missing_prior_depreciation(s: Scenario) -> list[str]:
    year = s.config.year
    return [
        f"{label} was placed in service in "
        f"{a.date_placed_in_service.year}, before the {year} return year, "
        f"but states no `prior_depreciation`"
        for label, a in _assets(s)
        if a.date_placed_in_service.year < year
        and a.prior_depreciation is None]


def _dual_source_activities(s: Scenario) -> list[str]:
    return [label for _sec, _i, label, act in depreciation_activities(s)
            if act.depreciable_assets and act.depreciation]


def _unacknowledged_stated_figures(s: Scenario) -> list[str]:
    return [label for _sec, _i, label, act in depreciation_activities(s)
            if act.depreciation and not act.depreciable_assets
            and act.acknowledges_depreciation_stated_outside_macrs is not True]


def _overrides_outside_asset_mode(s: Scenario) -> list[str]:
    return [label for _sec, _i, label, act in depreciation_activities(s)
            if act.depreciation_override is not None
            and not act.depreciable_assets]


def _unacknowledged_overrides(s: Scenario) -> list[str]:
    return [label for _sec, _i, label, act in depreciation_activities(s)
            if act.depreciation_override is not None
            and act.depreciation_override.acknowledgment is not True]


# Schedule E page 1 has three property columns (A, B, C); forms/sch_e.py
# prints one rental per column and checks its letters against this count.
SCHEDULE_E_PROPERTY_COLUMNS = 3


def _rentals_beyond_schedule_e_columns(s: Scenario) -> list[str]:
    """Every rental past the third, named by its recon key (the one naming
    scheme for activities) and its printed address. The only place this
    offender text is formatted: forms/sch_e.py raises through it too."""
    # The resolver imports this module, hence the import inside the function.
    from tenforty.forms.depreciation.resolver import _RECON_SECTION_SLUGS
    slug = _RECON_SECTION_SLUGS["rental_properties"]
    return [f"{slug}_{i} (rental property #{i}, {rp.address!r})"
            for i, rp in enumerate(s.rental_properties)
            if i >= SCHEDULE_E_PROPERTY_COLUMNS]


# The four predicates below need the engine, which lives in
# forms/depreciation/ and itself imports this module -- hence the imports
# inside the functions. Each skips an asset the engine has no figure for
# (unknown class, disposed, a prior-year asset with no usable stated
# convention): those are other entries' refusals.

def _assets_placed_after_return_year(s: Scenario) -> list[str]:
    year = s.config.year
    return [
        f"{label} was placed in service in "
        f"{a.date_placed_in_service.year}, after the {year} return year"
        for label, a in _assets(s) if a.date_placed_in_service.year > year]


def _prior_depreciation_mismatches(s: Scenario) -> list[str]:
    from tenforty.forms.depreciation import resolver
    year = s.config.year
    mid_quarter = resolver.mid_quarter_applies(s)
    found = []
    for label, a in _assets(s):
        if not resolver.is_computable(a, year):
            continue
        mismatch = resolver.prior_depreciation_mismatch(
            a, year, mid_quarter=mid_quarter)
        if mismatch is not None:
            stated, reconstructed = mismatch
            found.append(
                f"{label} states `prior_depreciation` of {stated:,} but the "
                f"MACRS tables reconstruct {reconstructed:,} for the years "
                f"before {year}")
    return found


def _computable_overridden_activities(s: Scenario):
    from tenforty.forms.depreciation import resolver
    for _sec, _i, label, act in depreciation_activities(s):
        if act.depreciation_override is None or not act.depreciable_assets:
            continue
        if all(resolver.is_computable(a, s.config.year)
               for a in act.depreciable_assets):
            yield label, act


def _stale_overrides(s: Scenario) -> list[str]:
    from tenforty.forms.depreciation import resolver
    mid_quarter = resolver.mid_quarter_applies(s)
    found = []
    for label, act in _computable_overridden_activities(s):
        engine = resolver.engine_amount(
            act, s.config.year, mid_quarter=mid_quarter)
        restated = irs_round(act.depreciation_override.restates_engine_amount)
        if restated != engine:
            found.append(
                f"{label} carries a `depreciation_override` restating the "
                f"engine's figure as {restated:,}, but the engine now "
                f"computes {engine:,}")
    return found


def _overrides_with_current_year_placement(s: Scenario) -> list[str]:
    from tenforty.forms.depreciation import resolver
    year = s.config.year
    found = []
    for label, act in _computable_overridden_activities(s):
        placed = resolver.placed_this_year(act, year)
        if placed:
            names = ", ".join(repr(a.description) for a in placed)
            found.append(
                f"{label} carries a `depreciation_override` and placed "
                f"{names} in service in {year}")
    return found


def _unacknowledged_listed_property(s: Scenario) -> list[str]:
    """Every personal-property asset on the return, unless the scenario
    states it has no listed property. Real property cannot be listed
    property and is never asked about."""
    if s.acknowledges_no_listed_property is True:
        return []
    return [label for label, a in _assets(s)
            if a.recovery_class in PERSONAL_PROPERTY_CLASSES]


def _unverifiable_mid_quarter_test(s: Scenario) -> list[str]:
    from tenforty.forms.depreciation import resolver
    if s.acknowledges_no_personal_property_behind_stated_depreciation is True:
        return []
    if not resolver.personal_property_placed_this_year(s):
        return []
    return resolver.stated_mode_activity_labels(s)


def _join(items: Sequence) -> str:
    return "; ".join(str(i) for i in items)


_DEPRECIATION_SHAPE_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="top_level_asset_list",
        stage="parse",
        offenders=_raw_top_level_asset_list,
        message=lambda o: (
            "A top-level `depreciable_assets:` list is no longer accepted: "
            "nothing tied those assets to the activity whose depreciation "
            "they are. Move each asset under its activity -- "
            "`rental_properties[n].depreciable_assets` or "
            "`schedule_c_businesses[n].depreciable_assets`. A `convention:` "
            "key belongs only on personal property placed in service before "
            "the return year; drop it everywhere else (it is computed)."),
    ),
    ScopedRefusal(
        name="stated_convention",
        stage="load",
        offenders=_assets_stating_a_computed_convention,
        message=lambda o: (
            f"{_join(o)} and carries `convention` or `quarter`. Those are "
            "stated only on personal property placed in service BEFORE the "
            "return year. For property placed this year the convention is "
            "computed -- half-year, or mid-quarter when the 40% test says "
            "so -- and stating it as well would let the two disagree. "
            "Remove the key(s)."),
    ),
    # Class first: the property-type predicates below classify by it.
    ScopedRefusal(
        name="unknown_recovery_class",
        stage="load",
        offenders=_unknown_class_assets,
        message=lambda o: (
            f"{_join(o)}; tenforty has MACRS tables only for "
            f"{list(SUPPORTED_RECOVERY_CLASSES)}. An asset in any other "
            "class cannot be depreciated here and is never approximated."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="negative_asset_amount",
        stage="load",
        offenders=_negative_asset_amounts,
        message=lambda o: (
            f"{_join(o)}. Asset amounts are carried through verbatim (never "
            "clamped), so a negative value cannot be silently corrected to "
            "0 -- it is refused instead."),
    ),
    ScopedRefusal(
        name="negative_stated_depreciation",
        stage="load",
        offenders=_negative_stated_depreciation,
        message=lambda o: (
            f"{_join(o)} states a negative `depreciation`. The stated amount "
            "is carried onto the return verbatim (never clamped), so a "
            "negative value cannot be silently corrected to 0 -- it is "
            "refused instead."),
    ),
    ScopedRefusal(
        name="asset_disposed",
        stage="load",
        offenders=_disposed_assets,
        message=lambda o: (
            f"{_join(o)} is marked `disposed`. Dispositions and retirements "
            "-- including partial dispositions, where a component is "
            "superseded by a later replacement -- are not modeled: the "
            "disposal-year proration, gain or loss and any recapture are "
            "all out of scope. This is a named follow-on; until it lands "
            "the return cannot be produced with this asset in the list."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="history_field_on_real_property",
        stage="load",
        offenders=_real_property_with_history_field,
        message=lambda o: (
            f"{_join(o)}. The field is an attestation about personal "
            "property only; remove it from real property."),
    ),
    ScopedRefusal(
        name="bonus_or_section_179_history",
        stage="load",
        offenders=_bonus_history_assets,
        message=lambda o: (
            f"{_join(o)}. An asset that took a special (bonus) depreciation "
            "allowance or a section 179 deduction computes wrong under the "
            "plain MACRS tables, and tenforty models neither. Set the field "
            "true only if the asset has no such history. Otherwise either "
            "add a `depreciation_override` to the activity (the return then "
            "uses the override amount; the other assets stay tracked), or "
            "remove the activity's asset list and state the activity's "
            "figure instead: its `depreciation` amount with "
            "`acknowledges_depreciation_stated_outside_macrs: true`."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="missing_prior_depreciation",
        stage="load",
        offenders=_assets_missing_prior_depreciation,
        message=lambda o: (
            f"{_join(o)}. An asset already in service needs the "
            "depreciation taken in earlier years (state 0 if none was)."),
    ),
    ScopedRefusal(
        name="missing_prior_year_convention",
        stage="load",
        offenders=_prior_year_assets_missing_convention,
        message=lambda o: (
            f"{_join(o)}, states no `convention`. Personal property placed "
            "in service in an earlier year took the convention that year's "
            "40% test gave it (26 U.S.C. 168(d)(3)), over everything placed "
            "in service that year -- which this return does not list, so "
            "tenforty cannot work it out and does not assume half-year. "
            "State what the earlier return used: `convention: half-year`, or "
            "`convention: mid-quarter` with `quarter:` (1-4) for the quarter "
            "the asset was placed in service."),
    ),
    ScopedRefusal(
        name="invalid_stated_convention",
        stage="load",
        offenders=_prior_year_assets_with_invalid_convention,
        message=lambda o: (
            f"{_join(o)}. A prior-year asset states `convention: half-year`, "
            "or `convention: mid-quarter` together with `quarter:` (1-4), "
            "the quarter of its own `date_placed_in_service`."),
    ),
    ScopedRefusal(
        name="dual_source_depreciation",
        stage="load",
        offenders=_dual_source_activities,
        message=lambda o: (
            f"{_join(o)} carries both `depreciable_assets` and a stated "
            "`depreciation` amount. One activity has one depreciation "
            "source: keep the asset list (and set `depreciation` to 0) or "
            "keep the stated amount (and remove the list). They are never "
            "added together."),
    ),
    ScopedRefusal(
        name="unacknowledged_stated_depreciation",
        stage="load",
        offenders=_unacknowledged_stated_figures,
        message=lambda o: (
            f"{_join(o)} states `depreciation` without an asset list. That "
            "figure comes from outside tenforty's MACRS model and is "
            "carried onto the return unverified. Set "
            "`acknowledges_depreciation_stated_outside_macrs: true` on "
            "that activity to accept it, or replace the amount with "
            "`depreciable_assets`."),
    ),
    ScopedRefusal(
        name="override_outside_asset_mode",
        stage="load",
        offenders=_overrides_outside_asset_mode,
        message=lambda o: (
            f"{_join(o)} carries a `depreciation_override` but no "
            "`depreciable_assets`. The override pins the figure for an "
            "asset-mode activity against the engine's own computation; "
            "with no assets there is nothing to override. State the "
            "activity's `depreciation` amount instead."),
    ),
    ScopedRefusal(
        name="unacknowledged_depreciation_override",
        stage="load",
        offenders=_unacknowledged_overrides,
        message=lambda o: (
            f"{_join(o)} carries a `depreciation_override` without "
            "`acknowledgment: true`. The override replaces the engine's "
            "computed depreciation on the return; it must be acknowledged "
            "explicitly."),
    ),
    ScopedRefusal(
        name="more_than_three_rental_properties",
        stage="load",
        offenders=_rentals_beyond_schedule_e_columns,
        message=lambda o: (
            f"{_join(o)}. Schedule E prints three rental properties "
            "(columns A, B and C) on its one page, and tenforty does not "
            "emit a second page, so a return with more than three rental "
            "properties cannot be produced. Multi-page Schedule E is a "
            "later feature."),
        exception=NotImplementedError,
    ),
)

# --- Depreciation: what the resolver refuses -------------------------------

_DEPRECIATION_RESOLVER_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="asset_placed_after_return_year",
        stage="load",
        offenders=_assets_placed_after_return_year,
        message=lambda o: (
            f"{_join(o)}. An asset not yet in service has no depreciation "
            "for this return; remove it from this year's scenario."),
    ),
    ScopedRefusal(
        name="prior_depreciation_mismatch",
        stage="load",
        offenders=_prior_depreciation_mismatches,
        message=lambda o: (
            f"{_join(o)}. A history that does not match the tables usually "
            "means an earlier year used a different class, method or "
            "convention. Correcting that is a change in accounting method "
            "(Form 3115, with a section 481(a) adjustment) -- CPA "
            "territory, which tenforty does not prepare. To proceed with "
            "the history as it stands, set "
            "`acknowledges_prior_depreciation_as_stated: true` on the "
            "asset; this year's deduction is still computed from the "
            "tables."),
    ),
    ScopedRefusal(
        name="stale_depreciation_override",
        stage="load",
        offenders=_stale_overrides,
        message=lambda o: (
            f"{_join(o)}. The override was acknowledged against a figure "
            "the engine no longer produces (the books changed). Review the "
            "override and re-acknowledge it by setting "
            "`restates_engine_amount` to the engine's current figure."),
    ),
    ScopedRefusal(
        name="override_with_current_year_placement",
        stage="load",
        offenders=_overrides_with_current_year_placement,
        message=lambda o: (
            f"{_join(o)}. Property placed in service this year requires "
            "Form 4562, which would print the engine's figures while the "
            "return claims the override amount -- an internally "
            "inconsistent filing. Overriding an activity in a year it "
            "places property in service is a named follow-on; until then "
            "remove the override, or state the activity's figure instead "
            "of listing assets."),
        exception=NotImplementedError,
    ),
)

# --- Depreciation: the taxpayer-wide convention test -----------------------

_DEPRECIATION_CONVENTION_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="unverifiable_mid_quarter_test",
        stage="load",
        whole_return=True,
        offenders=_unverifiable_mid_quarter_test,
        message=lambda o: (
            "The mid-quarter 40% test cannot be verified: an asset list "
            "places personal property in service this year, but "
            f"{_join(o)} states its depreciation as a single figure, and "
            "that figure does not show what it placed in service or when. "
            "The test's totals cover every activity on the return. If no "
            "personal property was placed in service this year behind any "
            "stated depreciation figure, set the top-level scenario key "
            "`acknowledges_no_personal_property_behind_stated_depreciation: "
            "true`. Otherwise the convention cannot be determined here."),
        exception=NotImplementedError,
    ),
)

# --- Depreciation: Form 4562 triggers the model cannot see -----------------
#
# LAST on purpose: tuple position is error precedence, and every specific
# refusal above should report before this general question does.

_DEPRECIATION_FORM_TRIGGER_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="unacknowledged_listed_property",
        stage="load",
        whole_return=True,
        offenders=_unacknowledged_listed_property,
        message=lambda o: (
            f"This return lists personal property ({_join(o)}). Form 4562 "
            "must be filed when claiming depreciation on any vehicle or "
            "other listed property, regardless of when it was placed in "
            "service (Instructions for Form 4562, \"Who Must File\"). "
            "tenforty emits Form 4562 only in a year property is placed in "
            "service, does not model listed property (Part V), and cannot "
            "tell a listed asset from any other. See the Form 4562 "
            "instructions for what counts as listed property. If NONE of "
            "these assets is listed property, set the top-level scenario "
            "key `acknowledges_no_listed_property: true`. If any of them is "
            "listed property, this return cannot be produced with that "
            "asset in the list."),
        exception=NotImplementedError,
    ),
)

# --- Form 8582: a limitation computed but not applied -----------------------

# What the two predicates below read from a Form 8582 result block.
_F8582_BLOCK_KEYS: tuple[str, ...] = (
    "f8582_line_1b_activities_with_loss",
    "f8582_line_1c_prior_year_unallowed_loss",
    "f8582_line_11_allowed_loss",
    "f8582_non_rental_passive_loss",
    "f8582_non_rental_passive_income",
)


def _f8582_block(schedule_results) -> dict | None:
    """The Form 8582 result block, or None when the return has none.

    STRICT when the block is present: a figure the predicates read that is
    missing from it is a wiring defect, and reading it as 0 would wave the
    return through. That raises ValueError -- deliberately not the refusal's
    own NotImplementedError, which would describe a defect in tenforty as a
    limit of scope on the filer's return."""
    block = schedule_results.get("f8582")
    if block is None:
        return None
    missing = [k for k in _F8582_BLOCK_KEYS if k not in block]
    if missing:
        raise ValueError(
            f"Form 8582 result is missing {', '.join(missing)}; the passive "
            f"loss refusals cannot be evaluated without it.")
    return block


def _unapplied_passive_loss_limitation(schedule_results) -> list[str]:
    """Why the return's passive-loss deduction differs from the allowable
    one; empty when the limitation does not bind.

    Schedule 1 line 5 deducts every current-year passive loss in full
    (Schedule E line 26 + Part II line 32) and no prior-year unallowed loss.
    That is right only when nothing is suspended by Form 8582's own figure,
    and there is no prior-year loss at all (an allowed one is never
    deducted)."""
    f8582 = _f8582_block(schedule_results)
    if f8582 is None:
        return []
    current = f8582["f8582_line_1b_activities_with_loss"]
    prior = f8582["f8582_line_1c_prior_year_unallowed_loss"]
    allowed = f8582["f8582_line_11_allowed_loss"]
    non_rental_loss = f8582["f8582_non_rental_passive_loss"]
    non_rental_income = f8582["f8582_non_rental_passive_income"]
    reasons: list[str] = []
    suspended = current + prior - allowed
    if suspended > 0:
        reasons.append(
            f"{suspended:,.0f} of passive loss is not allowed this year "
            f"(Form 8582 allows {allowed:,.0f} of {current + prior:,.0f}), "
            f"yet the return deducts every current-year loss in full")
        if non_rental_loss > non_rental_income:
            reasons.append(
                f"non-rental passive losses of {non_rental_loss:,.0f} exceed "
                f"non-rental passive income of {non_rental_income:,.0f}, and "
                f"the rental real estate special allowance does not cover "
                f"them")
    if prior > 0:
        reasons.append(
            f"a prior-year unallowed loss of {prior:,.0f} enters Form 8582 "
            f"but is never deducted on the return")
    return reasons


def _passive_loss_with_unknown_magi(schedule_results) -> list[str]:
    """What Form 8582 has to limit when it was computed without a modified
    AGI figure; empty when MAGI was known or there is nothing to limit."""
    f8582 = _f8582_block(schedule_results)
    if f8582 is None or not f8582.get("f8582_magi_unknown"):
        return []
    current = f8582["f8582_line_1b_activities_with_loss"]
    prior = f8582["f8582_line_1c_prior_year_unallowed_loss"]
    found: list[str] = []
    if current > 0:
        found.append(f"a current-year passive loss of {current:,.0f}")
    if prior > 0:
        found.append(f"a prior-year unallowed loss of {prior:,.0f}")
    return found


def _materially_participating_k1s_with(s: Scenario, box: str) -> list[str]:
    return [f"schedule_k1s[{i}] ({k1.entity_name})"
            for i, k1 in enumerate(s.schedule_k1s)
            if k1.material_participation and getattr(k1, box)]


def _participation_answers_the_tax_needs(schedule_results) -> list[str]:
    f8582 = _f8582_block(schedule_results) or {}
    return f8582.get("f8582_participation_unanswered", [])


def _participation_questions(s: Scenario) -> list[tuple[str, bool | None]]:
    """(input, answer) for each rental, and each passive K-1 with rental real
    estate."""
    return [
        *((f"rental_properties[{i}].actively_participated",
           rental.actively_participated)
          for i, rental in enumerate(s.rental_properties)),
        *((f"schedule_k1s[{i}].actively_participated",
           k1.actively_participated)
          for i, k1 in enumerate(s.schedule_k1s)
          if k1.net_rental_real_estate and not k1.material_participation)]


def _participation_answers_the_form_needs(s: Scenario) -> list[str]:
    unanswered = [where for where, answer in _participation_questions(s)
                  if answer is None]
    if not unanswered:
        return []
    from tenforty.forms import f8582       # it imports this module
    return unanswered if f8582.is_needed(s) else []


_PROFESSIONAL = "materially_participated_as_real_estate_professional"


def _professional_answers(s: Scenario) -> list[tuple[str, bool | None]]:
    return [(f"rental_properties[{i}].{_PROFESSIONAL}",
             getattr(rental, _PROFESSIONAL))
            for i, rental in enumerate(s.rental_properties)]


def _professional_answers_the_tax_needs(schedule_results) -> list[str]:
    f8582 = _f8582_block(schedule_results) or {}
    return f8582.get("f8582_professional_unanswered", [])


def _professional_answers_the_form_needs(s: Scenario) -> list[str]:
    unanswered = [where for where, answer in _professional_answers(s)
                  if answer is None]
    if not unanswered:
        return []
    from tenforty.forms import f8582       # it imports this module
    return unanswered if f8582.is_needed(s) else []


def _unusable_passive_activity_answers(s: Scenario) -> list[str]:
    return [
        f"{where} must be true or false, without quotes; got {answer!r}"
        for where, answer in (
            *((f"{section}[{i}].actively_participated",
               item.actively_participated)
              for section in ("rental_properties", "schedule_k1s")
              for i, item in enumerate(getattr(s, section))),
            *_professional_answers(s))
        if answer is not None and not isinstance(answer, bool)]


# From 26 U.S.C. 469(i)(6) and the Form 8582 instructions, "Active
# participation".
_ACTIVE_PARTICIPATION_TEST = (
    "Answer true or false for each. Active participation means taking a "
    "significant and genuine part, for example by making management decisions "
    "(approving tenants, rental terms or repairs) or arranging for others to "
    "provide services. A spouse's participation counts. The answer is false "
    "if, at any time in the year, the filer's interest, counted together "
    "with a spouse's, was less than 10 percent of the whole by value; and it "
    "is generally false for an interest held as a limited partner (26 U.S.C. "
    "469(i)(6)).")


# From 26 U.S.C. 469(c)(7) and the Form 8582 instructions, "Activities That
# Are Not Passive Activities". "More than 5 percent" is section
# 416(i)(1)(B)'s "5-percent owner".
_REAL_ESTATE_PROFESSIONAL_TEST = (
    "Answer true for a rental only if both are so. First, the filer is a real "
    "estate professional (26 U.S.C. 469(c)(7)): more than half of the "
    "personal services the filer performed in trades or businesses in the "
    "year, and more than 750 hours, were in real property trades or "
    "businesses in which the filer materially participated. On a joint "
    "return, one spouse must meet both conditions alone. Work as an employee "
    "does not count unless that person owned more than 5 percent of the "
    "employer. Second, the filer materially participated in that rental, "
    "judged by itself unless the filer elected to treat all rental real "
    "estate as one activity. Otherwise answer false.")


_PASSIVE_LOSS_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="material_participation_with_rental_real_estate",
        stage="load",
        offenders=lambda s: _materially_participating_k1s_with(
            s, "net_rental_real_estate"),
        message=lambda o: (
            f"{_join(o)}: the scenario states both `material_participation: "
            f"true` and an amount in `net_rental_real_estate`. Rental real "
            f"estate is a passive activity even when the filer materially "
            f"participates (26 U.S.C. 469(c)(2) and (c)(4)). The exception "
            f"is for a real estate professional (469(c)(7)), which tenforty "
            f"does not model, so it cannot prepare this return. Do not "
            f"change either answer just to get past this message: an untrue "
            f"answer can make the tax wrong."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="material_participation_with_other_rental",
        stage="load",
        offenders=lambda s: _materially_participating_k1s_with(
            s, "other_net_rental"),
        message=lambda o: (
            f"{_join(o)}: the scenario states both `material_participation: "
            f"true` and an amount in `other_net_rental`. tenforty cannot tell "
            f"whether the passive loss limit applies to this rental, so it "
            f"cannot prepare this return. Do not change either answer just "
            f"to get past this message: an untrue answer can make the tax "
            f"wrong."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="passive_activity_answer_unusable",
        stage="load",
        offenders=_unusable_passive_activity_answers,
        message=lambda o: f"{'; '.join(o)}.",
        whole_return=True,
    ),
    ScopedRefusal(
        name="real_estate_professional_not_modeled",
        stage="load",
        offenders=lambda s: [where for where, answer
                             in _professional_answers(s) if answer is True],
        message=lambda o: (
            f"{_join(o)}: true. tenforty does not model the rule that makes "
            f"a real estate professional's rental nonpassive (26 U.S.C. "
            f"469(c)(7)), so it cannot prepare this return. Do not change "
            f"the answer just to get past this message: an untrue answer can "
            f"make the tax wrong."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    # FIRST: with MAGI unknown, the allowed-loss figure the next entry reads
    # means nothing.
    ScopedRefusal(
        name="passive_loss_allowance_unknown_magi",
        stage="schedules",
        offenders=_passive_loss_with_unknown_magi,
        message=lambda o: (
            f"Form 8582 has {_join(o)} to limit, but the return's modified "
            f"adjusted gross income is unknown: the results this form was "
            f"computed from carry no `magi` figure. The special allowance "
            f"for rental real estate (IRC section 469(i)) phases out on "
            f"modified AGI, so the allowed loss cannot be evaluated, and "
            f"treating the missing figure as zero would grant the maximum "
            f"allowance. This return cannot be produced."),
        exception=NotImplementedError,
    ),
    # Before the questions: no answer to them would help.
    ScopedRefusal(
        name="rental_income_maybe_not_passive",
        stage="schedules",
        offenders=lambda results: (_f8582_block(results) or {}).get(
            "f8582_income_maybe_not_passive", []),
        message=lambda o: (
            f"{_join(o)}: this profit may not count as passive income, and "
            f"then it cannot absorb the passive losses on this return. See "
            f"\"Recharacterization of Passive Income\" in the Form 8582 "
            f"instructions. tenforty does not work that out, so it cannot "
            f"prepare this return."),
        exception=NotImplementedError,
    ),
    # Before the limitation: until this is answered, the allowed loss is not
    # known.
    ScopedRefusal(
        name="active_participation_unanswered",
        stage="schedules",
        offenders=_participation_answers_the_tax_needs,
        message=lambda o: (
            f"The tax on this return depends on {_join(o)}, which the "
            f"scenario does not state. Form 8582 allows some rental real "
            f"estate losses only if the filer actively participated in the "
            f"rental. {_ACTIVE_PARTICIPATION_TEST}"),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_8582_participation_unanswered",
        stage="emit",
        offenders=_participation_answers_the_form_needs,
        message=lambda o: (
            f"This return cannot be printed until the scenario states "
            f"{_join(o)}. Form 8582 lists rentals the filer actively "
            f"participated in apart from other passive activities. "
            f"{_ACTIVE_PARTICIPATION_TEST}"),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="real_estate_professional_unanswered",
        stage="schedules",
        offenders=_professional_answers_the_tax_needs,
        message=lambda o: (
            f"The tax on this return depends on {_join(o)}, which the "
            f"scenario does not state. Income from a real estate "
            f"professional's rental may not be passive, and then it cannot "
            f"cover passive losses. {_REAL_ESTATE_PROFESSIONAL_TEST}"),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_8582_real_estate_professional_unanswered",
        stage="emit",
        offenders=_professional_answers_the_form_needs,
        message=lambda o: (
            f"This return cannot be printed until the scenario states "
            f"{_join(o)}. Form 8582 lists passive activities, and a real "
            f"estate professional's rental may not be one. "
            f"{_REAL_ESTATE_PROFESSIONAL_TEST}"),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="passive_loss_limitation_not_applied",
        stage="schedules",
        offenders=_unapplied_passive_loss_limitation,
        message=lambda o: (
            f"The Form 8582 limitation is computed but not applied to the "
            f"return: {'; '.join(o)}. Schedule 1 line 5 takes Schedule E "
            f"line 26 and Part II line 32 as they stand, so the return's "
            f"income would not reflect the passive activity loss limitation "
            f"and this return cannot be produced. Applying the Form 8582 "
            f"result to Schedule E lines 22, 25 and 26 and to Schedule 1 is "
            f"tracked as a follow-up; until then tenforty produces only "
            f"returns on which every passive loss is deductible in full: "
            f"none suspended, and no prior-year unallowed loss carried in."),
        exception=NotImplementedError,
    ),
)

# --- Schedule E: answers the printed form requires ---------------------------

def _k1s_with_prior_year_unallowed_loss(s: Scenario) -> list[str]:
    """K-1s carrying a prior-year unallowed loss. The one modeled channel is
    `prior_year_passive_loss_carryforward` (rental properties carry none; the
    at-risk and basis limitations are attestation-gated and carry no amount)."""
    return [repr(k1.entity_name) for k1 in s.schedule_k1s
            if k1.prior_year_passive_loss_carryforward]


_SCHEDULE_E_PRINT_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="sch_e_line_27_prior_year_unallowed_loss",
        stage="emit",
        offenders=_k1s_with_prior_year_unallowed_loss,
        message=lambda o: (
            f"Schedule E line 27 asks whether the return reports any loss "
            f"not allowed in a prior year, and the K-1 from {_join(o)} "
            f"carries a `prior_year_passive_loss_carryforward`. tenforty "
            f"answers line 27 \"No\" and does not produce the \"Yes\" "
            f"treatment (the separate prior-year line 28 entries the line 27 "
            f"instructions call for), so this Schedule E cannot be emitted. "
            f"A prior-year passive loss is also outside what tenforty "
            f"computes: the Form 8582 limitation is computed but not applied "
            f"to the return (see passive_loss_limitation_not_applied), so no "
            f"prior-year unallowed loss is ever deducted."),
        exception=NotImplementedError,
    ),
)


# --- Form 3115 (Application for Change in Accounting Method) ---------------
#
# v1 prints ONE answer pattern: an individual's automatic change number 7
# (depreciation, impermissible to permissible), not under examination, not
# before Appeals or a court. Everything else is refused here by name rather
# than printed as an application tenforty cannot stand behind.

FORM_3115_KEY = "form_3115"
# The block's keys ARE the model's fields: none has a default, so every one
# is required and no other is known.
FORM_3115_BLOCK_KEYS: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(Form3115))
FORM_3115_ASSET_KEYS: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(Form3115Asset))
FORM_3115_SUPPORTED_CHANGE_NUMBER = 7
FORM_3115_SUPPORTED_APPLICANT_TYPE = "individual"
FORM_3115_SUPPORTED_TYPE_OF_CHANGE = "depreciation_or_amortization"
# Form 3115 instructions (Rev. December 2022), line 28: the 1-year election
# is for "a positive section 481(a) adjustment that is less than $50,000".
FORM_3115_DE_MINIMIS_LIMIT = 50_000

_FORM_3115_ASSET_TEXT_COLUMNS: tuple[str, ...] = (
    "description", "property_type", "use_in_activity",
    "tax_credits_or_grants", "present_method", "present_recovery_period",
    "present_convention", "proposed_method", "proposed_recovery_period",
    "proposed_convention", "code_section", "asset_class", "asset_account",
)
_FORM_3115_ASSET_AMOUNT_COLUMNS: tuple[str, ...] = (
    "unadjusted_basis", "depreciation_claimed_present_method")
_FORM_3115_IDENTITY_FIELDS: tuple[str, ...] = (
    "first_name", "last_name", "ssn", "address", "address_city",
    "address_state", "address_zip")


def _raw_form_3115(raw):
    return raw.get(FORM_3115_KEY) if isinstance(raw, dict) else None


def _raw_form_3115_assets(raw) -> list:
    """(label, row) for each asset row that is a mapping. A malformed
    `assets` value or row is reported by `_raw_form_3115_not_a_mapping`."""
    block = _raw_form_3115(raw)
    if not isinstance(block, dict) or not isinstance(block.get("assets"), list):
        return []
    return [(f"form_3115.assets[{i}]", row)
            for i, row in enumerate(block["assets"]) if isinstance(row, dict)]


def _raw_form_3115_not_a_mapping(raw) -> list[str]:
    block = _raw_form_3115(raw)
    if block is None:
        # A key written with no value is a block the user meant to fill,
        # not an absent one.
        if isinstance(raw, dict) and FORM_3115_KEY in raw:
            return ["form_3115 is present but empty (null); fill the block "
                    "or remove the key"]
        return []
    if not isinstance(block, dict):
        return [f"form_3115 must be a mapping; got {block!r}"]
    if "assets" not in block:
        return []
    assets = block["assets"]
    if not isinstance(assets, list):
        return [f"form_3115.assets must be a list of mappings; got {assets!r}"]
    return [f"form_3115.assets[{i}] must be a mapping; got {row!r}"
            for i, row in enumerate(assets) if not isinstance(row, dict)]


def _raw_form_3115_unknown_keys(raw) -> list[str]:
    block = _raw_form_3115(raw)
    if not isinstance(block, dict):
        return []
    out = [f"form_3115: {sorted(unknown)}"] if (
        unknown := set(block) - set(FORM_3115_BLOCK_KEYS)) else []
    for label, row in _raw_form_3115_assets(raw):
        if unknown := set(row) - set(FORM_3115_ASSET_KEYS):
            out.append(f"{label}: {sorted(unknown)}")
    return out


def _raw_form_3115_missing_keys(raw) -> list[str]:
    block = _raw_form_3115(raw)
    if not isinstance(block, dict):
        return []
    out = [f"form_3115: {missing}"] if (
        missing := [k for k in FORM_3115_BLOCK_KEYS if k not in block]) else []
    for label, row in _raw_form_3115_assets(raw):
        if missing := [k for k in FORM_3115_ASSET_KEYS if k not in row]:
            out.append(f"{label}: {missing}")
    return out


def _f3115(s: Scenario) -> Form3115 | None:
    return getattr(s, "form_3115", None)


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


def _f3115_year_mismatch(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None or f.year_of_change == s.config.year:
        return []
    return [f"year_of_change {f.year_of_change} is not the return's tax "
            f"year {s.config.year}"]


def _f3115_change_number(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None or (
            f.designated_change_number == FORM_3115_SUPPORTED_CHANGE_NUMBER
            and not isinstance(f.designated_change_number, bool)):
        return []
    return [f"designated_change_number {f.designated_change_number}"]


def _f3115_tax_year_dates(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    out = []
    if f.tax_year_begins.year != f.year_of_change:
        out.append(
            f"tax_year_begins {f.tax_year_begins.isoformat()} is not in the "
            f"year of change {f.year_of_change}")
    if f.tax_year_ends <= f.tax_year_begins:
        out.append(
            f"tax_year_ends {f.tax_year_ends.isoformat()} is not after "
            f"tax_year_begins {f.tax_year_begins.isoformat()}")
    return out


def _f3115_applicant_type(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None or f.applicant_type == FORM_3115_SUPPORTED_APPLICANT_TYPE:
        return []
    return [f"applicant_type {f.applicant_type!r}"]


def _f3115_type_of_change(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None or f.type_of_change == FORM_3115_SUPPORTED_TYPE_OF_CHANGE:
        return []
    return [f"type_of_change {f.type_of_change!r}"]


def _f3115_joint_filer(s: Scenario) -> list[str]:
    if _f3115(s) is None:
        return []
    status = FilingStatus(s.config.filing_status)
    return ([status.value] if status is FilingStatus.MARRIED_FILING_JOINTLY else [])


def _f3115_identity_missing(s: Scenario) -> list[str]:
    if _f3115(s) is None:
        return []
    return [f"config.{name}" for name in _FORM_3115_IDENTITY_FIELDS
            if _blank(getattr(s.config, name))]


def _f3115_contact_missing(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    return [f"form_3115.{name}" for name in ("contact_person", "contact_phone")
            if _blank(getattr(f, name))]


def _f3115_activity_code(s: Scenario) -> list[str]:
    f = _f3115(s)
    code = None if f is None else f.principal_business_activity_code
    if code is None or (isinstance(code, str) and re.fullmatch(r"\d{6}", code)):
        return []
    return [repr(code)]


def _f3115_election_ineligible(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None or not f.elect_one_year_spread:
        return []
    if 0 < f.section_481a_adjustment < FORM_3115_DE_MINIMIS_LIMIT:
        return []
    return [f"{f.section_481a_adjustment:,.2f}"]


def _f3115_no_assets(s: Scenario) -> list[str]:
    f = _f3115(s)
    return ["form_3115.assets"] if f is not None and not f.assets else []


def _f3115_asset_label(index: int, asset: Form3115Asset) -> str:
    return f"form_3115.assets[{index}] ({asset.description!r})"


def _f3115_asset_blank_columns(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    return [f"{_f3115_asset_label(i, a)} {column}"
            for i, a in enumerate(f.assets)
            for column in _FORM_3115_ASSET_TEXT_COLUMNS
            if _blank(getattr(a, column))]


def _f3115_asset_account_unknown(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    return [f"{_f3115_asset_label(i, a)} asset_account {a.asset_account!r}"
            for i, a in enumerate(f.assets)
            if not _blank(a.asset_account)
            and a.asset_account not in FORM_3115_ASSET_ACCOUNTS]


def _f3115_asset_negative_amounts(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    return [f"{_f3115_asset_label(i, a)} {column} {getattr(a, column):,.2f}"
            for i, a in enumerate(f.assets)
            for column in _FORM_3115_ASSET_AMOUNT_COLUMNS
            if getattr(a, column) < 0]


def _amendment_scenarios_with_form_3115(subject) -> list[str]:
    """Subject: ``{"original": Scenario, "amended": Scenario}``."""
    if not isinstance(subject, dict):
        return []
    return [label for label, s in subject.items() if _f3115(s) is not None]


def _is_bool_field(field: dataclasses.Field) -> bool:
    return field.type is bool or field.type == (bool | None)


# Yes/No answers on the block, and whether each may be stated None.
_FORM_3115_ANSWER_FIELDS: dict[str, bool] = {
    f.name: f.type != bool
    for f in dataclasses.fields(Form3115) if _is_bool_field(f)}
_FORM_3115_ASSET_ANSWER_FIELDS: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(Form3115Asset) if _is_bool_field(f))


def _f3115_non_boolean_answers(s: Scenario) -> list[str]:
    """Answers that are neither True nor False. The loader types every
    answer, so only a Scenario built in code can carry one; printed, it
    would check neither box of its Yes/No pair."""
    f = _f3115(s)
    if f is None:
        return []
    out = []
    for name, nullable in _FORM_3115_ANSWER_FIELDS.items():
        value = getattr(f, name)
        if not (isinstance(value, bool) or (nullable and value is None)):
            out.append(f"form_3115.{name} ({value!r})")
    for i, asset in enumerate(f.assets):
        for name in _FORM_3115_ASSET_ANSWER_FIELDS:
            value = getattr(asset, name)
            if not isinstance(value, bool):
                out.append(f"form_3115.assets[{i}].{name} ({value!r})")
    return out


def _cent_exact(amount) -> bool:
    """True when ``amount`` is a whole number of cents as written. A
    non-finite or non-numeric value is not this check's question."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return True
    if not math.isfinite(amount):
        return True
    value = Decimal(repr(amount))
    return value == value.quantize(Decimal("0.01"))


def _f3115_amounts_not_cent_exact(s: Scenario) -> list[str]:
    f = _f3115(s)
    if f is None:
        return []
    out = []
    if not _cent_exact(f.section_481a_adjustment):
        out.append(
            f"form_3115.section_481a_adjustment {f.section_481a_adjustment!r}")
    for i, asset in enumerate(f.assets):
        for column in _FORM_3115_ASSET_AMOUNT_COLUMNS:
            if not _cent_exact(getattr(asset, column)):
                out.append(f"{_f3115_asset_label(i, asset)} {column} "
                           f"{getattr(asset, column)!r}")
    return out


@dataclass(frozen=True)
class _Form3115Answer:
    """One Form 3115 answer v1 cannot print: the registry name's suffix, the
    block field, the answer that refuses, where it sits on the form, and
    why. The opposite answer prints."""

    name: str
    field: str
    refused: bool
    line: str
    reason: str


# Reasons restate the form (Rev. December 2022) or its instructions; none is
# a judgment about the applicant's eligibility.
_FORM_3115_UNSUPPORTED_ANSWERS: tuple[_Form3115Answer, ...] = (
    _Form3115Answer(
        "correspondence_by_fax_or_email",
        "wants_correspondence_by_fax_or_email", True,
        "page 1, correspondence by fax or encrypted email attachment",
        "a \"Yes\" needs an attached statement requesting the service, "
        "which tenforty does not produce"),
    _Form3115Answer(
        "eligibility_rules_restrict",
        "eligibility_rules_restrict_automatic_change", True, "line 2",
        "a \"Yes\" says the eligibility rules restrict the automatic change "
        "and needs an attached explanation of why the applicant qualifies"),
    _Form3115Answer(
        "information_incomplete", "all_required_information_provided", False,
        "line 3",
        "a \"No\" says the filer has not provided all the information and "
        "statements the form and the List of Automatic Changes require"),
    _Form3115Answer(
        "final_year_of_trade_or_business",
        "ceases_trade_or_terminates_in_year_of_change", True, "line 4",
        "a \"Yes\" needs an attached statement explaining why the applicant "
        "is eligible to change its method in that year"),
    _Form3115Answer(
        "section_381_principal_method",
        "changing_to_section_381_principal_method", True, "line 5",
        "the form says that on a \"Yes\" the applicant cannot file a Form "
        "3115 for this change"),
    _Form3115Answer(
        "under_examination", "under_examination", True, "line 6a",
        "unsupported in v1: an applicant under examination also completes "
        "lines 6b-6d, gives the examining agent a copy, picks a line 7b "
        "audit-protection category other than \"Not under exam\", and may "
        "have a 2-year adjustment period, none of which tenforty builds"),
    _Form3115Answer(
        "no_audit_protection", "audit_protection_applies", False, "line 7a",
        "a \"No\" needs an attached explanation, which tenforty does not "
        "produce"),
    _Form3115Answer(
        "before_appeals_or_court", "before_appeals_or_federal_court", True,
        "line 8a",
        "unsupported in v1: a return before Appeals or a federal court also "
        "needs lines 8b-8d and a copy to the Appeals officer or government "
        "counsel, none of which tenforty builds"),
    _Form3115Answer(
        "prior_change_within_five_years",
        "prior_method_change_within_five_years", True, "line 11a",
        "prior §446(e) change within 5 years — eligibility interaction "
        "with Rev. Proc. 2022-14 §6.01 not encoded in v1"),
    _Form3115Answer(
        "pending_request", "pending_ruling_or_method_change_request", True,
        "line 12",
        "a \"Yes\" needs an attached statement for each pending request, "
        "which tenforty does not produce"),
    _Form3115Answer(
        "overall_method_change", "changing_overall_method", True, "line 13",
        "a \"Yes\" requires Schedule A, which tenforty does not complete"),
    _Form3115Answer(
        "cut_off_basis", "cut_off_basis", True, "line 25",
        "on a \"Yes\" the form says to attach an explanation and not to "
        "complete lines 26 through 29, so there is no section 481(a) "
        "adjustment to print"),
    _Form3115Answer(
        "prior_adjustment_remaining",
        "prior_section_481a_adjustment_remaining", True, "line 27",
        "a \"Yes\" needs the remaining amount of a prior section 481(a) "
        "adjustment, which tenforty does not model"),
    _Form3115Answer(
        "related_party_adjustment",
        "adjustment_from_related_party_transactions", True, "line 29",
        "a \"Yes\" needs an attached explanation, which tenforty does not "
        "produce"),
    _Form3115Answer(
        "cladr", "depreciation_under_cladr", True, "Schedule E, line 1",
        "on a \"Yes\" the form says the only changes permitted are under "
        "Regulations section 1.167(a)-11(c)(1)(iii)"),
    _Form3115Answer(
        "depreciation_capitalized",
        "depreciation_capitalized_under_another_section", True,
        "Schedule E, line 2",
        "a \"Yes\" needs the applicable Code section entered, which "
        "tenforty does not model"),
    _Form3115Answer(
        "depreciation_election", "depreciation_election_made", True,
        "Schedule E, line 3",
        "a \"Yes\" needs the election stated, which tenforty does not "
        "model"),
    _Form3115Answer(
        "public_utility_property", "public_utility_property", True,
        "Schedule E, line 4c",
        "unsupported in v1: public utility property is not modeled"),
)


def _form_3115_answer_refusal(answer: _Form3115Answer) -> "ScopedRefusal":
    def offenders(s: Scenario) -> list[str]:
        f = _f3115(s)
        if f is None or getattr(f, answer.field) is not answer.refused:
            return []
        return [f"`form_3115.{answer.field}: "
                f"{'true' if answer.refused else 'false'}`"]

    return ScopedRefusal(
        name=f"form_3115_{answer.name}",
        stage="load",
        offenders=offenders,
        message=lambda o: (
            f"Form 3115 {answer.line}: {_join(o)} cannot be printed -- "
            f"{answer.reason}. No Form 3115 is emitted for this scenario."),
        exception=NotImplementedError,
    )


_FORM_3115_REFUSALS: tuple["ScopedRefusal", ...] = (
    ScopedRefusal(
        name="form_3115_not_a_mapping",
        stage="parse",
        offenders=_raw_form_3115_not_a_mapping,
        message=lambda o: f"Malformed `form_3115:` block: {_join(o)}.",
    ),
    ScopedRefusal(
        name="form_3115_unknown_key",
        stage="parse",
        offenders=_raw_form_3115_unknown_keys,
        message=lambda o: (
            f"Unknown key(s) in the `form_3115:` block -- {_join(o)}. "
            f"Known keys: {sorted(FORM_3115_BLOCK_KEYS)}; known asset keys: "
            f"{sorted(FORM_3115_ASSET_KEYS)}."),
    ),
    ScopedRefusal(
        name="form_3115_missing_key",
        stage="parse",
        offenders=_raw_form_3115_missing_keys,
        message=lambda o: (
            f"The `form_3115:` block is missing required key(s) -- "
            f"{_join(o)}. Every Form 3115 answer and every asset column is "
            f"an explicit statement with no default: an application is "
            f"signed under penalties of perjury, so nothing on it is "
            f"assumed and nothing is printed blank."),
    ),
    # First of the load entries: the predicates below read these answers.
    ScopedRefusal(
        name="form_3115_answer_not_boolean",
        stage="load",
        offenders=_f3115_non_boolean_answers,
        message=lambda o: (
            f"Form 3115: {_join(o)} must be true or false. Each is a Yes/No "
            f"answer on a signed application; any other value would print "
            f"with neither box checked."),
    ),
    ScopedRefusal(
        name="form_3115_year_of_change_mismatch",
        stage="load",
        offenders=_f3115_year_mismatch,
        message=lambda o: (
            f"Form 3115: {_join(o)}. The original Form 3115 is attached to "
            f"the return for the year of change, so `form_3115."
            f"year_of_change` must equal `config.year`."),
    ),
    ScopedRefusal(
        name="form_3115_change_number_unsupported",
        stage="load",
        offenders=_f3115_change_number,
        message=lambda o: (
            f"Form 3115 line 1a: {_join(o)} is not supported. tenforty "
            f"prints only designated automatic accounting method change "
            f"number {FORM_3115_SUPPORTED_CHANGE_NUMBER} (depreciation or "
            f"amortization, impermissible to permissible) in v1; each other "
            f"change has its own eligibility rules, schedules and "
            f"statements, none of which are built."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_3115_tax_year_dates",
        stage="load",
        offenders=_f3115_tax_year_dates,
        message=lambda o: (
            f"Form 3115 \"Tax year of change begins / ends\": {_join(o)}."),
    ),
    ScopedRefusal(
        name="form_3115_applicant_type_unsupported",
        stage="load",
        offenders=_f3115_applicant_type,
        message=lambda o: (
            f"Form 3115 type of applicant: {_join(o)} is not supported. "
            f"tenforty prints the application for an individual only "
            f"(`applicant_type: {FORM_3115_SUPPORTED_APPLICANT_TYPE}`), "
            f"with the name, identification number and address taken from "
            f"`config`."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_3115_type_of_change_unsupported",
        stage="load",
        offenders=_f3115_type_of_change,
        message=lambda o: (
            f"Form 3115 type of accounting method change: {_join(o)} is "
            f"not supported. tenforty checks only the \"Depreciation or "
            f"Amortization\" box (`type_of_change: "
            f"{FORM_3115_SUPPORTED_TYPE_OF_CHANGE}`)."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_3115_joint_filer_unsupported",
        stage="load",
        offenders=_f3115_joint_filer,
        message=lambda o: (
            f"Form 3115 on a joint return (filing_status {_join(o)}) is not "
            f"supported: the instructions call for both spouses' names, "
            f"identification numbers and signatures, and tenforty fills one "
            f"applicant's."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="form_3115_applicant_identity_missing",
        stage="load",
        offenders=_f3115_identity_missing,
        message=lambda o: (
            f"Form 3115 takes the applicant's name, identification number "
            f"and address from `config`, and {_join(o)} is blank. Set it; "
            f"the application is not printed with a blank identity cell."),
    ),
    ScopedRefusal(
        name="form_3115_contact_missing",
        stage="load",
        offenders=_f3115_contact_missing,
        message=lambda o: (
            f"Form 3115 contact person: {_join(o)} is blank. State the "
            f"contact person's name and telephone number."),
    ),
    ScopedRefusal(
        name="form_3115_business_activity_code_malformed",
        stage="load",
        offenders=_f3115_activity_code,
        message=lambda o: (
            f"`form_3115.principal_business_activity_code` is {_join(o)}; "
            f"the form takes the filer's 6-digit principal business "
            f"activity code. State six digits, or null when the filer is "
            f"not a business."),
    ),
    # Before the election: its limit is tested on the amount as printed.
    ScopedRefusal(
        name="form_3115_amount_not_cent_exact",
        stage="load",
        offenders=_f3115_amounts_not_cent_exact,
        message=lambda o: (
            f"Form 3115: {_join(o)} is not exact to the cent. Amounts are "
            f"printed as stated, to the cent at most, so a finer amount "
            f"would print as a different figure than the one tested "
            f"against the line 28 limit. State it to the cent."),
    ),
    ScopedRefusal(
        name="form_3115_one_year_election_ineligible",
        stage="load",
        offenders=_f3115_election_ineligible,
        message=lambda o: (
            f"`form_3115.elect_one_year_spread` is true but the stated "
            f"section 481(a) adjustment is {_join(o)}. The line 28 "
            f"de minimis election is for a positive adjustment that is less "
            f"than ${FORM_3115_DE_MINIMIS_LIMIT:,}; a negative adjustment "
            f"is taken in one year by rule, so there is no election to "
            f"make. Set `elect_one_year_spread: false`."),
    ),
    ScopedRefusal(
        name="form_3115_no_assets",
        stage="load",
        offenders=_f3115_no_assets,
        message=lambda o: (
            f"{_join(o)} is empty. Schedule E lines 4a and 7 require a "
            f"statement describing the property subject to the change; "
            f"list each item of property."),
    ),
    ScopedRefusal(
        name="form_3115_asset_field_blank",
        stage="load",
        offenders=_f3115_asset_blank_columns,
        message=lambda o: (
            f"Form 3115 Schedule E statement: {_join(o)} is blank. Every "
            f"column of every asset is printed as stated; none is left "
            f"blank."),
    ),
    ScopedRefusal(
        name="form_3115_asset_account_unknown",
        stage="load",
        offenders=_f3115_asset_account_unknown,
        message=lambda o: (
            f"Form 3115 Schedule E line 7h: {_join(o)} is not one of "
            f"{sorted(FORM_3115_ASSET_ACCOUNTS)}."),
    ),
    ScopedRefusal(
        name="form_3115_asset_amount_negative",
        stage="load",
        offenders=_f3115_asset_negative_amounts,
        message=lambda o: (
            f"Form 3115 Schedule E statement: {_join(o)} is negative. A "
            f"basis or a depreciation total is stated as a positive "
            f"amount."),
    ),
    *(_form_3115_answer_refusal(a) for a in _FORM_3115_UNSUPPORTED_ANSWERS),
    # Asked by ReturnOrchestrator.run_amendment_packet through
    # `enforce_named_refusal`, with the amendment's scenarios as the subject:
    # whether a run is an amendment is a property of the entry point, not of
    # a Scenario, so the ordinary emit pass (a lone Scenario) finds nothing.
    ScopedRefusal(
        name="form_3115_in_amendment_packet",
        stage="emit",
        offenders=_amendment_scenarios_with_form_3115,
        message=lambda o: (
            f"The {' and '.join(o)} scenario carries a `form_3115:` block, and an "
            f"amendment packet does not carry a Form 3115: the instructions "
            f"attach the original to the timely filed return for the year "
            f"of change, and tenforty does not build an amended-return "
            f"filing of the application. Remove the block from the "
            f"amendment scenarios."),
        exception=NotImplementedError,
    ),
)


# --- The depreciation audit workbook ---------------------------------------
#
# Every asset-mode return emits a workbook that reproduces its depreciation
# figures from visible inputs (tenforty/audit/depreciation_workbook.py). A
# return whose workbook cannot be built is not emitted at all.
#
# It fires when a workbook formula does not reproduce the engine's figure.
# Two scenario shapes do that today, both a stated `prior_depreciation` with
# cents on an asset whose basis ceiling binds: with
# `acknowledges_prior_depreciation_as_stated` (the engine takes the stated
# prior rounded) and without it (the stated prior rounds to the table
# reconstruction, which the engine takes). Whole-dollar priors emit.

def _depreciation_audit_unbuildable(s: Scenario) -> list[str]:
    # The audit module imports the engine, which imports this module.
    from tenforty.audit import depreciation_workbook
    return depreciation_workbook.unbuildable_reasons(s)


_DEPRECIATION_AUDIT_REFUSALS: tuple[ScopedRefusal, ...] = (
    # Also raised directly by `write_depreciation_audit` when the file
    # cannot be written.
    ScopedRefusal(
        name="depreciation_audit_unbuildable",
        stage="emit",
        whole_return=True,
        offenders=_depreciation_audit_unbuildable,
        message=lambda o: (
            f"The depreciation audit workbook cannot be built, so this "
            f"return is not emitted: {_join(o)}. Every return that "
            f"computes depreciation from `depreciable_assets` is emitted "
            f"with a workbook whose formulas reproduce the figures on its "
            f"forms; tenforty does not emit one without the other."),
        exception=NotImplementedError,
    ),
)


# --- Direct deposit of a refund --------------------------------------------
#
# Three config fields, all or none (see TaxReturnConfig). Refusal text never
# echoes a stated routing or account number: it says what is wrong with it.

DIRECT_DEPOSIT_FIELDS: tuple[str, ...] = (
    "refund_routing_number", "refund_account_number", "refund_account_type")
REFUND_ACCOUNT_TYPES: tuple[str, ...] = ("checking", "savings")
_ROUTING_NUMBER_DIGITS = 9
_ROUTING_CHECKSUM_WEIGHTS = (3, 7, 1, 3, 7, 1, 3, 7, 1)
_ACCOUNT_NUMBER_MIN_DIGITS, _ACCOUNT_NUMBER_MAX_DIGITS = 4, 17


def _direct_deposit_fields(subject) -> dict:
    config = getattr(subject, "config", None)
    return {name: getattr(config, name, None)
            for name in DIRECT_DEPOSIT_FIELDS}


def _is_digit_string(value) -> bool:
    return isinstance(value, str) and value.isascii() and value.isdigit()


def routing_number_passes_checksum(routing: str) -> bool:
    """The ABA check: 3-7-1 weights over the nine digits, sum divisible by
    10."""
    return sum(
        weight * int(digit)
        for weight, digit in zip(_ROUTING_CHECKSUM_WEIGHTS, routing)) % 10 == 0


def _direct_deposit_incomplete(s) -> list[str]:
    stated = _direct_deposit_fields(s)
    missing = [name for name, value in stated.items() if value is None]
    if not missing or len(missing) == len(stated):
        return []
    return [f"`{name}`" for name in missing]


def _direct_deposit_routing_invalid(s) -> list[str]:
    routing = _direct_deposit_fields(s)["refund_routing_number"]
    if routing is None:
        return []
    if not isinstance(routing, str):
        return ["it is not a string (an unquoted YAML number)"]
    if not _is_digit_string(routing):
        return ["it contains something other than the digits 0-9"]
    if len(routing) != _ROUTING_NUMBER_DIGITS:
        return [f"it has {len(routing)} digits"]
    if not routing_number_passes_checksum(routing):
        return ["it fails the checksum (a mistyped digit)"]
    return []


def _direct_deposit_account_invalid(s) -> list[str]:
    account = _direct_deposit_fields(s)["refund_account_number"]
    if account is None:
        return []
    if not isinstance(account, str):
        return ["it is not a string (an unquoted YAML number)"]
    if not _is_digit_string(account):
        return ["it contains something other than the digits 0-9"]
    if not (_ACCOUNT_NUMBER_MIN_DIGITS <= len(account)
            <= _ACCOUNT_NUMBER_MAX_DIGITS):
        return [f"it has {len(account)} digits"]
    return []


def _direct_deposit_type_invalid(s) -> list[str]:
    account_type = _direct_deposit_fields(s)["refund_account_type"]
    if account_type is None:
        return []
    if (not isinstance(account_type, str)
            or account_type not in REFUND_ACCOUNT_TYPES):
        return ["it is neither"]
    return []


def _amendment_scenarios_with_direct_deposit(subject) -> list[str]:
    """Subject: ``{"original": Scenario, "amended": Scenario}``."""
    if not isinstance(subject, dict):
        return []
    return [label for label, s in subject.items()
            if any(v is not None for v in _direct_deposit_fields(s).values())]


def _amended_contributions_changed(subject) -> list[tuple[str, int, int]]:
    """Same subject. An amended scenario with no California side has no
    amended Form 540; an original with none gave nothing."""
    if not isinstance(subject, dict) or subject["amended"].ca540 is None:
        return []
    original, amended = subject["original"].ca540, subject["amended"].ca540
    return voluntary_contributions.changed_lines(
        original.voluntary_contributions if original else (),
        amended.voluntary_contributions, subject["amended"].config.year)


_DIRECT_DEPOSIT_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="direct_deposit_incomplete",
        stage="load",
        offenders=_direct_deposit_incomplete,
        message=lambda o: (
            "Direct deposit of a refund takes `refund_routing_number`, "
            "`refund_account_number` and `refund_account_type` -- all three "
            f"or none. This scenario's config is missing {_join(o)}. A "
            "partial set cannot be printed: state the rest, or remove what "
            "is there."),
    ),
    ScopedRefusal(
        name="direct_deposit_routing_number_invalid",
        stage="load",
        offenders=_direct_deposit_routing_invalid,
        message=lambda o: (
            "`refund_routing_number` must be a quoted string of exactly 9 "
            "digits that passes the ABA routing-number checksum; "
            f"{_join(o)}. Quote it in the YAML: an unquoted number loses "
            "any leading zero. A number that fails here would send the "
            "refund nowhere, so it is refused rather than printed."),
    ),
    ScopedRefusal(
        name="direct_deposit_account_number_invalid",
        stage="load",
        offenders=_direct_deposit_account_invalid,
        message=lambda o: (
            "`refund_account_number` must be a quoted string of 4 to 17 "
            f"digits, with no spaces, hyphens or letters; {_join(o)}. Quote "
            "it in the YAML: an unquoted number loses any leading zero."),
    ),
    ScopedRefusal(
        name="direct_deposit_account_type_invalid",
        stage="load",
        offenders=_direct_deposit_type_invalid,
        message=lambda o: (
            "`refund_account_type` must be exactly \"checking\" or "
            f"\"savings\"; {_join(o)}."),
    ),
    # Asked by name from `run_amendment_packet`, whose subject is a pair of
    # scenarios; the ordinary emit pass (a lone Scenario) finds nothing.
    ScopedRefusal(
        name="direct_deposit_in_amendment_packet",
        stage="emit",
        offenders=_amendment_scenarios_with_direct_deposit,
        message=lambda o: (
            f"The {' and '.join(o)} scenario of this amendment packet "
            "carries direct deposit fields (`refund_routing_number`, "
            "`refund_account_number`, `refund_account_type`). The IRS does "
            "not offer direct deposit on a paper-filed amended return, and "
            "tenforty's amended returns are paper-filed, so Form 1040-X and "
            "the amended Form 540 carry no deposit boxes here. Printing "
            "nothing silently would leave the impression a deposit was "
            "requested. Remove the three fields from the scenario."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="contributions_changed_in_amendment_packet",
        stage="emit",
        offenders=_amended_contributions_changed,
        message=lambda o: (
            "The amended California return changes voluntary contributions: "
            + "; ".join(f"fund {fund}, from ${before:,} to ${after:,}"
                        for fund, before, after in o)
            + ". The Form 540 booklet says: \"You cannot amend voluntary "
            "contributions. Enter the amount from your original return.\" "
            "Give the amended scenario the same "
            "`voluntary_contributions` as the original."),
    ),
)


# --- Tax-exempt interest: entered on the 1099s only ------------------------

def _form_1095a_tax_exempt_interest(s: Scenario) -> list:
    block = s.form_1095a
    # `== 0`, not truthiness: a None or text amount on a scenario built in
    # code refuses too.
    if block is None or block.tax_exempt_interest == 0:
        return []
    return [block.tax_exempt_interest]


def _invalid_tax_exempt_interest(s: Scenario) -> list[str]:
    found = []
    for section, forms, field in (
            ("form1099_int", s.form1099_int, "tax_exempt_interest"),
            ("form1099_div", s.form1099_div, "exempt_interest_dividends")):
        for i, form in enumerate(forms):
            amount = getattr(form, field)
            if (isinstance(amount, bool)
                    or not isinstance(amount, (int, float))
                    or not math.isfinite(amount) or amount < 0):
                found.append(f"{section}[{i}] ({form.payer!r}) has "
                             f"`{field}` {amount!r}")
    return found


_TAX_EXEMPT_INTEREST_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="form_1095a_tax_exempt_interest",
        stage="load",
        offenders=_form_1095a_tax_exempt_interest,
        message=lambda o: (
            f"form_1095a.tax_exempt_interest is {_join(o)}, but tax-exempt "
            "interest is no longer entered there: the earned income credit "
            "and California checks never saw it. Enter it on the form that "
            "reported it -- `tax_exempt_interest` on the 1099-INT, or "
            "`exempt_interest_dividends` on the 1099-DIV -- and remove it "
            "from form_1095a. The premium tax credit counts it from there."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="invalid_tax_exempt_interest",
        stage="load",
        offenders=_invalid_tax_exempt_interest,
        message=lambda o: (
            f"{_join(o)}. Tax-exempt interest must be a number, zero or "
            "more; leave the field out when the form reports none."),
        whole_return=True,
    ),
)


# --- Declining the earned income credit ------------------------------------

def _declines_eic_in_another_year(s: Scenario) -> list[int]:
    if (s.config.declines_eic is None
            or s.config.year in _years.EIC_DECLINABLE_YEARS):
        return []
    return [s.config.year]


_EIC_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="declines_eic_wrong_year",
        stage="load",
        offenders=_declines_eic_in_another_year,
        message=lambda o: (
            f"config.declines_eic is stated on a tax year {_join(o)} return, "
            f"but tenforty supports declining the Earned Income Credit only "
            f"for tax year {_years.describe(_years.EIC_DECLINABLE_YEARS)}. "
            f"Remove declines_eic."),
        whole_return=True,
    ),
)


# --- Form 1040's work-authorization question -------------------------------

def _unusable_work_authorization_answers(s: Scenario) -> list[str]:
    cfg, problems = s.config, []
    first_year = _years.WORK_AUTHORIZATION_QUESTION_FIRST_YEAR
    for key in ("us_work_authorized", "spouse_us_work_authorized"):
        answer = getattr(cfg, key)
        if answer is None:
            continue
        if not isinstance(answer, bool):
            problems.append(
                f"config.{key} must be true, false, or null; got {answer!r}")
        elif cfg.year < first_year:
            problems.append(
                f"config.{key} is stated on a tax year {cfg.year} return, but "
                f"Form 1040 first asks the question for {first_year}; remove "
                f"it")
        elif (key.startswith("spouse_")
              and FilingStatus(cfg.filing_status)
              is not FilingStatus.MARRIED_FILING_JOINTLY):
            problems.append(
                f"config.{key} is stated, but this is not a joint return and "
                f"the form asks about a spouse only on one; remove it")
    return problems


_WORK_AUTHORIZATION_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="work_authorization_answer_unusable",
        stage="load",
        offenders=_unusable_work_authorization_answers,
        message=lambda o: f"{'; '.join(o)}.",
        whole_return=True,
    ),
)


# --- Section 1231: the answer and the K-1 disagree -------------------------

def _k1s_against_no_section_1231_gain(s: Scenario) -> list[str]:
    if s.config.acknowledges_no_section_1231_gain is not True:
        return []
    return [f"{k1.entity_name!r} ({k1.section_1231_gain:,.2f})"
            for k1 in s.schedule_k1s if k1.section_1231_gain]


_SECTION_1231_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="section_1231_answers_conflict",
        stage="compute",
        offenders=_k1s_against_no_section_1231_gain,
        message=lambda o: (
            f"section_1231_answers_conflict: two answers in this scenario "
            f"conflict. `acknowledges_no_section_1231_gain` is true, but a "
            f"Schedule K-1 shows a section 1231 amount: {_join(o)}. The tax "
            f"would leave that amount out. If the K-1 is entered wrong, "
            f"correct it. Otherwise prepare this return outside tenforty, "
            f"which does not support Form 4797."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Other K-1 amounts the answer says are not there -----------------------

def _k1s_against_no_self_employment(s: Scenario) -> list[str]:
    # A partnership amount with the answer false has its own refusal. An S
    # corporation K-1 has no such box, so an amount there is always wrong.
    return [f"{k1.entity_name!r} "
            f"({k1.partnership_self_employment_earnings:,.2f})"
            for k1 in s.schedule_k1s
            if k1.partnership_self_employment_earnings
            and (k1.entity_type != EntityType.PARTNERSHIP
                 or s.config.acknowledges_no_partnership_se_earnings is True)]


def _k1s_against_no_section_179(s: Scenario) -> list[str]:
    if s.config.acknowledges_no_section_179 is not True:
        return []
    return [f"{k1.entity_name!r} ({k1.section_179_deduction:,.2f})"
            for k1 in s.schedule_k1s if k1.section_179_deduction]


def _active_k1s_with_a_passive_carryforward(s: Scenario) -> list[str]:
    # A passive K-1's carryforward goes through Form 8582, which has its own
    # refusal.
    return [f"{k1.entity_name!r} "
            f"({k1.prior_year_passive_loss_carryforward:,.2f})"
            for k1 in s.schedule_k1s
            if k1.material_participation
            and k1.prior_year_passive_loss_carryforward]


def _k1s_past_the_fourth(s: Scenario) -> list[int]:
    return [len(s.schedule_k1s)] if _more_than_four_k1s(s) else []


# The loader refuses this too; a return built in code never meets the loader.
_FOREIGN_ACCOUNT_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="foreign_accounts_not_supported",
        stage="compute",
        offenders=lambda s: (
            ["yes"] if s.config.has_foreign_accounts is True else []),
        message=lambda o: (
            "foreign_accounts_not_supported: config.has_foreign_accounts is "
            "true. tenforty does not support Schedule B Part III for a filer "
            "with a foreign account, or FinCEN Form 114 (FBAR), so it cannot "
            "produce this return."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


_K1_ANSWER_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="more_than_four_k1s",
        stage="compute",
        offenders=_k1s_past_the_fourth,
        message=lambda o: (
            f"more_than_four_k1s: this return has more than four Schedule "
            f"K-1s ({o[0]}), counting any from an S corporation computed "
            f"here. `acknowledges_no_more_than_four_k1s` says there are not. "
            f"Schedule E Part II has room for four, and tenforty does not "
            f"print a second copy. Prepare this return outside tenforty."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="section_179_answers_conflict",
        stage="compute",
        offenders=_k1s_against_no_section_179,
        message=lambda o: (
            f"section_179_answers_conflict: two answers in this scenario "
            f"conflict. `acknowledges_no_section_179` is true, but a Schedule "
            f"K-1 shows a section 179 deduction: {_join(o)}. The return would "
            f"leave the deduction out. If the K-1 is entered wrong, correct "
            f"it. Otherwise prepare this return outside tenforty, which does "
            f"not take that deduction."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="active_k1_passive_carryforward",
        stage="compute",
        offenders=_active_k1s_with_a_passive_carryforward,
        message=lambda o: (
            f"active_k1_passive_carryforward: a Schedule K-1 with material "
            f"participation also has a passive loss carried in from earlier "
            f"years (`prior_year_passive_loss_carryforward`): {_join(o)}. "
            f"tenforty would leave the loss out, though some or all of it may "
            f"be deductible this year. If either entry is wrong, correct it. "
            f"Otherwise prepare this return outside tenforty."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="self_employment_answers_conflict",
        stage="compute",
        offenders=_k1s_against_no_self_employment,
        message=lambda o: (
            f"self_employment_answers_conflict: a Schedule K-1 shows "
            f"self-employment earnings that this scenario says are not "
            f"there: {_join(o)}. Either "
            f"`acknowledges_no_partnership_se_earnings` is true, or the K-1 "
            f"is not from a partnership. The tax would leave out the "
            f"self-employment tax. If the K-1 is entered wrong, correct it. "
            f"Otherwise prepare this return outside tenforty, which does not "
            f"work out self-employment tax on a K-1."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Form 1062: installments on the tax from a farmland sale ---------------

def _gains_that_could_be_farmland(s: Scenario) -> list[str]:
    """Gains that could come from farmland sold under IRC 1062, while no
    election is ruled out. A land lot need not be section 1250 property (land
    is not depreciable), but no broker reports its basis. Short-term gains and
    fund distributions cannot qualify."""
    cfg = s.config
    if (cfg.year < _years.FORM_1062_FIRST_YEAR
            or cfg.acknowledges_no_form_1062_election is True):
        return []
    # These gains have their own, earlier question. Let it refuse first.
    if ((_has_section_1231(s)
         and cfg.acknowledges_no_section_1231_gain is False)
            or (any(lot.is_section_1250 for lot in s.form1099_b)
                and cfg.acknowledges_no_unrecaptured_section_1250 is False)):
        return []
    lots = [
        f"form1099_b lot {lot.description!r}" for lot in s.form1099_b
        if lot.is_section_1250
        or (not lot.short_term and not lot.basis_reported_to_irs
            and lot.gain_loss > 0)]
    k1s = [
        f"the Schedule K-1 from {k1.entity_name!r}" for k1 in s.schedule_k1s
        if k1.net_long_term_capital_gain > 0 or k1.section_1231_gain > 0]
    return lots + k1s


_FORM_1062_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="form_1062_election_not_ruled_out",
        stage="compute",
        offenders=_gains_that_could_be_farmland,
        message=lambda o: (
            f"form_1062_election_not_ruled_out: this return has a gain that "
            f"could be a sale of farmland ({_join(o)}). A seller who elects "
            f"to pay that tax in installments files Form 1062, which changes "
            f"the balance due and which tenforty does not support. If no such "
            f"election is made, set `acknowledges_no_form_1062_election: "
            f"true` under `config`. Otherwise prepare this return outside "
            f"tenforty."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Schedule B line 8: foreign trusts -------------------------------------

def _foreign_trust_question(year: int) -> str:
    return (f"Schedule B line 8 asks: 'During {year}, did you receive a "
            "distribution from, or were you the grantor of, or transferor to, "
            "a foreign trust?'")


def _unusable_foreign_trust_answer(s: Scenario) -> list[str]:
    answer = s.config.has_foreign_trust
    if answer is None or isinstance(answer, bool):
        return []
    return [f"config.has_foreign_trust must be true or false; got {answer!r}. "
            f"{_foreign_trust_question(s.config.year)}"]


def _unanswered_foreign_trust(s: Scenario) -> list[str]:
    # A year with no Form 1040 yet refuses for that reason instead.
    computable = (*_years.FEDERAL_YEARS, *_years.FEDERAL_COMPUTE_ONLY_YEARS)
    if (s.config.year < _years.FOREIGN_TRUST_QUESTION_FIRST_YEAR
            or s.config.year not in computable
            or s.config.has_foreign_trust is not None):
        return []
    return [_foreign_trust_question(s.config.year)]


def _foreign_trust(s: Scenario) -> list[str]:
    if s.config.has_foreign_trust is not True:
        return []
    return [_foreign_trust_question(s.config.year)]


_FOREIGN_TRUST_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="foreign_trust_answer_unusable",
        stage="load",
        offenders=_unusable_foreign_trust_answer,
        message=lambda o: f"{'; '.join(o)}.",
        whole_return=True,
    ),
    ScopedRefusal(
        # At compute, not load: an S corporation file loads through the same
        # config and has no Schedule B.
        name="foreign_trust_not_answered",
        stage="compute",
        offenders=_unanswered_foreign_trust,
        message=lambda o: (
            f"foreign_trust_not_answered: {o[0]} A foreign trust requires "
            f"Part III at any amount of income, so this return must answer. "
            f"Set config.has_foreign_trust to true or false."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="foreign_trust_not_supported",
        stage="load",
        offenders=_foreign_trust,
        message=lambda o: (
            f"{o[0]} This return answers yes (config.has_foreign_trust: "
            f"true). tenforty does not support foreign trusts or Form 3520, "
            f"so it cannot produce this return."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Premium tax credit: who may claim it ----------------------------------

@dataclass(frozen=True)
class PremiumCreditFacts:
    """What the two eligibility questions turn on, once Form 8962 is figured.
    `forms.f8962.compute` poses them by name with this subject; the ordinary
    "schedules" pass carries a different one and finds nothing."""
    block: Form1095A
    year: int
    percent_of_poverty_line: int    # line 5
    credit: int                     # line 24


def _ptc_answers_before_their_first_year(s: Scenario) -> list[str]:
    first_year = _years.PTC_ENROLLMENT_QUESTION_FIRST_YEAR
    if (s.form_1095a is None or s.config.year >= first_year
            or s.form_1095a.ptc_no_income_based_enrollment is None):
        return []
    return [
        f"form_1095a.ptc_no_income_based_enrollment is stated on a tax year "
        f"{s.config.year} return, but tenforty reads it only from tax year "
        f"{first_year} on"]


def _below_poverty_line(subject) -> list:
    if (not isinstance(subject, PremiumCreditFacts)
            or subject.percent_of_poverty_line >= 100
            or subject.credit <= 0
            or subject.block.ptc_below_poverty_line_exception_met is not None):
        return []
    return [subject.percent_of_poverty_line]


def _income_based_enrollment(subject) -> list:
    if (not isinstance(subject, PremiumCreditFacts)
            or subject.year < _years.PTC_ENROLLMENT_QUESTION_FIRST_YEAR
            or subject.credit <= 0
            or subject.block.ptc_no_income_based_enrollment is True):
        return []
    return [subject.block.ptc_no_income_based_enrollment]


_PREMIUM_CREDIT_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="ptc_answer_wrong_year",
        stage="load",
        offenders=_ptc_answers_before_their_first_year,
        message=lambda o: f"{'; '.join(o)}. Remove it.",
        whole_return=True,
    ),
    ScopedRefusal(
        name="ptc_below_poverty_line",
        stage="schedules",
        offenders=_below_poverty_line,
        message=lambda o: (
            f"Household income on Form 8962 line 5 is {o[0]}% of the federal "
            f"poverty line. Below 100%, the premium tax credit is allowed "
            f"only under an exception, and "
            f"`form_1095a.ptc_below_poverty_line_exception_met` is not "
            f"answered. The exception's conditions are in the Form 8962 "
            f"instructions, under household income below 100% of the federal "
            f"poverty line. Answer true if you meet all of them. Answer false "
            f"if you do not: no credit is then allowed, and advance payments "
            f"are repaid up to the form's limit."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="ptc_income_based_enrollment",
        stage="schedules",
        offenders=_income_based_enrollment,
        message=lambda o: (
            "No premium tax credit is allowed for months of coverage that "
            "came from a special enrollment period based only on income. "
            + ("`form_1095a.ptc_no_income_based_enrollment` is false, so the "
               "affected months must be removed from the credit, which "
               "tenforty does not support. File this return by hand."
               if o[0] is False else
               "`form_1095a.ptc_no_income_based_enrollment` is not answered. "
               "Answer true if none of your months came from such an "
               "enrollment, or false if any did.")),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- State refunds: a prior-year SALT cap that depended on income ----------

def _prior_year_salt_cap_may_be_reduced(s: Scenario) -> list:
    """[(prior year, answer)] when the refund's taxable part turns on it."""
    cfg = s.config
    # Before loading params: a return with no refund to tax must not depend
    # on this year having any.
    if (not cfg.prior_year_itemized
            or not sum(g.state_tax_refund for g in s.form1099_g)):
        return []
    from tenforty.params.federal import load
    params = load(cfg.year)
    if params.prior_year_salt_cap_floor is None:
        return []
    # Read for THIS year's filing status, though the cap followed the prior
    # year's. A filer who was married filing separately and no longer is can
    # have had a lower floor than the one read here, and so not be asked.
    # `prior_year_salt_cap` in forms.sch_1 has the same limit in every year.
    floor = params.for_status(cfg.filing_status).prior_year_salt_cap_floor
    # At or under the floor, no reduction could have cut the deduction.
    if ((cfg.prior_year_salt_paid or 0) <= floor
            or cfg.prior_year_salt_cap_was_reduced is False):
        return []
    return [(cfg.year - 1, cfg.prior_year_salt_cap_was_reduced)]


def _prior_year_salt_cap_answered_too_early(s: Scenario) -> list[str]:
    cfg = s.config
    first_year = _years.PRIOR_YEAR_SALT_CAP_QUESTION_FIRST_YEAR
    if cfg.prior_year_salt_cap_was_reduced is None or cfg.year >= first_year:
        return []
    return [f"config.prior_year_salt_cap_was_reduced is stated on a tax year "
            f"{cfg.year} return, but tenforty reads it only from tax year "
            f"{first_year} on"]


def _prior_year_salt_cap_message(offenders: Sequence) -> str:
    (year, answer), = offenders
    why = (f"This return has a state tax refund, and its taxable part depends "
           f"on the limit your {year} return put on state and local taxes. ")
    if answer is None:
        return why + (
            f"High income reduced that limit for some filers. "
            f"`config.prior_year_salt_cap_was_reduced` is not answered. Look "
            f"at how your {year} Schedule A line 5e was figured: answer false "
            f"if it used the full limit for your filing status, or true if "
            f"income reduced the limit.")
    return why + (
        "`config.prior_year_salt_cap_was_reduced` is true, and tenforty "
        "cannot work out the taxable part of a refund under a reduced limit. "
        "File this return by hand.")


_STATE_REFUND_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="prior_year_salt_cap_answer_wrong_year",
        stage="load",
        offenders=_prior_year_salt_cap_answered_too_early,
        message=lambda o: f"{'; '.join(o)}. Remove it.",
        whole_return=True,
    ),
    ScopedRefusal(
        name="prior_year_salt_cap_reduced",
        stage="compute",
        offenders=_prior_year_salt_cap_may_be_reduced,
        message=_prior_year_salt_cap_message,
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Schedule D: qualified opportunity funds -------------------------------

_OPPORTUNITY_FUND_KEY = "config.disposed_of_qualified_opportunity_fund"

_OPPORTUNITY_FUND_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="opportunity_fund_answer_unusable",
        stage="load",
        offenders=lambda s: [
            answer for answer in
            (s.config.disposed_of_qualified_opportunity_fund,)
            if answer is not None and not isinstance(answer, bool)],
        message=lambda o: (
            f"{_OPPORTUNITY_FUND_KEY} must be true, false, or null "
            f"(unanswered); got {o[0]!r}."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="opportunity_fund_disposition",
        stage="load",
        offenders=lambda s: [
            s.config.year] if s.config.disposed_of_qualified_opportunity_fund
        is True else [],
        message=lambda o: (
            f"{_OPPORTUNITY_FUND_KEY} is true. Disposing of an investment in "
            f"a qualified opportunity fund during {o[0]} needs entries on "
            f"Form 8949 that tenforty does not support, so it cannot produce "
            f"this return."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Material participation ------------------------------------------------

def _passive_schedule_c_businesses(s: Scenario) -> list[str]:
    return [repr(biz.description) for biz in s.schedule_c_businesses
            if biz.material_participation is False]


def _unanswered_schedule_c_businesses(s: Scenario) -> list[str]:
    return [repr(biz.description) for biz in s.schedule_c_businesses
            if biz.material_participation is None]


def _say_participation(names: Sequence[str]) -> str:
    """How to answer, for `names` of Schedule C businesses."""
    return (
        f"Add this line to the `schedule_c_businesses` entry for "
        f"{_join(names)}: `material_participation: true`. Add it only if you "
        f"did materially participate during the year; the tests are in the "
        f"Schedule C instructions for line G. If you did not, answer false. "
        f"tenforty cannot prepare that return.")


_PARTICIPATION_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="schedule_c_not_materially_participating",
        stage="load",
        offenders=_passive_schedule_c_businesses,
        message=lambda o: (
            f"You answered that you did not materially participate in "
            f"Schedule C business {_join(o)}. tenforty cannot prepare this "
            f"return: its Schedule C line G always prints \"Yes\", and it "
            f"does not apply the passive activity rules to a Schedule C "
            f"business. Prepare the return another way. Do not change a true "
            f"answer to get past this."),
        exception=NotImplementedError,
    ),
    ScopedRefusal(
        name="schedule_c_participation_unanswered",
        stage="emit",
        offenders=_unanswered_schedule_c_businesses,
        message=lambda o: (
            f"Schedule C line G asks whether you materially participated in "
            f"the business, and the return does not say. "
            f"{_say_participation(o)}"),
    ),
    # Asked by name from forms/sch_c, before a result exists.
    ScopedRefusal(
        name="schedule_c_loss_participation_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("sch_c", {}).get(
            "loss_participation_unanswered", []),
        message=lambda o: (
            f"A Schedule C loss can be deducted in full only if you "
            f"materially participated in the business, and the return does "
            f"not say. {_say_participation(o)}"),
    ),
    # Asked by name from forms/f8995, which alone knows when an answer would
    # change the deduction; a finished Form 8995 has no such question left.
    ScopedRefusal(
        name="qbi_minimum_participation_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("f8995", {}).get(
            "participation_unanswered", []),
        message=lambda o: (
            f"This return may be owed the minimum qualified business income "
            f"deduction, which depends on whether you materially participate "
            f"in {_join(o)}. State true or false for each."),
    ),
)


# --- Gains taxed at special rates ------------------------------------------

_FUND_GAIN_PARTS = {
    "unrecaptured_section_1250_gain": "2b", "section_1202_gain": "2c",
    "collectibles_gain": "2d"}


def _unusable_special_rate_amounts(s: Scenario) -> list[str]:
    found = []
    entries = [
        *((f"form1099_div[{i}] ({f.payer!r})", f, tuple(_FUND_GAIN_PARTS))
          for i, f in enumerate(s.form1099_div)),
        # Collectibles are a "gain (loss)" on a K-1, so that may be negative.
        *((f"schedule_k1s[{i}] ({k.entity_name!r})", k, (
            "unrecaptured_section_1250_gain", "collectibles_gain"))
          for i, k in enumerate(s.schedule_k1s))]
    for label, entry, fields in entries:
        for field in fields:
            amount = getattr(entry, field)
            if amount is None:
                continue
            if (isinstance(amount, bool)
                    or not isinstance(amount, (int, float))
                    or not math.isfinite(amount)):
                found.append(f"{label} has `{field}` {amount!r}, which is "
                             f"not a number")
            elif amount < 0 and not (
                    label.startswith("schedule_k1s")
                    and field == "collectibles_gain"):
                found.append(f"{label} has `{field}` {amount!r}, which is "
                             f"below zero")
            elif (label.startswith("form1099_div")
                  and amount > entry.capital_gain_distributions):
                found.append(f"{label} has `{field}` {amount!r}, more than "
                             f"its `capital_gain_distributions`; box "
                             f"{_FUND_GAIN_PARTS[field]} is part of box 2a")
    return found


def _special_rate_message(gains: Sequence[tuple[str, bool]]) -> str:
    message = (
        f"This return has a gain taxed at a special rate: "
        f"{_join([name for name, _ in gains])}. Its tax comes from the "
        f"Schedule D Tax Worksheet, which tenforty does not calculate, so the "
        f"tax could be too low. ")
    if any(is_1250_sale for _, is_1250_sale in gains):
        message += (
            "Section 1250 gain should also come from Form 4797, which "
            "tenforty does not support. ")
    return message + (
        "Prepare this return another way. Do not remove a true flag or a "
        "correct amount to get past this.")


# Asked by name from forms/sch_d, before a result exists.
_SPECIAL_RATE_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="schedule_d_special_rate_gain",
        stage="schedules",
        offenders=lambda r: r.get("sch_d", {}).get("special_rate_gains", []),
        message=_special_rate_message,
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="fund_section_1202_gain",
        stage="schedules",
        offenders=lambda r: r.get("sch_d", {}).get("section_1202_gains", []),
        message=lambda o: (
            f"The 1099-DIV from {_join([repr(name) for name in o])} reports "
            f"section 1202 gain (box 2c, `section_1202_gain`). Part of it may "
            f"be excluded from income and the rest may be taxed at 28%. "
            f"tenforty calculates neither, so the tax could be wrong. Prepare "
            f"this return another way."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="special_rate_gain_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("sch_d", {}).get(
            "special_rate_unanswered", []),
        message=lambda o: (
            f"special_rate_gain_unanswered: part of a capital gain can be "
            f"taxed at a higher rate, and the return does not say whether any "
            f"of this one is. Look at {'; '.join(o)}. Enter each amount, or 0 "
            f"if it is blank."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="special_rate_amount_unusable",
        stage="load",
        offenders=_unusable_special_rate_amounts,
        message=lambda o: f"{'; '.join(o)}. Copy the amount from the form.",
        whole_return=True,
    ),
)


# --- Itemized deductions ---------------------------------------------------

def _gift_over_itemized_gifts_message(
        stated: float, itemized: float, has_block: bool) -> str:
    if not has_block:
        return (
            f"You stated a cash gift of ${stated:,.2f} in "
            f"`charitable_cash_nonitemizer`, and itemizing could be better for "
            f"you. To compare the two, tenforty needs all your itemized "
            f"amounts in the `itemized_deductions` block: mortgage interest, "
            f"property tax, medical expenses, every gift "
            f"(`charitable_contributions`), and state income tax that is not "
            f"on a W-2 (`state_income_tax`). State tax withheld on a W-2 is "
            f"added automatically, so do not enter it again. When the block is "
            f"present, tenforty ignores `form1098s`.")
    return (
        f"You stated a cash gift of ${stated:,.2f} in "
        f"`charitable_cash_nonitemizer`, but only ${itemized:,.2f} in "
        f"`itemized_deductions.charitable_contributions`. That figure must "
        f"include every gift, or itemizing is compared unfairly. Correct "
        f"whichever one is wrong.")


# Asked by name from the code that has the figures; no finished form records
# these questions, so the stage passes never find an offender.
_ITEMIZED_DEDUCTION_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="charitable_carryover_not_modeled",
        stage="schedules",
        offenders=lambda r: r.get("sch_a", {}).get("gifts_over_limit", []),
        message=lambda o: (
            f"Your charitable gifts of ${o[0][0]:,.2f} are more than the "
            f"${o[0][1]:,.2f} that can be deducted this year. The rest carry "
            f"to later years, and so can gifts below this year's floor. "
            f"tenforty does not work out that carryover. Prepare the return "
            f"another way."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="charitable_gift_kinds_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("sch_a", {}).get(
            "gifts_over_lowest_limit", []),
        message=lambda o: (
            f"Your charitable gifts of ${o[0]:,.2f} are more than 20% of your "
            f"adjusted gross income, so the limits in IRS Publication 526 may "
            f"apply. Set the top-level field "
            f"`charitable_gifts_all_cash_to_public_charities` to true only if "
            f"every gift was made this year, by cash or check, to a public "
            f"charity (one of Publication 526's \"50% limit "
            f"organizations\"), and was given to it, not held in trust \"for "
            f"the use of\" it. Otherwise set it to false."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="charitable_gifts_not_all_cash",
        stage="schedules",
        offenders=lambda r: r.get("sch_a", {}).get(
            "gifts_over_lowest_limit", []),
        message=lambda o: (
            f"Your charitable gifts of ${o[0]:,.2f} are more than 20% of your "
            f"adjusted gross income, and not all of them were this year's "
            f"cash to public charities. Several limits may then apply, "
            f"depending on what you gave and to whom, and tenforty does not "
            f"work them out. See IRS Publication 526 and prepare this return "
            f"another way."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="charitable_2021_election_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("sch_a", {}).get(
            "gifts_election_would_change", []),
        message=lambda o: (
            f"Your cash gifts of ${o[0][0]:,} are more than ${o[0][1]:,}, the "
            f"usual limit of 60% of your adjusted gross income. For 2021 you "
            f"may elect to deduct them up to 100% of it, unless any went to a "
            f"donor advised fund or a supporting organization (Internal "
            f"Revenue Code section 509(a)(3)). Set the top-level field "
            f"`elects_2021_qualified_charitable_contributions` to true to "
            f"make the election for all of them, or to false to deduct up to "
            f"60% now and carry the rest to later years."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="charitable_2021_election_wrong_year",
        stage="load",
        offenders=lambda s: [s.config.year] if (
            s.elects_2021_qualified_charitable_contributions is not None
            and s.config.year != _years.QUALIFIED_CONTRIBUTIONS_YEAR) else [],
        message=lambda o: (
            f"`elects_2021_qualified_charitable_contributions` applies only "
            f"to tax year 2021, and this return is for {o[0]}. Remove it."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="california_gift_kinds_unanswered",
        stage="schedules",
        offenders=lambda r: r.get("sch_ca", {}).get(
            "gifts_over_lowest_limit", []),
        message=lambda o: (
            f"This question is for your California return only. You itemize "
            f"there, and your charitable gifts of ${o[0]:,.2f} are more than "
            f"20% of your federal adjusted gross income, so lower limits may "
            f"apply to some of them. Set the top-level field "
            f"`charitable_gifts_all_cash_to_public_charities` to true only if "
            f"every gift was made this year, by cash or check, to a public "
            f"charity (one of IRS Publication 526's \"50% limit "
            f"organizations\"), and was given to it, not held in trust \"for "
            f"the use of\" it. Otherwise set it to false."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="california_gifts_not_all_cash",
        stage="schedules",
        offenders=lambda r: r.get("sch_ca", {}).get(
            "gifts_over_lowest_limit", []),
        message=lambda o: (
            f"You itemize for California, where your charitable gifts of "
            f"${o[0]:,.2f} are more than 20% of your federal adjusted gross "
            f"income, and not all of them were this year's cash to public "
            f"charities. Several limits may then apply, and tenforty does not "
            f"work them out. Prepare the California return another way. This "
            f"does not affect your federal return."),
        exception=NotImplementedError,
        whole_return=True,
    ),
    ScopedRefusal(
        name="nonitemizer_gift_exceeds_itemized_gifts",
        stage="schedules",
        offenders=lambda r: r.get("f1040", {}).get(
            "gift_over_itemized_gifts", []),
        message=lambda o: _gift_over_itemized_gifts_message(*o[0]),
        whole_return=True,
    ),
    ScopedRefusal(
        name="nonitemizer_gift_not_stated",
        stage="schedules",
        offenders=lambda r: r.get("f1040", {}).get("unstated_gift", []),
        message=lambda o: (
            f"You listed ${o[0]:,.2f} of gifts in `itemized_deductions."
            f"charitable_contributions`. Without itemizing you may still "
            f"deduct cash gifts to public charities, which could lower your "
            f"tax. State your total cash gifts in the config field "
            f"`charitable_cash_nonitemizer`, or 0 if none were cash."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="itemized_deduction_limitation",
        stage="schedules",
        offenders=lambda r: r.get("f1040", {}).get(
            "income_over_itemized_limit", []),
        message=lambda o: (
            f"This return itemizes, and its income of ${o[0][0]:,} (before "
            f"itemized deductions) is over ${o[0][1]:,}. Above that, itemized "
            f"deductions are reduced (26 U.S.C. 68), and tenforty does not "
            f"work out the reduction. Prepare the return another way."),
        exception=NotImplementedError,
        whole_return=True,
    ),
)


# --- Mortgage insurance premiums -------------------------------------------

def _stated_premiums(s: Scenario, *, deductible: bool) -> list[float]:
    """The premiums the return would use, when stated and when the year's
    deduction for them exists (or, with ``deductible=False``, does not)."""
    stated = mortgage_insurance.stated_premiums(s)
    if not stated or (mortgage_insurance.deduction_allowed(s.config.year)
                      is not deductible):
        return []
    return [stated]


def _negative_premiums(s: Scenario) -> list[float]:
    block = s.itemized_deductions
    negative = [p for p in (
        *(f.mortgage_insurance_premiums for f in s.form1098s),
        *([block.mortgage_insurance_premiums] if block else [])) if p < 0]
    if negative and mortgage_insurance.deduction_allowed(s.config.year):
        return negative
    return []


def _premiums_missing_from_block(s: Scenario) -> list[float]:
    if (s.itemized_deductions is None
            or s.itemized_deductions.mortgage_insurance_premiums):
        return []
    on_1098s = mortgage_insurance.form_1098_premiums(s)
    if on_1098s and mortgage_insurance.deduction_allowed(s.config.year):
        return [on_1098s]
    return []


_MORTGAGE_INSURANCE_REFUSALS: tuple[ScopedRefusal, ...] = (
    ScopedRefusal(
        name="negative_mortgage_insurance_premium",
        stage="load",
        offenders=_negative_premiums,
        message=lambda o: (
            f"A `mortgage_insurance_premiums` amount is negative "
            f"({_join([f'{p:,.2f}' for p in o])}). Enter the amount you "
            f"actually paid."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="mortgage_insurance_premiums_not_in_block",
        stage="load",
        offenders=_premiums_missing_from_block,
        message=lambda o: (
            f"Your Form 1098 entries state ${o[0]:,.2f} of mortgage insurance "
            f"premiums, but the `itemized_deductions` block has none, and "
            f"tenforty uses only the block when there is one. Copy the amount "
            f"to `itemized_deductions.mortgage_insurance_premiums`, or remove "
            f"it from the Form 1098 entry if it is not yours to deduct."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="mortgage_insurance_premiums_not_deductible_this_year",
        stage="load",
        offenders=lambda s: [
            (p, s.config.year) for p in _stated_premiums(s, deductible=False)
        ] if s.itemized_deductions is not None else [],
        message=lambda o: (
            f"Mortgage insurance premiums are not deductible for tax year "
            f"{o[0][1]}. Remove the ${o[0][0]:,.2f} in `itemized_deductions."
            f"mortgage_insurance_premiums`."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="mortgage_insurance_premiums_unanswered",
        stage="load",
        offenders=lambda s: [
            (p, s.config.year) for p in _stated_premiums(s, deductible=True)
        ] if s.mortgage_insurance_premiums_qualify is None else [],
        message=lambda o: (
            f"You stated ${o[0][0]:,.2f} of mortgage insurance premiums. Set "
            f"the top-level field `mortgage_insurance_premiums_qualify` to "
            f"true only if all of these are true, and to false otherwise: "
            f"(1) the insurance contract was issued after December 31, 2006; "
            f"(2) the loan was to buy, build or substantially improve your "
            f"main home or second home, and is secured by it; (3) the amount "
            f"is only your share, if someone other than a spouse filing "
            f"jointly with you also paid; and (4) no part of it was prepaid "
            f"for a period after {o[0][1]}, unless the Department of Veterans "
            f"Affairs or the Rural Housing Service provided the insurance."),
        whole_return=True,
    ),
    ScopedRefusal(
        name="mortgage_insurance_premiums_not_qualifying",
        stage="load",
        offenders=lambda s: _stated_premiums(s, deductible=True)
        if s.mortgage_insurance_premiums_qualify is False else [],
        message=lambda o: (
            f"You answered that the ${o[0]:,.2f} of mortgage insurance "
            f"premiums does not meet every condition. Either remove the "
            f"premiums, or enter only the part that qualifies and answer "
            f"true. If the amount came from a Form 1098 entry, change it "
            f"there."),
        whole_return=True,
    ),
)


_SCOPED_REFUSALS: tuple[ScopedRefusal, ...] = (
    _DEPRECIATION_SHAPE_REFUSALS + _DEPRECIATION_RESOLVER_REFUSALS
    + _DEPRECIATION_CONVENTION_REFUSALS + _DEPRECIATION_FORM_TRIGGER_REFUSALS
    + _PASSIVE_LOSS_REFUSALS + _SCHEDULE_E_PRINT_REFUSALS
    + _FORM_3115_REFUSALS + _DIRECT_DEPOSIT_REFUSALS
    + _DEPRECIATION_AUDIT_REFUSALS + _TAX_EXEMPT_INTEREST_REFUSALS
    + _EIC_REFUSALS
    + _WORK_AUTHORIZATION_REFUSALS
    + _FOREIGN_ACCOUNT_REFUSALS
    + _FOREIGN_TRUST_REFUSALS
    + _SECTION_1231_REFUSALS
    + _K1_ANSWER_REFUSALS
    + _FORM_1062_REFUSALS
    + _PREMIUM_CREDIT_REFUSALS
    + _STATE_REFUND_REFUSALS
    + _OPPORTUNITY_FUND_REFUSALS
    + _PARTICIPATION_REFUSALS
    + _SPECIAL_RATE_REFUSALS
    + _ITEMIZED_DEDUCTION_REFUSALS
    + _MORTGAGE_INSURANCE_REFUSALS
)


def enforce_scoped_refusals(
        subject, stage: str, *, single_activity: bool = False) -> None:
    """Raise the first registered refusal of ``stage`` whose predicate finds
    offending items in ``subject`` (the raw YAML mapping for "parse", the
    Scenario otherwise). Tuple position is error precedence.

    ``single_activity`` is for the depreciation resolver, which runs the
    ledger over the one activity it was handed: `whole_return` entries are
    skipped there."""
    if stage not in SCOPED_REFUSAL_STAGES:
        raise ValueError(
            f"Unknown scoped-refusal stage {stage!r}; expected one of "
            f"{SCOPED_REFUSAL_STAGES}.")
    for refusal in _SCOPED_REFUSALS:
        if refusal.stage != stage:
            continue
        if single_activity and refusal.whole_return:
            continue
        offenders = refusal.offenders(subject)
        if offenders:
            raise refusal.exception(refusal.message(offenders))


_FORM_3115_REFUSAL_NAMES: frozenset[str] = frozenset(
    r.name for r in _FORM_3115_REFUSALS)


def enforce_form_3115_refusals(scenario: Scenario) -> None:
    """Run only the Form 3115 load-stage entries of the ledger. For the emit
    path, which may be handed a Scenario that never passed the loader or the
    compute entry: the application is refused before any PDF is written."""
    for refusal in _SCOPED_REFUSALS:
        if (refusal.stage != "load"
                or refusal.name not in _FORM_3115_REFUSAL_NAMES):
            continue
        offenders = refusal.offenders(scenario)
        if offenders:
            raise refusal.exception(refusal.message(offenders))


_DIRECT_DEPOSIT_REFUSAL_NAMES: frozenset[str] = frozenset(
    r.name for r in _DIRECT_DEPOSIT_REFUSALS)


@dataclass(frozen=True)
class _ConfigOnly:
    """A scenario-shaped view holding only a config."""
    config: object


def refund_direct_deposit(config) -> tuple[str, str, str] | None:
    """``(routing number, account number, account type)`` when the config
    states direct deposit, else None.

    The one read path for the three fields. It runs their load-stage ledger
    entries first, so a caller that bypassed the loader still cannot print
    an incomplete or malformed set."""
    subject = _ConfigOnly(config)
    for refusal in _SCOPED_REFUSALS:
        if (refusal.stage != "load"
                or refusal.name not in _DIRECT_DEPOSIT_REFUSAL_NAMES):
            continue
        offenders = refusal.offenders(subject)
        if offenders:
            raise refusal.exception(refusal.message(offenders))
    stated = _direct_deposit_fields(subject)
    if stated["refund_routing_number"] is None:
        return None
    return tuple(stated[name] for name in DIRECT_DEPOSIT_FIELDS)


def enforce_named_refusal(name: str, subject) -> None:
    """Ask the one registered refusal ``name`` about ``subject`` and raise it
    if its predicate finds offenders. For a question only one entry point
    can pose, whose subject is not the Scenario the stage passes carry."""
    for refusal in _SCOPED_REFUSALS:
        if refusal.name == name:
            offenders = refusal.offenders(subject)
            if offenders:
                raise refusal.exception(refusal.message(offenders))
            return
    raise KeyError(f"No scoped refusal named {name!r} is registered.")


def raise_scoped_refusal(name: str, offenders: Sequence) -> None:
    """Raise the registered refusal ``name`` for ``offenders`` directly.

    For code that must stay fail-closed when reached without the ledger
    having run (a direct call that bypassed the loader and the orchestrator):
    it raises the ledger's own exception and text, so the registry remains
    the single owner of the refusal."""
    for refusal in _SCOPED_REFUSALS:
        if refusal.name == name:
            raise refusal.exception(refusal.message(offenders))
    raise KeyError(f"No scoped refusal named {name!r} is registered.")
