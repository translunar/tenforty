"""Schedule CA (540) Part II adjustments the filer enters (issue #48).

Each return below was worked by hand from that year's form before the code
ran. All start from ``itemizing_scenario``, whose page is worked in
tests/test_ca_sch_ca_part_ii_print.py: AGI 80,000, line 17 column A 30,500
(31,500 in 2025), column B 5,000, column C 1,000 (0 in 2025), line 18 26,500.
"""

import dataclasses
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from tenforty.ca_divergences import load_catalog
from tenforty.forms import sch_ca
from tenforty.mappings.pdf_sch_ca import PdfSchCa
from tenforty.models import AmendmentCase
from tenforty.scenario import _load_ca540
from tenforty.params import california as ca_params
from tests import test_amendment_packet_emit as packet_tests
from tests._ca_emit_helpers import (
    CA_YEARS, NO_MINIMUM_TAX_ITEMS, emit_ca, make_ca_scenario)
from tests._schca_tooltips import part_ii_cells
from tests.test_sch_ca_part_ii import _fed as schedule_a
from tests.test_ca_sch_ca_part_ii_print import (
    _expected, _printed, _template, itemizing_scenario)

FOREIGN_TAX = "foreign-property-tax-suspended-federally-ca-allows"
BIG_MORTGAGE = "acquisition-debt-cap-federal-750k-375k-tcja-ca-1m-500k"
HOME_EQUITY = "100k-hel-interest-suspended-federally-unless-used-for"
MORTGAGE_CREDIT = "federal-mortgage-interest-credit-reduces-deduction-no-ca"
INVESTMENT = "investment-interest-form-4952-ftb-3526-ca-amount-may"
CASUALTY = "personal-casualty-theft-suspended-federally-except"
IMPAIRMENT = "form-2106-unreimbursed-impairment-related-work-pre-1-1"
CLAIM_OF_RIGHT = "claim-of-right-deduction-or-credit-ca-uses-ca-tax-rate-ss"
UTILITY = "utility-loan-interest-ca-allows"
UNTAXED = "expenses-of-income-not-taxed-by-ca"
CA_ONLY = "expenses-of-income-taxed-only-by-ca"
LEGISLATOR = "state-legislator-travel-ca-overnight-only"
ADOPTION = "adoption-expenses-claimed-as-ca-credit"
OLD_LINE_27 = "ca-itemized-adjustments-adoption-nontaxable-income"
HSA = "medical-expenses-for-hsa-paid-items-federal-disallows-ca"
PREMIUMS = "se-health-insurance-above-line-if-reclassified-as"
PREMIUMS_PART_I = "se-health-insurance-if-reclassified-as-employee-no"
EMPLOYEE = "2-misc-itemized-deductions-suspended-federally-tcja-ca"
TAX_PREP = "tax-preparation-fees-suspended-federally-tcja-ca-doesn-t"
OTHER = "other-expenses-2-floor-suspended-federally-tcja-ca-doesn"
TYPE_CELLS = {  # the write-in boxes: line 6, 21, 27
    2021: ("4031", "5025", "5032"), 2022: ("5014", "6025", "6032"),
    2023: ("5014", "6025", "6032"),
    2024: tuple(f"540ca_form - {n}" for n in ("5014", "6025", "6032")),
    2025: tuple(f"540ca_form - {n}" for n in ("5014", "6025", "6032"))}
LINE_21_CELL = {2021: "5026", 2022: "6026", 2023: "6026",
                2024: "540ca_form - 6026", 2025: "540ca_form - 6026"}
LINE_27_CELL = {2021: "5033", 2022: "6033", 2023: "6033",
                2024: "540ca_form - 6033", 2025: "540ca_form - 6033"}


def entry(row, amount, **extra):
    return {"id": row, "amount": amount, **extra}


def add(row, amount, **extra):
    return entry(row, amount, direction="add", **extra)


