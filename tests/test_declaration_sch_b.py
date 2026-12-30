"""The Schedule B declaration validates against each year's own inventory,
covers the computation's keys, and its anchor phrases print (emit-
verification protocol step 4; adjudication
/private/tmp/pilot-packet-sch_b/ADJUDICATION.md).

These tests read the module directly, not the registry: declaration
modules are side-effect-free, and registration lives in
tenforty.declarations.forms (sch_b graduated there).
"""
import tempfile
import unittest
from pathlib import Path

from tenforty.declarations import propose, registry, sch_b
from tenforty.declarations.anchors import NearLabel
from tenforty.declarations.model import FormDeclaration, expand
from tenforty.declarations.validate import validate
from tenforty.verification import anchors as anchor_eval
from tenforty.verification import crosscheck as crosscheck_mod
from tenforty.verification import emit_manifest
from tenforty.verification.batteries import BATTERIES
from tenforty.verification.coverage import coverage_cells
from tenforty.verification.pending import PENDING_DECLARATIONS

REPO_ROOT = Path(__file__).resolve().parents[1]
YEARS = (2021, 2022, 2023, 2024, 2025)
FORM = ("federal", "sch_b")
NO_BOXES = {"foreign_accounts_no", "foreign_trust_no"}
TOTALS = {"total_interest", "excludable_savings_bond", "taxable_interest",
          "total_ordinary_dividends"}


def _rows(year):
    """The paper's payer rows: 14 interest; 16 dividend in 2021, else 15."""
    return 14, 16 if year == 2021 else 15


def _row_keys(year):
    interest, dividend = _rows(year)
    return ({f"interest_{c}_{i}" for c in ("payer", "amount")
             for i in range(1, interest + 1)}
            | {f"dividend_{c}_{i}" for c in ("payer", "amount")
               for i in range(1, dividend + 1)})


