"""An answer that contradicts the return, or signals something tenforty does
not do, has to stop the return rather than be ignored."""

import contextlib
import dataclasses
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pypdf import PdfReader

from tenforty import __main__ as cli
from tenforty.attestations import _ATTESTATIONS
from tenforty.forms.sch_a import NO_INCOME_TAX_STATES
from tenforty.models import EntityType, ItemizedDeductions, ScheduleK1
from tenforty.orchestrator import ReturnOrchestrator
from tests._scorp_fixtures import _make_v1_scenario, set_tax_year
from tests.helpers import SPREADSHEETS_DIR, make_k1_scenario

YEARS = (2021, 2022, 2023, 2024, 2025)
SELF_EMPLOYMENT = "acknowledges_no_partnership_se_earnings"


def k1(entity_type=EntityType.PARTNERSHIP, name="Synthetic Partners LP",
       **amounts):
    return ScheduleK1(
        entity_name=name, entity_ein="00-0000000", entity_type=entity_type,
        material_participation=True, material_participation_stated=True,
        **{"ordinary_business_income": 10_000.0, **amounts})


class _Returns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp)

    def with_k1s(self, *k1s, year=2025, **answers):
        base = make_k1_scenario()
        return dataclasses.replace(
            base, schedule_k1s=list(k1s),
            config=dataclasses.replace(base.config, year=year, **{
                "acknowledges_no_capital_loss_carryforward": True,
                "acknowledges_no_federal_amt": True, **answers}))

    def refuses(self, scenario, *phrases):
        with self.assertRaises(NotImplementedError) as caught:
            self.orch.compute_federal(scenario)
        for phrase in phrases:
            self.assertIn(phrase, str(caught.exception))
        return str(caught.exception)


