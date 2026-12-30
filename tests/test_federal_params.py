import math
import unittest

from tenforty.params.federal import load
from tenforty.models import FilingStatus


class FederalParamsTests(unittest.TestCase):
    def test_2025_single_structure_and_spot_values(self):
        p = load(2025)
        single = FilingStatus.SINGLE.value
        # 2025 standard deduction, single (IRS published).
        self.assertEqual(p.standard_deduction[single], 15_750)
        # QDCGT 0%/15% breakpoints, single (IRS published 2025).
        self.assertEqual(p.qdcgt_breakpoints[single], (48_350, 533_400))
        # Additional Medicare threshold, single.
        self.assertEqual(p.addl_medicare_threshold[single], 200_000)
        # Brackets ascend and terminate at infinity.
        bounds = [b for b, _ in p.ordinary_brackets[single]]
        self.assertEqual(bounds, sorted(bounds))
        self.assertTrue(math.isinf(p.ordinary_brackets[single][-1][0]))

    def test_2024_single_spot_values(self):
        p = load(2024)
        single = FilingStatus.SINGLE.value
        self.assertEqual(p.standard_deduction[single], 14_600)
        self.assertEqual(p.qdcgt_breakpoints[single], (47_025, 518_900))
        self.assertEqual(p.addl_medicare_threshold[single], 200_000)
        # 2024 SALT cap was flat $10k (pre-OBBBA).
        self.assertEqual(p.salt_cap_starting["single"], 10_000)
        self.assertIsNone(p.salt_phaseout_threshold)

    def test_2025_eic_income_ceiling_spot_values(self):
        # 2025 MFJ EITC maximum-AGI limits (Rev. Proc. 2024-40), used as the
        # orchestrator's conservative scope-gate threshold. Pinned so a future
        # from-memory edit can't silently regress them (a too-low ceiling would
        # let a possibly-EIC-eligible return past the refusals it feeds).
        p = load(2025)
        self.assertEqual(
            p.eic_income_ceiling,
            {0: 26_214, 1: 57_554, 2: 64_430, 3: 68_675},
        )

    def test_unknown_year_raises(self):
        with self.assertRaises(ValueError):
            load(1999)


class FederalParamsSaltStructureTests(unittest.TestCase):
    def test_2025_salt_cap_starting_single_and_mfs(self):
        p = load(2025)
        self.assertEqual(p.salt_cap_starting["single"], 40_000)
        self.assertEqual(p.salt_cap_starting["married_filing_separately"], 20_000)
        self.assertEqual(p.salt_cap_starting["married_filing_jointly"], 40_000)
        self.assertEqual(p.salt_cap_starting["head_of_household"], 40_000)
        self.assertEqual(p.salt_cap_starting["qualifying_widow"], 40_000)

    def test_2025_salt_phaseout_threshold_and_rate(self):
        p = load(2025)
        self.assertEqual(p.salt_phaseout_threshold, 500_000)
        self.assertAlmostEqual(p.salt_phaseout_rate, 0.30)

    def test_2025_salt_cap_floor(self):
        p = load(2025)
        self.assertEqual(p.salt_cap_floor["single"], 10_000)
        self.assertEqual(p.salt_cap_floor["married_filing_separately"], 5_000)

    def test_2024_salt_cap_starting_flat_no_phaseout(self):
        p = load(2024)
        self.assertEqual(p.salt_cap_starting["single"], 10_000)
        self.assertEqual(p.salt_cap_starting["married_filing_separately"], 5_000)
        self.assertIsNone(p.salt_phaseout_threshold)
        self.assertEqual(p.salt_phaseout_rate, 0.0)

    def test_2024_salt_cap_floor_equals_starting(self):
        p = load(2024)
        self.assertEqual(p.salt_cap_floor["single"], 10_000)
        self.assertEqual(p.salt_cap_floor["married_filing_separately"], 5_000)


class FederalParamsMedicalAndPriorSaltTests(unittest.TestCase):
    def test_medical_agi_floor_pct_both_years(self):
        for year in (2024, 2025):
            with self.subTest(year=year):
                p = load(year)
                self.assertAlmostEqual(p.medical_agi_floor_pct, 0.075)

    def test_2025_prior_year_salt_cap_single(self):
        """2025 return looks back to 2024 — pre-OBBBA $10k / $5k MFS."""
        p = load(2025)
        self.assertEqual(p.prior_year_salt_cap["single"], 10_000)
        self.assertEqual(p.prior_year_salt_cap["married_filing_separately"], 5_000)
        self.assertEqual(p.prior_year_salt_cap["married_filing_jointly"], 10_000)

    def test_2024_prior_year_salt_cap_single(self):
        """2024 return looks back to 2023 — also $10k / $5k MFS."""
        p = load(2024)
        self.assertEqual(p.prior_year_salt_cap["single"], 10_000)
        self.assertEqual(p.prior_year_salt_cap["married_filing_separately"], 5_000)


