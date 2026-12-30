import unittest

from tenforty.models import CA540Return, FilingStatus, VoluntaryContribution
from tenforty import years
from tenforty.params import california as ca_params
from tenforty.forms.f540 import (
    compute_standard_deduction,
    compute_exemption_credit,
    compute_ca_tax,
    compute,
    printed_line_keys,
)


def ca_years():
    return years.CALIFORNIA_YEARS


def _printed(year, values):
    """A compute result plus its printed Form 540 line keys, as the CA
    assembly point (orchestrator._compute_ca_results) adds them: the mapping's
    cells read those keys. These tests set ca_agi == federal_agi, so Schedule
    CA total subtractions (line 14) is 0 -- the unique value consistent with
    that setup."""
    return {**values, **printed_line_keys(
        year, {**values, "sch_ca_total_subtractions": 0})}


# Verified against FTB Form 540 PDFs (committed in T1; constants in T9a).
# DO NOT modify these values — they are the FTB-published actuals
# extracted from each year's f540.pdf line 18 (standard deduction)
# and lines 7-10 (exemption credit multipliers).
EXPECTED_STANDARD_DEDUCTION: dict[int, dict[FilingStatus, int]] = {
    2025: {
        FilingStatus.SINGLE: 5_706,
        FilingStatus.MARRIED_FILING_SEPARATELY: 5_706,
        FilingStatus.MARRIED_FILING_JOINTLY: 11_412,
        FilingStatus.HEAD_OF_HOUSEHOLD: 11_412,
        FilingStatus.QUALIFYING_WIDOW: 11_412,
    },
    2024: {
        FilingStatus.SINGLE: 5_540,
        FilingStatus.MARRIED_FILING_SEPARATELY: 5_540,
        FilingStatus.MARRIED_FILING_JOINTLY: 11_080,
        FilingStatus.HEAD_OF_HOUSEHOLD: 11_080,
        FilingStatus.QUALIFYING_WIDOW: 11_080,
    },
    2023: {
        FilingStatus.SINGLE: 5_363,
        FilingStatus.MARRIED_FILING_SEPARATELY: 5_363,
        FilingStatus.MARRIED_FILING_JOINTLY: 10_726,
        FilingStatus.HEAD_OF_HOUSEHOLD: 10_726,
        FilingStatus.QUALIFYING_WIDOW: 10_726,
    },
    2022: {
        FilingStatus.SINGLE: 5_202,
        FilingStatus.MARRIED_FILING_SEPARATELY: 5_202,
        FilingStatus.MARRIED_FILING_JOINTLY: 10_404,
        FilingStatus.HEAD_OF_HOUSEHOLD: 10_404,
        FilingStatus.QUALIFYING_WIDOW: 10_404,
    },
    2021: {
        FilingStatus.SINGLE: 4_803,
        FilingStatus.MARRIED_FILING_SEPARATELY: 4_803,
        FilingStatus.MARRIED_FILING_JOINTLY: 9_606,
        FilingStatus.HEAD_OF_HOUSEHOLD: 9_606,
        FilingStatus.QUALIFYING_WIDOW: 9_606,
    },
}


EXPECTED_EXEMPTION_CREDIT: dict[int, dict[FilingStatus, int]] = {
    2025: {
        FilingStatus.SINGLE: 153,
        FilingStatus.MARRIED_FILING_SEPARATELY: 153,
        FilingStatus.HEAD_OF_HOUSEHOLD: 153,
        FilingStatus.MARRIED_FILING_JOINTLY: 306,
        FilingStatus.QUALIFYING_WIDOW: 306,
    },
    2024: {
        FilingStatus.SINGLE: 149,
        FilingStatus.MARRIED_FILING_SEPARATELY: 149,
        FilingStatus.HEAD_OF_HOUSEHOLD: 149,
        FilingStatus.MARRIED_FILING_JOINTLY: 298,
        FilingStatus.QUALIFYING_WIDOW: 298,
    },
    2023: {
        FilingStatus.SINGLE: 144,
        FilingStatus.MARRIED_FILING_SEPARATELY: 144,
        FilingStatus.HEAD_OF_HOUSEHOLD: 144,
        FilingStatus.MARRIED_FILING_JOINTLY: 288,
        FilingStatus.QUALIFYING_WIDOW: 288,
    },
    2022: {
        FilingStatus.SINGLE: 140,
        FilingStatus.MARRIED_FILING_SEPARATELY: 140,
        FilingStatus.HEAD_OF_HOUSEHOLD: 140,
        FilingStatus.MARRIED_FILING_JOINTLY: 280,
        FilingStatus.QUALIFYING_WIDOW: 280,
    },
    2021: {
        FilingStatus.SINGLE: 129,
        FilingStatus.MARRIED_FILING_SEPARATELY: 129,
        FilingStatus.HEAD_OF_HOUSEHOLD: 129,
        FilingStatus.MARRIED_FILING_JOINTLY: 258,
        FilingStatus.QUALIFYING_WIDOW: 258,
    },
}


class StandardDeductionTests(unittest.TestCase):
    def test_all_years_all_filing_statuses(self):
        for year, expected_by_status in EXPECTED_STANDARD_DEDUCTION.items():
            for filing_status, expected in expected_by_status.items():
                with self.subTest(year=year, filing_status=filing_status):
                    self.assertEqual(
                        compute_standard_deduction(year=year, filing_status=filing_status),
                        expected,
                    )


class ExemptionCreditTests(unittest.TestCase):
    def test_all_years_all_filing_statuses(self):
        for year, expected_by_status in EXPECTED_EXEMPTION_CREDIT.items():
            for filing_status, expected in expected_by_status.items():
                with self.subTest(year=year, filing_status=filing_status):
                    self.assertEqual(
                        compute_exemption_credit(year=year, filing_status=filing_status),
                        expected,
                    )


class UnsupportedYearTests(unittest.TestCase):
    def test_year_not_in_supported_range_raises_not_implemented(self):
        with self.assertRaises(NotImplementedError) as ctx:
            compute_standard_deduction(year=2020, filing_status=FilingStatus.SINGLE)
        self.assertIn("2020", str(ctx.exception))
        self.assertIn("2021", str(ctx.exception))
        self.assertIn("2025", str(ctx.exception))


