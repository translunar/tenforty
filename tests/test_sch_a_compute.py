"""forms.sch_a.compute — Schedule A (Itemized Deductions) with OBBBA SALT."""

import unittest

from tenforty import years
from tenforty.forms import sch_a as form_sch_a
from tenforty.models import FilingStatus, ItemizedDeductions
from tests.helpers import make_simple_scenario


def _scenario(filing_status=FilingStatus.SINGLE, **itemized):
    s = make_simple_scenario()
    s.config.filing_status = filing_status
    s.config.first_name = "Test"
    s.config.last_name = "Filer"
    s.config.ssn = "000-00-0000"
    s.itemized_deductions = ItemizedDeductions(**itemized)
    return s


class SchAMedicalTests(unittest.TestCase):
    def test_below_floor_produces_zero_medical(self):
        scenario = _scenario(medical_expenses=5_000)
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_3_medical_floor"], 7_500)
        self.assertEqual(r["sch_a_line_4_medical_deductible"], 0)

    def test_above_floor_deducts_excess(self):
        scenario = _scenario(medical_expenses=10_000)
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_4_medical_deductible"], 2_500)


class NegativeAgiMedicalFloorTests(unittest.TestCase):
    """A share of a negative AGI would raise the medical deduction above the
    expenses paid. The floor stops at zero."""

    def _lines(self, year, agi):
        scenario = _scenario(medical_expenses=2_000)
        scenario.config.year = year
        result = form_sch_a.compute(scenario, upstream={"f1040": {"agi": agi}})
        return [result[k] for k in (
            "sch_a_line_1_medical_gross", "sch_a_line_2_agi",
            "sch_a_line_3_medical_floor", "sch_a_line_4_medical_deductible")]

    def test_the_floor_is_zero_when_agi_is_not_positive(self):
        for year in years.FEDERAL_YEARS:
            for agi in (-5_000, 0):
                with self.subTest(year=year, agi=agi):
                    self.assertEqual(
                        self._lines(year, agi), [2_000, agi, 0, 2_000])

    def test_a_small_positive_agi_still_has_a_floor(self):
        self.assertEqual(self._lines(2025, 1_000), [2_000, 1_000, 75, 1_925])


class SchASaltTests(unittest.TestCase):
    def test_below_cap_passes_through(self):
        scenario = _scenario(state_income_tax=5_000, property_tax=3_000)
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 8_000)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 8_000)
        self.assertEqual(r["sch_a_line_7_taxes_total"], 8_000)

    def test_capped_at_40k_single_obbba(self):
        scenario = _scenario(state_income_tax=35_000, property_tax=25_000)
        upstream = {"f1040": {"agi": 250_000, "magi": 250_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 60_000)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 40_000)

    def test_capped_at_20k_mfs_obbba(self):
        scenario = _scenario(
            filing_status=FilingStatus.MARRIED_FILING_SEPARATELY,
            state_income_tax=15_000, property_tax=10_000,
        )
        upstream = {"f1040": {"agi": 200_000, "magi": 200_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 20_000)

    def test_raises_on_magi_above_phaseout_threshold(self):
        scenario = _scenario(state_income_tax=50_000, property_tax=30_000)
        upstream = {"f1040": {"agi": 600_000, "magi": 600_000}}
        with self.assertRaisesRegex(NotImplementedError, "SALT phaseout"):
            form_sch_a.compute(scenario, upstream=upstream)


class SchASaltStateBlindTests(unittest.TestCase):
    def test_out_of_state_w2_withholding_still_counts_as_salt(self):
        # SALT is federal-law state-BLIND: sch_a sums W-2 box-17 state
        # withholding across ALL W-2s regardless of which state it was
        # withheld to (see tenforty/forms/sch_a.py's w2_state_income_tax
        # sum). The CA-withholding channel's new W2.state attribution field
        # is for f540/CA-540 line-71 sourcing only and must NOT filter this
        # federal SALT sum -- an out-of-state W-2 still contributes its full
        # withholding here.
        scenario = _scenario()
        scenario.w2s[0].state = "OR"
        scenario.w2s[0].state_tax_withheld = 5_000
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 5_000)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 5_000)


