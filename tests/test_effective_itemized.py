"""Schedule A prints whenever the return itemizes, whatever the source.

Itemized deductions can come from an ``itemized_deductions`` block or from
``form1098s``. The compute path always turned both into Schedule A inputs. The
printing path read only the block, so a Form 1098 filer's packet had no
Schedule A (issue 47).
"""
import ast
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from pypdf import PdfReader

from tenforty import years
from tenforty.forms import f1040x
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_sch_a import PdfSchA
from tenforty.models import (
    AmendmentCase, Form1098, ItemizedDeductions,
)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.federal import load
from tenforty.verification.batteries import BATTERIES
from tests.fixtures.spine_battery import build_itemizer_with_w2_state_tax
from tests.helpers import SPREADSHEETS_DIR

PACKAGE = Path(__file__).resolve().parents[1] / "tenforty"
INTEREST, PROPERTY_TAX, STATE_TAX = 20_000, 6_000, 9_000


def _printable(scenario):
    return dataclasses.replace(scenario, config=dataclasses.replace(
        scenario.config, digital_assets=False,
        acknowledges_no_source_documents=True))


def _homeowner(year, *amounts):
    """Itemizes only through ``form1098s``; one (interest, tax) per form."""
    return dataclasses.replace(
        _printable(build_itemizer_with_w2_state_tax(year)),
        form1098s=[Form1098(lender=f"Synthetic Bank {n}",
                            mortgage_interest=float(i), property_tax=float(t))
                   for n, (i, t) in enumerate(
                       amounts or ((INTEREST, PROPERTY_TAX),))])


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _print(self, scenario):
        return self.orch.run_full_return(scenario, self.tmp / "out")

    def _read(self, path, mapping, key):
        value = PdfReader(path).get_fields()[mapping[key]].get("/V") or "0"
        return int(value.replace(",", ""))