# ---------------------------------------------------------------------------
# compute_ca_tax oracles
#
# Oracle 1 (TAX_TABLE_BOUNDARY_ANCHORS_2025): FTB Tax Table boundary anchors
#   for TY2025. Values are PRE-VERIFIED bin midpoint computations against the
#   TY2025 rate schedules extracted from the FTB 540 booklet. Source: FTB-
#   published 2025 Tax Table (TY2025 540 booklet), extracted by team-lead.
#   $50,000 maps to bin $49,951–$50,050 (regular 100-wide bin, midpoint
#   $50,000.5). $100,000 maps to the truncated last bin $99,951–$100,000
#   (midpoint $99,975.5).
#
# Oracle 2 (TRIVIAL_TAX_TABLE_BINS): Status/year-invariant zero-tax incomes
#   ($0, $1, $25, $50). Holds for all supported CA years (see tenforty/years.py)
#   and all filing statuses.
#
# Oracle 3 (EXPECTED_CHRIS_PAT_MFJ_125K): FTB Personal Income Tax Booklet
#   "How to Figure Your Tax — Example: Chris and Pat Smith" (TY2021-TY2025),
#   MFJ, taxable income $125,000. Source: FTB-published rate-schedule worked
#   examples from each year's booklet.
#
# Oracle 4 (RATE_SCHEDULE_BOUNDARY_ANCHORS_2025): First dollar above the Tax
#   Table ($100,001) for TY2025 using Rate Schedule branch directly. Source:
#   hand-walked rate schedule by team-lead, verified independently by sp3.
# ---------------------------------------------------------------------------

# Oracle 1 — TY2025 Tax Table boundary anchors
# Format: (filing_status, taxable_income) -> expected tax
TAX_TABLE_BOUNDARY_ANCHORS_2025: dict[tuple[FilingStatus, int], int] = {
    # $50,000 — bin $49,951-$50,050 (regular 100-wide bin, midpoint $50,000.5)
    (FilingStatus.SINGLE,             50_000): 1_535,
    (FilingStatus.MARRIED_FILING_SEPARATELY, 50_000): 1_535,
    (FilingStatus.MARRIED_FILING_JOINTLY,    50_000):   778,
    (FilingStatus.QUALIFYING_WIDOW,   50_000):   778,
    (FilingStatus.HEAD_OF_HOUSEHOLD,  50_000):   778,
    # $100,000 — bin $99,951-$100,000 (TRUNCATED last bin, midpoint $99,975.5)
    (FilingStatus.SINGLE,            100_000): 5_736,
    (FilingStatus.MARRIED_FILING_SEPARATELY,100_000): 5_736,
    (FilingStatus.MARRIED_FILING_JOINTLY,   100_000): 3_068,
    (FilingStatus.QUALIFYING_WIDOW,  100_000): 3_068,
    (FilingStatus.HEAD_OF_HOUSEHOLD, 100_000): 3_708,
}

# Oracle 2 — trivial bins (status/year invariant)
# These hold for all supported CA years (see tenforty/years.py) and all filing statuses.
TRIVIAL_TAX_TABLE_BINS: list[int] = [0, 1, 25, 50]

# Oracle 3 — Chris+Pat MFJ $125k rate-schedule worked examples (FTB-published)
EXPECTED_CHRIS_PAT_MFJ_125K: dict[int, int] = {
    2025: 4_768,
    2024: 4_920,
    2023: 5_083,
    2022: 5_231,
    2021: 5_630,
}

# Oracle 4 — Rate Schedule branch boundary at $100,001 (TY2025, hand-walked)
RATE_SCHEDULE_BOUNDARY_ANCHORS_2025: dict[FilingStatus, int] = {
    # $100,001 — first dollar above the Tax Table; uses Rate Schedule branch
    FilingStatus.SINGLE:          5_739,
    FilingStatus.MARRIED_FILING_JOINTLY: 3_070,
}


class TaxTableBoundaryAnchors2025Tests(unittest.TestCase):
    """Oracle 1: TY2025 Tax Table boundary anchors at $50k and $100k."""

    def test_tax_table_boundary_anchors_2025(self):
        for (filing_status, taxable_income), expected in TAX_TABLE_BOUNDARY_ANCHORS_2025.items():
            with self.subTest(filing_status=filing_status, taxable_income=taxable_income):
                self.assertEqual(
                    compute_ca_tax(2025, filing_status, taxable_income),
                    expected,
                )


class TrivialTaxTableBinsTests(unittest.TestCase):
    """Oracle 2: Status/year-invariant zero-tax incomes."""

    def test_trivial_bins_all_years_all_statuses(self):
        all_statuses = list(FilingStatus)
        for year in range(2021, 2026):
            for status in all_statuses:
                for income in TRIVIAL_TAX_TABLE_BINS:
                    with self.subTest(year=year, status=status, income=income):
                        self.assertEqual(
                            compute_ca_tax(year, status, income),
                            0,
                        )


class ChrisPatMFJ125KTests(unittest.TestCase):
    """Oracle 3: FTB-published MFJ $125k rate-schedule worked examples."""

    def test_chris_pat_mfj_125k_all_years(self):
        for year, expected in EXPECTED_CHRIS_PAT_MFJ_125K.items():
            with self.subTest(year=year):
                self.assertEqual(
                    compute_ca_tax(year, FilingStatus.MARRIED_FILING_JOINTLY, 125_000),
                    expected,
                )


class RateScheduleBoundaryAnchors2025Tests(unittest.TestCase):
    """Oracle 4: Rate Schedule branch at $100,001 (TY2025)."""

    def test_rate_schedule_boundary_100001(self):
        for filing_status, expected in RATE_SCHEDULE_BOUNDARY_ANCHORS_2025.items():
            with self.subTest(filing_status=filing_status):
                self.assertEqual(
                    compute_ca_tax(2025, filing_status, 100_001),
                    expected,
                )