class FederalParamsQbiThresholdTests(unittest.TestCase):
    def test_2025_qbi_threshold_all_statuses(self):
        p = load(2025)
        self.assertEqual(p.qbi_threshold["single"], 197_300)
        self.assertEqual(p.qbi_threshold["married_filing_separately"], 197_300)
        self.assertEqual(p.qbi_threshold["head_of_household"], 197_300)
        self.assertEqual(p.qbi_threshold["married_filing_jointly"], 394_600)
        # QSS falls under Rev. Proc. 2024-40 "All Other Returns" (there is no
        # "and Surviving Spouses" grouping in the joint row), NOT the MFJ
        # amount. Corrected from a prior 394_600 (MFJ) — adjudicated by Juno
        # against Rev. Proc. 2023-34 §3.27 verbatim, 2026-07-11 (Layer-1
        # attestation catch).
        self.assertEqual(p.qbi_threshold["qualifying_widow"], 197_300)

    def test_2024_qbi_threshold_single(self):
        """2024 single QBI threshold (Rev. Proc. 2023-34)."""
        p = load(2024)
        self.assertEqual(p.qbi_threshold["single"], 191_950)
        self.assertEqual(p.qbi_threshold["married_filing_jointly"], 383_900)
        # QSS = "All Other Returns" = 191_950, not the MFJ 383_900 (same
        # §3.27 adjudication as 2025).
        self.assertEqual(p.qbi_threshold["qualifying_widow"], 191_950)


class StandardDeductionAllStatusesTests(unittest.TestCase):
    def test_2025_standard_deduction_all_statuses(self):
        p = load(2025)
        self.assertEqual(p.standard_deduction["single"], 15_750)
        self.assertEqual(p.standard_deduction["married_filing_jointly"], 31_500)
        self.assertEqual(p.standard_deduction["married_filing_separately"], 15_750)
        self.assertEqual(p.standard_deduction["head_of_household"], 23_625)
        self.assertEqual(p.standard_deduction["qualifying_widow"], 31_500)

    def test_2024_standard_deduction_all_statuses(self):
        p = load(2024)
        self.assertEqual(p.standard_deduction["single"], 14_600)
        self.assertEqual(p.standard_deduction["married_filing_jointly"], 29_200)
        self.assertEqual(p.standard_deduction["married_filing_separately"], 14_600)
        self.assertEqual(p.standard_deduction["head_of_household"], 21_900)
        self.assertEqual(p.standard_deduction["qualifying_widow"], 29_200)


class CapitalLossLimitAllYearsAllStatusesTests(unittest.TestCase):
    """IRC §1211(b): $3,000 net-capital-loss limit against ordinary income
    ($1,500 for MFS). Statutory, not inflation-indexed — pinned identically
    across every supported federal year."""

    ALL_YEARS = (2021, 2022, 2023, 2024, 2025)
    NON_MFS_STATUSES = (
        FilingStatus.SINGLE.value,
        FilingStatus.MARRIED_FILING_JOINTLY.value,
        FilingStatus.HEAD_OF_HOUSEHOLD.value,
        FilingStatus.QUALIFYING_WIDOW.value,
    )
    MFS = FilingStatus.MARRIED_FILING_SEPARATELY.value

    def test_capital_loss_limit_every_year_every_status(self):
        for year in self.ALL_YEARS:
            p = load(year)
            with self.subTest(year=year, status=self.MFS):
                self.assertEqual(p.capital_loss_limit[self.MFS], 1_500)
            for status in self.NON_MFS_STATUSES:
                with self.subTest(year=year, status=status):
                    self.assertEqual(p.capital_loss_limit[status], 3_000)


class QbiMinimumSchemaTests(unittest.TestCase):
    def test_both_amounts_or_neither_every_year(self):
        # One without the other would silently switch the minimum off, or
        # leave it with no condition.
        from tenforty import years
        for year in years.FEDERAL_YEARS + years.FEDERAL_COMPUTE_ONLY_YEARS:
            p = load(year)
            with self.subTest(year=year):
                self.assertEqual(p.qbi_minimum_deduction is None,
                                 p.qbi_minimum_active_income is None)


class BracketSchemaTests(unittest.TestCase):
    def test_brackets_are_status_keyed_every_year(self):
        from tenforty import years
        statuses = {s.value for s in FilingStatus}
        for year in years.FEDERAL_YEARS + years.FEDERAL_COMPUTE_ONLY_YEARS:
            p = load(year)
            with self.subTest(year=year):
                self.assertIsInstance(p.ordinary_brackets, dict)
                self.assertTrue(p.ordinary_brackets)
                self.assertLessEqual(set(p.ordinary_brackets), statuses)
                self.assertIn(FilingStatus.SINGLE.value, p.ordinary_brackets)
            for status, schedule in p.ordinary_brackets.items():
                with self.subTest(year=year, status=status):
                    self.assertIsInstance(schedule, tuple)
                    bounds = [b for b, _ in schedule]
                    self.assertEqual(bounds, sorted(bounds))
                    self.assertEqual(len(bounds), len(set(bounds)))
                    self.assertTrue(math.isinf(schedule[-1][0]))
