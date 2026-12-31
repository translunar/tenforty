"""Schedule D prints for K-1 capital gains and losses, not only for sales.

A K-1 gain or loss goes on Schedule D line 5 or 12. The packet had a Schedule
D only for Form 1099-B sales, and Form 1040 ticked "Schedule D not required"
beside a K-1 gain. Capital gain distributions alone still need no Schedule D.
"""
import dataclasses
import tempfile
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty import years
from tenforty.forms import f1040x
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_sch_d import PdfSchD
from tenforty.models import AmendmentCase, Form1099DIV
from tenforty.orchestrator import ReturnOrchestrator
from tests.fixtures.spine_battery import build_qbi_k1_deduction
from tests.helpers import (
    NO_SPECIAL_RATE_FUND_GAIN, NO_SPECIAL_RATE_K1_GAIN, SPREADSHEETS_DIR)

_FUND = Form1099DIV(payer="Synthetic Fund", ordinary_dividends=0.0,
                    capital_gain_distributions=4_000.0,
                    **NO_SPECIAL_RATE_FUND_GAIN)


def _return(year, *gains, funds=()):
    """One K-1 per (short-term, long-term) pair, plus fund distributions."""
    base = build_qbi_k1_deduction(year)
    return dataclasses.replace(
        base,
        config=dataclasses.replace(base.config, digital_assets=False,
                                   acknowledges_no_source_documents=True),
        schedule_k1s=[dataclasses.replace(
            base.schedule_k1s[0], entity_name=f"Synthetic S-Corp {n}",
            net_short_term_capital_gain=float(short),
            net_long_term_capital_gain=float(long),
            **NO_SPECIAL_RATE_K1_GAIN)
            for n, (short, long) in enumerate(gains)],
        form1099_div=list(funds))


class ScheduleDForK1GainsTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _print(self, scenario):
        """(results, Schedule D fields or None, "not required" ticked)."""
        results, emitted = self.orch.run_full_return(
            scenario, self.tmp / "out")
        year = scenario.config.year
        box = PdfReader(emitted["1040"]).get_fields()[
            Pdf1040.get_mapping(year)["sch_d_not_required"]].get("/V")
        fields = (PdfReader(emitted["sch_d"]).get_fields()
                  if "sch_d" in emitted else None)
        return results, fields, box not in (None, "/Off", "")

    def _line(self, year, fields, key):
        mapping = PdfSchD.get_mapping(year)
        name = mapping.get("scalars", mapping)[key]
        text = str(fields[name].get("/V") or "0").replace(",", "")
        number = int(text.strip("()-") or 0)
        return -number if text[0] in "(-" else number

    def test_every_kind_of_k1_gain_prints_schedule_d(self):
        for year in years.FEDERAL_YEARS:
            for name, gains, funds, short, long in (
                    ("long-term gain", [(0, 9_000)], (), 0, 9_000),
                    ("short-term gain", [(700, 0)], (), 700, 0),
                    ("loss", [(0, -900)], (), 0, -900),
                    ("one K-1, netting to zero",
                     [(500, -500)], (), 500, -500),
                    ("two K-1s, netting to zero on one line",
                     [(0, 800), (0, -800)], (), 0, 0),
                    ("hidden by a distribution",
                     [(0, 800), (0, -800)], (_FUND,), 0, 0),
                    ("loss equal to a distribution",
                     [(0, -4_000)], (_FUND,), 0, -4_000)):
                with self.subTest(year=year, case=name):
                    results, fields, ticked = self._print(
                        _return(year, *gains, funds=funds))
                    self.assertIsNotNone(fields)
                    self.assertFalse(ticked)
                    self.assertEqual(self._line(
                        year, fields, "sch_d_line_5_net_short_k1"), short)
                    self.assertEqual(self._line(
                        year, fields, "sch_d_line_12_net_long_k1"), long)
                    total = short + long + sum(
                        f.capital_gain_distributions for f in funds)
                    self.assertEqual(self._line(
                        year, fields, "sch_d_line_16_total"), total)
                    self.assertEqual(
                        results["capital_gain_loss"] or 0, total)

    def test_distributions_alone_need_no_schedule_d(self):
        for year in years.FEDERAL_YEARS:
            for gains in ([], [(0, 0)]):
                with self.subTest(year=year, k1s=len(gains)):
                    results, fields, ticked = self._print(
                        _return(year, *gains, funds=[_FUND]))
                    self.assertEqual(results["capital_gain_loss"], 4_000)
                    self.assertIsNone(fields)
                    self.assertTrue(ticked)

    def test_no_gain_has_neither(self):
        _, fields, ticked = self._print(_return(2025, (0, 0)))
        self.assertIsNone(fields)
        self.assertFalse(ticked)

    def test_a_changed_k1_gain_attaches_schedule_d_to_a_1040x(self):
        original = _return(2025, (0, 9_000))
        filed = self.orch.compute_federal(original)
        path = self.tmp / "filed.yaml"
        path.write_text(yaml.safe_dump(
            {k: filed[k] for k in f1040x.REQUIRED_FILED_KEYS}))
        unused = self.tmp / "unused_ca.yaml"
        unused.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        manifest = self.orch.run_amendment_packet(
            original, _return(2025, (0, 9_500)), AmendmentCase(
                year=2025, explanation="Corrected.",
                original_refund_received=max(0.0, float(filed["overpaid"])),
                original_refund_applied=0.0, original_tax_paid=0.0),
            path, unused, self.tmp / "packet")
        reasons = {f.filename: f.reason for f in manifest.mailed_files}
        self.assertEqual(reasons.get("f1040sd_2025.pdf"), "changed")


if __name__ == "__main__":
    unittest.main()
