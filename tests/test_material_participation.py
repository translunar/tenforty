"""Material participation, as the filer states it for a Schedule C business
and for an 1120-S shareholder. All identities and amounts are synthetic.

A stated "no" is honored in every year. For Schedule C that means a refusal,
because line G would print "Yes". For a shareholder it means a passive K-1.
An unanswered shareholder is treated as active. An unanswered Schedule C
computes when it has a profit, but does not print and may not deduct a loss.
"""
import copy
import tempfile
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty import attestations, years
from tenforty.forms import sch_c, sch_e_part_ii
from tenforty.mappings.pdf_sch_e import PdfSchE
from tenforty.models import EntityType, ScheduleCBusiness, ScheduleK1
from tenforty.orchestrator import NIIT_NOT_COMPUTED_KEY, ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import _w2
from tests.helpers import (
    REPO_ROOT, SPREADSHEETS_DIR, make_simple_scenario,
    scope_out_attestation_defaults,
)

_SCORP = yaml.safe_load(
    (REPO_ROOT / "tests" / "fixtures" / "scorp_v1_smoke.yaml").read_text())
# What the shareholder's box 1 comes to at the fixture's 100,000 of receipts.
INCOME = 70_000
YEARS = range(2021, 2026)
COLUMNS = ("passive_loss", "passive_income", "nonpassive_loss",
           "nonpassive_income")


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _write(self, data) -> Path:
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump(data))
        return path

    def _load_schedule_c(self, *, year=2025, **business):
        return load_scenario(self._write({
            "config": {
                "year": year, "filing_status": "single",
                "birthdate": "1985-03-01", "state": "TX",
                **scope_out_attestation_defaults(),
                "prior_year_itemized": False},
            "schedule_c_businesses": [{
                "description": "Example Route",
                "gross_receipts": 60_000.0, **business}]}))

    def _load_scorp(self, *, receipts=100_000.0, **shareholder):
        """The 1120-S fixture with its owner's wages set over the net
        investment income tax threshold."""
        data = copy.deepcopy(_SCORP)
        data["config"].update(
            digital_assets=False, acknowledges_no_source_documents=True,
            acknowledges_qbi_below_threshold=True,
            acknowledges_form_7203_attached_separately=True)
        data["s_corp_return"]["income"]["gross_receipts"] = receipts
        data["s_corp_return"]["shareholders"][0].update(shareholder)
        scenario = load_scenario(self._write(data))
        scenario.w2s = [_w2(2025, "Example Employer", 250_000.0, 60_000.0)]
        return scenario


class ScheduleCTests(_TestCase):

    def test_no_refuses_at_load_in_every_year(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                with self.assertRaises(NotImplementedError) as ctx:
                    self._load_schedule_c(year=year,
                                          material_participation=False)
                message = str(ctx.exception)
                for words in ("Example Route", "line G", "another way",
                              "Do not change a true answer"):
                    self.assertIn(words, message)

    def test_no_refuses_when_the_form_is_computed_directly(self):
        scenario = make_simple_scenario()
        scenario.schedule_c_businesses = [ScheduleCBusiness(
            description="Example Route", gross_receipts=1_000.0,
            material_participation=False)]
        with self.assertRaisesRegex(NotImplementedError, "line G"):
            sch_c.compute(scenario, {})

    def test_yes_and_unanswered_compute_alike(self):
        results = [self.orch.compute_federal(self._load_schedule_c(**answer))
                   for answer in ({}, {"material_participation": None},
                                  {"material_participation": True})]
        self.assertGreater(results[0]["sch_1_line_3_business_income"], 0)
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])

    def _assert_names_the_line_to_add(self, message):
        for words in ("'Example Route'", "`schedule_c_businesses`",
                      "`material_participation: true`"):
            self.assertIn(words, message)

    def test_an_unanswered_business_does_not_print(self):
        for year in YEARS:
            for answer in (None, True):
                with self.subTest(year=year, answer=answer):
                    s = self._load_schedule_c(
                        year=year, material_participation=answer)
                    r = self.orch.compute_federal(s)
                    s.config.digital_assets = False
                    s.config.acknowledges_no_source_documents = True
                    out = self.tmp / f"{year}_{answer}"
                    if answer is None:
                        with self.assertRaises(ValueError) as ctx:
                            self.orch.emit_pdfs(s, r, out)
                        self._assert_names_the_line_to_add(str(ctx.exception))
                        self.assertEqual(list(out.glob("*.pdf")), [])
                        continue
                    self.orch.emit_pdfs(s, r, out)
                    fields = PdfReader(
                        out / f"f1040sc_1_{year}.pdf").get_fields()
                    line_g, = (f for name, f in fields.items()
                               if name.endswith("Page1[0].c1_2[0]"))
                    self.assertEqual(line_g["/V"], "/Yes")

    def test_an_unanswered_loss_refuses_at_compute(self):
        def load(gross, **answer):
            s = self._load_schedule_c(gross_receipts=gross, supplies=5_000.0,
                                      **answer)
            s.config.acknowledges_sch_c_all_investment_at_risk = True
            s.w2s = [_w2(2025, "Example Employer", 90_000.0, 9_000.0)]
            return s
        with self.assertRaises(ValueError) as ctx:
            self.orch.compute_federal(load(1_000.0))
        self._assert_names_the_line_to_add(str(ctx.exception))
        r = self.orch.compute_federal(
            load(1_000.0, material_participation=True))
        self.assertEqual(r["sch_1_line_3_business_income"], -4_000)
        # Break-even is not a loss.
        self.orch.compute_federal(load(5_000.0))

    def test_only_the_unanswered_business_is_named(self):
        s = self._load_schedule_c()
        s.schedule_c_businesses.append(ScheduleCBusiness(
            description="Answered Shop", gross_receipts=1_000.0,
            material_participation=True))
        with self.assertRaises(ValueError) as ctx:
            attestations.enforce_scoped_refusals(s, "emit")
        self.assertIn("Example Route", str(ctx.exception))
        self.assertNotIn("Answered Shop", str(ctx.exception))

    def test_a_quoted_answer_refuses(self):
        with self.assertRaisesRegex(
                ValueError, "material_participation.*true, false"):
            self._load_schedule_c(material_participation="no")


