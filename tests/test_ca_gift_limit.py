"""Gifts to charity on Schedule CA (540) Part II lines 11-14 (issue #48).

Each return was worked by hand from that year's form before the code ran.
Unless a test says otherwise the filer is single with 80,000 of wages and
4,000 of California withholding, so California's limit, 50% of federal AGI,
is 40,000. Line 5e: 4,000 in A, 4,000 taken out in B.
"""

import dataclasses
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

from tenforty import __main__ as cli
from tenforty import charitable
from tenforty.models import FilingStatus, ItemizedDeductions
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import _load_ca540
from tenforty.summary import SNAPSHOT_SCHEMA, cover_table
from tests._ca_emit_helpers import CA_YEARS, REPO_ROOT, emit_ca, make_ca_scenario
from tests.test_ca_part_ii_adjustments import entry, page

SEATING = "college-athletic-seating-rights-disallowed-federally-tcja"
DISALLOWED = "postsecondary-charitable-deduction-ca-disallows-for"
EASEMENT = "conservation-easement-2-5x-basis-secure-2-0-ca-adds-back"
CARRYOVER = "federal-charitable-carryover-may-be-smaller-than-ca"
CAP_ROWS = ("cash-charitable-deduction-cap-federal-60-agi-ca-50-of",
            "cash-charitable-deduction-cap-federal-60-agi-ca-50-of-2")


def giver(year, gifts, wages=80_000.0, all_cash=True, election=None,
          status=FilingStatus.SINGLE):
    base = make_ca_scenario(year, status)
    config = base.config
    if status is FilingStatus.MARRIED_FILING_JOINTLY:
        config = dataclasses.replace(
            config, spouse_first_name="Sam", spouse_last_name="Test",
            spouse_ssn="000-00-0000", spouse_birthdate="1980-01-01")
    return dataclasses.replace(
        base, config=config,
        w2s=[dataclasses.replace(base.w2s[0], wages=wages)],
        itemized_deductions=ItemizedDeductions(charitable_contributions=gifts),
        charitable_gifts_all_cash_to_public_charities=all_cash,
        elects_2021_qualified_charitable_contributions=election)


# (name, year, gifts, election, entries, gift boxes, 17, 30, CA carryover)
WORKED = (
    ("over 50%, under the federal 60%", 2024, 45_000, None, [],
     {"11A": 45_000, "11B": 5_000, "14A": 45_000, "14B": 5_000},
     (49_000, 9_000, 0), 40_000, 5_000),
    # Column A is the federal 48,000; California starts from all 60,000.
    ("over both limits", 2023, 60_000, None, [],
     {"11A": 48_000, "11B": 8_000, "14A": 48_000, "14B": 8_000},
     (52_000, 12_000, 0), 40_000, 20_000),
    # 2021 instructions: California "does not conform" to the "increased
    # limitations and carryovers" for 2020 and 2021 gifts.
    ("the 2021 federal election", 2021, 70_000, True, [],
     {"11A": 70_000, "11B": 30_000, "14A": 70_000, "14B": 30_000},
     (74_000, 34_000, 0), 40_000, 30_000),
    ("seating rights share the limit", 2022, 38_000, None,
     [entry(SEATING, 5_000)],
     {"11A": 38_000, "11B": 3_000, "11C": 5_000,
      "14A": 38_000, "14B": 3_000, "14C": 5_000},
     (42_000, 7_000, 5_000), 40_000, 3_000),
    ("a disallowed gift", 2025, 20_000, None, [entry(DISALLOWED, 6_000)],
     {"11A": 20_000, "11B": 6_000, "14A": 20_000, "14B": 6_000},
     (24_000, 10_000, 0), 14_000, 0),
    # 50,000 - 12,000 = 38,000 fits the limit; column A is only 48,000.
    ("a disallowed gift comes out before the limit", 2024, 50_000, None,
     [entry(DISALLOWED, 12_000)],
     {"11A": 48_000, "11B": 10_000, "14A": 48_000, "14B": 10_000},
     (52_000, 14_000, 0), 38_000, 0),
    # This year's cash, then the easement, then the carryover.
    ("easement, then carryover", 2023, 30_000, None,
     [entry(CARRYOVER, 6_000), entry(EASEMENT, 8_000)],
     {"11A": 30_000, "12C": 8_000, "13C": 2_000,
      "14A": 30_000, "14C": 10_000},
     (34_000, 4_000, 10_000), 40_000, 4_000),
    ("nothing left for the carryover", 2023, 35_000, None,
     [entry(EASEMENT, 8_000), entry(CARRYOVER, 1_000)],
     {"11A": 35_000, "12C": 5_000, "14A": 35_000, "14C": 5_000},
     (39_000, 4_000, 5_000), 40_000, 4_000),
)


