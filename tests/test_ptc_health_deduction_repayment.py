"""A repaid advance credit beside the self-employed health insurance deduction.

Form 8962 instructions, Line 28, 2021-2025: "If you are self-employed and are
claiming the self-employed health insurance deduction, see Self-Employed
Health Insurance Deduction and PTC in Pub. 974 for the amount to enter on line
28." Table 5 is then the wrong limit, so such a return refuses whenever line
28 applies, even when the repayment is under Table 5's amount.

Where line 5 is 400 or more: "there is no repayment limitation ... Leave line
28 blank" (2022-2025; 2021 lists it among the cases that leave it blank).
"""
import tempfile
import unittest
from pathlib import Path

from tenforty.models import (
    FilingStatus, Form1095A, Form1095AMonth, Form1099INT, ScheduleCBusiness)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.f8962 import load
from tests.helpers import REPO_ROOT
from tests.test_f8962_spine_wiring import _scenario

SINGLE, MFJ = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY
YEARS = range(2021, 2026)
HEALTH = 1_200.0
# A 2021 return with less income refuses first, over the earned income credit.
LOWEST_2021_PERCENT = 250


def block(slcsp, aptc, premium=100.0, **fields):
    return Form1095A(months=tuple(
        Form1095AMonth(premium, slcsp, aptc) for _ in range(12)), **fields)


class RepaymentTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def _return(self, percent, b, *, year=2024, status=SINGLE, health=HEALTH):
        """Income of `percent` of the poverty line after the deduction."""
        line = load(year).fpl_48_by_family_size[2 if status is MFJ else 1]
        income = line * percent // 100 + 50 + health
        # Interest over the earned income credit's limit keeps it out.
        s = _scenario(income - 12_000.0, 500.0, b, year=year)
        s.form1099_int = [Form1099INT(payer="Example Bank",
                                      interest=12_000.0)]
        c = s.config
        c.digital_assets = c.has_foreign_accounts = c.has_foreign_trust = False
        c.self_employed_health_insurance_deduction = health
        if status is MFJ:
            c.filing_status = MFJ
            c.spouse_first_name, c.spouse_last_name = "Pat", "Example"
            c.spouse_ssn, c.spouse_birthdate = "000-00-0001", "1980-01-01"
            for w in s.w2s:
                w.owner = "taxpayer"
        return s

    def _refuses(self, s):
        with self.assertRaisesRegex(
                NotImplementedError, r"repayment limit from Pub\. 974"):
            self.orch.compute_federal(s)

    def test_a_schedule_c_filer_just_under_200_percent(self):
        s = self._return(199, block(45.0, 45.0))
        half_se = 1_413
        s.w2s[0].wages = 30_300.0 - 20_000.0 + half_se
        s.form1099_int = []
        s.config.acknowledges_sch_c_all_investment_at_risk = True
        s.schedule_c_businesses = [ScheduleCBusiness(
            description="Example Route", business_code="541990",
            gross_receipts=20_000.0, material_participation=True)]
        self._refuses(s)
        s.config.self_employed_health_insurance_deduction = 0.0
        self.assertEqual(self.orch.compute_federal(s)["agi"], 30_300)

    def test_every_year_status_and_income_range(self):
        # A free benchmark plan gives no credit at any income.
        for year in YEARS:
            for status in (SINGLE, MFJ):
                for percent in (99, 101, 199, 250, 299, 350, 399):
                    if year == 2021 and percent < LOWEST_2021_PERCENT:
                        continue
                    with self.subTest(year=year, status=status,
                                      percent=percent):
                        self._refuses(self._return(
                            percent, block(0.0, 90.0), year=year,
                            status=status))

    def test_an_advance_under_the_table_limit_still_refuses(self):
        # Line 28 is filled in whether or not it limits the repayment.
        for year in YEARS:
            with self.subTest(year=year):
                s = self._return(250, block(0.0, 5.0), year=year)
                self._refuses(s)
                s.config.self_employed_health_insurance_deduction = 0.0
                r = self.orch.compute_federal(s)
                self.assertEqual(r["f8962_repayment"], 60)
                self.assertGreater(r["f8962_line_28_printed"], 60)

    def test_below_the_poverty_line_without_the_exception(self):
        for year in YEARS[1:]:
            with self.subTest(year=year):
                self._refuses(self._return(99, block(
                    400.0, 90.0, ptc_below_poverty_line_exception_met=False),
                    year=year))

    def test_the_unemployment_rule_of_2021(self):
        self._refuses(self._return(
            350, block(0.0, 90.0, received_unemployment_2021=True),
            year=2021))

    def test_a_possible_credit_keeps_its_own_refusal(self):
        for percent in (101, 250):
            with self.subTest(percent=percent), self.assertRaisesRegex(
                    NotImplementedError, "2014-41"):
                self.orch.compute_federal(
                    self._return(percent, block(600.0, 600.0, 600.0)))

    # --- still computed -----------------------------------------------------
    def _prints(self, s):
        r = self.orch.compute_federal(s)
        self.assertEqual(r["sch_1_line_17_se_health"], HEALTH)
        out = self.tmp / f"{s.config.year}-{s.config.filing_status.value}"
        self.orch.emit_pdfs(s, r, out)
        self.assertEqual(len(list(out.glob("*8962*"))), 1)
        return r

    def test_no_limit_applies_over_400_percent(self):
        for year in YEARS:
            for status in (SINGLE, MFJ):
                with self.subTest(year=year, status=status):
                    r = self._prints(self._return(
                        401, block(90.0, 90.0), year=year, status=status))
                    self.assertIsNone(r["f8962_line_28_printed"])
                    self.assertEqual(r["f8962_repayment"], 1_080)

    def test_nothing_to_repay(self):
        for year in YEARS:
            for status in (SINGLE, MFJ):
                with self.subTest(year=year, status=status):
                    r = self._prints(self._return(
                        250, block(0.0, 0.0), year=year, status=status))
                    self.assertEqual(r["f8962_repayment"], 0)

    def test_no_deduction_still_uses_the_table(self):
        for year in YEARS:
            with self.subTest(year=year):
                r = self.orch.compute_federal(self._return(
                    250, block(0.0, 90.0), year=year, health=0.0))
                self.assertEqual(
                    r["f8962_repayment"],
                    load(year).repayment_caps["single"][1][1])


if __name__ == "__main__":
    unittest.main()
