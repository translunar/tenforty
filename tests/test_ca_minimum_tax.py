"""A California return that would owe the alternative minimum tax is refused.

Every return below was worked by hand from that year's Schedule P (540), its
instructions and the official tax table before the code ran.
"""

import dataclasses
import unittest

from tenforty.models import FilingStatus, ItemizedDeductions
from tests._ca_emit_helpers import emit_ca, make_ca_scenario

EMPLOYEE = "2-misc-itemized-deductions-suspended-federally-tcja-ca"
OPERATING_LOSS = "federal-nol-carryover-ca-nol-carryover-differs-in"


def filer(year, wages, status=FilingStatus.SINGLE, **amounts):
    base = make_ca_scenario(year, status, state_tax_withheld=0.0)
    w2 = dataclasses.replace(
        base.w2s[0], wages=wages, state_wages=wages, ss_wages=wages,
        medicare_wages=wages)
    return dataclasses.replace(
        base, w2s=[w2], itemized_deductions=ItemizedDeductions(**amounts)
        if amounts else None)


def near_the_line(employee_expenses):
    """2024 single, wages 170,000, property tax 4,500. Schedule P line 21 is
    170,000 whatever the deductions: 79,952 x 7% = 5,596.64, so 5,597.
    Schedule CA line 24 is 3,400."""
    return (filer(2024, 170_000.0, property_tax=4_500.0),
            {"divergences": [{"id": EMPLOYEE, "amount": employee_expenses}]})


class MinimumTaxOwedTests(unittest.TestCase):
    def test_one_dollar_decides_it(self):
        # Deductions 72,649: taxable income 97,351, regular tax 5,601.
        scenario, ca540 = near_the_line(71_549.0)
        results, _ = emit_ca(scenario, ca540=ca540)
        self.assertEqual(results["f540_taxable_income"], 97_351)
        lines = results["sch_p_540"]
        self.assertEqual(
            [lines[n] for n in ("3", "5", "21", "24", "25", "26")],
            [4_500, 68_149, 170_000, 5_597, 5_601, 0])

        # A dollar more: taxable income 97,350, regular tax 5,591.
        scenario, ca540 = near_the_line(71_550.0)
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(scenario, ca540=ca540)
        message = str(caught.exception)
        for text in ("$6", "$5,597", "$5,591", "Schedule P (540)",
                     "property taxes, $4,500",
                     "miscellaneous deductions, $68,150",
                     "The federal return is not affected"):
            self.assertIn(text, message)
        self.assertNotIn("home equity", message)

    def test_standard_deduction_goes_ahead(self):
        # 2025: 300,000 - 92,749 = 207,251; 14,507.57.
        results, _ = emit_ca(filer(2025, 300_000.0))
        self.assertEqual(results["sch_p_540"]["1"], 5_706)
        self.assertEqual(results["sch_p_540"]["24"], 14_508)
        self.assertEqual(results["sch_p_540"]["26"], 0)

    def test_an_operating_loss_that_alone_makes_it_owed_says_so(self):
        # 2023 single, wages 200,000, loss 100,000. Taxable income 94,637.
        # Line 21 is 200,000: 112,829 x 7% = 7,898.03. Without the loss
        # added back, 12,829 x 7% = 898.
        ca540 = {"divergences": [{"id": OPERATING_LOSS, "amount": 100_000.0}]}
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(filer(2023, 200_000.0), ca540=ca540)
        message = str(caught.exception)
        self.assertIn("operating loss, $100,000", message)
        self.assertIn("line 20", message)
        self.assertIn("$7,898", message)

    def test_an_operating_loss_that_does_not_decide_it_is_not_blamed(self):
        scenario, ca540 = near_the_line(120_000.0)
        ca540["divergences"].append({"id": OPERATING_LOSS, "amount": 1_000.0})
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(scenario, ca540=ca540)
        self.assertNotIn("line 20", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