class SchATotalsTests(unittest.TestCase):
    def test_line_17_equals_sum_of_components(self):
        scenario = _scenario(
            medical_expenses=10_000,
            state_income_tax=5_000, property_tax=3_000,
            mortgage_interest=12_000,
            charitable_contributions=2_500,
        )
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_17_total"], 2_500 + 8_000 + 12_000 + 2_500)

    def test_identity_fields_populated_from_config(self):
        scenario = _scenario(state_income_tax=1)
        upstream = {"f1040": {"agi": 50_000, "magi": 50_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["taxpayer_name"], "Test Filer")
        self.assertEqual(r["taxpayer_ssn"], "000-00-0000")


class SchASalesTaxGateTests(unittest.TestCase):
    def test_raises_for_no_income_tax_state_without_ack(self):
        scenario = _scenario(state_income_tax=0, property_tax=5_000)
        scenario.config.state = "TX"
        scenario.config.acknowledges_sch_a_sales_tax_unsupported = False
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        with self.assertRaisesRegex(NotImplementedError, "sales tax"):
            form_sch_a.compute(scenario, upstream=upstream)

    def test_proceeds_for_no_income_tax_state_with_ack(self):
        scenario = _scenario(state_income_tax=0, property_tax=5_000)
        scenario.config.state = "TX"
        scenario.config.acknowledges_sch_a_sales_tax_unsupported = True
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5a_state_income_tax"], 0)
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 5_000)

    def test_proceeds_for_income_tax_state_regardless_of_ack(self):
        scenario = _scenario(state_income_tax=4_000, property_tax=3_000)
        scenario.config.state = "CA"
        scenario.config.acknowledges_sch_a_sales_tax_unsupported = False
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(scenario, upstream=upstream)
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 7_000)


class SchASaltYearAwarenessTests(unittest.TestCase):
    """Verify sch_a.compute uses year-correct SALT cap from FederalParams."""

    def test_2024_salt_flat_10k_single(self):
        """2024 SALT cap is flat $10k for single — no phaseout."""
        s = _scenario(state_income_tax=6_000, property_tax=5_000)
        s.config.year = 2024
        upstream = {"f1040": {"agi": 100_000, "magi": 100_000}}
        r = form_sch_a.compute(s, upstream=upstream)
        # SALT sum = 11_000; 2024 flat cap = 10_000
        self.assertEqual(r["sch_a_line_5d_salt_sum"], 11_000)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 10_000)

    def test_2024_high_magi_does_not_raise(self):
        """2024 has no phaseout threshold — even $600k MAGI should not raise."""
        s = _scenario(state_income_tax=8_000, property_tax=3_000)
        s.config.year = 2024
        upstream = {"f1040": {"agi": 600_000, "magi": 600_000}}
        # Should NOT raise NotImplementedError — 2024 is flat cap
        r = form_sch_a.compute(s, upstream=upstream)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 10_000)

    def test_2025_salt_40k_under_phaseout_threshold(self):
        """2025 scenario below $500k MAGI → cap = $40k starting, no raise."""
        s = _scenario(state_income_tax=35_000, property_tax=10_000)
        s.config.year = 2025
        upstream = {"f1040": {"agi": 300_000, "magi": 300_000}}
        r = form_sch_a.compute(s, upstream=upstream)
        self.assertEqual(r["sch_a_line_5e_salt_capped"], 40_000)

    def test_2025_above_500k_still_raises(self):
        """2025 scenario above $500k MAGI still raises NotImplementedError."""
        s = _scenario(state_income_tax=50_000, property_tax=30_000)
        s.config.year = 2025
        upstream = {"f1040": {"agi": 600_000, "magi": 600_000}}
        with self.assertRaisesRegex(NotImplementedError, "SALT phaseout"):
            form_sch_a.compute(s, upstream=upstream)


if __name__ == "__main__":
    unittest.main()
