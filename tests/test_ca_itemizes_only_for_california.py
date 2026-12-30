"""A filer who takes the federal standard deduction but itemizes for
California (issue #48), and the choice between the two on line 30.

Every return below was worked by hand from that year's Schedule CA (540)
before the code ran. (I also wrote in lines 2 and 3, which tenforty leaves
blank when there are no medical expenses.) Wages, and so AGI, are 80,000; 7.5% of that is 6,000.
"""

import dataclasses
import unittest
from unittest import mock

from pypdf import PdfReader

from tenforty.models import (
    AmendmentCase, FilingStatus, Form1098, ItemizedDeductions)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import _load_ca540
from tests import test_amendment_packet_emit as packet_tests
from tests._ca_emit_helpers import CA_YEARS, emit_ca, make_ca_scenario
from tests.test_ca_part_ii_adjustments import (
    FOREIGN_TAX, UTILITY, entry, page)
from tests.test_ca_sch_ca_part_ii_print import itemizing_scenario

BOX = {2021: "Check Box 5", 2022: "5000 CB", 2023: "5000 CB",
       2024: "540ca_form - 5000 CB", 2025: "540ca_form - 5000 CB"}
STANDARD = {2021: 4_803, 2022: 5_202, 2023: 5_363, 2024: 5_540, 2025: 5_706}
SEPARATE = FilingStatus.MARRIED_FILING_SEPARATELY


def scenario(year, withheld=4_000.0, status=FilingStatus.SINGLE, **amounts):
    base = make_ca_scenario(year, status, state_tax_withheld=withheld)
    return dataclasses.replace(
        base, itemized_deductions=ItemizedDeductions(**amounts)
        if amounts else None)


def usual(year):
    return scenario(year, medical_expenses=1_000.0, property_tax=3_000.0,
                    mortgage_interest=2_500.0, charitable_contributions=1_000.0)


def nonzero(cells):
    return {token: text for token, text in cells.items() if text != "0"}


def text_of(values):
    return {token: str(value) for token, value in values.items()}


def box(year, pdfs):
    return str(PdfReader(str(pdfs["sch_ca"])).get_fields()[BOX[year]].get("/V"))


class WorkedReturnTests(unittest.TestCase):
    def _check(self, year, filer, expected, entries=()):
        results, pdfs = emit_ca(filer, ca540={"divergences": list(entries)})
        self.assertEqual(
            nonzero(page(year, pdfs["sch_ca"])), text_of(expected))
        self.assertEqual(box(year, pdfs), "/Yes")
        self.assertEqual(results["sch_ca_ca_agi"], 80_000)
        self.assertEqual(results["f540_deduction"], expected["30"])
        self.assertEqual(
            results["f540_taxable_income"], 80_000 - expected["30"])
        return {name: str(f.get("/V")) for name, f in PdfReader(
            str(pdfs["sch_a_for_ca"])).get_fields().items() if f.get("/V")}

    def test_every_year(self):
        # Federal Schedule A: 7,000 + 2,500 + 1,000 = 10,500, under every
        # federal standard deduction. California: 10,500 - 4,000 = 6,500.
        for year in CA_YEARS:
            with self.subTest(year=year):
                copy = self._check(year, usual(year), {
                    "1": 1_000, "2": 80_000, "3": 6_000,
                    "5aA": 4_000, "5aB": 4_000, "5bA": 3_000, "5dA": 7_000,
                    "5eA": 7_000, "5eB": 4_000, "7A": 7_000, "7B": 4_000,
                    "8aA": 2_500, "8eA": 2_500, "10A": 2_500,
                    "11A": 1_000, "14A": 1_000, "17A": 10_500, "17B": 4_000,
                    **dict.fromkeys(("18", "26", "28", "29", "30"), 6_500)})
                self.assertIn("10500", copy.values())

    def test_the_only_itemized_amount_is_a_part_ii_entry(self):
        self._check(2023, scenario(2023), {
            "5aA": 4_000, "5aB": 4_000,
            "5dA": 4_000, "5eA": 4_000, "5eB": 4_000,
            "6": "Foreign prop. tax", "6C": 7_000,
            "7A": 4_000, "7B": 4_000, "7C": 7_000,
            "17A": 4_000, "17B": 4_000, "17C": 7_000,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 7_000)},
            [entry(FOREIGN_TAX, 7_000)])

    def test_state_tax_over_the_federal_cap(self):
        # 12,000 + 3,000 = 15,000, capped at 10,000. Federal total 12,500,
        # under the 2022 standard deduction of 12,950. California takes back
        # all 12,000 and restores the 5,000 the cap cut: 3,000 + 2,500.
        self._check(2022, scenario(
            2022, 12_000.0, property_tax=3_000.0, mortgage_interest=2_500.0), {
            "5aA": 12_000, "5aB": 12_000, "5bA": 3_000, "5dA": 15_000,
            "5eA": 10_000, "5eB": 12_000, "5eC": 5_000,
            "7A": 10_000, "7B": 12_000, "7C": 5_000,
            "8aA": 2_500, "8eA": 2_500, "10A": 2_500,
            "17A": 12_500, "17B": 12_000, "17C": 5_000,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 5_500)})

    def test_the_2021_gift_deducted_without_itemizing_counts(self):
        # 4,700 alone is under the 4,803 standard deduction.
        base = make_ca_scenario(2021)
        filer = dataclasses.replace(
            base, form1098s=[Form1098(lender="Example Bank",
                                      mortgage_interest=4_700.0)],
            config=dataclasses.replace(
                base.config, charitable_cash_nonitemizer=300.0))
        self._check(2021, filer, {
            "5aA": 4_000, "5aB": 4_000,
            "5dA": 4_000, "5eA": 4_000, "5eB": 4_000,
            "7A": 4_000, "7B": 4_000, "8aA": 4_700, "8eA": 4_700,
            "10A": 4_700, "11A": 300, "14A": 300, "17A": 9_000, "17B": 4_000,
            **dict.fromkeys(("18", "26", "28", "29", "30"), 5_000)})