# (name, year, entries, the cells that differ from the base page)
WORKED = (
    ("foreign property tax", 2022, [entry(FOREIGN_TAX, 900)],
     {"6": "Foreign prop. tax", "6C": 900, "7C": 1_900, "17C": 1_900,
      **dict.fromkeys(("18", "26", "28", "29", "30"), 27_400)}),
    ("mortgage interest, three rows", 2023,
     [entry(BIG_MORTGAGE, 3_000), entry(HOME_EQUITY, 1_200),
      entry(MORTGAGE_CREDIT, 500)],
     {"8aC": 4_700, "8eC": 4_700, "10C": 4_700, "17C": 5_700,
      **dict.fromkeys(("18", "26", "28", "29", "30"), 31_200)}),
    ("investment interest", 2024, [add(INVESTMENT, 450)],
     {"9C": 450, "10C": 450, "17C": 1_450,
      **dict.fromkeys(("18", "26", "28", "29", "30"), 26_950)}),
    ("casualty loss", 2025, [add(CASUALTY, 5_000)],
     {"15C": 5_000, "17C": 5_000,
      **dict.fromkeys(("18", "26", "28", "29", "30"), 31_500)}),
    ("claim of right", 2021, [add(CLAIM_OF_RIGHT, 3_500)],
     {"16C": 3_500, "17C": 4_500,
      **dict.fromkeys(("18", "26", "28", "29", "30"), 30_000)}),
    ("line 27 added", 2022, [entry(UTILITY, 250)],
     {"27": 250, "27 type": "Utility loan interest",
      **dict.fromkeys(("28", "29", "30"), 26_750)}),
    ("line 27 subtracted", 2025, [entry(UNTAXED, 400)],
     {"27": -400, "27 type": "Expenses of income not taxed by California",
      **dict.fromkeys(("28", "29", "30"), 26_100)}),
    # 17C = 1,000 + 900 + 3,000 + 450 + 5,000 + 3,800 = 14,150.
    # 18 = 30,500 - 5,000 + 14,150. 27 = 250 - 400.
    ("everything together", 2024,
     [entry(FOREIGN_TAX, 900), entry(BIG_MORTGAGE, 3_000),
      add(INVESTMENT, 450), add(CASUALTY, 5_000), add(IMPAIRMENT, 300),
      add(CLAIM_OF_RIGHT, 3_500), entry(UTILITY, 250), entry(UNTAXED, 400)],
     {"6": "Foreign prop. tax", "6C": 900, "7C": 1_900, "8aC": 3_000,
      "8eC": 3_000, "9C": 450, "10C": 3_450, "15C": 5_000, "16C": 3_800,
      "17C": 14_150, "18": 39_650, "26": 39_650, "27": -150,
      "27 type": "See statement",
      **dict.fromkeys(("28", "29", "30"), 39_500)}),
)


def page(year, pdf_path):
    """{token: printed text} for every filled Part II box."""
    cells = {**part_ii_cells(_template(year)), "27": LINE_27_CELL[year],
             "21": LINE_21_CELL[year],
             "27 type": TYPE_CELLS[year][2], "21 type": TYPE_CELLS[year][1]}
    printed = _printed(pdf_path)
    return {token: printed[field] for token, field in cells.items()
            if printed[field] is not None}


class WorkedReturnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = {year: emit_ca(itemizing_scenario(year))[0]
                    for year in CA_YEARS}
        cls.done = {name: emit_ca(itemizing_scenario(year),
                                  ca540={"divergences": entries})
                    for name, year, entries, _ in WORKED}

    def test_every_box_matches_the_hand_worked_page(self):
        for name, year, _, changed in WORKED:
            expected = {t: str(v) for t, v in
                        {**_expected(year), **changed}.items()}
            with self.subTest(name):
                self.assertEqual(
                    page(year, self.done[name][1]["sch_ca"]), expected)

    def test_the_deduction_reaches_form_540(self):
        for name, year, _, changed in WORKED:
            results = self.done[name][0]
            with self.subTest(name):
                self.assertEqual(results["f540_deduction"], changed["30"])
                self.assertEqual(results["f540_taxable_income"],
                                 80_000 - changed["30"])

    def test_california_agi_does_not_move(self):
        for name, year, _, _ in WORKED:
            part_i = {k: v for k, v in self.done[name][0].items()
                      if k.startswith("sch_ca_") and "part_ii" not in k}
            with self.subTest(name):
                self.assertEqual(part_i, {
                    k: v for k, v in self.base[year].items()
                    if k.startswith("sch_ca_") and "part_ii" not in k})
                self.assertEqual(part_i["sch_ca_ca_agi"], 80_000)

    def test_two_kinds_on_line_27_come_with_a_statement(self):
        _, pdfs = self.done["everything together"]
        text = PdfReader(str(pdfs["sch_ca_line_27_stmt"])).pages[0].extract_text()
        for part in ("Schedule CA (540), Part II, Line 27",
                     "Utility loan interest", "250",
                     "Expenses of income not taxed by California", "-400",
                     "-150"):
            self.assertIn(part, text)
        for name, *_ in WORKED[:-1]:
            with self.subTest(name):
                self.assertFalse([k for k in self.done[name][1]
                                  if k.endswith("_stmt")])