def nonzero(cells):
    return {token: text for token, text in cells.items() if text != "0"}


class WorkedReturnTests(unittest.TestCase):
    def test_every_box(self):
        for name, year, gifts, election, entries, boxes, line_17, line_30, \
                carryover in WORKED:
            with self.subTest(name):
                results, pdfs = emit_ca(
                    giver(year, float(gifts), election=election),
                    ca540={"divergences": entries})
                expected = {
                    "5aA": 4_000, "5aB": 4_000, "5dA": 4_000, "5eA": 4_000,
                    "5eB": 4_000, "7A": 4_000, "7B": 4_000, **boxes,
                    **dict(zip(("17A", "17B", "17C"), line_17)),
                    **dict.fromkeys(("18", "26", "28", "29", "30"), line_30)}
                self.assertEqual(
                    nonzero(page(year, pdfs["sch_ca"])),
                    {t: str(v) for t, v in expected.items() if v})
                self.assertEqual(results["f540_deduction"], line_30)
                self.assertEqual(results["sch_ca_ca_agi"], 80_000)
                self.assertEqual(
                    results.get("ca_charitable_carryover", 0), carryover)

    def test_at_the_limit_nothing_is_taken_off(self):
        for year in CA_YEARS:
            with self.subTest(year=year):
                results, pdfs = emit_ca(giver(year, 40_000.0))
                self.assertNotIn("11B", page(year, pdfs["sch_ca"]))
                self.assertNotIn("ca_charitable_carryover", results)
                results, pdfs = emit_ca(giver(year, 40_001.0))
                self.assertEqual(page(year, pdfs["sch_ca"])["11B"], "1")
                self.assertEqual(results["ca_charitable_carryover"], 1)

    def test_itemizing_for_california_only(self):
        # Joint, 50,000 of wages and no withholding: 26,000 is under the
        # federal standard deduction, 29,200.
        filer = giver(2024, 26_000.0, wages=50_000.0,
                      status=FilingStatus.MARRIED_FILING_JOINTLY)
        filer = dataclasses.replace(filer, w2s=[
            dataclasses.replace(filer.w2s[0], state_tax_withheld=0.0)])
        results, pdfs = emit_ca(filer)
        printed = page(2024, pdfs["sch_ca"])
        self.assertEqual((printed["11A"], printed["11B"], printed["30"]),
                         ("26000", "1000", "25000"))
        self.assertEqual(results["ca_charitable_carryover"], 1_000)
        self.assertIn("sch_a_for_ca", pdfs)

    def test_california_only_with_gifts_over_the_federal_limit_too(self):
        # 2021, joint, 32,000 of wages. Column A is 60%, 19,200, under the
        # 25,100 standard deduction, so the 2021 election is not asked about.
        filer = giver(2021, 20_000.0, wages=32_000.0,
                      status=FilingStatus.MARRIED_FILING_JOINTLY)
        filer = dataclasses.replace(filer, w2s=[
            dataclasses.replace(filer.w2s[0], state_tax_withheld=0.0)])
        results, pdfs = emit_ca(filer)
        printed = page(2021, pdfs["sch_ca"])
        self.assertEqual((printed["11A"], printed["11B"], printed["30"]),
                         ("19200", "3200", "16000"))
        self.assertEqual(results["ca_charitable_carryover"], 4_000)


class QuestionTests(unittest.TestCase):
    """Single, 40,000 of wages, so 20% is 8,000. Federally 4,000 + 9,000 is
    under the 14,600 standard deduction; California's is 5,540."""

    def _filer(self, gifts=9_000.0, **kw):
        return giver(2024, gifts, wages=40_000.0, **kw)

    def test_unanswered_refuses_the_california_return_only(self):
        filer = self._filer(all_cash=None)
        with self.assertRaisesRegex(ValueError, "California") as ctx:
            emit_ca(filer)
        self.assertIn("charitable_gifts_all_cash_to_public_charities",
                      str(ctx.exception))
        self.assertIn("20%", str(ctx.exception))
        orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets", work_dir=Path("."))
        self.assertEqual(
            orch.compute_federal(filer)["applied_deduction"], 14_600)

    def test_not_all_cash_is_refused_for_california(self):
        with self.assertRaisesRegex(NotImplementedError, "California"):
            emit_ca(self._filer(all_cash=False))

    def test_all_cash_is_calculated(self):
        results, _ = emit_ca(self._filer())
        self.assertEqual(results["f540_deduction"], 9_000)

    def test_at_twenty_percent_nothing_is_asked(self):
        results, _ = emit_ca(self._filer(8_000.0, all_cash=None))
        self.assertEqual(results["f540_deduction"], 8_000)
        with self.assertRaisesRegex(ValueError, "California"):
            emit_ca(self._filer(8_001.0, all_cash=None))

    def test_not_asked_when_itemizing_cannot_win(self):
        # 10,500 is 21% of 50,000 and under the joint 11,080.
        results, _ = emit_ca(giver(
            2024, 10_500.0, wages=50_000.0, all_cash=None,
            status=FilingStatus.MARRIED_FILING_JOINTLY))
        self.assertEqual(results["f540_deduction"], 11_080)

    def test_california_additions_count_toward_twenty_percent(self):
        entries = {"divergences": [entry(SEATING, 2_000)]}
        with self.assertRaisesRegex(ValueError, "California"):
            emit_ca(self._filer(7_000.0, all_cash=None), ca540=entries)
        results, _ = emit_ca(self._filer(7_000.0), ca540=entries)
        self.assertEqual(results["f540_deduction"], 9_000)

    def test_additions_alone_are_not_asked_about(self):
        results, _ = emit_ca(self._filer(0.0, all_cash=None), ca540={
            "divergences": [entry(SEATING, 9_000)]})
        self.assertEqual(results["f540_deduction"], 9_000)