class SchBDeclarationValidatesTests(unittest.TestCase):
    def test_each_year_declared(self):
        # 2026 has its own checks in tests/test_sch_b_2026.py.
        self.assertEqual(sorted(sch_b.DECLARATIONS), [*YEARS, 2026])
        for year in YEARS:
            decl = sch_b.DECLARATIONS[year]
            with self.subTest(year=year):
                self.assertIsInstance(decl, FormDeclaration)
                self.assertEqual(decl.form, FORM)
                self.assertEqual(decl.key, year)
                interest, dividend = _rows(year)
                self.assertEqual(len(decl.lines),
                                 11 + 2 * (interest - 1) + 2 * (dividend - 1))

    def test_each_year_validates_clean(self):
        for year in YEARS:
            with self.subTest(year=year):
                findings = validate(sch_b.DECLARATIONS[year],
                                    siblings=sch_b.DECLARATIONS.values())
                self.assertEqual(findings, [], "\n".join(
                    f.message for f in findings))

    def test_only_the_grid_cells_carry_exemptions(self):
        # By design (the row-1 Q1 amount cells and the S2 positional rows);
        # no defect exemptions.
        for year in YEARS:
            interest, dividend = _rows(year)
            expected = {"1(Amount)", "5(Amount)"} | {
                f"{line}[{i}]{cell}"
                for line, rows in (("1", interest), ("5", dividend))
                for i in range(2, rows + 1) for cell in ("", "(Amount)")}
            with self.subTest(year=year):
                self.assertEqual(
                    {ln.line for ln in sch_b.DECLARATIONS[year].lines
                     if ln.inventory_exemption}, expected)

    def test_bound_keys_and_header(self):
        for year in YEARS:
            decl = sch_b.DECLARATIONS[year]
            with self.subTest(year=year):
                self.assertEqual({ln.key for ln in decl.lines if ln.key},
                                 TOTALS | NO_BOXES | _row_keys(year))
                self.assertEqual(set(decl.not_printed),
                                 {"taxpayer_name", "taxpayer_ssn"})

    def test_postures(self):
        # Totals value-only; every payer-row cell two-state (absent when the
        # return has fewer payers); Part III's two "No" boxes value-only.
        for year in YEARS:
            lines = sch_b.DECLARATIONS[year].lines
            with self.subTest(year=year):
                self.assertEqual(
                    {ln.key for ln in lines if ln.key and ln.single_state
                     is None}, _row_keys(year))
                self.assertEqual(
                    {ln.key for ln in lines if ln.single_state == "value"},
                    TOTALS | NO_BOXES)
                self.assertEqual(
                    sorted(ln.line for ln in lines
                           if ln.single_state == "nothing"),
                    ["7b"])

    def test_the_documented_witness_discrepancies_are_the_raw_findings(self):
        for year in YEARS:
            decl = sch_b.DECLARATIONS[year]
            by_line = {ln.line: ln.line_id for ln in expand(decl, {})}
            raw = crosscheck_mod.crosscheck(
                decl, propose.stylesheet_lines("sch_b", year))
            in_force = crosscheck_mod.discrepancies_in_force(sch_b, year)
            with self.subTest(year=year):
                self.assertEqual(set(in_force),
                                 {by_line[f.line] for f in raw})
                self.assertEqual(crosscheck_mod.crosscheck(
                    decl, propose.stylesheet_lines("sch_b", year),
                    discrepancies=in_force), [])

    def test_explicit_phrases_print_exactly_once(self):
        # The anchor evaluator matches whole printed tokens: a phrase that
        # ends mid-token prints zero times.
        for year in YEARS:
            words = anchor_eval._page_words(
                str(REPO_ROOT / "pdfs" / "federal" / str(year)
                    / "f1040sb.pdf"), 0)
            for ln in sch_b.DECLARATIONS[year].lines:
                if not isinstance(ln.anchor, NearLabel):
                    continue
                with self.subTest(year=year, line=ln.line):
                    self.assertEqual(len(anchor_eval._phrase_boxes(
                        words, ln.anchor.phrase)), 1, ln.anchor.phrase)

    def test_graduated(self):
        # Graduated: registered for every year and off the pending list,
        # together (a registered form that is still pending is a hard
        # registry error).
        self.assertNotIn(FORM, PENDING_DECLARATIONS)
        for year in YEARS:
            with self.subTest(year=year):
                self.assertIs(registry.for_form(FORM, year),
                              sch_b.DECLARATIONS[year])



def _sch_b_records():
    """(row id, RecordedForm) for every Schedule B the registered batteries
    emit natively (states observed, no expected values)."""
    manifest = emit_manifest.load_manifest()
    records = []
    for battery in BATTERIES:
        for name, year, build in battery.scenarios():
            rid = emit_manifest.row_id(battery.name, name, year)
            row = manifest.get(rid)
            if not row or row["routing"] != "native" or row["refusal"]:
                continue
            if not any(f.startswith("federal/sch_b") for f in row["forms"]):
                continue
            out = Path(tempfile.mkdtemp()) / "out"
            records += [(rid, rec) for rec in emit_manifest.emit(
                battery, build(), out).record if rec.form == FORM]
    return records


class SchBCoverageTests(unittest.TestCase):
    """Every declared state is exercised, every year: emit_battery_sch_b's
    full payer grid observes every row's value state; the single-payer rows
    observe the rest absent."""

    @classmethod
    def setUpClass(cls):
        cls.records = _sch_b_records()

    def test_every_year_has_records(self):
        self.assertEqual(sorted({rec.key for _, rec in self.records}),
                         list(YEARS))

    def test_no_cell_is_uncovered(self):
        report = coverage_cells(self.records,
                                [sch_b.DECLARATIONS[y] for y in YEARS])
        self.assertEqual(list(report.uncovered), [], "\n".join(
            map(str, report.uncovered)))


if __name__ == "__main__":
    unittest.main()
