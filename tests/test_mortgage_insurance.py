"""The deduction for mortgage insurance premiums (Schedule A line 8d).

2021 is computed with INVENTED params, on purpose: these tests check the rule,
and tests/test_params_attestation.py checks the official values.
"""
import dataclasses
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import openpyxl
import yaml

from tenforty import __main__ as cli
from tenforty import mortgage_insurance
from tenforty.forms import sch_a
from tenforty.mappings.f1040 import F1040
from tenforty.models import FilingStatus, Form1098, ItemizedDeductions, W2
from tenforty.oracle.flattener import flatten_scenario
from tenforty.orchestrator import (
    ReturnOrchestrator, _scenario_with_effective_itemized)
from tenforty.params.federal import load
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import battery_for
from tests.helpers import (
    SPREADSHEETS_DIR, make_simple_scenario, scope_out_attestation_defaults)

SYNTHETIC = {
    "mortgage_insurance_phaseout_start": {
        s.value: 79_000 for s in FilingStatus},
    "mortgage_insurance_phaseout_step": {s.value: 700 for s in FilingStatus},
    "mortgage_insurance_phaseout_rate_per_step": 0.25,
}
QUALIFY = "mortgage_insurance_premiums_qualify"
LATER_YEARS = (2022, 2023, 2024, 2025)


def synthetic_2021(**overrides):
    return mock.patch(
        "tenforty.params.federal.y2021.PARAMS",
        dataclasses.replace(load(2021), **{**SYNTHETIC, **overrides}))


def form1098(premiums=1_000.0, **kwargs):
    return {"lender": "Example Bank", "mortgage_interest": 16_000.0,
            "mortgage_insurance_premiums": premiums, **kwargs}


def data(year=2021, wages=78_000.0, **extra):
    return {
        "config": {
            "year": year, "filing_status": "single",
            "birthdate": "1985-06-15", "state": "CA",
            "first_name": "Test", "last_name": "Example",
            "ssn": "000-00-0000", "digital_assets": False,
            **scope_out_attestation_defaults(),
            "has_foreign_trust": False,
        },
        "w2s": [{
            "employer": "Example Co", "wages": wages,
            "federal_tax_withheld": 9_000.0, "ss_wages": wages,
            "ss_tax_withheld": round(wages * 0.062, 2),
            "medicare_wages": wages,
            "medicare_tax_withheld": round(wages * 0.0145, 2)}],
        **extra,
    }


def loaded(contents):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "s.yaml"
        path.write_text(yaml.safe_dump(contents))
        return load_scenario(path)


def computed(scenario):
    with tempfile.TemporaryDirectory() as tmp:
        return ReturnOrchestrator(
            spreadsheets_dir=Path(tmp), work_dir=Path(tmp)
        ).compute_federal(scenario)


class InputTests(unittest.TestCase):
    def test_the_block_field_loads(self):
        with synthetic_2021():
            s = loaded(data(**{QUALIFY: True}, itemized_deductions={
                "mortgage_insurance_premiums": 1_000.0}))
        self.assertEqual(
            s.itemized_deductions.mortgage_insurance_premiums, 1_000.0)

    def test_the_answer_loads_as_true_false_or_unstated(self):
        for extra, expected in (({QUALIFY: True}, True),
                                ({QUALIFY: False}, False), ({}, None)):
            with self.subTest(extra=extra):
                self.assertIs(
                    getattr(loaded(data(**extra)), QUALIFY), expected)

    def test_a_quoted_answer_refuses(self):
        with self.assertRaisesRegex(ValueError, QUALIFY):
            loaded(data(**{QUALIFY: "true"}))

    def test_stated_premiums_adds_the_1098s_and_the_block_wins(self):
        s = make_simple_scenario()
        s.form1098s = [Form1098("A", 1.0, mortgage_insurance_premiums=300.25),
                       Form1098("B", 1.0, mortgage_insurance_premiums=200.0)]
        self.assertEqual(mortgage_insurance.stated_premiums(s), 500.25)
        s.itemized_deductions = ItemizedDeductions(
            mortgage_insurance_premiums=70.0)
        self.assertEqual(mortgage_insurance.stated_premiums(s), 70.0)

    def test_1098_premiums_reach_schedule_a_only_when_deductible(self):
        for year in (2021, *LATER_YEARS):
            with self.subTest(year=year), synthetic_2021():
                s = make_simple_scenario()
                s.config = dataclasses.replace(s.config, year=year)
                s.form1098s = [
                    Form1098("A", 9.0, mortgage_insurance_premiums=300.0)]
                it = _scenario_with_effective_itemized(s).itemized_deductions
                self.assertEqual(it.mortgage_insurance_premiums,
                                 300.0 if year == 2021 else 0.0)


