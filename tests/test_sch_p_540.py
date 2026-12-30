"""Schedule P (540) Parts I and II: is the alternative minimum tax owed?

Every return below was worked by hand from that year's form and instructions
before the code ran. Each line is rounded to whole dollars, half up.
"""

import unittest

from tenforty.forms import sch_p_540
from tenforty.models import (
    CA540Return, CASchCAAdjustment, DivergenceDirection, DivergenceSource)
from tenforty.params import california

SINGLE, JOINT, SEPARATE, HEAD = (
    "single", "married_filing_jointly", "married_filing_separately",
    "head_of_household")
HOME_EQUITY = "100k-hel-interest-suspended-federally-unless-used-for"
FOREIGN_TAX = "foreign-property-tax-suspended-federally-ca-allows"
LARGER_LOAN = "acquisition-debt-cap-federal-750k-375k-tcja-ca-1m-500k"
OPERATING_LOSS = "federal-nol-carryover-ca-nol-carryover-differs-in"
ADD, SUBTRACT = DivergenceDirection.ADDITION, DivergenceDirection.SUBTRACTION


def entry(row, line, amount, direction=ADD):
    return CASchCAAdjustment(
        source=DivergenceSource.USER, sch_ca_line=line, direction=direction,
        amount=amount, description=row, catalog_id=row)


def schedule_p(year, status, *, agi, deduction, tax, federal_agi=None,
               itemized=False, entries=(), **part_ii):
    """`part_ii` takes Schedule CA Part II lines, such as line_5b_col_a."""
    return sch_p_540.compute(
        {"f540_federal_agi": agi if federal_agi is None else federal_agi,
         "f540_ca_agi": agi, "f540_deduction": deduction,
         "f540_taxable_income": max(0, agi - deduction), "f540_ca_tax": tax,
         **{f"sch_ca_line_part_ii_{line[5:]}": amount
            for line, amount in part_ii.items()}},
        CA540Return(divergences=list(entries)),
        california.load(year).for_status(status), itemized=itemized)