class HandEnteredK1Tests(_TestCase):
    """A K-1's own answer decides its Schedule E column in every year, so a
    quoted "false", which Python reads as true, must not pass."""

    def _load_k1(self, *, year=2025, **answer):
        return load_scenario(self._write({
            "config": {
                "year": year, "filing_status": "single",
                "birthdate": "1985-03-01", "state": "TX",
                **scope_out_attestation_defaults(),
                "prior_year_itemized": False},
            "schedule_k1s": [{
                "entity_name": "Example Partners",
                "entity_ein": "00-0000000", "entity_type": "partnership",
                "ordinary_business_income": 1_000.0, **answer}]}))

    def test_anything_but_true_or_false_refuses_in_every_year(self):
        cases = [{"material_participation": value}
                 for value in ("false", "no", "true", 0, 1, None)] + [{}]
        for year in years.FEDERAL_YEARS:
            for answer in cases:
                with self.subTest(year=year, answer=answer):
                    with self.assertRaisesRegex(
                            ValueError, "Example Partners.*"
                            "`material_participation` must be true or false"):
                        self._load_k1(year=year, **answer)

    def test_true_and_false_load(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                k1, = self._load_k1(
                    material_participation=answer).schedule_k1s
                self.assertIs(k1.material_participation, answer)
                self.assertIs(k1.material_participation_stated, True)

    def test_a_file_cannot_set_the_internal_field(self):
        for value in (True, False):
            with self.subTest(value=value), self.assertRaisesRegex(
                    ValueError, "Example Partners.*"
                    "material_participation_stated.*Remove"):
                self._load_k1(material_participation=True,
                              material_participation_stated=value)


class ShareholderTests(_TestCase):

    def _k1(self, **shareholder):
        effective, _ = self.orch._build_effective_scenario(
            self._load_scorp(**shareholder))
        k1, = effective.schedule_k1s
        return k1

    def _columns(self, **shareholder):
        """The filled Schedule E line 28 columns of the corporation's row."""
        effective, _ = self.orch._build_effective_scenario(
            self._load_scorp(**shareholder))
        out, _ = sch_e_part_ii.compute(effective, upstream={})
        row = {c: out[f"sch_e_part_ii_row_a_{c}"] for c in COLUMNS}
        return {c: amount for c, amount in row.items() if amount}

    def test_the_answer_reaches_the_k1(self):
        for answer, participates, stated in (
                (None, True, False), (True, True, True),
                (False, False, True)):
            with self.subTest(answer=answer):
                k1 = self._k1(material_participation=answer)
                self.assertIs(k1.material_participation, participates)
                self.assertIs(k1.material_participation_stated, stated)

    def test_a_quoted_answer_refuses(self):
        with self.assertRaisesRegex(
                ValueError, "material_participation.*true, false"):
            self._load_scorp(material_participation="no")

    def test_unanswered_and_yes_stay_nonpassive(self):
        unanswered = self.orch.compute_federal(self._load_scorp())
        yes = self.orch.compute_federal(
            self._load_scorp(material_participation=True))
        self.assertEqual(unanswered["sch_1_line_5_rental_re_royalty"], INCOME)
        # The allocations carry the answer itself, so they alone may differ.
        for results in (unanswered, yes):
            del results["f1120s_sch_k1_allocations"]
        self.assertEqual(unanswered, yes)
        for answer in ({}, {"material_participation": True}):
            with self.subTest(answer=answer):
                self.assertEqual(self._columns(**answer),
                                 {"nonpassive_income": INCOME})

    def test_no_makes_the_income_passive(self):
        result = self.orch.compute_federal(
            self._load_scorp(material_participation=False))
        self.assertEqual(self._columns(material_participation=False),
                         {"passive_income": INCOME})
        self.assertEqual(result["sch_1_line_5_rental_re_royalty"], INCOME)


class ShareholderInvestmentIncomeTests(_TestCase):
    """Wages alone are over the threshold; the corporation's income is the
    only other income, so it alone decides whether the tax may be owed."""

    def test_active_income_does_not_count(self):
        for answer in (None, True):
            with self.subTest(answer=answer):
                results, emitted = self.orch.run_full_return(
                    self._load_scorp(material_participation=answer),
                    self.tmp / f"out-{answer}")
                self.assertFalse(results.get(NIIT_NOT_COMPUTED_KEY))
                self.assertTrue(emitted)

    def test_passive_income_counts_and_refuses_to_print(self):
        scenario = self._load_scorp(material_participation=False)
        results = self.orch.compute_federal(scenario)
        # 3.8% of the whole 70,000: wages use up the threshold by themselves.
        self.assertEqual(results[NIIT_NOT_COMPUTED_KEY], 2_660)
        out = self.tmp / "out"
        with self.assertRaisesRegex(NotImplementedError, "Form 8960"):
            self.orch.run_full_return(scenario, out)
        self.assertEqual(list(out.rglob("*.pdf")), [])


class ShareholderLossTests(_TestCase):
    """10,000 of receipts less 30,000 of officer pay: a 20,000 loss."""
    LOSS = 20_000

    def _loss(self, answer, passive_income=0.0):
        scenario = self._load_scorp(receipts=10_000.0,
                                    material_participation=answer)
        if passive_income:
            scenario.schedule_k1s = [ScheduleK1(
                entity_name="Example Partners", entity_ein="00-0000009",
                entity_type=EntityType.PARTNERSHIP,
                material_participation=False,
                ordinary_business_income=passive_income)]
        return scenario

    def test_an_active_loss_is_deducted(self):
        for answer in (None, True):
            with self.subTest(answer=answer):
                result = self.orch.compute_federal(self._loss(answer))
                self.assertEqual(result["sch_1_line_5_rental_re_royalty"],
                                 -self.LOSS)

    def test_a_limited_passive_loss_refuses_and_is_never_deducted(self):
        # Form 8582 allows a passive loss only against passive income. With
        # 5,000 of it, 15,000 is suspended; tenforty refuses such a return.
        for income, allowed in ((0.0, "0"), (5_000.0, "5,000")):
            with self.subTest(passive_income=income):
                with self.assertRaisesRegex(
                        NotImplementedError,
                        rf"Form 8582 allows {allowed} of 20,000"):
                    self.orch.compute_federal(self._loss(False, income))

    def test_a_covered_passive_loss_prints_in_the_passive_columns(self):
        # Low wages: the partnership income would otherwise raise the
        # investment income tax and stop the return from printing.
        scenario = self._loss(False, 25_000.0)
        scenario.w2s = [_w2(2025, "Example Employer", 60_000.0, 6_000.0)]
        results, emitted = self.orch.run_full_return(
            scenario, self.tmp / "out")
        self.assertEqual(results["sch_1_line_5_rental_re_royalty"], 5_000)
        self.assertIn("f8582", emitted)
        fields = PdfReader(emitted["sch_e"]).get_fields()
        mapping = PdfSchE.get_mapping(2025)["scalars"]
        printed = {
            (row, column): fields[
                mapping[f"sch_e_part_ii_row_{row}_{column}"]].get("/V")
            for row in "ab" for column in COLUMNS}
        amounts = {cell: value for cell, value in printed.items()
                   if value not in (None, "", "0")}
        self.assertEqual(amounts, {("a", "passive_income"): "25000",
                                   ("b", "passive_loss"): "20000"})


if __name__ == "__main__":
    unittest.main()