class QuestionTests(unittest.TestCase):
    def _refuses(self, contents, *phrases):
        with synthetic_2021(), self.assertRaises(
                (ValueError, NotImplementedError)) as caught:
            loaded(contents)
        for phrase in phrases:
            self.assertIn(phrase, str(caught.exception))

    def _loads(self, contents):
        with synthetic_2021():
            return loaded(contents)

    def test_a_negative_premium(self):
        for extra in ({"form1098s": [form1098(-5.0), form1098(500.0)]},
                      {"itemized_deductions": {
                          "mortgage_insurance_premiums": -5.0}}):
            with self.subTest(extra=extra):
                self._refuses(data(**{QUALIFY: True}, **extra),
                              "negative", "amount you actually paid")
        self._loads(data(**{QUALIFY: True}, form1098s=[form1098(5.0)]))

    def test_1098_premiums_left_out_of_the_block(self):
        block = {"mortgage_interest": 16_000.0}
        contents = data(**{QUALIFY: True}, form1098s=[form1098()],
                        itemized_deductions=block)
        self._refuses(contents, "$1,000.00", "Copy", "remove it from the")
        block["mortgage_insurance_premiums"] = 1_000.0
        self._loads(contents)

    def test_block_premiums_in_a_year_without_the_deduction(self):
        for year in LATER_YEARS:
            with self.subTest(year=year):
                contents = data(year, itemized_deductions={
                    "mortgage_insurance_premiums": 1_000.0})
                self._refuses(contents, str(year), "Remove")
                contents["itemized_deductions"] = {}
                self._loads(contents)

    def test_unanswered(self):
        for extra in ({"form1098s": [form1098()]},
                      {"itemized_deductions": {
                          "mortgage_insurance_premiums": 1_000.0}}):
            with self.subTest(extra=extra):
                self._refuses(
                    data(**extra), QUALIFY, "December 31, 2006",
                    "buy, build or substantially improve",
                    "main home or second home", "your share", "prepaid",
                    "after 2021")
                self._loads(data(**{QUALIFY: True}, **extra))

    def test_not_qualifying(self):
        contents = data(**{QUALIFY: False}, form1098s=[form1098()])
        self._refuses(contents, "remove the premiums",
                      "only the part that qualifies", "Form 1098 entry")
        contents["form1098s"] = [form1098(0.0)]
        self._loads(contents)

    def test_a_return_without_premiums_is_never_asked(self):
        self._loads(data(form1098s=[form1098(0.0)]))
        self._loads(data(itemized_deductions={"mortgage_interest": 1.0}))

    def test_later_years_accept_an_amount_only_on_the_1098(self):
        for year in LATER_YEARS:
            for extra in ({}, {"itemized_deductions": {
                    "mortgage_interest": 16_000.0}}):
                with self.subTest(year=year, extra=extra):
                    self._loads(data(year, form1098s=[form1098()], **extra))


