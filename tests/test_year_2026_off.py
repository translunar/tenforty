"""Tax year 2026 is off: mappings and rules may land, but nothing computes or
prints until the year is declared. Delete this file when 2026 is activated.
"""
import tempfile
import unittest
from pathlib import Path

from tenforty import years
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.helpers import SPREADSHEETS_DIR
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario, _write_yaml

_REFUSAL = "No federal parameters for year 2026"


class Year2026IsOffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        # The fixture reads the year's params, so it is built inside the
        # make-believe year; every call below runs outside it.
        with synthetic_2026():
            self.scenario = _scenario(wages=60_000.0)
            self.scenario.config.digital_assets = False
            self.scenario.config.acknowledges_no_source_documents = True
            self.results = self.orch.compute_federal(self.scenario)

    def test_no_federal_year_tier_declares_2026(self):
        self.assertNotIn(2026, years.FEDERAL_YEARS)
        self.assertNotIn(2026, years.FEDERAL_COMPUTE_ONLY_YEARS)

    def test_every_entry_refuses(self):
        path = _write_yaml(self.tmp, year=2026)
        for name, call in {
            "load": lambda: load_scenario(path),
            "compute": lambda: self.orch.compute_federal(self.scenario),
            "run_full_return": lambda: self.orch.run_full_return(
                self.scenario, self.tmp / "full"),
            "emit_pdfs": lambda: self.orch.emit_pdfs(
                self.scenario, self.results, self.tmp / "emit"),
        }.items():
            with self.subTest(entry=name), self.assertRaisesRegex(
                    ValueError, _REFUSAL):
                call()
        self.assertEqual(list(self.tmp.rglob("*.pdf")), [])


if __name__ == "__main__":
    unittest.main()
