"""The refusal ledger: field-less, scenario-triggered refusals.

A sibling species to the config-field ``Attestation`` registry. An entry has
no ``TaxReturnConfig`` field, so it taxes no scenario at load; it fires only
when its own predicate finds offending items in the scenario.

``FIRING_PROOFS`` is the mechanical form of U-1 for this registry: every
registered refusal names the test that makes it fire, and an entry without a
proof (or naming a test that does not exist) fails the suite.
"""

import dataclasses
import importlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import attestations
from tenforty.attestations import (
    ScopedRefusal,
    _ATTESTATIONS,
    enforce_scoped_refusals,
)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.helpers import (
    SPREADSHEETS_DIR, make_simple_scenario, scope_out_attestation_defaults,
)

# refusal name -> "tests.module::Class::test_method" that makes it fire.
FIRING_PROOFS: dict[str, str] = {
    "charitable_gift_kinds_unanswered":
        "tests.test_charitable_limits::QuestionTests::test_unanswered",
    "charitable_gifts_not_all_cash":
        "tests.test_charitable_limits::QuestionTests::test_not_all_cash",
    "charitable_2021_election_unanswered":
        "tests.test_charitable_limits::QuestionTests::test_the_election_when_it_matters",
    "charitable_2021_election_wrong_year":
        "tests.test_charitable_limits::QuestionTests::test_the_election_belongs_to_2021",
    "california_gift_kinds_unanswered":
        "tests.test_ca_gift_limit::QuestionTests::test_unanswered_refuses_the_california_return_only",
    "california_gifts_not_all_cash":
        "tests.test_ca_gift_limit::QuestionTests::test_not_all_cash_is_refused_for_california",
    "negative_mortgage_insurance_premium":
        "tests.test_mortgage_insurance::QuestionTests::test_a_negative_premium",
    "mortgage_insurance_premiums_not_in_block":
        "tests.test_mortgage_insurance::QuestionTests::test_1098_premiums_left_out_of_the_block",
    "mortgage_insurance_premiums_not_deductible_this_year":
        "tests.test_mortgage_insurance::QuestionTests::test_block_premiums_in_a_year_without_the_deduction",
    "mortgage_insurance_premiums_unanswered":
        "tests.test_mortgage_insurance::QuestionTests::test_unanswered",
    "mortgage_insurance_premiums_not_qualifying":
        "tests.test_mortgage_insurance::QuestionTests::test_not_qualifying",
    "foreign_accounts_not_supported":
        "tests.test_ignored_answers::ForeignAccountTests::test_yes_refuses_a_return_built_in_code",
    "foreign_trust_answer_unusable":
        "tests.test_foreign_trust_question::LoadTests::test_only_true_or_false_is_an_answer",
    "foreign_trust_not_answered":
        "tests.test_foreign_trust_question::LoadTests::test_no_answer_refuses_to_compute_and_quotes_the_form",
    "foreign_trust_not_supported":
        "tests.test_foreign_trust_question::LoadTests::test_yes_refuses",
    "section_1231_answers_conflict":
        "tests.test_form_1062_question::Section1231ConflictTests::test_the_two_answers_conflict",
    "more_than_four_k1s":
        "tests.test_ignored_answers::MoreThanFourK1sTests::test_five_refuse_whatever_the_answer",
    "section_179_answers_conflict":
        "tests.test_ignored_answers::Section179Tests::test_yes_with_an_amount_names_the_conflict",
    "self_employment_answers_conflict":
        "tests.test_ignored_answers::SelfEmploymentTests::test_yes_with_an_amount_names_the_conflict",
    "active_k1_passive_carryforward":
        "tests.test_ignored_answers::PassiveCarryforwardTests::test_an_active_k1_with_one_is_refused",
    "form_1062_election_not_ruled_out":
        "tests.test_form_1062_question::Form1062Tests::test_each_possible_farmland_gain_asks",
    "work_authorization_answer_unusable":
        "tests.test_work_authorization_question::LoadTests::test_an_answer_before_2026_refuses",
    "itemized_deduction_limitation":
        "tests.test_itemized_rules_2026::ItemizedLimitationTests::test_it_fires_from_a_loaded_return",
    "nonitemizer_gift_exceeds_itemized_gifts":
        "tests.test_itemized_rules_2026::GiftLargerThanItemizedGiftsTests::test_it_fires_from_a_loaded_return",
    "nonitemizer_gift_not_stated":
        "tests.test_itemized_rules_2026::GiftNotStatedTests::test_it_fires_from_a_loaded_return",
    "charitable_carryover_not_modeled":
        "tests.test_itemized_rules_2026::GiftFloorTests::test_the_refusal_fires_from_a_loaded_return",
    "declines_eic_wrong_year":
        "tests.test_eic_2026_refusal::OtherYearsTests::test_the_answer_refuses_at_load_in_another_year",
    "ptc_answer_wrong_year":
        "tests.test_f8962_2026_rules::EarlierYearsAreNotAskedTests::test_an_answer_refuses_at_load_before_its_first_year",
    "ptc_below_poverty_line":
        "tests.test_f8962_2026_rules::PovertyLineQuestionTests::test_unanswered_refuses_from_a_loaded_return",
    "ptc_income_based_enrollment":
        "tests.test_f8962_2026_rules::EnrollmentQuestionTests::test_unanswered_refuses_from_a_loaded_return",
    "prior_year_salt_cap_answer_wrong_year":
        "tests.test_state_refund_salt_phase_down::AnswerBeforeTheQuestionTests::test_any_answer_refuses_at_load",
    "prior_year_salt_cap_reduced":
        "tests.test_state_refund_salt_phase_down::RefusalTests::test_unanswered_refuses_from_a_loaded_return",
    "opportunity_fund_answer_unusable":
        "tests.test_sch_d_questions::OpportunityFundTests::test_a_quoted_answer_refuses",
    "opportunity_fund_disposition":
        "tests.test_sch_d_questions::OpportunityFundTests::test_yes_refuses_at_load_and_at_compute",
    "schedule_c_participation_unanswered":
        "tests.test_material_participation::ScheduleCTests::test_an_unanswered_business_does_not_print",
    "schedule_c_loss_participation_unanswered":
        "tests.test_material_participation::ScheduleCTests::test_an_unanswered_loss_refuses_at_compute",
    "qbi_minimum_participation_unanswered":
        "tests.test_qbi_minimum_deduction::WholeReturnTests::test_an_unanswered_schedule_c_refuses",
    "schedule_d_special_rate_gain":
        "tests.test_special_rate_sales::SpecialRateSaleTests::test_a_whole_return_refuses_every_year",
    "fund_section_1202_gain":
        "tests.test_special_rate_fund_and_k1_gains::AmountTests::test_section_1202_gain_refuses_even_when_losses_exceed_it",
    "special_rate_gain_unanswered":
        "tests.test_special_rate_fund_and_k1_gains::QuestionTests::test_an_unanswered_fund_gain_refuses_every_year",
    "special_rate_amount_unusable":
        "tests.test_special_rate_fund_and_k1_gains::LoadTests::test_an_unusable_amount_refuses_naming_field_and_source",
    "schedule_c_not_materially_participating":
        "tests.test_material_participation::ScheduleCTests::test_no_refuses_at_load_in_every_year",
    "form_1095a_tax_exempt_interest":
        "tests.test_tax_exempt_interest::Form1095AFieldRefusalTests::test_a_nonzero_amount_refuses_at_load",
    "invalid_tax_exempt_interest":
        "tests.test_tax_exempt_interest::AmountRefusalTests::test_a_bad_amount_refuses_at_load_naming_field_and_payer",
    "top_level_asset_list":
        "tests.test_asset_nest_loading::TopLevelAssetListRefusalTests::test_top_level_list_refuses_with_migration_pointer",
    "stated_convention":
        "tests.test_asset_nest_loading::StatedConventionRefusalTests::test_asset_carrying_convention_refuses",
    "unknown_recovery_class":
        "tests.test_asset_nest_loading::UnknownRecoveryClassRefusalTests::test_class_outside_the_supported_eight_refuses",
    "negative_asset_amount":
        "tests.test_asset_nest_loading::NegativeAssetAmountRefusalTests::test_negative_basis_refuses",
    "negative_stated_depreciation":
        "tests.test_asset_nest_loading::NegativeStatedDepreciationRefusalTests::test_negative_rental_depreciation_refuses",
    "asset_disposed":
        "tests.test_asset_nest_loading::DisposedRefusalTests::test_disposed_asset_refuses_naming_partial_dispositions",
    "history_field_on_real_property":
        "tests.test_asset_nest_loading::HistoryFieldOnRealPropertyRefusalTests::test_real_property_carrying_the_field_refuses",
    "bonus_or_section_179_history":
        "tests.test_asset_nest_loading::BonusHistoryRefusalTests::test_personal_property_without_true_history_field_refuses",
    "missing_prior_depreciation":
        "tests.test_asset_nest_loading::MissingPriorDepreciationRefusalTests::test_prior_year_asset_without_prior_depreciation_refuses",
    "missing_prior_year_convention":
        "tests.test_stated_prior_convention::MissingPriorYearConventionTests::test_prior_year_personal_asset_without_a_convention_refuses",
    "invalid_stated_convention":
        "tests.test_stated_prior_convention::InvalidStatedConventionTests::test_mid_quarter_without_its_quarter_refuses",
    "dual_source_depreciation":
        "tests.test_asset_nest_loading::DualSourceRefusalTests::test_assets_and_stated_scalar_on_one_activity_refuse",
    "unacknowledged_stated_depreciation":
        "tests.test_asset_nest_loading::UnacknowledgedStatedFigureRefusalTests::test_stated_scalar_without_acknowledgment_refuses",
    "override_outside_asset_mode":
        "tests.test_asset_nest_loading::OverrideOutsideAssetModeRefusalTests::test_override_on_an_activity_with_no_assets_refuses",
    "unacknowledged_depreciation_override":
        "tests.test_asset_nest_loading::UnacknowledgedOverrideRefusalTests::test_override_without_acknowledgment_refuses",
    "more_than_three_rental_properties":
        "tests.test_asset_nest_loading::FourthRentalRefusalTests::test_a_fourth_rental_refuses_naming_its_recon_key",
    "asset_placed_after_return_year":
        "tests.test_depreciation_resolver::AssetPlacedAfterReturnYearTests::test_ledger_fires_and_twin_in_the_return_year_is_silent",
    "prior_depreciation_mismatch":
        "tests.test_depreciation_resolver::PriorDepreciationReconciliationTests::test_ledger_fires_on_a_scenario_with_a_mismatched_prior",
    "stale_depreciation_override":
        "tests.test_depreciation_resolver::ValuePinnedOverrideTests::test_ledger_fires_on_a_stale_override",
    "override_with_current_year_placement":
        "tests.test_depreciation_resolver::ValuePinnedOverrideTests::test_ledger_fires_on_override_with_current_year_placement",
    "unverifiable_mid_quarter_test":
        "tests.test_mid_quarter_convention::StatedModeInteractionTests::test_fires_in_exactly_that_shape",
    "unacknowledged_listed_property":
        "tests.test_listed_property_acknowledgment::ListedPropertyAcknowledgmentTests::test_personal_property_without_the_acknowledgment_refuses",
    "material_participation_with_rental_real_estate":
        "tests.test_material_participation_rental::RefusalTests::test_a_loss_or_income_refuses_in_every_year",
    "material_participation_with_other_rental":
        "tests.test_material_participation_rental::RefusalTests::test_a_loss_or_income_refuses_in_every_year",
    "passive_activity_answer_unusable":
        "tests.test_active_participation::LoadTests::test_an_unusable_answer_refuses",
    "real_estate_professional_not_modeled":
        "tests.test_real_estate_professional::ComputeTests::test_yes_refuses_even_without_a_loss",
    "real_estate_professional_unanswered":
        "tests.test_real_estate_professional::ComputeTests::test_unanswered_refuses_when_the_income_covers_a_loss",
    "form_8582_real_estate_professional_unanswered":
        "tests.test_real_estate_professional::FormTests::test_it_is_asked_before_form_8582_prints",
    "rental_income_maybe_not_passive":
        "tests.test_recharacterized_rental_income::RefusalTests::test_a_profit_beside_another_rentals_loss",
    "active_participation_unanswered":
        "tests.test_active_participation::ComputeTests::test_unanswered_refuses_by_name_before_any_figure",
    "form_8582_participation_unanswered":
        "tests.test_active_participation::PrintTests::test_an_answer_that_only_picks_the_list_is_asked_at_print",
    "passive_loss_allowance_unknown_magi":
        "tests.test_passive_loss_limitation_refusal::UnknownMagiRefusalTests::test_emit_refuses_a_results_dict_without_magi",
    "passive_loss_limitation_not_applied":
        "tests.test_passive_loss_limitation_refusal::LimitationBindsRefusalTests::test_suspended_rental_loss_refuses_and_allowed_twin_computes",
    "sch_e_line_27_prior_year_unallowed_loss":
        "tests.test_sch_e_totals_and_line_27::Line27YesRefusalTests::test_nonpassive_k1_carryforward_refuses_the_emit",
    "form_3115_not_a_mapping":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_not_a_mapping",
    "form_3115_unknown_key":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_unknown_key",
    "form_3115_missing_key":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_missing_key",
    "form_3115_year_of_change_mismatch":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_year_of_change_mismatch",
    "form_3115_change_number_unsupported":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_change_number_unsupported",
    "form_3115_tax_year_dates":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_tax_year_dates",
    "form_3115_applicant_type_unsupported":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_applicant_type_unsupported",
    "form_3115_type_of_change_unsupported":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_type_of_change_unsupported",
    "form_3115_joint_filer_unsupported":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_joint_filer_unsupported",
    "form_3115_applicant_identity_missing":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_applicant_identity_missing",
    "form_3115_contact_missing":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_contact_missing",
    "form_3115_business_activity_code_malformed":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_business_activity_code_malformed",
    "form_3115_one_year_election_ineligible":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_one_year_election_ineligible",
    "form_3115_no_assets":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_no_assets",
    "form_3115_asset_field_blank":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_asset_field_blank",
    "form_3115_asset_account_unknown":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_asset_account_unknown",
    "form_3115_asset_amount_negative":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_asset_amount_negative",
    "form_3115_amount_not_cent_exact":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_amount_not_cent_exact",
    "form_3115_answer_not_boolean":
        "tests.test_f3115_emit::NonBooleanAnswerTests::test_emit_refuses_non_boolean_answers",
    "form_3115_correspondence_by_fax_or_email":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_correspondence_by_fax_or_email",
    "form_3115_eligibility_rules_restrict":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_eligibility_rules_restrict",
    "form_3115_information_incomplete":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_information_incomplete",
    "form_3115_final_year_of_trade_or_business":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_final_year_of_trade_or_business",
    "form_3115_section_381_principal_method":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_section_381_principal_method",
    "form_3115_under_examination":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_under_examination",
    "form_3115_no_audit_protection":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_no_audit_protection",
    "form_3115_before_appeals_or_court":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_before_appeals_or_court",
    "form_3115_prior_change_within_five_years":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_prior_change_within_five_years",
    "form_3115_pending_request":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_pending_request",
    "form_3115_overall_method_change":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_overall_method_change",
    "form_3115_cut_off_basis":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_cut_off_basis",
    "form_3115_prior_adjustment_remaining":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_prior_adjustment_remaining",
    "form_3115_related_party_adjustment":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_related_party_adjustment",
    "form_3115_cladr":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_cladr",
    "form_3115_depreciation_capitalized":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_depreciation_capitalized",
    "form_3115_depreciation_election":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_depreciation_election",
    "form_3115_public_utility_property":
        "tests.test_f3115_scenario::RefusalFiringTests::test_fires_form_3115_public_utility_property",
    "form_3115_in_amendment_packet":
        "tests.test_f3115_emit::AmendmentPacketRefusalTests::test_amended_scenario_with_the_block_refuses",
    "direct_deposit_incomplete":
        "tests.test_direct_deposit::LoadRefusalTests::test_a_partial_set_refuses_naming_what_is_missing",
    "direct_deposit_routing_number_invalid":
        "tests.test_direct_deposit::LoadRefusalTests::test_routing_number_must_be_nine_digits_passing_the_checksum",
    "direct_deposit_account_number_invalid":
        "tests.test_direct_deposit::LoadRefusalTests::test_account_number_must_be_four_to_seventeen_digits",
    "direct_deposit_account_type_invalid":
        "tests.test_direct_deposit::LoadRefusalTests::test_account_type_must_be_checking_or_savings",
    "direct_deposit_in_amendment_packet":
        "tests.test_direct_deposit::AmendmentPacketRefusalTests::test_fields_on_either_scenario_refuse",
    "contributions_changed_in_amendment_packet":
        "tests.test_amendment_packet_emit::AmendedContributionTests::test_a_changed_gift_is_refused_before_anything_is_written",
    "depreciation_audit_unbuildable":
        "tests.test_depreciation_audit_refusal::UnbuildableRefusalTests::test_mirror_mismatch_fires",
}