class DeductiblePremiumTests(unittest.TestCase):
    def test_each_step(self):
        view = dataclasses.replace(load(2021), **SYNTHETIC).for_status("single")
        for premium, agi, expected in (
                (1_000, 78_999, 1_000), (1_000, 79_000, 1_000),
                (1_000, 79_001, 750), (1_000, 79_700, 750),
                (1_000, 79_701, 500), (1_000, 81_100, 250),
                (1_000, 81_101, 0), (1_000, 200_000, 0),
                (1_002, 79_001, 751)):
            with self.subTest(premium=premium, agi=agi):
                self.assertEqual(mortgage_insurance.deductible_premium(
                    premium, agi, view), expected)

    def test_each_status_uses_its_own_column(self):
        params = dataclasses.replace(load(2021), **{
            **SYNTHETIC,
            "mortgage_insurance_phaseout_start": {
                s.value: 40_000 if s.value == "married_filing_separately"
                else 79_000 for s in FilingStatus},
            "mortgage_insurance_phaseout_step": {
                s.value: 350 if s.value == "married_filing_separately"
                else 700 for s in FilingStatus}})
        for status, agi, expected in (("single", 40_351, 1_000),
                                      ("married_filing_separately",
                                       40_351, 500)):
            with self.subTest(status=status):
                self.assertEqual(mortgage_insurance.deductible_premium(
                    1_000, agi, params.for_status(status)), expected)


    def test_the_2021_worksheet_at_both_ends(self):
        # The official limits, not the invented ones: a partial step counts as
        # a whole one, and nothing is left above $109,000 ($54,500).
        for status, agi, expected in (
                ("single", 100_000, 1_000), ("single", 100_001, 900),
                ("single", 101_000, 900), ("single", 101_001, 800),
                ("single", 109_000, 100), ("single", 109_001, 0),
                ("single", 150_000, 0),
                ("married_filing_separately", 50_000, 1_000),
                ("married_filing_separately", 50_001, 900),
                ("married_filing_separately", 50_501, 800),
                ("married_filing_separately", 54_500, 100),
                ("married_filing_separately", 54_501, 0),
                ("married_filing_separately", 80_000, 0)):
            with self.subTest(status=status, agi=agi):
                self.assertEqual(mortgage_insurance.deductible_premium(
                    1_000, agi, load(2021).for_status(status)), expected)


class ScheduleATests(unittest.TestCase):
    LINES = ("sch_a_line_8d_mortgage_insurance",
             "sch_a_line_8e_mortgage_total")

    def test_both_inputs_reach_lines_8d_8e_10_and_17(self):
        for extra in ({"form1098s": [form1098()]},
                      {"itemized_deductions": {
                          "mortgage_interest": 16_000.0,
                          "mortgage_insurance_premiums": 1_000.0}}):
            for wages, expected in ((78_000.0, 1_000), (79_001.0, 750)):
                with self.subTest(extra=extra, wages=wages), synthetic_2021():
                    s = _scenario_with_effective_itemized(loaded(
                        data(wages=wages, **{QUALIFY: True}, **extra)))
                    out = sch_a.compute(s, {"f1040": {"agi": wages}})
                    self.assertEqual(out[self.LINES[0]], expected)
                    self.assertEqual(out[self.LINES[1]], 16_000 + expected)
                    self.assertEqual(out["sch_a_line_10_interest_total"],
                                     16_000 + expected)
                    self.assertEqual(out["sch_a_line_17_total"],
                                     16_000 + expected)
                    self.assertEqual(out["schedule_a_total"],
                                     16_000 + expected)

    def test_a_whole_return_deducts_it(self):
        with synthetic_2021():
            without = computed(loaded(data(form1098s=[form1098(0.0)])))
            with_it = computed(loaded(data(
                **{QUALIFY: True}, form1098s=[form1098()])))
        self.assertEqual(without["taxable_income"]
                         - with_it["taxable_income"], 1_000)

    def test_no_deduction_adds_no_line(self):
        for wages, premiums in ((78_000.0, 0.0), (200_000.0, 1_000.0)):
            with self.subTest(wages=wages), synthetic_2021():
                s = _scenario_with_effective_itemized(loaded(data(
                    wages=wages, **{QUALIFY: True},
                    form1098s=[form1098(premiums)])))
                out = sch_a.compute(s, {"f1040": {"agi": wages}})
                self.assertNotIn(self.LINES[0], out)
                self.assertEqual(out[self.LINES[1]], 16_000)
                self.assertEqual(out["sch_a_line_10_interest_total"], 16_000)

    def test_a_direct_call_in_a_later_year_raises(self):
        for year in LATER_YEARS:
            with self.subTest(year=year):
                s = make_simple_scenario()
                s.config = dataclasses.replace(s.config, year=year)
                s.itemized_deductions = ItemizedDeductions(
                    mortgage_insurance_premiums=1.0)
                with self.assertRaisesRegex(ValueError, "premiums"):
                    sch_a.compute(s, {"f1040": {"agi": 50_000}})