class WorkedScheduleTests(unittest.TestCase):
    def check(self, lines, **expected):
        self.assertEqual({k: lines[k[1:]] for k in expected}, expected)

    def test_standard_deduction(self):
        # 2025 single. 300,000 - 92,749 = 207,251; x 7% = 14,507.57.
        lines = schedule_p(2025, SINGLE, agi=300_000, deduction=5_706,
                           tax=23_000)
        self.check(lines, L1=5_706, L2=0, L3=0, L5=0, L14=5_706, L15=294_294,
                   L19=300_000, L21=300_000, L22=92_749, L23=207_251,
                   L24=14_508, L25=23_000, L26=0)

    def test_itemized_and_owed(self):
        # 2024 single. Property tax 4,000 + 500, line 25 of 60,000.
        # 64,500 + 100,000 = 164,500; less 90,048 = 74,452; 5,211.64.
        lines = schedule_p(
            2024, SINGLE, agi=170_000, deduction=70_000, tax=5_000,
            itemized=True, line_5b_col_a=4_000, line_5c_col_a=500, line_25=60_000,
            line_28=70_000, line_29=70_000)
        self.check(lines, L1=0, L3=4_500, L5=60_000, L14=64_500, L15=100_000,
                   L18=0, L21=164_500, L23=74_452, L24=5_212, L26=212)

    def test_equal_taxes_owe_nothing_and_a_dollar_does(self):
        # 2023 joint. 116,229 + 10,007 = 126,236: 700.49, so 700.
        # A dollar more is 700.56, so 701.
        for tax, agi, tentative, owed in (
                (700, 126_236, 700, 0), (700, 126_237, 701, 1)):
            lines = schedule_p(2023, JOINT, agi=agi, deduction=10_726, tax=tax)
            self.check(lines, L24=tentative, L26=owed)

    def test_half_a_dollar_rounds_up(self):
        # 2023 joint. 116,229 + 10,050 = 126,279: 703.50.
        self.check(schedule_p(2023, JOINT, agi=126_279, deduction=10_726,
                              tax=703), L24=704, L26=1)

    def test_medical_takes_the_smaller_figure(self):
        # 2022. 2.5% of 120,020 is 3,000.50.
        for federal, expected in ((9_000, 3_001), (2_999, 2_999)):
            self.check(schedule_p(
                2022, SINGLE, agi=120_020, deduction=20_000, tax=9_000,
                itemized=True, line_4_col_a=federal, line_28=20_000,
                line_29=20_000), L2=expected)

    def test_medical_uses_federal_agi_and_no_california_extra(self):
        self.check(schedule_p(
            2022, SINGLE, agi=120_000, federal_agi=100_000, deduction=20_000,
            tax=9_000, itemized=True, line_4_col_a=9_000,
            line_4_additions=5_000, line_28=20_000, line_29=20_000), L2=2_500)

    def test_property_taxes(self):
        # Lines 5b and 5c, line 6 column A less B, and foreign property tax.
        self.check(schedule_p(
            2021, SINGLE, agi=120_000, deduction=20_000, tax=9_000,
            itemized=True, line_5b_col_a=3_000, line_5c_col_a=200,
            line_6_col_a=900, line_6_subtractions=400, line_6_additions=700,
            line_28=20_000, line_29=20_000,
            entries=[entry(FOREIGN_TAX, "Part II 6", 700)]), L3=4_400)

    def test_home_equity_interest_counts_and_the_larger_loan_does_not(self):
        self.check(schedule_p(
            2025, SINGLE, agi=120_000, deduction=20_000, tax=9_000,
            itemized=True, line_28=20_000, line_29=20_000, entries=[
                entry(HOME_EQUITY, "Part II 8a", 1_200),
                entry(LARGER_LOAN, "Part II 8a", 5_000)]), L4=1_200)

    def test_standard_deduction_adds_no_itemized_line(self):
        # The federal return itemized; California takes the standard deduction.
        lines = schedule_p(
            2025, SINGLE, agi=120_000, deduction=5_706, tax=9_000,
            line_5b_col_a=3_000, line_4_col_a=100, line_28=4_000, line_29=3_900,
            entries=[entry(HOME_EQUITY, "Part II 8a", 100)])
        self.check(lines, L1=5_706, L2=0, L3=0, L4=0, L14=5_706, L18=0)

    def test_high_income_limit(self):
        # 2025 joint. Lines 28 and 29 differ by 6,000, taken off on line 18.
        # Exemption: 600,000 - 463,745 = 136,255; 25% = 34,063.75, so 34,064;
        # 123,667 - 34,064 = 89,603. 510,397 x 7% = 35,727.79.
        lines = schedule_p(
            2025, JOINT, agi=626_000, deduction=44_000, tax=45_000,
            itemized=True, line_5b_col_a=24_000, line_28=50_000,
            line_29=44_000)
        self.check(lines, L3=24_000, L15=582_000, L18=-6_000, L19=600_000,
                   L22=89_603, L23=510_397, L24=35_728, L26=0)

    def test_exemption_shrinks_and_runs_out(self):
        # 2024 single: starts at 337,678; gone at 697,870.
        for income, exemption in (
                (337_678, 90_048), (337_679, 90_048), (337_680, 90_047),
                (437_678, 65_048), (697_868, 0), (697_869, 0), (697_870, 0),
                (900_000, 0)):
            with self.subTest(income=income):
                self.check(schedule_p(2024, SINGLE, agi=income,
                                      deduction=5_540, tax=90_000),
                           L21=income, L22=exemption)

    def test_deductions_larger_than_income(self):
        # Line 15 is negative: 10,000 - 30,000.
        self.check(schedule_p(
            2023, HEAD, agi=10_000, deduction=30_000, tax=0, itemized=True,
            line_5b_col_a=8_000, line_28=30_000, line_29=30_000),
            L14=8_000, L15=-20_000, L21=-12_000, L23=0, L24=0, L26=0)

    def test_operating_loss_is_added_back(self):
        self.check(schedule_p(
            2023, SINGLE, agi=90_000, deduction=5_363, tax=4_000,
            entries=[entry(OPERATING_LOSS, "Part I §B 9b2", 15_000,
                           SUBTRACT)]), L16=15_000, L21=105_000)

    def test_separate_filer_with_high_income(self):
        # 2025. 500,000 - 479,188 = 20,812; 25% = 5,203, added to line 21.
        # At 800,000 a quarter is 80,203, held to 61,830.
        for agi, line_21 in ((500_000, 505_203), (800_000, 861_830)):
            self.check(schedule_p(2025, SEPARATE, agi=agi, deduction=5_706,
                                  tax=50_000), L21=line_21, L22=0)


if __name__ == "__main__":
    unittest.main()