# The config-field registry as it stood before the ledger was added. A literal,
# not derived from the registry, so the pin cannot become a tautology.
_CONFIG_FIELD_ATTESTATIONS_BEFORE_LEDGER = [
    "has_foreign_accounts",
    "acknowledges_sch_a_sales_tax_unsupported",
    "acknowledges_qbi_below_threshold",
    "acknowledges_no_more_than_four_k1s",
    "acknowledges_unlimited_at_risk",
    "basis_tracked_externally",
    "acknowledges_no_section_1231_gain",
    "acknowledges_no_section_179",
    "acknowledges_no_partnership_se_earnings",
    "acknowledges_no_k1_credits",
    "acknowledges_form_7203_attached_separately",
    "acknowledges_sch_c_all_investment_at_risk",
    "acknowledges_no_estate_trust_k1",
    "prior_year_itemized",
    "acknowledges_no_wash_sale_adjustments",
    "acknowledges_no_other_basis_adjustments",
    "acknowledges_no_28_rate_gain",
    "acknowledges_no_unrecaptured_section_1250",
    "acknowledges_no_1120s_schedule_l_needed",
    "acknowledges_no_1120s_schedule_m_needed",
    "acknowledges_constant_shareholder_ownership",
    "acknowledges_no_section_1375_tax",
    "acknowledges_no_section_1374_tax",
    "acknowledges_cogs_aggregate_only",
    "acknowledges_officer_comp_aggregate_only",
    "acknowledges_no_elective_payment_election",
    "acknowledges_no_540nr_filing",
    "acknowledges_no_ca_amt_preferences",
    "acknowledges_no_ca_nol_carryover",
    "acknowledges_no_ca_depreciation_divergence",
    "acknowledges_no_ca_ira_basis_divergence",
    "acknowledges_no_ca_rdp_status",
    "acknowledges_no_excess_business_loss_carryover",
    "acknowledges_no_1031_personal_property_divergence",
    "acknowledges_no_ic_worker_reclassification",
    "acknowledges_no_other_state_tax_credit",
    "acknowledges_no_railroad_retirement_benefits",
    "acknowledges_no_paid_family_leave_benefits",
    "acknowledges_no_capital_loss_carryforward",
    "acknowledges_no_federal_amt",
]