def medical_scenario(year, expenses):
    base = itemizing_scenario(year)
    return dataclasses.replace(base, itemized_deductions=dataclasses.replace(
        base.itemized_deductions, medical_expenses=expenses))


def reclassified(scenario):
    """The filer says California treats them as an employee."""
    return dataclasses.replace(scenario, config=dataclasses.replace(
        scenario.config, acknowledges_no_ic_worker_reclassification=False))


class MedicalTests(unittest.TestCase):
    """Line 4 instructions: count these expenses with the other medical
    expenses, take off 7.5% of federal AGI, and enter the difference from the
    federal deduction in column C. AGI is 80,000, so the floor is 6,000."""

    def _check(self, year, scenario, entries, changed):
        results, pdfs = emit_ca(scenario, ca540={"divergences": entries})
        expected = {t: str(v) for t, v in
                    {**_expected(year), **changed}.items() if v is not None}
        self.assertEqual(page(year, pdfs["sch_ca"]), expected)
        self.assertEqual(results["f540_deduction"], changed["30"])
        return results

    def test_hsa_expenses_when_other_medical_already_passes_the_floor(self):
        self._check(2025, itemizing_scenario(2025), [entry(HSA, 1_200)], {
            "4C": 1_200, "17C": 1_200,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 27_700)})

    def test_hsa_expenses_fill_the_rest_of_the_floor_first(self):
        # 5,000 + 2,500 - 6,000 = 1,500. 17A = 10,000 + 4,000 + 2,500.
        self._check(2023, medical_scenario(2023, 5_000.0),
                    [entry(HSA, 2_500)], {
            "1": 5_000, "4A": 0, "4C": 1_500, "17A": 16_500, "17C": 2_500,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 14_000)})

    def test_hsa_expenses_that_stay_under_the_floor_add_nothing(self):
        self._check(2022, medical_scenario(2022, 1_000.0),
                    [entry(HSA, 2_000)], {
            "1": 1_000, "4A": 0, "17A": 16_500,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 12_500)})

    def test_the_floor_prints_when_the_federal_return_has_no_medical(self):
        # 9,000 - 6,000 = 3,000. 17A = 10,000 + 4,000 + 2,500.
        self._check(2024, medical_scenario(2024, 0.0), [entry(HSA, 9_000)], {
            "1": None, "4A": 0, "4C": 3_000, "17A": 16_500, "17C": 4_000,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 15_500)})

    def test_premiums_of_a_worker_california_treats_as_an_employee(self):
        # Part I line 17 column B raises California AGI by 3,000; line 2 of
        # Part II is still the federal AGI.
        results = self._check(
            2024, reclassified(itemizing_scenario(2024)),
            [entry(PREMIUMS_PART_I, 3_000), entry(PREMIUMS, 2_400)], {
                "4C": 2_400, "17C": 3_400,
                **dict.fromkeys(("18", "26", "28", "29", "30"), 28_900)})
        self.assertEqual(results["sch_ca_ca_agi"], 83_000)
        self.assertEqual(results["f540_taxable_income"], 54_100)

    def test_both_kinds_share_one_floor(self):
        # 3,000 + 2,000 + 2,400 - 6,000 = 1,400.
        self._check(2021, reclassified(medical_scenario(2021, 3_000.0)),
                    [entry(HSA, 2_000), entry(PREMIUMS_PART_I, 2_400),
                     entry(PREMIUMS, 2_400)], {
            "1": 3_000, "4A": 0, "4C": 1_400, "17A": 16_500, "17C": 2_400,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 13_900)})

    def test_premiums_need_the_part_i_entry_behind_them(self):
        worker = reclassified(itemizing_scenario(2024))
        for scenario, entries, words in (
                (worker, [entry(PREMIUMS, 2_400)], PREMIUMS_PART_I),
                (worker, [entry(PREMIUMS_PART_I, 2_399),
                          entry(PREMIUMS, 2_400)], "2,399"),
                (itemizing_scenario(2024),
                 [entry(PREMIUMS_PART_I, 3_000), entry(PREMIUMS, 2_400)],
                 "acknowledges_no_ic_worker_reclassification")):
            with self.subTest(words):
                with self.assertRaisesRegex(ValueError, words):
                    emit_ca(scenario, ca540={"divergences": entries})


