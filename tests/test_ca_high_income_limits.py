"""California's two reductions above the high-income line (issue #48): the
Itemized Deductions Worksheet (Schedule CA (540) line 29) and the AGI
Limitation Worksheet (Form 540 line 32, exemption credits).

Worked by hand from each year's worksheets before the code ran. The lines in
use: single 212,288 (2021), 229,908 (2022), 237,035 (2023), 244,857 (2024) and
252,203 (2025); joint 459,821 (2022) and 474,075 (2023); head of household
367,291 (2024). Letters and numbers in comments are worksheet lines.
"""

import dataclasses
import unittest

from tenforty.forms import f540
from tenforty.models import CA540Return, FilingStatus, ItemizedDeductions
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import emit_ca, make_ca_scenario
from tests.test_ca_part_ii_adjustments import page
from tests.test_ca_sch_ca_part_ii_print import _printed, itemizing_scenario

SINGLE = FilingStatus.SINGLE
JOINT = FilingStatus.MARRIED_FILING_JOINTLY
SEPARATE = FilingStatus.MARRIED_FILING_SEPARATELY
HEAD = FilingStatus.HEAD_OF_HOUSEHOLD


def form_540(year, status, agi, **counts):
    return f540.compute(year, status, agi, agi, CA540Return(), **counts)


def filer(year, wages, **amounts):
    return dataclasses.replace(
        itemizing_scenario(year, wages=wages),
        itemized_deductions=ItemizedDeductions(**amounts) if amounts else None)


class ExemptionCreditTests(unittest.TestCase):
    # (year, status, AGI, dependents, seniors, line 32)
    WORKED = (
        # c 15,143; d 6.06 -> 7; e 42; 149 - 42.
        (2024, SINGLE, 260_000, 0, 0, 107),
        # c 25,925; d 10.37 -> 11; e 66. i 288 - 132 = 156; m 892 - 132 = 760.
        (2023, JOINT, 500_000, 2, 0, 916),
        # c 140,179; d 57; e 342. i 280 - 684 is 0; m 433 - 342 = 91. What
        # lines 7-9 cannot absorb does not reduce line 10.
        (2022, JOINT, 600_000, 1, 0, 91),
        # Separate filers step every 1,250: c 2,712; d 2.17 -> 3; e 18.
        (2021, SEPARATE, 215_000, 0, 0, 111),
        # c 5,000; d exactly 2; e 12; f counts the senior: 298 - 24.
        (2024, HEAD, 372_291, 0, 1, 274),
        (2025, SINGLE, 252_203, 0, 0, 153),   # at the line: no reduction
        (2025, SINGLE, 252_204, 0, 0, 147),   # one dollar over: a whole step
        (2025, SINGLE, 254_703, 0, 0, 147),   # exactly one step
        (2025, SINGLE, 254_704, 0, 0, 141),
    )

    def test_worked_credits(self):
        for year, status, agi, dependents, seniors, line_32 in self.WORKED:
            with self.subTest(year=year, status=status.value, agi=agi):
                out = form_540(year, status, agi, num_dependents=dependents,
                               num_seniors=seniors)
                self.assertEqual(out["f540_exemption_credit"], line_32)

    def test_line_11_prints_the_full_credit_and_line_32_the_reduced_one(self):
        results, pdfs = emit_ca(make_ca_scenario(2024, w2s=[dataclasses.replace(
            make_ca_scenario(2024).w2s[0], wages=260_000.0)]))
        self.assertEqual(results["f540_line11_exemption_amount"], 149)
        self.assertEqual(results["f540_exemption_credit"], 107)
        self.assertEqual(results["f540_taxable_income"], 254_460)
        self.assertEqual(
            results["f540_line_33_tax_less_exemption_credits"],
            results["f540_ca_tax"] - 107)
        printed = _printed(pdfs["f540"])
        self.assertEqual(printed["540-2031"], "107")


class ItemizedLimitTests(unittest.TestCase):
    def _check(self, year, scenario, line_28, line_29, line_32):
        results, pdfs = emit_ca(scenario)
        printed = page(year, pdfs["sch_ca"])
        self.assertEqual(
            (printed["28"], printed["29"], printed["30"]),
            (str(line_28), str(line_29), str(line_29)))
        self.assertEqual(results["f540_deduction"], line_29)
        self.assertEqual(results["f540_exemption_credit"], line_32)

    def test_six_percent_of_the_excess_is_smaller(self):
        # 28 = 8,000 + 30,000. 4: 30,400. 7: 55,143. 8: 3,308.58 -> 3,309.
        # Exemption: 55,143 / 2,500 -> 23 steps, 149 - 138.
        self._check(2024, filer(2024, 300_000.0, property_tax=8_000.0,
                                mortgage_interest=30_000.0),
                    38_000, 34_691, 11)

    def test_eighty_percent_is_smaller(self):
        # 28 = 10,000 + 30,000. 4: 32,000. 8: 562,965 x 6% = 33,778.
        self._check(2023, filer(2023, 800_000.0, property_tax=10_000.0,
                                mortgage_interest=30_000.0),
                    40_000, 8_000, 0)

    def test_medical_is_protected(self):
        # Medical 60,000 - 30,000 = 30,000; 28 = 35,000; 3: 5,000; 4: 4,000.
        self._check(2022, filer(2022, 400_000.0, medical_expenses=60_000.0,
                                property_tax=5_000.0),
                    35_000, 31_000, 0)

    def test_nothing_but_protected_amounts_is_not_reduced(self):
        self._check(2022, filer(2022, 400_000.0, medical_expenses=60_000.0),
                    30_000, 30_000, 0)

    def test_the_choice_uses_the_reduced_total(self):
        # 7,000 beats the 5,363 standard deduction, but 7,000 - 5,600 doesn't.
        results, pdfs = emit_ca(filer(2023, 600_000.0, property_tax=7_000.0))
        self.assertEqual(results["f540_deduction"], 5_363)
        self.assertNotIn("sch_a_for_ca", pdfs)

    def test_at_the_line_nothing_is_reduced(self):
        self._check(2024, filer(2024, 244_857.0, property_tax=8_000.0,
                                mortgage_interest=30_000.0),
                    38_000, 38_000, 149)


class RefusalTests(unittest.TestCase):
    def test_over_a_million_of_taxable_income_is_refused_by_name(self):
        # The 2024 standard deduction is 5,540.
        self.assertEqual(form_540(2024, SINGLE, 1_005_540)
                         ["f540_taxable_income"], 1_000_000)
        with self.assertRaisesRegex(
                NotImplementedError, "Mental Health Services Tax.*line 62"):
            form_540(2024, SINGLE, 1_005_541)
        with self.assertRaisesRegex(
                NotImplementedError, "Behavioral Health Services Tax"):
            form_540(2025, SINGLE, 1_100_000)

    def test_the_2025_limit_row_is_automatic(self):
        with self.assertRaisesRegex(ValueError, "already"):
            _load_ca540({"divergences": [{
                "id": "ca-itemized-deduction-phaseout-above-federal-agi-"
                      "threshold", "amount": 100}]}, 2025)


if __name__ == "__main__":
    unittest.main()