class LargerDeductionTests(unittest.TestCase):
    def _takes_the_standard(self, year, filer, entries=(), **ca540):
        results, pdfs = emit_ca(
            filer, ca540={"divergences": list(entries), **ca540})
        self.assertEqual(results["f540_deduction"], STANDARD[year])
        self.assertEqual(page(year, pdfs["sch_ca"]), {})
        self.assertNotIn("sch_a_for_ca", pdfs)
        self.assertNotEqual(box(year, pdfs), "/Yes")

    def test_a_smaller_itemized_total_changes_nothing(self):
        self._takes_the_standard(2024, scenario(2024, mortgage_interest=3_000.0))
        self._takes_the_standard(2024, scenario(2024, mortgage_interest=3_000.0),
                                 [entry(UTILITY, 100)])

    def test_an_equal_total_takes_the_standard_deduction(self):
        self._takes_the_standard(2024, scenario(2024, mortgage_interest=5_540.0))

    def test_a_federal_itemizer_has_no_box_and_no_extra_schedule_a(self):
        _, pdfs = emit_ca(itemizing_scenario(2024))
        self.assertNotEqual(box(2024, pdfs), "/Yes")
        self.assertNotIn("sch_a_for_ca", pdfs)


class GiftLimitTests(unittest.TestCase):
    def test_gifts_over_half_of_income_are_refused_for_california_only(self):
        # 26,000 is under the joint federal standard deduction of 29,200 and
        # over 50% of 50,000.
        base = scenario(2024, 0.0, FilingStatus.MARRIED_FILING_JOINTLY,
                        charitable_contributions=26_000.0)
        filer = dataclasses.replace(
            base, charitable_gifts_all_cash_to_public_charities=True,
            config=dataclasses.replace(
                base.config, spouse_birthdate="1980-01-01"),
            w2s=[dataclasses.replace(base.w2s[0], wages=50_000.0)])
        with self.assertRaisesRegex(
                NotImplementedError, "California.s limit of 50%"):
            emit_ca(filer)