class TwoPercentTests(unittest.TestCase):
    """Lines 19-25: add up the expenses and take off 2% of federal AGI
    (2% of 80,000 is 1,600). Lines 26 and on then carry the result."""

    def _check(self, year, entries, changed):
        results, pdfs = emit_ca(itemizing_scenario(year),
                                ca540={"divergences": entries})
        self.assertEqual(page(year, pdfs["sch_ca"]), {
            t: str(v) for t, v in {**_expected(year), **changed}.items()})
        self.assertEqual(results["f540_deduction"], changed["30"])
        self.assertEqual(results["sch_ca_ca_agi"], 80_000)
        return pdfs

    def test_above_the_floor_every_year(self):
        for year in CA_YEARS:
            with self.subTest(year=year):
                self._check(year, [
                    entry(EMPLOYEE, 1_000), entry(TAX_PREP, 400),
                    entry(OTHER, 900, note="Safe deposit box")], {
                    "19": 1_000, "20": 400, "21": 900,
                    "21 type": "Safe deposit box", "22": 2_300,
                    "23": 80_000, "24": 1_600, "25": 700,
                    **dict.fromkeys(("26", "28", "29", "30"), 27_200)})

    def test_below_the_floor_nothing_is_allowed(self):
        self._check(2023, [entry(TAX_PREP, 500)], {
            "20": 500, "22": 500, "23": 80_000, "24": 1_600, "25": 0,
            **dict.fromkeys(("26", "28", "29", "30"), 26_500)})

    def test_several_kinds_on_line_21_come_with_a_statement(self):
        pdfs = self._check(2021, [
            entry(OTHER, 2_000, note="Claim of right repayment"),
            entry(OTHER, 100, note="Custodial fees")], {
            "21": 2_100, "21 type": "See statement", "22": 2_100,
            "23": 80_000, "24": 1_600, "25": 500,
            **dict.fromkeys(("26", "28", "29", "30"), 27_000)})
        text = PdfReader(str(pdfs["sch_ca_line_21_stmt"])).pages[0].extract_text()
        for part in ("Line 21", "Claim of right repayment", "2,000",
                     "Custodial fees", "2,100"):
            self.assertIn(part, text)

    def test_line_21_needs_the_type_of_expense(self):
        with self.assertRaisesRegex(ValueError, "line 21.*`note`"):
            emit_ca(itemizing_scenario(2024),
                    ca540={"divergences": [entry(OTHER, 900)]})

    def test_the_floor_rounds_and_is_never_negative(self):
        for agi, floor in ((80_025, 1_601), (80_024, 1_600), (-500, 0)):
            with self.subTest(agi=agi):
                part_ii = sch_ca.compute_part_ii_itemized(
                    schedule_a(sch_a_line_2_agi=agi),
                    _load_ca540({"divergences": [entry(TAX_PREP, 2_000)]},
                                2024).divergences, ca_params.load(2024))
                self.assertEqual(part_ii["sch_ca_line_part_ii_24"], floor)
                self.assertEqual(part_ii["sch_ca_line_part_ii_25"],
                                 2_000 - floor)
                self.assertEqual(part_ii["ca_itemized_total"], 2_000 - floor)


