"""Form 540 side 4: a line for each voluntary contribution fund.

The funds and codes come from each year's form: every one is named in its
box's own description in the PDF.
"""

import contextlib
import dataclasses
import re
import unittest
from unittest import mock

from pypdf import PdfReader

from tenforty import voluntary_contributions as funds
from tenforty.mappings.pdf_f540 import PdfF540
from tenforty.models import FilingStatus
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import CA_YEARS, REPO_ROOT, emit_ca, make_ca_scenario


def form_boxes(year):
    """code -> (box, fund name), as the blank form describes its boxes."""
    path = REPO_ROOT / f"pdfs/california/{year}/f540.pdf"
    out = {}
    for box, field in PdfReader(str(path)).get_fields().items():
        text = " ".join(str(field.get("/TU") or "").split())
        if match := re.search(r"Code (4\d\d)\. (.*)", text):
            out[match[1]] = (box, match[2])
    return out


def simple(name):
    name = name.replace("See instructions", "").replace("A L S", "ALS")
    name = name.replace(" and Parks Pass", "/Parks Pass").replace("’", "'")
    return name.strip(". ")


def gift(code, amount):
    return {"fund_code": code, "amount": amount}


def emit(year, *gifts, senior=False):
    filer = make_ca_scenario(year)
    seniors = contextlib.nullcontext()
    if senior and year == 2025:
        # Federal returns with a filer over 65 are refused for 2025 (Schedule
        # 1-A), so only California's own count can say so here.
        seniors = mock.patch(
            "tenforty.forms.f540.ca_senior_count", return_value=1)
    elif senior:
        filer = dataclasses.replace(filer, config=dataclasses.replace(
            filer.config, birthdate="1950-01-01"))
    with seniors:
        results, pdfs = emit_ca(
            filer, ca540={"voluntary_contributions": [*gifts]})
    return results, {
        name: field.get("/V")
        for name, field in PdfReader(str(pdfs["f540"])).get_fields().items()}


class FormTests(unittest.TestCase):
    def test_the_funds_are_the_ones_on_each_years_form(self):
        for year, count in zip(CA_YEARS, (21, 20, 18, 18, 18)):
            with self.subTest(year=year):
                boxes = form_boxes(year)
                self.assertEqual(len(boxes), count)
                self.assertEqual(
                    {code: name.replace("’", "'")
                     for code, name in funds.for_year(year).items()},
                    {code: simple(name) for code, (_, name) in boxes.items()})

    def test_every_fund_prints_on_its_own_line(self):
        for year in CA_YEARS:
            boxes = form_boxes(year)
            # A different amount for each fund; the filer is over 65, so the
            # seniors fund (code 400) is open too.
            amounts = {code: 11 + i for i, code in enumerate(sorted(boxes))}
            results, printed = emit(
                year, *(gift(c, float(a)) for c, a in amounts.items()),
                senior=True)
            with self.subTest(year=year):
                self.assertEqual(
                    {code: printed[box] for code, (box, _) in boxes.items()},
                    {code: str(a) for code, a in amounts.items()})
                total = PdfF540.get_mapping(year)["f540_voluntary_contributions"]
                self.assertEqual(printed[total], str(sum(amounts.values())))

    def test_unused_fund_lines_stay_blank(self):
        for year in CA_YEARS:
            with self.subTest(year=year):
                _, printed = emit(year, gift("401", 25.0))
                self.assertEqual(
                    {code: printed[box]
                     for code, (box, _) in form_boxes(year).items()
                     if printed[box]}, {"401": "25"})

    def test_line_110_is_the_sum_of_the_printed_lines(self):
        # 10.40 twice is 20.80; the form shows 10 and 10, so 20. Two gifts to
        # one fund share its line: 20.80 prints as 21.
        for year in CA_YEARS:
            with self.subTest(year=year):
                results, _ = emit(year, gift("401", 10.4), gift("403", 10.4))
                self.assertEqual(results["f540_voluntary_contributions"], 20)
                results, _ = emit(year, gift("401", 10.4), gift("401", 10.4))
                self.assertEqual(results["f540_contribution_401"], 21)
                self.assertEqual(results["f540_voluntary_contributions"], 21)