def _synthetic(name: str, stage: str, exception=ValueError) -> ScopedRefusal:
    """A refusal that fires on any scenario carrying a W-2, naming the
    employers it found."""
    return ScopedRefusal(
        name=name,
        stage=stage,
        offenders=lambda subject: [w.employer for w in subject.w2s],
        message=lambda offenders: (
            f"synthetic refusal {name} fired for {', '.join(offenders)}"),
        exception=exception,
    )


def _minimal_yaml(tmp: Path) -> Path:
    cfg = {
        "year": 2025, "filing_status": "single", "birthdate": "1980-01-01",
        "state": "CA", "first_name": "Test", "last_name": "Filer",
        "ssn": "000-00-0000", "has_foreign_accounts": False,
        "prior_year_itemized": False,
        **scope_out_attestation_defaults(),
    }
    data = {
        "config": cfg,
        "w2s": [{
            "employer": "Example Employer", "wages": 50_000.0,
            "federal_tax_withheld": 5_000.0, "ss_wages": 50_000.0,
            "ss_tax_withheld": 3_100.0, "medicare_wages": 50_000.0,
            "medicare_tax_withheld": 725.0,
        }],
    }
    path = tmp / "scenario.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


class ScopedRefusalDispatchTests(unittest.TestCase):
    def test_fires_at_its_own_stage_with_its_message(self):
        entry = _synthetic("synthetic_load", "load")
        scenario = make_simple_scenario()
        with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
            with self.assertRaises(ValueError) as cm:
                enforce_scoped_refusals(scenario, "load")
        self.assertEqual(
            str(cm.exception),
            "synthetic refusal synthetic_load fired for "
            + ", ".join(w.employer for w in scenario.w2s))

    def test_does_not_fire_at_the_other_stage(self):
        entry = _synthetic("synthetic_load", "load")
        scenario = make_simple_scenario()
        with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
            # Positive twin: the same entry on the same scenario DOES fire at
            # its own stage, so the silence below is reachable negative space.
            with self.assertRaises(ValueError):
                enforce_scoped_refusals(scenario, "load")
            enforce_scoped_refusals(scenario, "compute")

    def test_silent_when_predicate_finds_nothing(self):
        entry = _synthetic("synthetic_load", "load")
        scenario = make_simple_scenario()
        with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
            with self.assertRaises(ValueError):
                enforce_scoped_refusals(scenario, "load")
            scenario.w2s = []
            enforce_scoped_refusals(scenario, "load")

    def test_raises_the_entrys_own_exception_type(self):
        entry = _synthetic(
            "synthetic_compute", "compute", exception=NotImplementedError)
        scenario = make_simple_scenario()
        with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
            with self.assertRaisesRegex(
                    NotImplementedError, "synthetic refusal synthetic_compute"):
                enforce_scoped_refusals(scenario, "compute")

    def test_unknown_stage_is_refused(self):
        with self.assertRaisesRegex(ValueError, "stage"):
            enforce_scoped_refusals(make_simple_scenario(), "render")

    def test_entry_with_unknown_stage_cannot_be_constructed(self):
        with self.assertRaisesRegex(ValueError, "stage"):
            _synthetic("bad_stage", "render")


