"""Form 8582 line 6 leaves the deductible part of self-employment tax out of
modified AGI, so the deduction does not enlarge the special allowance."""
import unittest

from tenforty.forms import f8582
from tenforty.models import ScheduleCBusiness
from tests.passive_returns import (
    LIMITED, YEARS, PassiveCase, passive, rental,
)


def _return(loss, year=2025):
    """Wages of 90,000 and a 20,000 business profit. Half of the
    self-employment tax is 1,413, so AGI before the rental is 108,587 and
    modified AGI is 110,000: the allowance is 25,000 less 5,000."""
    scenario = passive(rental(net=-loss), wages=90_000.0, year=year)
    scenario.schedule_c_businesses = [ScheduleCBusiness(
        description="Synthetic consulting", business_code="541990",
        gross_receipts=20_000.0, material_participation=True)]
    return scenario


class ModifiedAgiTests(PassiveCase):
    def test_the_deduction_does_not_enlarge_the_allowance(self):
        for year in YEARS:
            with self.subTest(year):
                self.assertEqual(
                    self.agi(_return(20_000, year)), 108_587 - 20_000)
                message = self.refusal(_return(20_001, year))
                self.assertIn(LIMITED, message)
                self.assertIn("1 of passive loss is not allowed", message)

    def test_a_missing_deduction_is_a_fault_not_a_zero(self):
        with self.assertRaisesRegex(KeyError, "sch_1_line_15_se_tax"):
            f8582.compute(_return(100), upstream={"f1040": {"magi": 1_000}})


if __name__ == "__main__":
    unittest.main()