class BatteryRowTests(unittest.TestCase):
    """The rows that compare tenforty with the vendor workbook must reach the
    deduction. These use the real 2021 params."""

    def test_the_rows_deduct_all_and_part_of_the_premiums(self):
        rows = dict(battery_for(2021))
        for name, part in (("mortgage_insurance_full__single", False),
                           ("mortgage_insurance_reduced__single", True)):
            with self.subTest(name=name):
                s = rows[name]()
                result = computed(s)
                line_8d = result["schedule_a_total"] - 20_000
                self.assertGreater(line_8d, 0)
                self.assertEqual(line_8d < 1_500, part)
                self.assertGreater(result["schedule_a_total"],
                                   load(2021).standard_deduction["single"])


class HandWorkedReturnTests(unittest.TestCase):
    """Four invented 2021 returns, worked by hand from the official 2021 form
    and instructions by someone who had not seen this code. These use the real
    2021 params."""

    LINES = {
        "5e": "sch_a_line_5e_salt_capped",
        "8a": "sch_a_line_8a_mortgage_interest",
        "8d": "sch_a_line_8d_mortgage_insurance",
        "8e": "sch_a_line_8e_mortgage_total",
        "10": "sch_a_line_10_interest_total",
        "14": "sch_a_line_14_charity_total",
        "17": "sch_a_line_17_total",
    }
    # status, AGI, state tax, property tax, interest, premiums, gifts
    # -> lines 5e, 8a, 8d, 8e, 10, 14, 17
    RETURNS = {
        "A": (("single", 84_300, 0, 4_215, 9_840, 1_326, 1_150),
              (4_215, 9_840, 1_326, 11_166, 11_166, 1_150, 16_531)),
        "B": (("married_filing_jointly", 103_450, 0, 7_260, 21_375, 2_418,
               2_900),
              (7_260, 21_375, 1_451, 22_826, 22_826, 2_900, 32_986)),
        "C": (("head_of_household", 112_700, 0, 6_135, 16_480, 1_875, 900),
              (6_135, 16_480, 0, 16_480, 16_480, 900, 23_515)),
        "D": (("single", 105_200, 6_480, 7_915, 18_260, 1_640, 900),
              (10_000, 18_260, 656, 18_916, 18_916, 900, 29_816)),
    }

    def test_every_line_matches(self):
        for name, (facts, expected) in self.RETURNS.items():
            status, agi, state, prop, interest, premiums, gifts = facts
            s = make_simple_scenario()
            s.config = dataclasses.replace(
                s.config, year=2021, filing_status=status,
                spouse_birthdate="1986-07-04" if name == "B" else None)
            s.mortgage_insurance_premiums_qualify = True
            s.itemized_deductions = ItemizedDeductions(
                state_income_tax=state, property_tax=prop,
                mortgage_interest=interest,
                mortgage_insurance_premiums=premiums,
                charitable_contributions=gifts)
            out = sch_a.compute(s, upstream={"f1040": {"agi": agi}})
            got = {line: out.get(key, 0) for line, key in self.LINES.items()}
            with self.subTest(name):
                self.assertEqual(
                    got, dict(zip(self.LINES, expected, strict=True)))