class SelfEmploymentTests(_Returns):
    def test_yes_with_an_amount_names_the_conflict(self):
        for year in YEARS:
            for amount in (5_000.0, -5_000.0):
                with self.subTest(year=year, amount=amount):
                    self.refuses(
                        self.with_k1s(
                            k1(partnership_self_employment_earnings=amount),
                            year=year),
                        "self_employment_answers_conflict", SELF_EMPLOYMENT,
                        "Synthetic Partners LP", f"{amount:,.2f}")

    def test_an_s_corporation_amount_is_refused_whatever_the_answer(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                self.refuses(
                    self.with_k1s(
                        k1(EntityType.S_CORP, "Synthetic Inc",
                           partnership_self_employment_earnings=5_000.0),
                        **{SELF_EMPLOYMENT: answer}),
                    "self_employment_answers_conflict", "Synthetic Inc")

    def test_no_with_an_amount_still_refuses(self):
        message = self.refuses(self.with_k1s(
            k1(partnership_self_employment_earnings=5_000.0),
            **{SELF_EMPLOYMENT: False}))
        self.assertNotIn(f"{SELF_EMPLOYMENT}: true", message)

    def test_yes_without_an_amount_computes(self):
        for entity_type in (EntityType.PARTNERSHIP, EntityType.S_CORP):
            with self.subTest(entity_type):
                self.orch.compute_federal(self.with_k1s(k1(entity_type)))


class PassiveCarryforwardTests(_Returns):
    def test_an_active_k1_with_one_is_refused(self):
        for year in YEARS:
            for entity_type in (EntityType.PARTNERSHIP, EntityType.S_CORP):
                with self.subTest(year=year, entity_type=entity_type):
                    self.refuses(
                        self.with_k1s(
                            k1(entity_type,
                               prior_year_passive_loss_carryforward=3_000.0),
                            k1(name="Synthetic Other LP"), year=year),
                        "active_k1_passive_carryforward",
                        "'Synthetic Partners LP' (3,000.00)",
                        "leave the loss out", "outside tenforty")

    def test_a_passive_k1_keeps_its_own_refusal(self):
        passive = dataclasses.replace(
            k1(prior_year_passive_loss_carryforward=3_000.0),
            material_participation=False)
        self.assertNotIn("active_k1_passive_carryforward", self.refuses(
            self.with_k1s(passive), "Form 8582 limitation"))


class Section179Tests(_Returns):
    FIELD = "acknowledges_no_section_179"

    def test_yes_with_an_amount_names_the_conflict(self):
        for year in YEARS:
            for entity_type in (EntityType.PARTNERSHIP, EntityType.S_CORP):
                with self.subTest(year=year, entity_type=entity_type):
                    self.refuses(
                        self.with_k1s(
                            k1(entity_type, section_179_deduction=500.0),
                            year=year),
                        "section_179_answers_conflict", self.FIELD,
                        "Synthetic Partners LP", "500.00")

    def test_no_with_an_amount_does_not_suggest_yes(self):
        message = self.refuses(
            self.with_k1s(k1(section_179_deduction=500.0),
                          **{self.FIELD: False}), self.FIELD)
        self.assertNotIn(f"{self.FIELD}: true", message)

    def test_yes_without_an_amount_computes(self):
        self.orch.compute_federal(self.with_k1s(k1()))


class MoreThanFourK1sTests(_Returns):
    FIELD = "acknowledges_no_more_than_four_k1s"

    def test_five_refuse_whatever_the_answer(self):
        five = [k1(name=f"Synthetic {i} LP") for i in range(5)]
        for year in YEARS:
            for answer in (True, False):
                with self.subTest(year=year, answer=answer):
                    message = self.refuses(
                        self.with_k1s(*five, year=year,
                                      **{self.FIELD: answer}),
                        self.FIELD, "more than four Schedule K-1s")
                    self.assertNotIn(f"{self.FIELD}: true", message)

    def test_a_computed_k1_counts(self):
        """The fifth comes from the filer's own S corporation."""
        corporation = _make_v1_scenario()
        scenario = self.with_k1s(
            *[k1(name=f"Synthetic {i} LP") for i in range(4)],
            **{f: True for f in vars(corporation.config)
               if f.startswith("acknowledges_")
               and getattr(corporation.config, f) is True})
        self.refuses(dataclasses.replace(
            scenario, s_corp_return=corporation.s_corp_return),
            "more than four Schedule K-1s (5)")

    def test_four_compute(self):
        self.orch.compute_federal(self.with_k1s(
            *[k1(name=f"Synthetic {i} LP") for i in range(4)]))


class _Corporation(_Returns):
    def corporation(self, year=2025, **answers):
        scenario = set_tax_year(_make_v1_scenario(), year)
        return dataclasses.replace(scenario, config=dataclasses.replace(
            scenario.config, **answers))

    def refuses_the_corporation(self, scenario, *phrases):
        for run in (self.orch.compute_corporate,
                    lambda s: self.orch.run_full_federal_scorp_return(
                        s, self.tmp / "out")):
            with self.assertRaises(NotImplementedError) as caught:
                run(scenario)
            for phrase in phrases:
                self.assertIn(phrase, str(caught.exception))
        self.assertFalse((self.tmp / "out").exists())


class ShareholderOwnershipTests(_Corporation):
    FIELD = "acknowledges_constant_shareholder_ownership"

    def test_no_refuses_the_corporation(self):
        for year in YEARS:
            with self.subTest(year=year):
                self.refuses_the_corporation(
                    self.corporation(year, **{self.FIELD: False}),
                    self.FIELD, "changed during the year")

    def test_yes_prints(self):
        _, printed = self.orch.run_full_federal_scorp_return(
            self.corporation(), self.tmp / "out")
        self.assertIn("1120s", printed)

    def test_no_means_nothing_without_a_corporation(self):
        self.orch.compute_federal(self.with_k1s(k1(), **{self.FIELD: False}))


class ElectivePaymentTests(_Corporation):
    FIELD = "acknowledges_no_elective_payment_election"

    def with_amount(self, year, amount=700.0):
        scenario = self.corporation(year)
        scenario.s_corp_return.payments.refundable_credits = amount
        return scenario

    def test_no_refuses_the_corporation(self):
        for year in YEARS:
            with self.subTest(year=year):
                self.refuses_the_corporation(
                    self.corporation(year, **{self.FIELD: False}),
                    self.FIELD, "Form 3800")

    def test_an_amount_refuses_where_the_form_has_no_line(self):
        for year in (2021, 2022):
            for amount in (700.0, -700.0):
                with self.subTest(year=year, amount=amount):
                    self.refuses_the_corporation(
                        self.with_amount(year, amount),
                        "payments.refundable_credits", str(year))

    def test_an_amount_prints_on_line_24d(self):
        for year, box in ((2023, "f1_43[0]"), (2024, "f1_43[0]"),
                          (2025, "f1_47[0]")):
            with self.subTest(year=year):
                results, printed = self.orch.run_full_federal_scorp_return(
                    self.with_amount(year), self.tmp / str(year))
                self.assertEqual(700, results["f1120s_total_payments"])
                fields = PdfReader(str(printed["1120s"])).get_fields()
                self.assertEqual("700", next(
                    f.get("/V") for name, f in fields.items()
                    if name.endswith(f"Page1[0].{box}")))
                notes = [n for n in results["f1120s_attach_by_hand"]
                         if "Form 3800" in n]
                self.assertEqual(1, len(notes))
                self.assertIn("line 24d", notes[0])

    def test_no_amount_leaves_no_note(self):
        for year in YEARS:
            results = self.orch.compute_corporate(self.corporation(year))
            self.assertNotIn(
                "Form 3800", " ".join(results["f1120s_attach_by_hand"]))

    def test_the_question_names_the_real_input(self):
        entry = next(a for a in _ATTESTATIONS if a.field == self.FIELD)
        self.assertIn("s_corp_return.payments.refundable_credits",
                      entry.load_error)


class Form1125Tests(_Corporation):
    """The form: line 2 "attach Form 1125-A"; line 7 "see instructions--attach
    Form 1125-E"."""

    COST = "acknowledges_cogs_aggregate_only"
    PAY = "acknowledges_officer_comp_aggregate_only"

    def with_amounts(self, year=2025, cost=0.0, pay=0.0, answer=True):
        scenario = self.corporation(year, **{self.COST: answer,
                                             self.PAY: answer})
        scenario.s_corp_return.income.cogs_aggregate = cost
        scenario.s_corp_return.deductions.compensation_of_officers = pay
        return scenario

    def test_the_form_says_so_every_year(self):
        for year in YEARS:
            with self.subTest(year=year):
                text = PdfReader(
                    f"pdfs/federal/{year}/f1120s.pdf").pages[0].extract_text()
                self.assertIn("Cost of goods sold (attach Form 1125-A)", text)
                self.assertRegex(
                    text, r"Compensation of officers \(see instructions.{1,3}"
                          r"attach Form 1125-E\)")

    def test_each_amount_is_named_whatever_the_answer(self):
        for year in YEARS:
            for answer in (True, False):
                for amounts, forms in (
                        ({}, []),
                        ({"cost": 5_000.0}, ["1125-A"]),
                        ({"pay": 5_000.0}, ["1125-E"]),
                        ({"cost": 1.0, "pay": 1.0}, ["1125-A", "1125-E"])):
                    with self.subTest(year=year, answer=answer, **amounts):
                        results, _ = self.orch.run_full_federal_scorp_return(
                            self.with_amounts(year, answer=answer, **amounts),
                            self.tmp / "out")
                        notes = results["f1120s_attach_by_hand"]
                        self.assertEqual(len(forms), len(notes))
                        for form, note in zip(forms, notes):
                            self.assertIn(f"Form {form}", note)

    def test_both_commands_print_the_notes(self):
        scenario = self.with_amounts(cost=5_000.0, pay=5_000.0)
        scenario.config.acknowledges_unlimited_at_risk = True
        scenario.config.basis_tracked_externally = True
        scenario.config.acknowledges_no_k1_credits = True
        scenario.config.acknowledges_no_source_documents = True
        scenario.config.acknowledges_no_capital_loss_carryforward = True
        scenario.config.acknowledges_no_federal_amt = True
        for command in ("scorp", "federal"):
            with self.subTest(command), \
                    mock.patch.object(cli, "load_scenario",
                                      return_value=scenario), \
                    mock.patch.object(sys, "argv", [
                        "tenforty", command, "s.yaml",
                        "--output-dir", str(self.tmp / command)]), \
                    contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(0, cli.main())
                self.assertIn("prepare by hand", printed.getvalue())
                self.assertIn("Form 1125-A", printed.getvalue())
                self.assertIn("Form 1125-E", printed.getvalue())


class SalesTaxTests(_Returns):
    FIELD = "acknowledges_sch_a_sales_tax_unsupported"

    def itemizer(self, state, answer, year=2025):
        scenario = self.with_k1s(year=year, state=state,
                                 **{self.FIELD: answer})
        return dataclasses.replace(scenario, itemized_deductions=(
            ItemizedDeductions(mortgage_interest=30_000.0)))

    def test_the_message_says_what_happens(self):
        message = next(a for a in _ATTESTATIONS
                       if a.field == self.FIELD).load_error
        self.assertIn("Set true to go ahead without it", message)
        self.assertIn("Set false otherwise", message)
        self.assertNotIn("v1 will then raise", message)

    def test_false_refuses_and_true_goes_ahead_without_an_income_tax(self):
        for state in sorted(NO_INCOME_TAX_STATES):
            for year in YEARS:
                with self.subTest(state=state, year=year):
                    self.refuses(self.itemizer(state, False, year),
                                 self.FIELD)
                    results = self.orch.compute_federal(
                        self.itemizer(state, True, year))
                    self.assertEqual(30_000, results["schedule_a_total"])

    def test_neither_answer_matters_with_an_income_tax(self):
        for answer in (True, False):
            results = self.orch.compute_federal(self.itemizer("CA", answer))
            self.assertEqual(30_000, results["schedule_a_total"])


class ForeignAccountTests(_Returns):
    def test_yes_refuses_a_return_built_in_code(self):
        for year in YEARS:
            with self.subTest(year=year):
                scenario = self.with_k1s(
                    year=year, has_foreign_accounts=True,
                    acknowledges_no_source_documents=True)
                self.refuses(scenario, "foreign_accounts_not_supported",
                             "FinCEN Form 114")
                with self.assertRaisesRegex(
                        NotImplementedError, "foreign_accounts_not_supported"):
                    self.orch.run_full_return(scenario, self.tmp / "out")
        self.assertFalse((self.tmp / "out").exists())

    def test_no_computes(self):
        self.orch.compute_federal(self.with_k1s(has_foreign_accounts=False))


if __name__ == "__main__":
    unittest.main()
