"""The answer that signals a problem must stop the California return.

Each California question in the attestation registry has one. It used to change
nothing: the return printed as if the filer had answered the other way.
"""

import dataclasses
import tempfile
import unittest
from pathlib import Path

from tenforty.attestations import _CA_ATTESTATIONS
from tenforty.california_answers import PROBLEM_ANSWERS
from tenforty.ca_divergences import load_catalog
from tenforty.verification import emit_manifest
from tests._ca_fixtures import _make_ca_withholding_scenario, _write_ca_yaml

YEARS = (2021, 2022, 2023, 2024, 2025)

NOL = "acknowledges_no_ca_nol_carryover"
NOL_ROW = "federal-nol-carryover-ca-nol-carryover-differs-in"
DEPRECIATION = "acknowledges_no_ca_depreciation_divergence"
BONUS_ROW = "bonus-depreciation-30-50-100-ca-doesn-t-conform"
IRA = "acknowledges_no_ca_ira_basis_divergence"
IRA_ROW = "federal-ira-basis-may-differ-from-ca-basis-residency-se"
EXCESS_LOSS = "acknowledges_no_excess_business_loss_carryover"
EXCESS_LOSS_ROW = "excess-business-loss-limit-ca-conforms-generally-doesn-t"
WORKER = "acknowledges_no_ic_worker_reclassification"
WORKER_ROW = "ic-reclassified-as-employee-income-prop-22-ab5"
RAILROAD = "acknowledges_no_railroad_retirement_benefits"
FAMILY_LEAVE = "acknowledges_no_paid_family_leave_benefits"

# Nothing the filer can enter makes these returns right.
ALWAYS_REFUSED = (
    "acknowledges_no_540nr_filing",
    "acknowledges_no_ca_amt_preferences",
    "acknowledges_no_ca_rdp_status",
    "acknowledges_no_1031_personal_property_divergence",
    "acknowledges_no_other_state_tax_credit",
)

# question -> (what the filer enters, California AGI on 80,000 of wages)
ENTERED = {
    NOL: ({"divergences": [{"id": NOL_ROW, "amount": 500}]}, 79_500),
    DEPRECIATION: ({"divergences": [
        {"id": BONUS_ROW, "amount": 500, "direction": "add"}]}, 80_500),
    IRA: ({"divergences": [
        {"id": IRA_ROW, "amount": 500, "direction": "sub"}]}, 79_500),
    EXCESS_LOSS: ({"divergences": [
        {"id": EXCESS_LOSS_ROW, "amount": 500, "direction": "add"}]}, 80_500),
    WORKER: ({"divergences": [{"id": WORKER_ROW, "amount": 500}]}, 80_500),
    RAILROAD: ({"rrb_tier_1_2_amount": 500}, 79_500),
    FAMILY_LEAVE: ({"pfl_amount": 500}, 79_500),
}


class _Returns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = emit_manifest._orchestrator(self.tmp / "work")

    def scenario(self, year=2025, **answers):
        base = _make_ca_withholding_scenario()
        return dataclasses.replace(
            base, ca540=None, config=dataclasses.replace(
                base.config, year=year, digital_assets=False, **answers))

    def california(self, scenario, ca540=None):
        path = _write_ca_yaml(
            {"ca540": {"interest_and_penalties": 0, **(ca540 or {})}},
            self.tmp)
        out = self.tmp / "ca"
        with emit_manifest._no_workbook():
            return self.orch.run_full_california_return(scenario, path, out)

    def refusal(self, scenario, ca540=None) -> str:
        with self.assertRaises(NotImplementedError) as caught:
            self.california(scenario, ca540)
        self.assertEqual([], list(self.tmp.glob("ca/*.pdf")))
        return str(caught.exception)