class HighIncomeBinMidpointTests(unittest.TestCase):
    """Regression pin for the midpoint-convention fix (Layer-2 oracle
    disagreement): the FTB Tax Table uses the integer bin midpoint."""

    def test_high_income_bin_uses_integer_midpoint(self):
        # FTB Tax Table 2024, bin $70,651–$70,750, Single column = $3,117.
        # The integer bin midpoint (70,700) reproduces it; the half-dollar
        # midpoint (70,700.5) rounds $1 high. Regression pin for the
        # midpoint-convention fix (Layer-2 oracle disagreement).
        self.assertEqual(
            compute_ca_tax(year=2024, filing_status=FilingStatus.SINGLE,
                           taxable_income=70_700),
            3_117)
        self.assertEqual(
            compute_ca_tax(year=2024, filing_status=FilingStatus.MARRIED_FILING_SEPARATELY,
                           taxable_income=70_700),
            3_117)


class ComputeCaTaxUnsupportedYearTests(unittest.TestCase):
    """Oracle 5: NotImplementedError contract for unsupported years."""

    def test_year_not_in_supported_range_raises_not_implemented(self):
        with self.assertRaises(NotImplementedError) as ctx:
            compute_ca_tax(year=2020, filing_status=FilingStatus.SINGLE, taxable_income=50_000)
        self.assertIn("2020", str(ctx.exception))
        self.assertIn("2021", str(ctx.exception))
        self.assertIn("2025", str(ctx.exception))


class ComputePipelineWalkTests(unittest.TestCase):
    """Hand-walked oracles for compute() pipeline (TY2025)."""

    def test_ty2025_single_50k_no_credits(self):
        result = compute(
            year=2025,
            filing_status=FilingStatus.SINGLE,
            federal_agi=50_000,
            ca_agi=50_000,
            ca540=CA540Return(),
        )
        self.assertEqual(result["f540_ca_agi"], 50_000)
        self.assertEqual(result["f540_deduction"], 5_706)
        self.assertEqual(result["f540_taxable_income"], 44_294)
        self.assertEqual(result["f540_ca_tax"], 1_193)
        self.assertEqual(result["f540_exemption_credit"], 153)
        self.assertEqual(result["f540_renter_credit"], 0)
        self.assertEqual(result["f540_total_credits"], 153)
        self.assertEqual(result["f540_total_liability"], 1_040)

    def test_ty2025_mfj_100k_two_dependents_no_renter(self):
        result = compute(
            year=2025,
            filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
            federal_agi=100_000,
            ca_agi=100_000,
            ca540=CA540Return(),
            num_dependents=2,
        )
        self.assertEqual(result["f540_deduction"], 11_412)
        self.assertEqual(result["f540_taxable_income"], 88_588)
        self.assertEqual(result["f540_ca_tax"], 2_386)
        # 306 base + 2 × $475 dependent = 1,256
        self.assertEqual(result["f540_exemption_credit"], 1_256)
        self.assertEqual(result["f540_total_credits"], 1_256)
        self.assertEqual(result["f540_total_liability"], 1_130)

    def test_ty2025_single_40k_renter_eligible(self):
        result = compute(
            year=2025,
            filing_status=FilingStatus.SINGLE,
            federal_agi=40_000,
            ca_agi=40_000,
            ca540=CA540Return(),
            renter_credit_eligible=True,
        )
        self.assertEqual(result["f540_taxable_income"], 34_294)
        self.assertEqual(result["f540_ca_tax"], 736)
        self.assertEqual(result["f540_exemption_credit"], 153)
        self.assertEqual(result["f540_renter_credit"], 60)
        self.assertEqual(result["f540_total_credits"], 213)
        self.assertEqual(result["f540_total_liability"], 523)


class AgiPhaseoutGateTests(unittest.TestCase):
    """AGI phaseout gate fires for federal_agi > AGI_PHASEOUT_THRESHOLD."""

    def test_phaseout_gate_fires_all_5_years(self):
        for year in range(2021, 2026):
            with self.subTest(year=year):
                params = ca_params.load(year)
                with self.assertRaises(NotImplementedError) as ctx:
                    compute(
                        year=year,
                        filing_status=FilingStatus.SINGLE,
                        federal_agi=params.for_status(
                            FilingStatus.SINGLE).agi_phaseout_threshold + 1,
                        ca_agi=50_000,
                        ca540=CA540Return(),
                    )
                self.assertIn(str(year), str(ctx.exception))
                self.assertIn("phaseout", str(ctx.exception).lower())

    def test_phaseout_gate_strict_at_threshold_does_not_fire(self):
        # At exactly the threshold, gate uses strict `>`, so does NOT fire.
        for year in range(2021, 2026):
            with self.subTest(year=year):
                params = ca_params.load(year)
                # Should not raise; produce a valid dict
                result = compute(
                    year=year,
                    filing_status=FilingStatus.SINGLE,
                    federal_agi=params.for_status(
                        FilingStatus.SINGLE).agi_phaseout_threshold,
                    ca_agi=50_000,
                    ca540=CA540Return(),
                )
                self.assertIsInstance(result, dict)


class ChrisPatMFJ125kFinalLiabilityTests(unittest.TestCase):
    """Cross-pipeline check: feed Chris+Pat MFJ $125k taxable through compute()."""

    def test_chris_pat_mfj_125k_pipeline_all_years(self):
        for year, expected_ca_tax in EXPECTED_CHRIS_PAT_MFJ_125K.items():
            with self.subTest(year=year):
                std_ded = EXPECTED_STANDARD_DEDUCTION[year][FilingStatus.MARRIED_FILING_JOINTLY]
                exemption = EXPECTED_EXEMPTION_CREDIT[year][FilingStatus.MARRIED_FILING_JOINTLY]
                ca_agi = 125_000 + std_ded
                result = compute(
                    year=year,
                    filing_status=FilingStatus.MARRIED_FILING_JOINTLY,
                    federal_agi=ca_agi,
                    ca_agi=ca_agi,
                    ca540=CA540Return(),
                )
                self.assertEqual(result["f540_taxable_income"], 125_000)
                self.assertEqual(result["f540_ca_tax"], expected_ca_tax)
                self.assertEqual(result["f540_total_liability"], expected_ca_tax - exemption)