class EveryYearTests(unittest.TestCase):
    def test_each_box_is_the_one_its_tooltip_names(self):
        for year in CA_YEARS:
            fields = PdfReader(str(_template(year))).get_fields()
            mapping = PdfSchCa.get_mapping(year)
            for line in ("6", "27"):
                name = mapping[f"sch_ca_line_part_ii_{line}_type"]
                with self.subTest(year=year, line=line):
                    self.assertRegex(str(fields[name]["/TU"]),
                                     rf"Line {line}\..*(List type|Specify)")
            _, pdfs = emit_ca(itemizing_scenario(year), ca540={
                "divergences": WORKED[-1][2]})
            with self.subTest(year=year):
                got = page(year, pdfs["sch_ca"])
                self.assertEqual(
                    {t: got[t] for t in ("6", "6C", "8aC", "8eC", "9C",
                                         "10C", "15C", "16C", "27")},
                    {"6": "Foreign prop. tax", "6C": "900", "8aC": "3000",
                     "8eC": "3000", "9C": "450", "10C": "3450",
                     "15C": "5000", "16C": "3800", "27": "-150"})

    def test_printed_types_fit_their_boxes(self):
        for year in CA_YEARS:
            fields = PdfReader(str(_template(year))).get_fields()
            for line, name in zip(("6", "21", "27"), TYPE_CELLS[year]):
                widget = fields[name].indirect_reference.get_object()
                width = float(widget["/Rect"][2]) - float(widget["/Rect"][0])
                with self.subTest(year=year, line=line):
                    self.assertIn("/Helv 10 Tf", str(widget["/DA"]))
                    self.assertLessEqual(
                        sch_ca.TYPE_BOX_WIDTH[line], width - 4)
        for row, label in sch_ca.PRINTED_TYPES.items():
            with self.subTest(row=row):
                line = "6" if row == FOREIGN_TAX else "27"
                self.assertLessEqual(stringWidth(label, "Helvetica", 10),
                                     sch_ca.TYPE_BOX_WIDTH[line])


class RefusalTests(unittest.TestCase):
    def _message(self, *entries, year=2024, scenario=None):
        out = Path(tempfile.mkdtemp())
        with self.assertRaises(ValueError) as ctx:
            emit_ca(scenario or itemizing_scenario(year), out,
                    ca540={"divergences": list(entries)})
        self.assertEqual(list(out.glob("*.pdf")), [])
        return str(ctx.exception)

    def test_nothing_federal_to_subtract_from(self):
        sub = {"direction": "sub"}
        for row, line, extra in (
                ("foreign-income-and-generation-skipping-tax-deductible",
                 "6", {}),
                (INVESTMENT, "9", sub), (CASUALTY, "15", sub),
                (IMPAIRMENT, "16", sub),
                ("gambling-losses-up-to-winnings-incl-ca-lottery-ca", "16", {}),
                ("federal-estate-tax-on-ird-deductible-federally-ca", "16", {})):
            with self.subTest(row):
                message = self._message(entry(row, 100, **extra))
                self.assertIn(f"line {line}", message)
                self.assertIn("no federal amount on that line", message)
                self.assertIn("nothing to remove", message)

    def test_column_b_may_take_out_all_of_column_a_but_no_more(self):
        sch_ca._check_subtraction("11", 0, 0)
        sch_ca._check_subtraction("11", 500, 500)
        with self.assertRaisesRegex(ValueError, "501, more than the federal 500"):
            sch_ca._check_subtraction("11", 501, 500)

    def test_a_missing_california_credit_is_named(self):
        for row, extra, credit in (
                (ADOPTION, {}, "adoption cost credit"),
                (CLAIM_OF_RIGHT, {"direction": "sub"}, "IRC 1341"),
                ("college-access-tax-credit-fund-deduction-must-remove-if",
                 {}, "College Access Tax Credit")):
            with self.subTest(row):
                self.assertIn(credit,
                              self._message(entry(row, 5_000, **extra)))

    def test_a_small_repayment_belongs_on_line_21(self):
        # Line 21 instructions: a claim of right repayment of "$3,000 or less".
        self.assertIn("line 21", self._message(add(CLAIM_OF_RIGHT, 3_000)))

    def test_one_dollar_over_stays_on_line_16(self):
        # "more than $3,000": 26,500 + 3,001.
        results, pdfs = emit_ca(itemizing_scenario(2024), ca540={
            "divergences": [add(CLAIM_OF_RIGHT, 3_001)]})
        printed = page(2024, pdfs["sch_ca"])
        self.assertEqual((printed["16C"], printed["30"]), ("3001", "29501"))

    def test_the_combined_line_27_row_points_to_its_replacements(self):
        for year in CA_YEARS:
            message = self._message(add(OLD_LINE_27, 100), year=year)
            for row in (UTILITY, UNTAXED, CA_ONLY, LEGISLATOR, ADOPTION):
                with self.subTest(year=year, row=row):
                    self.assertIn(row, message)
            self.assertEqual(
                _load_ca540({"reviewed": [OLD_LINE_27]}, year)
                .reviewed_divergence_ids, (OLD_LINE_27,))

    def test_legislators_travel_has_no_federal_amount(self):
        self.assertIn("no federal amount",
                      self._message(entry(LEGISLATOR, 100)))

    def test_line_27_cannot_take_out_more_than_is_there(self):
        self.assertIn("26,500", self._message(entry(UNTAXED, 26_501)))

    def test_the_same_row_twice_needs_two_different_notes(self):
        def load(*notes, row=UTILITY):
            return _load_ca540({"divergences": [
                {"id": row, "amount": 100, **({"note": n} if n else {})}
                for n in notes]}, 2024).divergences
        self.assertEqual(len(load("Heat pump loan", "Insulation loan")), 2)
        for notes in ((None, None), ("Heat pump loan", None),
                      ("Heat pump loan", " heat pump LOAN ")):
            with self.subTest(notes=notes):
                with self.assertRaisesRegex(ValueError, "different `note`"):
                    load(*notes)
        with self.assertRaisesRegex(ValueError, "at most once"):
            load("France", "Spain", row=FOREIGN_TAX)

    def test_repeated_rows_print_their_notes(self):
        _, pdfs = emit_ca(itemizing_scenario(2024), ca540={"divergences": [
            entry(UTILITY, 100, note="Heat pump loan"),
            entry(UTILITY, 60, note="Insulation loan")]})
        self.assertEqual(page(2024, pdfs["sch_ca"])["27"], "160")
        text = PdfReader(str(pdfs["sch_ca_line_27_stmt"])).pages[0].extract_text()
        self.assertIn("Heat pump loan", text)
        self.assertIn("Insulation loan", text)

    def test_a_type_too_long_for_its_box_moves_to_the_statement(self):
        note = "Interest on the utility loan for the heat pump and insulation"
        _, pdfs = emit_ca(itemizing_scenario(2024), ca540={"divergences": [
            entry(UTILITY, 100, note=note)]})
        self.assertEqual(page(2024, pdfs["sch_ca"])["27 type"], "See statement")
        self.assertIn(note, PdfReader(
            str(pdfs["sch_ca_line_27_stmt"])).pages[0].extract_text())


