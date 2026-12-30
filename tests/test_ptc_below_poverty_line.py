"""Form 8962 when household income is below the poverty line, 2021-2025.

The credit is then allowed only under an exception (Form 8962 instructions,
"Household income below 100% of the federal poverty line"). A filer outside
it repays the advance, up to the line 28 limit, and files Form 8962 only if
there was an advance.
"""
import tempfile
import unittest
from pathlib import Path

from tenforty.forms import f8962
from tenforty.models import (
    FilingStatus, Form1095A, Form1095AMonth, Form1099INT)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.f8962 import load
from tests.helpers import REPO_ROOT
from tests.test_f8962_spine_wiring import _scenario

ANSWER = "ptc_below_poverty_line_exception_met"
SINGLE, MFJ = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY
YEARS = range(2021, 2026)
# Table 5, income under 200% of the poverty line: single, any other status.
LIMITS = {2021: (325, 650), 2022: (325, 650), 2023: (350, 700),
          2024: (375, 750), 2025: (375, 750)}


def block(answer=None, *, covered=12, aptc=300.0, slcsp=700.0, **fields):
    return Form1095A(months=tuple(
        Form1095AMonth(600.0, slcsp, aptc) if n < covered
        else Form1095AMonth() for n in range(12)),
        **{ANSWER: answer}, **fields)


def compute(b, magi=9_000.0, year=2025, status=SINGLE):
    return f8962.compute(b, magi, year, load(year), filing_status=status,
                         family_size=2 if status is MFJ else 1)


class ComputeTests(unittest.TestCase):

    def test_unanswered_refuses_every_year(self):
        for year in YEARS:
            with self.subTest(year=year), self.assertRaisesRegex(
                    NotImplementedError, f"{ANSWER}.*not answered"):
                compute(block(), year=year)

    def test_yes_computes_the_ordinary_credit(self):
        r = compute(block(True))
        self.assertLess(r["f8962_line_5"], 100)
        self.assertEqual(r["f8962_line_24"], 7_200)

    def test_the_poverty_line_is_the_boundary(self):
        line = load(2025).fpl_48_by_family_size[1]
        with self.assertRaisesRegex(NotImplementedError, ANSWER):
            compute(block(), line - 1.0)
        for answer in (None, True, False):
            with self.subTest(answer=answer):
                r = compute(block(answer), float(line))
                self.assertEqual(r["f8962_line_5"], 100)
                self.assertGreater(r["f8962_line_24"], 0)

    def test_no_repays_the_advance_up_to_the_limit(self):
        for year, limits in LIMITS.items():
            for status, limit in zip((SINGLE, MFJ), limits):
                with self.subTest(year=year, status=status):
                    r = compute(block(False), year=year, status=status)
                    self.assertEqual(
                        [r[f"f8962_line_{n}"] for n in
                         ("24", "25", "26_printed", "27_printed",
                          "28_printed", "29_printed")],
                        [0, 3_600, None, 3_600, limit, limit])
                    self.assertEqual(r["f8962_repayment_to_schedule_2"],
                                     limit)

    def test_a_small_advance_is_repaid_in_full(self):
        r = compute(block(False, aptc=10.0))
        self.assertEqual(r["f8962_repayment_to_schedule_2"], 120)

    def test_only_the_advance_column_is_completed(self):
        # Lines 7 and 8 are skipped; lines 11-23 keep column (f) alone.
        for covered, wanted in (
                (12, {"f8962_line_11_f"}),
                (6, {f"f8962_month_{n}_f" for n in range(1, 7)})):
            with self.subTest(covered=covered):
                r = compute(block(False, covered=covered))
                self.assertEqual(
                    {k for k in r if k.startswith(
                        ("f8962_line_7", "f8962_line_8", "f8962_line_11_",
                         "f8962_month_"))}, wanted)

    def test_not_asked_when_there_is_no_credit_to_lose(self):
        r = compute(block(slcsp=0.0))
        self.assertEqual(r["f8962_repayment_to_schedule_2"], 375)

    def test_the_2021_unemployment_rule_is_not_asked(self):
        # Its line 5 is 133 whatever the income.
        r = compute(block(received_unemployment_2021=True), 5_000.0, 2021)
        self.assertEqual(r["f8962_line_5"], 133)


class WholeReturnTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def _return(self, b, *, health=0.0):
        # Under the poverty line, with investment income over the EIC limit.
        s = _scenario(1_000.0, 500.0, b, year=2025)
        s.form1099_int = [Form1099INT(payer="Example Bank",
                                      interest=12_000.0)]
        s.config.digital_assets = False
        s.config.has_foreign_accounts = False
        s.config.has_foreign_trust = False
        s.config.self_employed_health_insurance_deduction = health
        return s

    def _net(self, results):
        return results["overpaid"] - results["amount_owed"]

    def test_the_repayment_reaches_the_balance(self):
        without = self.orch.compute_federal(self._return(None))
        r = self.orch.compute_federal(self._return(block(False)))
        self.assertEqual(self._net(r), self._net(without) - 375)
        self.assertEqual(r["schedule2_tax"], 375)

    def test_no_advance_means_no_credit_and_no_form(self):
        without = self.orch.compute_federal(self._return(None))
        s = self._return(block(False, aptc=0.0))
        r = self.orch.compute_federal(s)
        self.assertEqual(self._net(r), self._net(without))
        out = self.tmp / "none"
        self.orch.emit_pdfs(s, r, out)
        self.assertTrue(list(out.glob("*1040*")))
        self.assertEqual(list(out.glob("*8962*")), [])

    def test_no_with_an_advance_prints_the_form(self):
        s = self._return(block(False))
        out = self.tmp / "advance"
        self.orch.emit_pdfs(s, self.orch.compute_federal(s), out)
        self.assertEqual(len(list(out.glob("*8962*"))), 1)

    def test_a_health_deduction_with_no_credit_and_no_advance(self):
        r = self.orch.compute_federal(
            self._return(block(False, aptc=0.0), health=500.0))
        self.assertEqual(r["sch_1_line_17_se_health"], 500)

    def test_a_health_deduction_with_a_limited_repayment_refuses(self):
        # Line 28 then comes from Pub. 974, which tenforty does not model.
        with self.assertRaisesRegex(NotImplementedError, "Pub. 974"):
            self.orch.compute_federal(
                self._return(block(False), health=500.0))


if __name__ == "__main__":
    unittest.main()