class SignConventionTests(unittest.TestCase):
    """Verify sign convention for each line item in the final-liability formula."""

    BASELINE_KWARGS = dict(
        year=2025,
        filing_status=FilingStatus.SINGLE,
        federal_agi=50_000,
        ca_agi=50_000,
    )

    def test_voluntary_contribution_increases_liability(self):
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_vc = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(
                voluntary_contributions=[VoluntaryContribution("WLD", 50.0)],
            ),
        )
        self.assertEqual(
            with_vc["f540_total_liability"],
            baseline["f540_total_liability"] + 50,
        )

    def test_use_tax_increases_liability(self):
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_use = compute(**self.BASELINE_KWARGS, ca540=CA540Return(use_tax=25))
        self.assertEqual(
            with_use["f540_total_liability"],
            baseline["f540_total_liability"] + 25,
        )

    def test_estimated_tax_penalty_increases_liability(self):
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_pen = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(estimated_tax_penalty=15),
        )
        self.assertEqual(
            with_pen["f540_total_liability"],
            baseline["f540_total_liability"] + 15,
        )

    def test_estimated_payments_decreases_liability(self):
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_pay = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(estimated_payments=200),
        )
        self.assertEqual(
            with_pay["f540_total_liability"],
            baseline["f540_total_liability"] - 200,
        )

    def test_ptet_credit_decreases_liability(self):
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_ptet = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(ptet_credit=100),
        )
        self.assertEqual(
            with_ptet["f540_total_liability"],
            baseline["f540_total_liability"] - 100,
        )

    def test_ca_withholding_decreases_liability(self):
        # CA W-2 box-17 withholding (line 71) — omitted entirely until
        # 2026-07-16 (see loud comment at the balance term in f540.compute).
        baseline = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        with_wh = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(),
            ca_withholding=3_000,
        )
        self.assertEqual(
            with_wh["f540_total_liability"],
            baseline["f540_total_liability"] - 3_000,
        )


class VoluntaryContributionAggregationTests(unittest.TestCase):
    """CA540Return().voluntary_contributions defaults to []; explicit [] also
    yields $0; multi-item sums correctly."""

    BASELINE_KWARGS = dict(
        year=2025,
        filing_status=FilingStatus.SINGLE,
        federal_agi=50_000,
        ca_agi=50_000,
    )

    def test_default_voluntary_yields_zero(self):
        # CA540Return() defaults voluntary_contributions to []; replaces the
        # legacy None-pass case (the new signature requires CA540Return).
        result = compute(**self.BASELINE_KWARGS, ca540=CA540Return())
        self.assertEqual(result["f540_voluntary_contributions"], 0)

    def test_empty_list_voluntary_yields_zero(self):
        result = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(voluntary_contributions=[]),
        )
        self.assertEqual(result["f540_voluntary_contributions"], 0)

    def test_multiple_voluntary_contributions_sum(self):
        result = compute(
            **self.BASELINE_KWARGS,
            ca540=CA540Return(
                voluntary_contributions=[
                    VoluntaryContribution("WLD", 25.0),
                    VoluntaryContribution("KID", 30.0),
                    VoluntaryContribution("ALZ", 45.0),
                ],
            ),
        )
        self.assertEqual(result["f540_voluntary_contributions"], 100)


class CaWithholdingTests(unittest.TestCase):
    """CA W-2 box-17 withholding (Form 540 line 71).

    Regression coverage for the omission found 2026-07-16: forms/f540.py's
    final-liability balance had no withholding term at all, and
    ``f540_line71_ca_withholding`` was producer-less (the pdf mapping
    already read that exact key). See the loud comment at the balance
    term in f540.compute for the finding writeup.
    """

    BASELINE_KWARGS = dict(
        year=2025,
        filing_status=FilingStatus.SINGLE,
        federal_agi=50_000,
        ca_agi=50_000,
        ca540=CA540Return(),
    )

    def test_ca_withholding_appears_in_result(self):
        result = compute(**self.BASELINE_KWARGS, ca_withholding=3_000)
        self.assertEqual(result["f540_line71_ca_withholding"], 3_000)

    def test_zero_withholding_matches_pre_change_baseline(self):
        # Exact pre-change output for these inputs (the individual pieces
        # are separately pinned in ComputePipelineWalkTests.
        # test_ty2025_single_50k_no_credits); asserted here as a full-dict
        # equality so the new key/term can't silently perturb anything else.
        expected_pre_change = {
            "f540_ca_agi": 50_000,
            "f540_deduction": 5_706,
            "f540_taxable_income": 44_294,
            "f540_ca_tax": 1_193,
            "f540_exemption_credit": 153,
            "f540_renter_credit": 0,
            "f540_ptet_credit": 0,
            "f540_total_credits": 153,
            "f540_voluntary_contributions": 0,
            "f540_use_tax": 0,
            "f540_estimated_tax_penalty": 0,
            "f540_estimated_payments": 0,
            "f540_total_liability": 1_040,
            "f540_filing_status": FilingStatus.SINGLE,
        }
        omitted = compute(**self.BASELINE_KWARGS)
        explicit_zero = compute(**self.BASELINE_KWARGS, ca_withholding=0)
        self.assertEqual(omitted, explicit_zero)
        expected_with_new_key = {
            **expected_pre_change,
            "f540_line71_ca_withholding": 0,
            # Line 13 — federal AGI carried onto the 540 (== the federal_agi
            # input); newly emitted so line 13 stops printing blank.
            "f540_federal_agi": 50_000,
            # Line 112 — unstated by default (None); never part of the liability.
            "f540_interest_and_penalties": None,
        }
        self.assertEqual(omitted, expected_with_new_key)