class PrintingTests(_TestCase):

    def test_a_form_1098_itemizer_gets_a_filled_schedule_a(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                results, emitted = self._print(_homeowner(year))
                self.assertIn("sch_a", emitted)
                lines = PdfSchA.get_mapping(year)["scalars"]
                for key, amount in (
                        ("sch_a_line_8a_mortgage_interest", INTEREST),
                        ("sch_a_line_5b_property_tax", PROPERTY_TAX),
                        ("sch_a_line_17_total", results["schedule_a_total"])):
                    self.assertEqual(
                        self._read(emitted["sch_a"], lines, key), amount, key)
                self.assertEqual(
                    self._read(emitted["1040"], Pdf1040.get_mapping(year),
                               "applied_deduction"),
                    results["schedule_a_total"])

    def test_a_form_1098_standard_deduction_filer_gets_none(self):
        scenario = _homeowner(2025, (100, 100))
        results, emitted = self._print(scenario)
        self.assertGreater(results["schedule_a_total"], 0)
        self.assertNotIn("sch_a", emitted)

    def test_two_form_1098s_are_summed(self):
        _, emitted = self._print(_homeowner(2025, (15_000, 4_000), (5_000, 1)))
        lines = PdfSchA.get_mapping(2025)["scalars"]
        self.assertEqual(self._read(
            emitted["sch_a"], lines, "sch_a_line_8a_mortgage_interest"),
            20_000)
        self.assertEqual(self._read(
            emitted["sch_a"], lines, "sch_a_line_5b_property_tax"), 4_001)

    def test_a_block_still_wins_over_form_1098s(self):
        scenario = dataclasses.replace(
            _homeowner(2025),
            itemized_deductions=ItemizedDeductions(mortgage_interest=30_000.0))
        _, emitted = self._print(scenario)
        self.assertEqual(self._read(
            emitted["sch_a"], PdfSchA.get_mapping(2025)["scalars"],
            "sch_a_line_8a_mortgage_interest"), 30_000)

    def test_a_stated_gift_that_computes_also_prints(self):
        # Printing must judge the filer's own inputs. Seen as a block with no
        # gifts, this Form 1098 filer's gift would refuse. Invented amounts.
        rules = {"nonitemizer_gift_cap": {
            s: 400 for s in load(2025).standard_deduction}}
        scenario = _homeowner(2025, (100, 100))
        scenario = dataclasses.replace(scenario, config=dataclasses.replace(
            scenario.config, charitable_cash_nonitemizer=300.0))
        with mock.patch("tenforty.params.federal.y2025.PARAMS",
                        dataclasses.replace(load(2025), **rules)):
            results = self.orch.compute_federal(scenario)
            self.assertEqual(results["charitable_nonitemizer"], 300)
            self.assertFalse(self.orch._should_emit_sch_a(
                scenario, {"f1040": results}))

    def test_every_itemizing_battery_row_prints_schedule_a(self):
        seen = 0
        for battery in BATTERIES:
            if battery.name != "spine_battery":
                continue
            for name, year, build in battery.scenarios():
                scenario = _printable(build())
                try:
                    results = self.orch.compute_federal(scenario)
                except NotImplementedError:
                    continue    # a row that refuses has nothing to print
                total = results["schedule_a_total"]
                if not total or results["applied_deduction"] != total:
                    continue
                seen += 1
                with self.subTest(row=name, year=year):
                    self.assertIn("sch_a", self._print(scenario)[1])
        self.assertGreaterEqual(seen, len(years.FEDERAL_YEARS))


class AmendedReturnTests(_TestCase):

    def _amend(self, original, amended):
        year = original.config.year
        filed = self.orch.compute_federal(original)
        path = self.tmp / "filed.yaml"
        path.write_text(yaml.safe_dump(
            {k: filed[k] for k in f1040x.REQUIRED_FILED_KEYS}))
        unused = self.tmp / "unused_ca.yaml"
        unused.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        out = self.tmp / f"packet_{year}"
        manifest = self.orch.run_amendment_packet(
            original, amended, AmendmentCase(
                year=year, explanation="Corrected.",
                original_refund_received=max(0.0, float(filed["overpaid"])),
                original_refund_applied=0.0, original_tax_paid=0.0),
            path, unused, out)
        reasons = {f.filename: f.reason for f in manifest.mailed_files}
        return manifest, reasons.get(f"f1040sa_{year}.pdf")

    def test_a_changed_form_1098_attaches_schedule_a(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                manifest, reason = self._amend(
                    _homeowner(year), _homeowner(year, (21_000, 6_000)))
                self.assertEqual(reason, "changed")
                self.assertNotIn("sch_a", manifest.dropped)

    def test_moving_from_a_block_to_a_form_1098_is_not_a_drop(self):
        original = dataclasses.replace(
            _homeowner(2025), form1098s=[],
            itemized_deductions=ItemizedDeductions(
                mortgage_interest=20_000.0, property_tax=6_000.0))
        manifest, reason = self._amend(
            original, _homeowner(2025, (21_000, 6_000)))
        self.assertEqual(reason, "changed")
        self.assertNotIn("sch_a", manifest.dropped)

    def test_an_unchanged_schedule_a_is_not_attached(self):
        # Line 2 of Schedule A is AGI, so change something that leaves it.
        original = _homeowner(2025)
        amended = dataclasses.replace(original, w2s=[dataclasses.replace(
            original.w2s[0], federal_tax_withheld=27_000.0)])
        manifest, reason = self._amend(original, amended)
        self.assertIsNone(reason)
        self.assertNotIn("sch_a", manifest.dropped)

    def test_a_real_drop_is_reported(self):
        manifest, reason = self._amend(
            _homeowner(2025), _homeowner(2025, (100, 100)))
        self.assertIsNone(reason)
        self.assertIn("sch_a", manifest.dropped)


# Code that reads the itemized inputs as the filer stated them. Anything that
# needs Schedule A's figures goes through _scenario_with_effective_itemized.
READERS = {
    "forms/f1040_spine.py:_nonitemizer_gift",
    "forms/sch_a.py:compute",
    "oracle/flattener.py:_flatten_1098s",
    "orchestrator.py:_compute_native_schedules",
    "orchestrator.py:_scenario_with_effective_itemized",
    "orchestrator.py:_should_emit_sch_a",
    "scenario.py:_validate_charitable_itemizer",
}


def _readers(path, name):
    found = set()

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if (isinstance(node, ast.Attribute)
                and node.attr in ("itemized_deductions", "form1098s")
                and isinstance(node.ctx, ast.Load)):
            found.add(f"{name}:{function}")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(path.read_text()), "<module>")
    return found


class ReaderTests(_TestCase):

    def test_only_known_code_reads_the_itemized_inputs(self):
        found = set()
        for path in PACKAGE.rglob("*.py"):
            found |= _readers(path, path.relative_to(PACKAGE).as_posix())
        self.assertEqual(
            found, READERS,
            "a new reader of itemized_deductions or form1098s must use "
            "_scenario_with_effective_itemized, or be added here with a reason")

    def test_the_scan_finds_a_planted_reader(self):
        planted = self.tmp / "planted.py"
        planted.write_text("def f(s):\n    return s.form1098s\n")
        self.assertEqual(_readers(planted, "planted.py"), {"planted.py:f"})


if __name__ == "__main__":
    unittest.main()