class ProblemAnswerRefusesTests(_Returns):
    def test_every_question_refuses_in_every_year(self):
        for year in YEARS:
            for attestation in _CA_ATTESTATIONS:
                with self.subTest(year=year, field=attestation.field):
                    message = self.refusal(
                        self.scenario(year, **{attestation.field: False}))
                    self.assertIn(f"`{attestation.field}` is false", message)
                    self.assertIn("The federal return is not affected",
                                  message)

    def test_the_good_answers_still_print(self):
        for year in YEARS:
            with self.subTest(year=year):
                results, pdfs = self.california(self.scenario(year))
                self.assertEqual(80_000, results["f540_ca_agi"])
                self.assertIn("f540", pdfs)

    def test_the_federal_return_still_prints(self):
        answers = {a.field: False for a in _CA_ATTESTATIONS}
        with emit_manifest._no_workbook():
            before, _ = self.orch.run_full_return(
                self.scenario(), self.tmp / "fed_before")
            after, pdfs = self.orch.run_full_return(
                self.scenario(**answers), self.tmp / "fed_after")
        self.assertIn("1040", pdfs)
        self.assertEqual(before["total_tax"], after["total_tax"])

    def test_every_problem_is_named_at_once(self):
        message = self.refusal(self.scenario(**{NOL: False, IRA: False}))
        self.assertIn(f"`{NOL}` is false", message)
        self.assertIn(f"`{IRA}` is false", message)
        self.assertNotIn(DEPRECIATION, message)

    def test_the_message_names_the_rows_for_that_year(self):
        new_in_2025 = "168-n-qualified-production-property-100-depreciation"
        self.assertIn(new_in_2025,
                      self.refusal(self.scenario(2025, **{DEPRECIATION: False})))
        self.assertNotIn(new_in_2025,
                         self.refusal(self.scenario(2024, **{DEPRECIATION: False})))


class EnteredAmountPrintsTests(_Returns):
    def test_the_amount_prints_with_the_problem_answer(self):
        for year in YEARS:
            for field, (ca540, agi) in ENTERED.items():
                if (year, field) == (2021, EXCESS_LOSS):
                    # That year's row can only add, so it takes no direction.
                    ca540 = {"divergences": [
                        {"id": EXCESS_LOSS_ROW, "amount": 500}]}
                with self.subTest(year=year, field=field):
                    results, pdfs = self.california(
                        self.scenario(year, **{field: False}), ca540)
                    self.assertEqual(agi, results["f540_ca_agi"])
                    self.assertIn("f540", pdfs)

    def test_a_reviewed_row_prints_with_no_amount(self):
        """A suspended loss carryover: it exists and changes nothing."""
        results, _ = self.california(
            self.scenario(**{NOL: False}), {"reviewed": [NOL_ROW]})
        self.assertEqual(80_000, results["f540_ca_agi"])

    def test_an_unrelated_row_does_not_answer_the_question(self):
        self.refusal(self.scenario(**{NOL: False}), {"divergences": [
            {"id": BONUS_ROW, "amount": 500, "direction": "add"}]})
        self.refusal(self.scenario(**{NOL: False}), {"reviewed": [BONUS_ROW]})

    def test_a_zero_benefit_amount_does_not_answer_the_question(self):
        self.refusal(self.scenario(**{RAILROAD: False}),
                     {"rrb_tier_1_2_amount": 0})
        self.refusal(self.scenario(**{FAMILY_LEAVE: False}), {"pfl_amount": 0})


class RegistryTests(unittest.TestCase):
    def test_every_california_question_is_covered(self):
        self.assertEqual({a.field for a in _CA_ATTESTATIONS},
                         set(PROBLEM_ANSWERS))

    def test_the_two_kinds_are_the_ones_tested_here(self):
        no_way_out = {field for field, answer in PROBLEM_ANSWERS.items()
                      if not answer.rows and answer.amount_field is None}
        self.assertEqual(set(ALWAYS_REFUSED), no_way_out)
        self.assertEqual(set(ENTERED), set(PROBLEM_ANSWERS) - no_way_out)

    def test_every_row_exists_and_can_be_entered(self):
        catalogs = {year: {e.id: e for e in load_catalog(year)}
                    for year in YEARS}
        for field, answer in PROBLEM_ANSWERS.items():
            for row in answer.rows:
                with self.subTest(field=field, row=row):
                    found = [c[row] for c in catalogs.values() if row in c]
                    self.assertTrue(found)
                    for entry in found:
                        self.assertIsNone(entry.entry_refused)
                        self.assertNotIn(
                            entry.sch_ca_line, ("Sch D 540", "Schedule D-1"))


if __name__ == "__main__":
    unittest.main()