class AmendedPacketTests(unittest.TestCase):
    """The amended California return is complete: every page mails."""

    setUp = packet_tests.AmendmentPacketEmitTests.setUp
    tearDown = packet_tests.AmendmentPacketEmitTests.tearDown
    _write_federal_filed = (
        packet_tests.AmendmentPacketEmitTests._write_federal_filed)
    _write_ca_filed = packet_tests.AmendmentPacketEmitTests._write_ca_filed

    def test_the_amended_page_and_its_statement_are_mailed(self):
        def scenario(entries):
            base = itemizing_scenario(2024)
            return dataclasses.replace(
                base, config=dataclasses.replace(
                    base.config, digital_assets=False), ca540=_load_ca540(
                    {"interest_and_penalties": 0, **NO_MINIMUM_TAX_ITEMS,
                     "divergences": entries}, 2024))
        original, amended = scenario([]), scenario(WORKED[-1][2])
        filed, federal = self._write_federal_filed(original)
        ca_filed, ca = self._write_ca_filed(original, federal)
        case = AmendmentCase(
            year=2024, explanation="California itemized adjustments.",
            original_refund_received=0.0,
            original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -ca["f540_total_liability"]),
            ca_original_refund_applied=0.0)
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed, ca_filed, out)
        mailed = [m.filename for m in manifest.mailed_files]
        at = mailed.index("sch_ca_2024.pdf")
        self.assertEqual(mailed[at + 1], "sch_ca_line_27_stmt_2024.pdf")
        self.assertTrue((out / mailed[at + 1]).exists())
        self.assertEqual(page(2024, out / "sch_ca_2024.pdf")["30"], "39500")


class CatalogSplitTests(unittest.TestCase):
    def test_line_27_has_one_row_for_each_use(self):
        for year in CA_YEARS:
            rows = {e.id: e.direction.value for e in load_catalog(year)
                    if e.sch_ca_line == "Part II 27"}
            with self.subTest(year=year):
                self.assertEqual(rows, {
                    OLD_LINE_27: "Both", UTILITY: "Add", CA_ONLY: "Add",
                    UNTAXED: "Sub", LEGISLATOR: "Sub", ADOPTION: "Sub"})


if __name__ == "__main__":
    unittest.main()