class EntryTests(unittest.TestCase):
    def test_the_limit_rows_are_automatic(self):
        for year in CA_YEARS:
            for row in CAP_ROWS:
                with self.subTest(year=year, row=row):
                    with self.assertRaisesRegex(ValueError, "already makes"):
                        _load_ca540({"divergences": [entry(row, 100)]}, year)

    def test_a_disallowed_gift_must_be_in_the_federal_gifts(self):
        with self.assertRaisesRegex(ValueError, "no federal amount"):
            emit_ca(giver(2024, 0.0), ca540={
                "divergences": [entry(DISALLOWED, 100), entry(SEATING, 9_000)]})
        with self.assertRaisesRegex(ValueError, "21,000.*20,000"):
            emit_ca(giver(2024, 20_000.0), ca540={
                "divergences": [entry(DISALLOWED, 21_000)]})

    def test_an_easement_over_thirty_percent_is_refused(self):
        # California allows an easement up to 30% of federal AGI: 24,000.
        results, _ = emit_ca(giver(2023, 0.0), ca540={
            "divergences": [entry(EASEMENT, 24_000)]})
        self.assertEqual(results["f540_deduction"], 24_000)
        with self.assertRaisesRegex(ValueError, "24,001.*30%.*24,000"):
            emit_ca(giver(2023, 0.0), ca540={
                "divergences": [entry(EASEMENT, 24_001)]})

    def test_rows_with_no_federal_amount_say_so(self):
        for row in (DISALLOWED + "-2",
                    "conservation-easement-federal-50-agi-ca-30-agi",
                    "conservation-easement-carryover-federal-15-yr-ca-5-yr",
                    "pre-1-1-2002-stock-to-private-foundation-federal-fmv-ca"):
            with self.subTest(row):
                with self.assertRaisesRegex(ValueError, "no federal amount"):
                    emit_ca(giver(2024, 20_000.0),
                            ca540={"divergences": [entry(row, 100)]})


class NoteTests(unittest.TestCase):
    def test_the_filer_is_told_the_california_carryover(self):
        note, = charitable.california_notes({"ca_charitable_carryover": 5_000})
        for part in ("$5,000", "California", "five years"):
            self.assertIn(part, note)
        self.assertEqual(charitable.california_notes({}), [])

    def test_the_california_command_prints_it(self):
        with mock.patch.object(
                cli.ReturnOrchestrator, "run_full_california_return",
                return_value=({"ca_charitable_carryover": 5_000}, {})), \
             mock.patch.object(cli, "_assemble_packets_and_prune",
                               return_value=({}, {})), \
             tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.yaml"
            path.write_text((REPO_ROOT / "tests/fixtures/simple_w2.yaml")
                            .read_text())
            ca = Path(tmp) / "ca.yaml"
            ca.write_text(yaml.safe_dump({"ca540": {"use_tax": 0.0}}))
            out = io.StringIO()
            with redirect_stdout(out), mock.patch("sys.argv", [
                    "tenforty", "ca", str(path), str(ca),
                    "--output-dir", tmp]):
                cli.main()
        self.assertIn("$5,000", out.getvalue())

    def test_the_cover_sheet_shows_it(self):
        text = str(cover_table([{
            "schema": SNAPSHOT_SCHEMA, "year": 2024, "label": "Original",
            "results": {"agi": 1, "ca_charitable_carryover": 5_000}}]))
        self.assertIn("Gifts carried to later years, California", text)
        self.assertIn("5,000", text)


if __name__ == "__main__":
    unittest.main()
