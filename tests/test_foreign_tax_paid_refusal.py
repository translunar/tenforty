"""Foreign tax paid on a Form 1099-DIV (box 7) refuses.

The tax may be a credit on Schedule 3 line 1, through Form 1116 or, for small
amounts reported on payee statements, without it; or a deduction on Schedule A
line 6. tenforty computes none of these, so a scenario that states the amount
is refused rather than computed with it dropped. Claiming it is elective, so
leaving the amount out is a valid way to file. All identities and amounts are
synthetic.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty.models import FilingStatus, Form1099DIV, Scenario
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import _battery_config, _w2
from tests.helpers import FIXTURES_DIR, REPO_ROOT

_YEAR = 2025


def _scenario(*foreign_taxes, status=FilingStatus.SINGLE, year=_YEAR):
    return Scenario(
        config=_battery_config(year, status),
        w2s=[_w2(year, employer="Synthetic Employer", wages=90_000.0,
                 federal_tax_withheld=12_000.0)],
        form1099_div=[
            Form1099DIV(payer=f"Synthetic Fund {i}",
                        ordinary_dividends=2_000.0,
                        foreign_tax_paid=foreign_tax)
            for i, foreign_tax in enumerate(foreign_taxes)])


class ForeignTaxPaidRefusalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def test_refuses_naming_the_credit_the_payer_and_the_way_out(self):
        with self.assertRaises(NotImplementedError) as cm:
            self.orch.compute_federal(_scenario(0.0, 250.0))
        message = str(cm.exception)
        for fragment in ("Synthetic Fund 1", "250.00", "foreign tax credit",
                         "Schedule 3 line 1", "Schedule A line 6",
                         "`foreign_tax_paid`"):
            self.assertIn(fragment, message)
        self.assertNotIn("Synthetic Fund 0", message)

    def test_every_payer_is_named_with_its_amount(self):
        with self.assertRaisesRegex(
                NotImplementedError,
                r"Synthetic Fund 0.*12\.34.*Synthetic Fund 1.*56\.78"):
            self.orch.compute_federal(_scenario(12.34, 56.78))

    def test_every_year_refuses(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                with self.assertRaisesRegex(
                        NotImplementedError, "foreign tax credit"):
                    self.orch.compute_federal(_scenario(250.0, year=year))

    def test_refuses_before_the_workbook_runs(self):
        scenario = _scenario(250.0, status=FilingStatus.QUALIFYING_WIDOW)
        # Reachability: this status takes the workbook path.
        self.assertFalse(self.orch._scenario_in_spine_scope(scenario))
        with mock.patch.object(
                self.orch, "_compute_1040_via_workbook") as workbook:
            with self.assertRaisesRegex(
                    NotImplementedError, "foreign tax credit"):
                self.orch.compute_federal(scenario)
        workbook.assert_not_called()

    def test_full_return_writes_nothing(self):
        scenario = _scenario(250.0)
        scenario.config.acknowledges_no_source_documents = True
        out = self.tmp / "out"
        with self.assertRaisesRegex(
                NotImplementedError, "foreign tax credit"):
            self.orch.run_full_return(scenario, out)
        self.assertFalse(out.exists())

    def test_emit_refuses_results_computed_without_the_amount(self):
        without = _scenario(0.0)
        without.config.acknowledges_no_source_documents = True
        results = self.orch.compute_federal(without)
        # Reachability: these results emit when no amount is stated.
        self.assertTrue(self.orch.emit_pdfs(
            without, results, self.tmp / "twin")["1040"].exists())
        stated = _scenario(250.0)
        stated.config.acknowledges_no_source_documents = True
        out = self.tmp / "out"
        with self.assertRaisesRegex(
                NotImplementedError, "foreign tax credit"):
            self.orch.emit_pdfs(stated, results, out)
        self.assertEqual(list(out.glob("*")), [])

    def test_zero_computes(self):
        results = self.orch.compute_federal(_scenario(0.0))
        self.assertEqual(results["dividend_income"], 2_000)

    def test_amount_stated_in_yaml_reaches_the_refusal(self):
        raw = yaml.safe_load((FIXTURES_DIR / "simple_w2.yaml").read_text())
        path = self.tmp / "scenario.yaml"
        for amount in (250.0, "250.00"):
            with self.subTest(amount=amount):
                raw["form1099_div"] = [{
                    "payer": "Synthetic Fund", "ordinary_dividends": 2_000.0,
                    "foreign_tax_paid": amount}]
                path.write_text(yaml.safe_dump(raw))
                with self.assertRaisesRegex(
                        NotImplementedError, r"250\.00.*foreign tax credit"):
                    self.orch.compute_federal(load_scenario(path))


if __name__ == "__main__":
    unittest.main()