class CodeTests(unittest.TestCase):
    def _load(self, year, *gifts):
        return _load_ca540({"voluntary_contributions": [*gifts]},
                           year).voluntary_contributions

    def _refused(self, year, given):
        with self.assertRaises(ValueError) as ctx:
            self._load(year, given)
        return str(ctx.exception)

    def test_a_number_without_quotes_is_accepted(self):
        self.assertEqual(self._load(2025, gift(401, 5.0))[0].fund_code, "401")

    def test_the_old_code_for_alzheimers_still_works(self):
        for year in CA_YEARS:
            with self.subTest(year=year):
                loaded, = self._load(year, gift("ALZ", 5.0))
                self.assertEqual(loaded.fund_code, "401")

    def test_old_codes_that_match_no_single_fund_are_refused(self):
        for code in ("WLD", "KID"):
            with self.subTest(code=code):
                message = self._refused(2024, gift(code, 5.0))
                self.assertIn(code, message)
                self.assertIn("401 (Alzheimer", message)

    def test_a_fund_from_another_year_is_refused_and_the_valid_ones_named(self):
        for year, code in ((2021, "447"), (2022, "443"), (2023, "431"),
                           (2024, "440"), (2025, "410")):
            with self.subTest(year=year):
                message = self._refused(year, gift(code, 5.0))
                self.assertIn(f"'{code}'", message)
                self.assertIn(str(year), message)
                for valid in form_boxes(year):
                    self.assertIn(f"{valid} (", message)

    def test_a_code_set_in_python_is_checked_too(self):
        from tenforty.forms.f540 import compute
        from tenforty.models import CA540Return, VoluntaryContribution
        with self.assertRaisesRegex(ValueError, "'WLD'"):
            compute(year=2024, filing_status=FilingStatus.SINGLE,
                    federal_agi=50_000, ca_agi=50_000,
                    ca540=CA540Return(voluntary_contributions=[
                        VoluntaryContribution("WLD", 5.0)]))

    def test_a_misnamed_key_is_explained(self):
        # The starter template used to call the key `name`.
        self.assertIn("fund_code", self._refused(
            2024, {"name": "401", "amount": 5.0}))
        self.assertIn("amount", self._refused(2024, {"fund_code": "401"}))


class AmountTests(unittest.TestCase):
    def test_less_than_a_dollar_is_refused(self):
        for amount in (0.99, 0.0, -5.0):
            with self.subTest(amount=amount):
                with self.assertRaisesRegex(ValueError, r"\$1 or more"):
                    emit(2024, gift("401", amount))
        results, _ = emit(2024, gift("401", 1.0))
        self.assertEqual(results["f540_voluntary_contributions"], 1)

    def test_the_seniors_fund_has_the_booklets_limit(self):
        for year, limit in zip(CA_YEARS, (129, 140, 144, 149, 153)):
            with self.subTest(year=year):
                results, _ = emit(year, gift("400", float(limit)),
                                  senior=True)
                self.assertEqual(results["f540_contribution_400"], limit)
                with self.assertRaisesRegex(ValueError, f"400.*{limit}"):
                    emit(year, gift("400", limit + 1.0), senior=True)

    def test_the_seniors_fund_is_closed_to_younger_filers(self):
        with self.assertRaisesRegex(ValueError, "400.*65"):
            emit(2024, gift("400", 5.0))

    def test_a_couple_over_65_may_give_twice_as_much(self):
        base = make_ca_scenario(2024, FilingStatus.MARRIED_FILING_JOINTLY)
        filer = dataclasses.replace(base, config=dataclasses.replace(
            base.config, birthdate="1950-01-01", spouse_first_name="Sam",
            spouse_last_name="Test", spouse_ssn="000-00-0000",
            spouse_birthdate="1951-01-01"))
        results, _ = emit_ca(filer, ca540={
            "voluntary_contributions": [gift("400", 298.0)]})
        self.assertEqual(results["f540_contribution_400"], 298)
        with self.assertRaisesRegex(ValueError, "298"):
            emit_ca(filer, ca540={
                "voluntary_contributions": [gift("400", 299.0)]})


if __name__ == "__main__":
    unittest.main()