class WorkbookTests(unittest.TestCase):
    """The path for filing statuses outside the native spine."""

    def test_only_2021_maps_the_workbook_cell(self):
        key = "mortgage_insurance_premiums"
        self.assertEqual(F1040.get_inputs(2021)[key], "S46")
        self.assertEqual(F1040.SHEET_MAP[2021][key], "Sch. A")
        for year in LATER_YEARS:
            with self.subTest(year=year):
                self.assertNotIn(key, F1040.get_inputs(year))
                self.assertNotIn(key, F1040.SHEET_MAP[year])

    def test_the_cell_is_the_input_for_line_8d(self):
        path = SPREADSHEETS_DIR / "federal" / "2021" / "1040.xlsx"
        if not path.exists():
            self.skipTest("2021 workbook not present")
        sheet = openpyxl.load_workbook(path)["Sch. A"]
        self.assertIsNone(sheet["S46"].value)
        self.assertFalse(sheet["S46"].protection.locked)
        self.assertEqual(sheet["L46"].value, "8d")
        self.assertIn("S46", sheet["M46"].value)

    def test_only_2021_sends_the_1098_premiums(self):
        for year in (2021, *LATER_YEARS):
            with self.subTest(year=year), synthetic_2021():
                s = make_simple_scenario()
                s.config = dataclasses.replace(s.config, year=year)
                s.form1098s = [
                    Form1098("A", 1.0, mortgage_insurance_premiums=300.0),
                    Form1098("B", 1.0, mortgage_insurance_premiums=200.0)]
                flat = flatten_scenario(s)
                self.assertEqual(flat.get("mortgage_insurance_premiums"),
                                 500.0 if year == 2021 else None)

    def test_premiums_in_the_block_refuse(self):
        s = make_simple_scenario()
        s.config = dataclasses.replace(
            s.config, year=2021, filing_status="married_filing_separately")
        with tempfile.TemporaryDirectory() as tmp:
            orchestrator = ReturnOrchestrator(
                spreadsheets_dir=Path(tmp), work_dir=Path(tmp))
            s.itemized_deductions = ItemizedDeductions(
                mortgage_insurance_premiums=300.0)
            with self.assertRaisesRegex(
                    NotImplementedError, "mortgage insurance premiums"):
                orchestrator._compute_1040_via_workbook(s)
            # Without them it goes on, and stops at the missing workbook.
            s.itemized_deductions = ItemizedDeductions()
            with self.assertRaises(FileNotFoundError):
                orchestrator._compute_1040_via_workbook(s)


class NoteTests(unittest.TestCase):
    def test_later_years_name_the_year_and_the_amount(self):
        for year in LATER_YEARS:
            for extra in ({}, {"itemized_deductions": {
                    "mortgage_interest": 16_000.0}}):
                with self.subTest(year=year, extra=extra):
                    note = mortgage_insurance.not_deductible_note(loaded(
                        data(year, form1098s=[form1098()], **extra)))
                    self.assertIn(str(year), note)
                    self.assertIn("$1,000.00", note)

    def test_no_note_in_2021_or_without_premiums(self):
        with synthetic_2021():
            self.assertIsNone(mortgage_insurance.not_deductible_note(loaded(
                data(**{QUALIFY: True}, form1098s=[form1098()]))))
        self.assertIsNone(mortgage_insurance.not_deductible_note(loaded(
            data(2024, form1098s=[form1098(0.0)]))))
        self.assertIsNone(
            mortgage_insurance.not_deductible_note(loaded(data(2024))))

    def test_the_premiums_change_no_later_year_figure(self):
        for year in LATER_YEARS:
            with self.subTest(year=year):
                self.assertEqual(
                    computed(loaded(data(year, form1098s=[form1098()]))),
                    computed(loaded(data(year, form1098s=[form1098(0.0)]))))

    def _printed(self, contents, *arguments, patches=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.yaml"
            path.write_text(yaml.safe_dump(contents))
            path.with_suffix(".ca.yaml").write_text("{}")
            out = io.StringIO()
            with redirect_stdout(out), mock.patch(
                    "sys.argv", ["tenforty", arguments[0], str(path),
                                 *arguments[1:]]):
                self.assertEqual(cli.main(), 0)
            return out.getvalue()

    def test_the_federal_command_prints_it(self):
        self.assertIn("is not deductible for tax year 2024", self._printed(
            data(2024, form1098s=[form1098()]), "federal"))
        self.assertNotIn("not deductible", self._printed(
            data(2024, form1098s=[form1098(0.0)]), "federal"))

    def test_the_california_command_prints_it(self):
        with mock.patch.object(
                ReturnOrchestrator, "run_full_california_return",
                return_value=({}, {})), mock.patch.object(
                cli, "_assemble_packets_and_prune", return_value=({}, [])):
            self.assertIn("is not deductible for tax year 2024", self._printed(
                data(2024, form1098s=[form1098()]),
                "ca", "--output-dir", "unused"))


if __name__ == "__main__":
    unittest.main()