class SeparateFilerTests(unittest.TestCase):
    """"You and your spouse/RDP must either both itemize your deductions ...
    or both take the standard deduction."

    A separate filer's federal return needs the workbook, so these use the
    same filer's federal results as a single person: the federal standard
    deduction is the same, and only it and the AGI matter here."""

    def setUp(self):
        real = ReturnOrchestrator.compute_federal
        patcher = mock.patch.object(
            ReturnOrchestrator, "compute_federal", autospec=True,
            side_effect=lambda orch, filer: real(orch, dataclasses.replace(
                filer, config=dataclasses.replace(
                    filer.config, filing_status=FilingStatus.SINGLE))))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_spouse_itemizes_so_the_smaller_itemized_total_is_used(self):
        filer = scenario(2024, status=SEPARATE, mortgage_interest=3_000.0)
        results, pdfs = emit_ca(filer, ca540={"spouse_itemizes": True})
        self.assertEqual(results["f540_deduction"], 3_000)
        self.assertEqual(page(2024, pdfs["sch_ca"])["30"], "3000")
        self.assertEqual(box(2024, pdfs), "/Yes")

    def test_spouse_itemizes_and_the_filer_has_nothing_to_itemize(self):
        results, pdfs = emit_ca(scenario(2024, status=SEPARATE),
                                ca540={"spouse_itemizes": True})
        self.assertEqual(results["f540_deduction"], 0)
        self.assertEqual(results["f540_taxable_income"], 80_000)
        self.assertEqual(page(2024, pdfs["sch_ca"])["30"], "0")

    def test_spouse_takes_the_standard_deduction_so_the_filer_must(self):
        filer = scenario(2024, status=SEPARATE, mortgage_interest=9_000.0)
        results, pdfs = emit_ca(filer, ca540={"spouse_itemizes": False})
        self.assertEqual(results["f540_deduction"], 5_540)
        self.assertNotIn("sch_a_for_ca", pdfs)

    def test_the_same_holds_when_the_federal_return_itemizes(self):
        base = itemizing_scenario(2024)
        filer = dataclasses.replace(base, config=dataclasses.replace(
            base.config, filing_status=SEPARATE))
        results, pdfs = emit_ca(filer, ca540={"spouse_itemizes": False})
        self.assertEqual(results["f540_deduction"], 5_540)
        printed = page(2024, pdfs["sch_ca"])
        self.assertEqual((printed["29"], printed["30"]), ("26500", "5540"))

    def test_the_question_is_asked_only_when_it_matters(self):
        with self.assertRaisesRegex(ValueError, "spouse_itemizes"):
            emit_ca(scenario(2024, status=SEPARATE, mortgage_interest=3_000.0))
        with self.assertRaisesRegex(ValueError, "spouse_itemizes"):
            emit_ca(scenario(2024, status=SEPARATE),
                    ca540={"divergences": [entry(FOREIGN_TAX, 100)]})
        results, _ = emit_ca(scenario(2024, status=SEPARATE))
        self.assertEqual(results["f540_deduction"], 5_540)

    def test_only_a_separate_filer_may_answer(self):
        with self.assertRaisesRegex(ValueError, "married_filing_separately"):
            emit_ca(scenario(2024), ca540={"spouse_itemizes": True})

    def test_the_answer_is_true_or_false(self):
        with self.assertRaisesRegex(ValueError, "spouse_itemizes"):
            _load_ca540({"spouse_itemizes": "false"}, 2024)


class AmendedPacketTests(unittest.TestCase):
    setUp = packet_tests.AmendmentPacketEmitTests.setUp
    tearDown = packet_tests.AmendmentPacketEmitTests.tearDown
    _write_federal_filed = (
        packet_tests.AmendmentPacketEmitTests._write_federal_filed)
    _write_ca_filed = packet_tests.AmendmentPacketEmitTests._write_ca_filed

    def test_the_amended_california_return_mails_schedule_a(self):
        def with_ca(filer):
            return dataclasses.replace(
                filer, config=dataclasses.replace(
                    filer.config, digital_assets=False),
                ca540=_load_ca540({"interest_and_penalties": 0}, 2024))
        original, amended = with_ca(scenario(2024)), with_ca(usual(2024))
        filed, federal = self._write_federal_filed(original)
        ca_filed, ca = self._write_ca_filed(original, federal)
        case = AmendmentCase(
            year=2024, explanation="Itemizing for California.",
            original_refund_received=0.0,
            original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -ca["f540_total_liability"]),
            ca_original_refund_applied=0.0)
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed, ca_filed, out)
        mailed = [m.filename for m in manifest.mailed_files]
        self.assertIn("f1040sa_for_ca_2024.pdf", mailed)
        self.assertTrue((out / "f1040sa_for_ca_2024.pdf").exists())
        self.assertEqual(page(2024, out / "sch_ca_2024.pdf")["30"], "6500")


if __name__ == "__main__":
    unittest.main()
