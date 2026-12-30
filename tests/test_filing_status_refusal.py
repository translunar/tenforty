"""tenforty prepares single, joint and head-of-household returns. The other two
filing statuses refuse before anything is calculated, and no return reaches the
vendor workbook, which is a test cross-check only."""
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tenforty import years
from tenforty.models import FilingStatus, W2
from tenforty.orchestrator import ReturnOrchestrator
from tests.fixtures.spine_battery import _battery_config
from tests.helpers import REPO_ROOT
from tests.fixtures.spine_battery import build_wages_only

UNSUPPORTED = {
    FilingStatus.MARRIED_FILING_SEPARATELY: "married filing separately",
    FilingStatus.QUALIFYING_WIDOW: "qualifying surviving spouse",
}
# From a wage deep in the earned income credit range to one far above it.
WAGES = (0.0, 9_000.0, 30_000.0, 90_000.0, 300_000.0)


def _scenario(year, status, wages=90_000.0, **config):
    s = build_wages_only(year, FilingStatus.SINGLE)
    ss = min(wages, 130_000.0)
    s.w2s = [W2(employer="Example Co", wages=wages,
                federal_tax_withheld=round(wages * .15), ss_wages=ss,
                ss_tax_withheld=round(ss * .062, 2), medicare_wages=wages,
                medicare_tax_withheld=round(wages * .0145, 2),
                state_wages=wages)]
    cfg = (s.config if status in UNSUPPORTED
           else _battery_config(year, status))
    s.config = dataclasses.replace(cfg, filing_status=status, **config)
    return s


class FilingStatusRefusalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")
        for target, name in ((ReturnOrchestrator, "_compute_1040_via_workbook"),
                             (self.orch.engine, "compute")):
            patch = mock.patch.object(target, name, side_effect=AssertionError(
                "a production return reached the workbook"))
            patch.start()
            self.addCleanup(patch.stop)

    def _refused(self, call, status):
        with self.assertRaises(NotImplementedError) as ctx:
            call()
        message = str(ctx.exception)
        self.assertIn(f"cannot prepare a {UNSUPPORTED[status]} return yet",
                      message)
        self.assertIn("No part of this return was calculated", message)

    def test_both_statuses_refuse_every_year(self):
        for year in years.FEDERAL_YEARS:
            for status in UNSUPPORTED:
                for wages in WAGES:
                    with self.subTest(year=year, status=status, wages=wages):
                        s = _scenario(year, status, wages)
                        self._refused(lambda: self.orch.compute_federal(s),
                                      status)

    def test_a_status_given_as_text_refuses(self):
        status = FilingStatus.MARRIED_FILING_SEPARATELY
        s = _scenario(2024, status)
        s.config.filing_status = status.value
        self._refused(lambda: self.orch.compute_federal(s), status)

    def test_it_comes_before_every_other_question(self):
        # Source documents are asked for before anything is computed.
        status = FilingStatus.QUALIFYING_WIDOW
        s = _scenario(2024, status, acknowledges_no_source_documents=None)
        out = self.tmp / "out"
        self._refused(lambda: self.orch.run_full_return(s, out), status)
        self.assertFalse(out.exists())

    def test_every_status_and_year_is_native_or_refused(self):
        computed = set()
        for year in years.FEDERAL_YEARS:
            for status in FilingStatus:
                for wages in WAGES:
                    with self.subTest(year=year, status=status, wages=wages):
                        try:
                            results = self.orch.compute_federal(
                                _scenario(year, status, wages))
                        except NotImplementedError:
                            continue
                        self.assertIn("total_tax", results)
                        computed.add((year, status.value))
        self.assertEqual(computed, {
            (y, s) for y in years.FEDERAL_YEARS
            for s in years.NATIVE_SPINE_STATUSES[y]})


if __name__ == "__main__":
    unittest.main()