class California2024ConstantsTests(unittest.TestCase):
    """Pin params/california/y2024.py to FTB-published 2024 values.

    This is the by-construction validation for the 2024 CA port: the CA
    compute logic is already validated for 2025 and reads everything from
    these per-year params, so correct 2024 params ⇒ correct 2024
    compute. Each value is confirmed against the FTB 2024 Form 540 booklet
    and 2024 California Tax Rate Schedules (booklet p. 75).
    """

    def setUp(self):
        self.params_2024 = ca_params.load(2024)

    def test_standard_deduction(self):
        # Source: FTB Form 540 (TY2024) side 2, line 18 worksheet
        self.assertEqual(self.params_2024.standard_deduction[FilingStatus.SINGLE.value], 5_540)
        self.assertEqual(self.params_2024.standard_deduction[FilingStatus.MARRIED_FILING_JOINTLY.value], 11_080)

    def test_exemption_credit(self):
        # Source: FTB Form 540 (TY2024) side 1, lines 7-10; per-person = $149
        self.assertEqual(self.params_2024.exemption_credit[FilingStatus.SINGLE.value], 149)      # 1 × $149
        self.assertEqual(self.params_2024.exemption_credit[FilingStatus.MARRIED_FILING_JOINTLY.value], 298)  # 2 × $149

    def test_dependent_exemption_and_phaseout(self):
        # Source: FTB Form 540 (TY2024) side 2, line 10 ($461 each)
        self.assertEqual(self.params_2024.dependent_exemption_amount, 461)
        # Source: FTB Form 540 (TY2024) side 2, line 32
        self.assertEqual(self.params_2024.agi_phaseout_threshold[FilingStatus.SINGLE.value], 244_857)

    def test_rate_schedule_single_endpoints(self):
        # Source: FTB 2024 Tax Rate Schedules (booklet p. 75), Schedule X
        sched = self.params_2024.rate_schedule[FilingStatus.SINGLE.value]
        # 9 brackets; lowest bracket starts at 1% from $0
        self.assertEqual(len(sched), 9)
        self.assertEqual(sched[0], (0, 0.01))
        # Top marginal rate is 12.3% (1% mental-health surcharge above $1M
        # is handled separately, not as a RATE_SCHEDULE row)
        self.assertEqual(sched[-1][1], 0.123)

    def test_rate_schedule_mfj_endpoints(self):
        # Source: FTB 2024 Tax Rate Schedules (booklet p. 75), Schedule Y
        # MFJ thresholds are exactly 2× Schedule X
        sched = self.params_2024.rate_schedule[FilingStatus.MARRIED_FILING_JOINTLY.value]
        self.assertEqual(len(sched), 9)
        self.assertEqual(sched[0], (0, 0.01))
        self.assertEqual(sched[-1][1], 0.123)

    def test_renter_credit_single(self):
        # Source: FTB Personal Income Tax Booklet (TY2024) p. 25,
        # "Nonrefundable Renter's Credit Qualification Record" Q2 + Q11
        self.assertEqual(self.params_2024.renter_credit_agi_threshold[FilingStatus.SINGLE.value], 52_421)
        self.assertEqual(self.params_2024.renter_credit_amount[FilingStatus.SINGLE.value], 60)


class F540SettlementChainTests(unittest.TestCase):
    """540 lines 93-100 + 111/115: one internally consistent settlement story
    per posture, derived from the LINE-78 TOTAL (never the estimated-payments
    component alone). Guards the defect where line 93/95 read only estimated
    payments — which collapsed line 95 toward 0 whenever payments arrived via
    CA withholding, so line 100 (tax due) printed the full tax ignoring
    payments and lines 97/99 (overpaid) went unfilled."""

    from tenforty.mappings.pdf_f540 import PdfF540
    _D = PdfF540.get_derivations(2025)

    def _c(self, *, estimated=0.0, withholding=0):
        return _printed(2025, compute(
            year=2025, filing_status=FilingStatus.SINGLE,
            federal_agi=50_000, ca_agi=50_000,
            ca540=CA540Return(estimated_payments=estimated),
            ca_withholding=withholding,
        ))

    def test_line_93_reads_the_line_78_total_not_just_estimated(self):
        # Payments arrive ENTIRELY via CA withholding (estimated = 0). Line 93
        # (payments balance) must reflect them; the old component-only sourcing
        # returned 0 here.
        c = self._c(estimated=0.0, withholding=3_000)
        self.assertEqual(self._D["540_form_3023"](c), 3_000)   # line 93
        self.assertEqual(self._D["540_form_3025"](c), 3_000)   # line 95

    def test_line_94_use_tax_balance_reads_line_78_total(self):
        # Withholding-only payments + use tax. Line 94 (use tax MINUS total
        # payments) must read the LINE-78 total, not the estimated-payments
        # component: with $3,000 withholding and $100 use tax, line 93 = 2,900
        # and line 94 = 0. Component-only sourcing wrongly returned 100 (use
        # tax) while line 93 was 2,900 — the form contradicting itself.
        c = _printed(2025, compute(
            year=2025, filing_status=FilingStatus.SINGLE,
            federal_agi=50_000, ca_agi=50_000,
            ca540=CA540Return(use_tax=100), ca_withholding=3_000,
        ))
        self.assertEqual(self._D["540_form_3023"](c), 2_900)  # line 93
        self.assertEqual(self._D["540_form_3024"](c), 0)      # line 94
        # When use tax EXCEEDS total payments, line 94 fills and line 93 = 0.
        c2 = _printed(2025, compute(
            year=2025, filing_status=FilingStatus.SINGLE,
            federal_agi=50_000, ca_agi=50_000,
            ca540=CA540Return(use_tax=5_000), ca_withholding=200,
        ))
        self.assertEqual(self._D["540_form_3023"](c2), 0)      # line 93
        self.assertEqual(self._D["540_form_3024"](c2), 4_800)  # line 94 = 5000-200

    def test_refund_posture_one_story(self):
        c = self._c(estimated=5_000)  # payments >> tax
        line97 = self._D["540_form_3027"](c)   # overpaid tax
        line99 = self._D["540_form_4004"](c)
        line100 = self._D["540_form_4005"](c)  # tax due
        line111 = self._D["540_form_5002"](c)  # amount you owe
        line115 = self._D["540_form_5007"](c)  # refund
        self.assertGreater(line97, 0)
        self.assertEqual(line97, line99)
        self.assertEqual(line100, 0)
        self.assertIsNone(line111)
        self.assertEqual(line115, line97)  # refund foots against overpaid

    def test_owe_posture_one_story(self):
        c = self._c(estimated=100)  # payments << tax
        line97 = self._D["540_form_3027"](c)
        line99 = self._D["540_form_4004"](c)
        line100 = self._D["540_form_4005"](c)  # tax due
        line111 = self._D["540_form_5002"](c)  # amount you owe
        line115 = self._D["540_form_5007"](c)
        self.assertEqual(line97, 0)
        self.assertEqual(line99, 0)
        self.assertGreater(line100, 0)
        self.assertEqual(line100, line111)  # tax due == amount owed (no vol/penalty)
        self.assertIsNone(line115)