class ScopedRefusalWiringTests(unittest.TestCase):
    """The loader and the orchestrator actually call the ledger."""

    def test_load_scenario_enforces_load_stage(self):
        entry = _synthetic("synthetic_load", "load")
        with tempfile.TemporaryDirectory() as tmp:
            path = _minimal_yaml(Path(tmp))
            load_scenario(path)  # twin: loads with the ledger as registered
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                with self.assertRaisesRegex(
                        ValueError, "synthetic refusal synthetic_load"):
                    load_scenario(path)

    def test_load_scenario_enforces_parse_stage_on_the_raw_mapping(self):
        entry = ScopedRefusal(
            name="synthetic_parse",
            stage="parse",
            offenders=lambda raw: sorted(k for k in raw if k == "w2s"),
            message=lambda offenders: (
                f"synthetic parse refusal fired for {offenders}"),
            exception=ValueError,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = _minimal_yaml(Path(tmp))
            load_scenario(path)
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                with self.assertRaisesRegex(
                        ValueError, r"synthetic parse refusal fired for \['w2s'\]"):
                    load_scenario(path)

    def test_load_scenario_does_not_enforce_compute_stage(self):
        entry = _synthetic("synthetic_compute", "compute")
        with tempfile.TemporaryDirectory() as tmp:
            path = _minimal_yaml(Path(tmp))
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                scenario = load_scenario(path)
                # Twin: the entry is live and would fire at compute.
                with self.assertRaises(ValueError):
                    enforce_scoped_refusals(scenario, "compute")

    def _orchestrator(self, tmp: str) -> ReturnOrchestrator:
        return ReturnOrchestrator(
            spreadsheets_dir=SPREADSHEETS_DIR, work_dir=Path(tmp))

    def test_compute_federal_enforces_compute_stage(self):
        entry = _synthetic(
            "synthetic_compute", "compute", exception=NotImplementedError)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                with self.assertRaisesRegex(
                        NotImplementedError,
                        "synthetic refusal synthetic_compute"):
                    self._orchestrator(tmp).compute_federal(
                        make_simple_scenario())

    def test_compute_federal_enforces_load_stage_for_programmatic_scenarios(self):
        """A Scenario built in code never passed through load_scenario, so
        compute re-checks the load-stage entries rather than trusting that
        the loader ran."""
        entry = _synthetic("synthetic_load", "load")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                with self.assertRaisesRegex(
                        ValueError, "synthetic refusal synthetic_load"):
                    self._orchestrator(tmp).compute_federal(
                        make_simple_scenario())

    def test_effective_scenario_rerun_enforces_the_ledger(self):
        """The S-corp path re-runs compute-time gates on the effective
        scenario (with synthesized K-1s); the ledger rides along."""
        from tests._scorp_fixtures import _make_v1_scenario
        scenario = _make_v1_scenario()
        seen: list[tuple[int, str]] = []
        real = attestations.enforce_scoped_refusals

        def spy(subject, stage):
            seen.append((len(subject.schedule_k1s), stage))
            return real(subject, stage)

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch(
                    "tenforty.orchestrator.enforce_scoped_refusals", spy):
                effective, _ = self._orchestrator(
                    tmp)._build_effective_scenario(scenario)
        self.assertGreater(
            len(effective.schedule_k1s), len(scenario.schedule_k1s))
        self.assertIn((len(effective.schedule_k1s), "compute"), seen)


class SCorpPathLoadStageRecheckTests(unittest.TestCase):
    """On the S-corp path the effective scenario gains synthesized K-1s
    AFTER the original scenario was checked. The LOAD-stage entries must be
    re-run on that effective scenario too, not only the compute-stage ones."""

    def test_load_stage_entry_fires_on_the_effective_scenario_only(self):
        from tests._scorp_fixtures import _make_v1_scenario
        scenario = _make_v1_scenario()
        self.assertEqual(scenario.schedule_k1s, [])
        entry = ScopedRefusal(
            name="synthetic_load_k1",
            stage="load",
            offenders=lambda subject: [
                k.entity_name for k in subject.schedule_k1s],
            message=lambda offenders: (
                f"synthetic load refusal saw K-1s: {offenders}"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            orchestrator = ReturnOrchestrator(
                spreadsheets_dir=SPREADSHEETS_DIR, work_dir=Path(tmp))
            with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
                # Silent on the scenario as given: it has no K-1 yet.
                enforce_scoped_refusals(scenario, "load")
                # Fires once the corporate pipeline has added one -- which
                # only a load-stage run over the EFFECTIVE scenario can see.
                with self.assertRaisesRegex(
                        ValueError, "synthetic load refusal saw K-1s"):
                    orchestrator._build_effective_scenario(scenario)


class ScopedRefusalRegistryTests(unittest.TestCase):
    def test_registered_names(self):
        # A literal, in precedence order: tuple position is which refusal a
        # multi-violation scenario reports.
        self.assertEqual(
            [r.name for r in attestations._SCOPED_REFUSALS], [
                "top_level_asset_list",
                "stated_convention",
                "unknown_recovery_class",
                "negative_asset_amount",
                "negative_stated_depreciation",
                "asset_disposed",
                "history_field_on_real_property",
                "bonus_or_section_179_history",
                "missing_prior_depreciation",
                "missing_prior_year_convention",
                "invalid_stated_convention",
                "dual_source_depreciation",
                "unacknowledged_stated_depreciation",
                "override_outside_asset_mode",
                "unacknowledged_depreciation_override",
                "more_than_three_rental_properties",
                "asset_placed_after_return_year",
                "prior_depreciation_mismatch",
                "stale_depreciation_override",
                "override_with_current_year_placement",
                "unverifiable_mid_quarter_test",
                "unacknowledged_listed_property",
                "material_participation_with_rental_real_estate",
                "material_participation_with_other_rental",
                "passive_activity_answer_unusable",
                "real_estate_professional_not_modeled",
                "passive_loss_allowance_unknown_magi",
                "rental_income_maybe_not_passive",
                "active_participation_unanswered",
                "form_8582_participation_unanswered",
                "real_estate_professional_unanswered",
                "form_8582_real_estate_professional_unanswered",
                "passive_loss_limitation_not_applied",
                "sch_e_line_27_prior_year_unallowed_loss",
                "form_3115_not_a_mapping",
                "form_3115_unknown_key",
                "form_3115_missing_key",
                "form_3115_answer_not_boolean",
                "form_3115_year_of_change_mismatch",
                "form_3115_change_number_unsupported",
                "form_3115_tax_year_dates",
                "form_3115_applicant_type_unsupported",
                "form_3115_type_of_change_unsupported",
                "form_3115_joint_filer_unsupported",
                "form_3115_applicant_identity_missing",
                "form_3115_contact_missing",
                "form_3115_business_activity_code_malformed",
                "form_3115_amount_not_cent_exact",
                "form_3115_one_year_election_ineligible",
                "form_3115_no_assets",
                "form_3115_asset_field_blank",
                "form_3115_asset_account_unknown",
                "form_3115_asset_amount_negative",
                "form_3115_correspondence_by_fax_or_email",
                "form_3115_eligibility_rules_restrict",
                "form_3115_information_incomplete",
                "form_3115_final_year_of_trade_or_business",
                "form_3115_section_381_principal_method",
                "form_3115_under_examination",
                "form_3115_no_audit_protection",
                "form_3115_before_appeals_or_court",
                "form_3115_prior_change_within_five_years",
                "form_3115_pending_request",
                "form_3115_overall_method_change",
                "form_3115_cut_off_basis",
                "form_3115_prior_adjustment_remaining",
                "form_3115_related_party_adjustment",
                "form_3115_cladr",
                "form_3115_depreciation_capitalized",
                "form_3115_depreciation_election",
                "form_3115_public_utility_property",
                "form_3115_in_amendment_packet",
                "direct_deposit_incomplete",
                "direct_deposit_routing_number_invalid",
                "direct_deposit_account_number_invalid",
                "direct_deposit_account_type_invalid",
                "direct_deposit_in_amendment_packet",
                "contributions_changed_in_amendment_packet",
                "depreciation_audit_unbuildable",
                "form_1095a_tax_exempt_interest",
                "invalid_tax_exempt_interest",
                "declines_eic_wrong_year",
                "work_authorization_answer_unusable",
                "foreign_accounts_not_supported",
                "foreign_trust_answer_unusable",
                "foreign_trust_not_answered",
                "foreign_trust_not_supported",
                "section_1231_answers_conflict",
                "more_than_four_k1s",
                "section_179_answers_conflict",
                "active_k1_passive_carryforward",
                "self_employment_answers_conflict",
                "form_1062_election_not_ruled_out",
                "ptc_answer_wrong_year",
                "ptc_below_poverty_line",
                "ptc_income_based_enrollment",
                "prior_year_salt_cap_answer_wrong_year",
                "prior_year_salt_cap_reduced",
                "opportunity_fund_answer_unusable",
                "opportunity_fund_disposition",
                "schedule_c_not_materially_participating",
                "schedule_c_participation_unanswered",
                "schedule_c_loss_participation_unanswered",
                "qbi_minimum_participation_unanswered",
                "schedule_d_special_rate_gain",
                "fund_section_1202_gain",
                "special_rate_gain_unanswered",
                "special_rate_amount_unusable",
                "charitable_carryover_not_modeled",
                "charitable_gift_kinds_unanswered",
                "charitable_gifts_not_all_cash",
                "charitable_2021_election_unanswered",
                "charitable_2021_election_wrong_year",
                "california_gift_kinds_unanswered",
                "california_gifts_not_all_cash",
                "nonitemizer_gift_exceeds_itemized_gifts",
                "nonitemizer_gift_not_stated",
                "itemized_deduction_limitation",
                "negative_mortgage_insurance_premium",
                "mortgage_insurance_premiums_not_in_block",
                "mortgage_insurance_premiums_not_deductible_this_year",
                "mortgage_insurance_premiums_unanswered",
                "mortgage_insurance_premiums_not_qualifying",
            ])

    def test_whole_return_entries_are_exactly_the_return_wide_ones(self):
        self.assertEqual(
            [r.name for r in attestations._SCOPED_REFUSALS if r.whole_return],
            ["unverifiable_mid_quarter_test",
             "unacknowledged_listed_property",
             "material_participation_with_rental_real_estate",
             "material_participation_with_other_rental",
             "passive_activity_answer_unusable",
             "real_estate_professional_not_modeled",
             "form_8582_participation_unanswered",
             "form_8582_real_estate_professional_unanswered",
             "depreciation_audit_unbuildable",
             "form_1095a_tax_exempt_interest",
             "invalid_tax_exempt_interest",
             "declines_eic_wrong_year",
             "work_authorization_answer_unusable",
             "foreign_accounts_not_supported",
             "foreign_trust_answer_unusable",
             "foreign_trust_not_answered",
             "foreign_trust_not_supported",
             "section_1231_answers_conflict",
             "more_than_four_k1s",
             "section_179_answers_conflict",
             "active_k1_passive_carryforward",
             "self_employment_answers_conflict",
             "form_1062_election_not_ruled_out",
             "ptc_answer_wrong_year",
             "ptc_below_poverty_line",
             "ptc_income_based_enrollment",
             "prior_year_salt_cap_answer_wrong_year",
             "prior_year_salt_cap_reduced",
             "opportunity_fund_answer_unusable",
             "opportunity_fund_disposition",
             "schedule_d_special_rate_gain",
             "fund_section_1202_gain",
             "special_rate_gain_unanswered",
             "special_rate_amount_unusable",
             "charitable_carryover_not_modeled",
             "charitable_gift_kinds_unanswered",
             "charitable_gifts_not_all_cash",
             "charitable_2021_election_unanswered",
             "charitable_2021_election_wrong_year",
             "california_gift_kinds_unanswered",
             "california_gifts_not_all_cash",
             "nonitemizer_gift_exceeds_itemized_gifts",
             "nonitemizer_gift_not_stated",
             "itemized_deduction_limitation",
             "negative_mortgage_insurance_premium",
             "mortgage_insurance_premiums_not_in_block",
             "mortgage_insurance_premiums_not_deductible_this_year",
             "mortgage_insurance_premiums_unanswered",
             "mortgage_insurance_premiums_not_qualifying"])

    def test_names_are_unique(self):
        names = [r.name for r in attestations._SCOPED_REFUSALS]
        self.assertEqual(len(names), len(set(names)))

    def test_every_refusal_has_a_firing_proof(self):
        registered = {r.name for r in attestations._SCOPED_REFUSALS}
        self.assertEqual(
            registered - set(FIRING_PROOFS), set(),
            "refusal(s) registered without a firing-proof test")
        self.assertEqual(
            set(FIRING_PROOFS) - registered, set(),
            "firing proof(s) name a refusal that is not registered")

    def test_every_firing_proof_names_a_real_test(self):
        for name, node in FIRING_PROOFS.items():
            with self.subTest(refusal=name):
                module_name, class_name, method_name = node.split("::")
                module = importlib.import_module(module_name)
                cls = getattr(module, class_name)
                self.assertTrue(issubclass(cls, unittest.TestCase))
                self.assertTrue(method_name.startswith("test_"))
                self.assertTrue(callable(getattr(cls, method_name)))

    def test_every_firing_proof_reddens_when_its_refusal_is_neutered(self):
        """A proof that stays green with its refusal switched off proves
        nothing (some other refusal is firing, or the assertion is vacuous).
        Neuter each entry in turn -- its predicate finds nothing -- and
        require the named test to FAIL."""
        registry = attestations._SCOPED_REFUSALS
        for name, node in FIRING_PROOFS.items():
            with self.subTest(refusal=name):
                module_name, class_name, method_name = node.split("::")
                cls = getattr(
                    importlib.import_module(module_name), class_name)
                neutered = tuple(
                    dataclasses.replace(r, offenders=lambda subject: [])
                    if r.name == name else r for r in registry)
                self.assertNotEqual(neutered, registry)
                result = unittest.TestResult()
                with mock.patch.object(
                        attestations, "_SCOPED_REFUSALS", neutered):
                    cls(method_name).run(result)
                self.assertEqual(result.testsRun, 1)
                self.assertFalse(
                    result.wasSuccessful(),
                    f"{node} still passes with {name} neutered")
                # And it passes with the registry intact, so the red above is
                # the neutering, not a broken test.
                intact = unittest.TestResult()
                cls(method_name).run(intact)
                self.assertTrue(intact.wasSuccessful(), intact.failures)

    def test_completeness_gate_fails_an_unproven_entry(self):
        """The gate itself fires: an entry with no proof is caught."""
        entry = _synthetic("synthetic_unproven", "load")
        with mock.patch.object(attestations, "_SCOPED_REFUSALS", (entry,)):
            with self.assertRaisesRegex(
                    AssertionError, "without a firing-proof test"):
                self.test_every_refusal_has_a_firing_proof()

    def test_config_field_registry_is_untouched(self):
        self.assertEqual(
            [a.field for a in _ATTESTATIONS],
            _CONFIG_FIELD_ATTESTATIONS_BEFORE_LEDGER)


if __name__ == "__main__":
    unittest.main()