class F540AmountDueLinesTests(unittest.TestCase):
    """540 lines 111 / 112 / 113 / 114 / 115, every supported year, per the FTB
    booklet (the text for lines 111, 114 and 115 is identical 2021-2025):

    * Line 111: no amount on line 99 -> line 94 + 96 + 100 + 110. An amount on
      line 99 and line 110 more than it -> line 110 - line 99.
    * Line 114: an amount on line 111 -> line 111 + 112 + 113. Otherwise, when
      line 110 + 112 + 113 is more than line 99 -> that sum - line 99.
    * Line 115: no line 110/112/113 -> line 99; their sum less than line 99 ->
      line 99 - the sum.
    * Line 98 is unmodeled: a 0 term, no key read (a line-98 feature adds a
      compute key); tests/test_compute_keys_f540.py proves a supplied key is
      ignored.

    Cells are located by the template's own tooltips (not the mapping's cell
    tables) and read through the same resolve step the PDF fill uses. All
    figures are synthetic; expectations are relations between printed lines.
    """

    YEARS = (2021, 2022, 2023, 2024, 2025)
    _LINE_TOOLTIP = {
        94: r"Line 94 ?\. Use Tax balance",
        99: r"Line 99\. Overpaid tax available",
        100: r"Line 100\. Tax due",
        111: r"Line 111\. Amount You Owe",
        112: r"Line 112\. Interest, late return",
        113: r"Line 113\. Underpayment of estimated tax",
        114: r"Line 114\. Total amount due",
        115: r"Line 115\. Refund or no amount due",
    }
    _cells: dict = {}

    @classmethod
    def _cell(cls, year: int, line: int) -> str:
        if year not in cls._cells:
            import re
            from pathlib import Path
            from pypdf import PdfReader
            pdf = (Path(__file__).parent.parent / "pdfs" / "california"
                   / str(year) / "f540.pdf")
            found = {}
            for name, f in PdfReader(str(pdf)).get_fields().items():
                if f.get("/FT") != "/Tx":
                    continue
                tu = " ".join(str(f.get("/TU")).split())
                for n, pattern in cls._LINE_TOOLTIP.items():
                    if re.search(pattern, tu):
                        assert n not in found, (year, n, found[n], name)
                        found[n] = name
            assert set(found) == set(cls._LINE_TOOLTIP), (year, found)
            cls._cells[year] = found
        return cls._cells[year][line]

    def _face(self, year: int, *, withholding: int = 0, agi: int = 80_000, **ca540):
        """{line: printed int or None (blank)} for the amount-due block."""
        from tenforty.filing.pdf import PdfFiller
        from tenforty.mappings.pdf_f540 import PdfF540
        values = _printed(year, compute(
            year=year, filing_status=FilingStatus.SINGLE,
            federal_agi=agi, ca_agi=agi,
            ca540=CA540Return(**ca540), ca_withholding=withholding))
        resolved = PdfFiller.resolve_fields(
            PdfF540.get_mapping(year), values,
            aggregations=PdfF540.get_aggregations(year),
            derivations=PdfF540.get_derivations(year),
            checkbox_states=PdfF540.get_checkbox_states(year))
        out = {}
        for line in self._LINE_TOOLTIP:
            raw = resolved.get(self._cell(year, line))
            out[line] = None if raw is None else int(raw.replace(",", ""))
        return out

    def _tax(self, year: int) -> int:
        """The return's total tax, read off the form: line 100 with no payments."""
        tax = self._face(year)[100]
        self.assertGreater(tax, 1_000)
        return tax

    def test_balance_due_without_penalties(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=1_000)
                self.assertEqual(f[99], 0)
                self.assertEqual(f[100], self._tax(year) - 1_000)
                self.assertEqual(f[111], f[100])
                self.assertEqual(f[114], f[111])
                self.assertIsNone(f[115])

    def test_line_113_penalty_is_in_line_114_and_not_in_line_111(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=1_000, estimated_tax_penalty=40)
                self.assertEqual(f[113], 40)
                self.assertEqual(f[111], f[100])            # the penalty is NOT here
                self.assertEqual(f[114], f[111] + 40)       # it is added here, once
                self.assertIsNone(f[115])

    def test_use_tax_balance_and_contributions_are_in_line_111(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(
                    year, withholding=200, use_tax=500,
                    voluntary_contributions=[
                        VoluntaryContribution(fund_code="WLD", amount=50.0)])
                self.assertEqual(f[94], 300)                # use tax 500 - payments 200
                self.assertEqual(f[100], self._tax(year))   # no payments left for tax
                self.assertEqual(f[111], f[94] + f[100] + 50)
                self.assertEqual(f[114], f[111])

    def test_overpaid_but_penalty_exceeds_it_lands_on_line_114_only(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=self._tax(year) + 30,
                               estimated_tax_penalty=40)
                self.assertEqual(f[99], 30)
                self.assertIsNone(f[111])                   # line 110 is not more than 99
                self.assertEqual(f[114], 40 - 30)
                self.assertIsNone(f[115])

    def test_overpaid_but_contribution_exceeds_it(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(
                    year, withholding=self._tax(year) + 30,
                    voluntary_contributions=[
                        VoluntaryContribution(fund_code="WLD", amount=50.0)])
                self.assertEqual(f[99], 30)
                self.assertEqual(f[111], 50 - 30)
                self.assertEqual(f[114], f[111])
                self.assertIsNone(f[115])

    def test_overpaid_more_than_the_penalty_is_a_reduced_refund(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=self._tax(year) + 100,
                               estimated_tax_penalty=40)
                self.assertEqual(f[99], 100)
                self.assertEqual(f[115], 100 - 40)
                self.assertIsNone(f[111])
                self.assertIsNone(f[114])

    def test_pure_refund(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=self._tax(year) + 100)
                self.assertEqual(f[115], 100)
                self.assertEqual(f[115], f[99])
                self.assertIsNone(f[111])
                self.assertIsNone(f[112])
                self.assertIsNone(f[114])

    def test_overpayment_exactly_absorbed_prints_no_amount_due(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=self._tax(year) + 40,
                               estimated_tax_penalty=40)
                self.assertEqual(f[115], 0)
                self.assertIsNone(f[111])
                self.assertIsNone(f[114])

    def test_line_112_prints_and_enters_line_114(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                f = self._face(year, withholding=1_000, estimated_tax_penalty=40,
                               interest_and_penalties=25)
                self.assertEqual(f[112], 25)
                self.assertEqual(f[111], f[100])
                self.assertEqual(f[114], f[111] + 25 + 40)

    def test_line_112_reduces_a_refund_and_can_exceed_it(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                tax = self._tax(year)
                f = self._face(year, withholding=tax + 100, interest_and_penalties=25)
                self.assertEqual(f[115], 100 - 25)
                self.assertIsNone(f[114])
                g = self._face(year, withholding=tax + 10, interest_and_penalties=25)
                self.assertEqual(g[114], 25 - 10)
                self.assertIsNone(g[111])
                self.assertIsNone(g[115])

    def test_stated_zero_line_112_prints_zero_and_unstated_stays_blank(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                self.assertEqual(
                    self._face(year, withholding=1_000, interest_and_penalties=0)[112], 0)
                self.assertIsNone(self._face(year, withholding=1_000)[112])

    def test_total_liability_does_not_change_with_line_112(self):
        # f540_total_liability is the tax position (Schedule X reads it); line
        # 112 is interest and penalties and stays out of it.
        base = compute(year=2025, filing_status=FilingStatus.SINGLE,
                       federal_agi=80_000, ca_agi=80_000, ca540=CA540Return())
        with_112 = compute(year=2025, filing_status=FilingStatus.SINGLE,
                           federal_agi=80_000, ca_agi=80_000,
                           ca540=CA540Return(interest_and_penalties=25))
        self.assertEqual(with_112["f540_total_liability"], base["f540_total_liability"])
        self.assertEqual(with_112["f540_interest_and_penalties"], 25)
        self.assertIsNone(base["f540_interest_and_penalties"])


class F540NonrefundableCreditClampTests(unittest.TestCase):
    """The 540's credits are nonrefundable. The form face, every year 2021-2025:
    line 33 "Subtract line 32 from line 31. If less than zero, enter 0." and
    line 48 "Subtract line 47 from line 35. If less than zero, enter 0."
    ``f540_total_liability`` must follow the same two clamps, so a credit larger
    than the tax never turns into an overpayment. Synthetic filers only."""

    YEARS = (2021, 2022, 2023, 2024, 2025)

    def _compute(self, year, agi, *, withholding=0, renter=False, **ca540):
        return compute(
            year=year, filing_status=FilingStatus.SINGLE,
            federal_agi=agi, ca_agi=agi, ca540=CA540Return(**ca540),
            ca_withholding=withholding, renter_credit_eligible=renter)

    def test_exemption_credit_larger_than_the_tax_is_not_an_overpayment(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                r = self._compute(year, 8_000)
                # The premise: the credit really does exceed the tax here.
                self.assertGreater(r["f540_ca_tax"], 0)
                self.assertGreater(r["f540_exemption_credit"], r["f540_ca_tax"])
                self.assertEqual(r["f540_total_liability"], 0)

    def test_only_payments_come_back_when_the_exemption_credit_exceeds_the_tax(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                r = self._compute(year, 8_000, withholding=500)
                self.assertEqual(r["f540_total_liability"], -500)

    def test_renter_credit_larger_than_line_35_is_not_an_overpayment(self):
        for year in self.YEARS:
            with self.subTest(year=year):
                # Tax a little above the exemption credit, renter credit above
                # what is left: line 48 clamps to zero.
                agi = next(
                    a for a in range(15_000, 40_000, 100)
                    if 0 < (self._compute(year, a)["f540_ca_tax"]
                            - self._compute(year, a)["f540_exemption_credit"]) < 40)
                r = self._compute(year, agi, renter=True)
                left = r["f540_ca_tax"] - r["f540_exemption_credit"]
                self.assertGreater(r["f540_renter_credit"], left)   # premise
                self.assertEqual(r["f540_total_liability"], 0)

    def _line_33(self, year, agi):
        r = self._compute(year, agi)
        return r["f540_ca_tax"] - r["f540_exemption_credit"]

    def test_ptet_credit_beyond_what_line_48_absorbs_refuses(self):
        # Unlike the exemption and renter credits, an unused PTET credit
        # carries forward (FTB 3804-CR). No carryover is modeled, so the excess
        # is refused rather than clamped away.
        for year in self.YEARS:
            with self.subTest(year=year):
                room = self._line_33(year, 80_000)
                self.assertGreater(room, 1_000)                       # premise
                with self.assertRaises(NotImplementedError) as ctx:
                    self._compute(year, 80_000, ptet_credit=room + 1)
                msg = str(ctx.exception)
                self.assertIn("FTB 3804-CR", msg)
                self.assertIn("carryover", msg)
                self.assertIn("ptet_credit", msg)

    def test_ptet_credit_that_line_48_fully_absorbs_computes(self):
        # Control just under the boundary: the whole credit is used, nothing to
        # carry, so it computes — to exactly zero tax.
        for year in self.YEARS:
            with self.subTest(year=year):
                room = self._line_33(year, 80_000)
                r = self._compute(year, 80_000, ptet_credit=room)
                self.assertEqual(r["f540_ptet_credit"], room)
                self.assertEqual(r["f540_total_liability"], 0)

    def test_ptet_credit_crowded_out_by_the_renter_credit_refuses(self):
        # Line 47 holds both credits; when together they exceed line 35 some
        # credit goes unused, and with a PTET credit present that is a
        # carryover question.
        for year in self.YEARS:
            with self.subTest(year=year):
                agi = 35_000
                room = self._line_33(year, agi)
                renter = self._compute(year, agi, renter=True)["f540_renter_credit"]
                self.assertGreater(renter, 0)                         # premise
                self.assertGreater(room, renter)                      # premise
                with self.assertRaises(NotImplementedError):
                    self._compute(year, agi, renter=True, ptet_credit=room - renter + 1)
                ok = self._compute(year, agi, renter=True, ptet_credit=room - renter)
                self.assertEqual(ok["f540_total_liability"], 0)

    def test_credits_smaller_than_the_tax_are_unchanged(self):
        # Control: where no clamp bites, the liability is tax less credits.
        for year in self.YEARS:
            with self.subTest(year=year):
                r = self._compute(year, 80_000, ptet_credit=200)
                self.assertEqual(
                    r["f540_total_liability"],
                    r["f540_ca_tax"] - r["f540_exemption_credit"] - 200)

    def test_total_liability_agrees_with_the_printed_amount_due_or_refund(self):
        # One story: a positive liability is printed line 114, a negative one
        # is minus printed line 115 (line 112 left at zero), across credit-
        # exceeds-tax, balance-due and refund postures.
        from tenforty.mappings.pdf_f540 import PdfF540
        cells = F540AmountDueLinesTests
        grid = [
            dict(agi=8_000), dict(agi=8_000, withholding=500),
            dict(agi=12_000, renter=True), dict(agi=20_000, renter=True, withholding=40),
            dict(agi=80_000), dict(agi=80_000, withholding=9_000),
            dict(agi=80_000, ptet_credit=200),
            dict(agi=80_000, ptet_credit=1_000, withholding=3_000),
            dict(agi=80_000, estimated_tax_penalty=40),
            dict(agi=80_000, use_tax=75, withholding=20),
            dict(agi=8_000, voluntary_contributions=[
                VoluntaryContribution(fund_code="WLD", amount=50.0)]),
        ]
        for year in self.YEARS:
            d = PdfF540.get_derivations(year)
            for case in grid:
                with self.subTest(year=year, case={k: v for k, v in case.items()
                                                   if k != "voluntary_contributions"}):
                    r = _printed(year, self._compute(
                        year, case["agi"],
                        **{k: v for k, v in case.items() if k != "agi"}))
                    due = d[cells._cell(year, 114)](r)
                    refund = d[cells._cell(year, 115)](r)
                    printed = due if due is not None else -(refund or 0)
                    self.assertEqual(r["f540_total_liability"], printed)


class F540CentsRoundOnceTests(unittest.TestCase):
    """Form 540 prints whole dollars, so an input with cents rounds to the
    nearest dollar, half up. Amounts that share a line are added with their
    cents and rounded once."""

    # input name -> result key
    FIELDS = {
        "estimated_payments": "f540_estimated_payments",
        "use_tax": "f540_use_tax",
        "estimated_tax_penalty": "f540_estimated_tax_penalty",
        "interest_and_penalties": "f540_interest_and_penalties",
        "ptet_credit": "f540_ptet_credit",
    }
    CASES = ((100.49, 100), (100.50, 101), (100.75, 101), (100.0, 100))

    def _compute(self, year, *, withholding=0, **ca540):
        return compute(
            year=year, filing_status=FilingStatus.SINGLE, federal_agi=80_000,
            ca_agi=80_000, ca540=CA540Return(**ca540),
            ca_withholding=withholding)

    def test_each_stated_amount_rounds_to_the_nearest_dollar(self):
        for year in ca_years():
            for name, key in self.FIELDS.items():
                for stated, printed in self.CASES:
                    with self.subTest(year=year, field=name, stated=stated):
                        r = self._compute(year, **{name: stated})
                        self.assertEqual(r[key], printed)

    def test_withholding_rounds_to_the_nearest_dollar(self):
        for year in ca_years():
            for stated, printed in self.CASES:
                with self.subTest(year=year, stated=stated):
                    r = self._compute(year, withholding=stated)
                    self.assertEqual(r["f540_line71_ca_withholding"], printed)

    def test_voluntary_contributions_add_their_cents_then_round_once(self):
        gifts = [VoluntaryContribution("WLD", 10.40),
                 VoluntaryContribution("ALZ", 10.40)]
        for year in ca_years():
            with self.subTest(year=year):
                r = self._compute(year, voluntary_contributions=gifts)
                self.assertEqual(r["f540_voluntary_contributions"], 21)

    def test_total_liability_is_the_sum_of_the_printed_amounts(self):
        # Every amount carries cents that round, some up and some down, so
        # rounding the total instead of the lines would differ.
        for year in ca_years():
            with self.subTest(year=year):
                r = _printed(year, self._compute(
                    year, withholding=300.50, estimated_payments=200.50,
                    use_tax=40.40, estimated_tax_penalty=30.40,
                    voluntary_contributions=[VoluntaryContribution("WLD", 5.40)]))
                due = r.get("f540_line_114_total_amount_due")
                self.assertIsNotNone(due)
                self.assertEqual(r["f540_total_liability"], due)

    def test_ptet_credit_limit_uses_the_printed_credit(self):
        for year in ca_years():
            with self.subTest(year=year):
                r = self._compute(year)
                room = r["f540_ca_tax"] - r["f540_exemption_credit"]
                self.assertEqual(self._compute(
                    year, ptet_credit=room + 0.40)["f540_ptet_credit"], room)
                with self.assertRaises(NotImplementedError):
                    self._compute(year, ptet_credit=room + 0.50)


class F540Line13FederalAgiTests(unittest.TestCase):
    """Line 13 (federal AGI carried from the 1040) is now emitted; it printed
    blank on every 540 before."""

    def test_federal_agi_emitted(self):
        c = compute(
            year=2025, filing_status=FilingStatus.SINGLE,
            federal_agi=73_210, ca_agi=73_210, ca540=CA540Return(),
        )
        self.assertEqual(c["f540_federal_agi"], 73_210)
