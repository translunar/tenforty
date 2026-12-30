"""Federal tax-year 2021 parameters (officially sourced, dual-transcription).

Every value below is transcribed verbatim from an official IRS publication.
Sources:
  - Rev. Proc. 2020-45 (TY2021 annual inflation adjustments):
    https://www.irs.gov/pub/irs-drop/rp-20-45.pdf
    - §.16 Standard Deduction
    - §.01 Tax Rate Tables, Table 3 (Unmarried Individuals / Single schedule)
    - §.03 Maximum Capital Gains Rate (zero-rate / 15%-rate breakpoints)
    - §.27 Qualified Business Income (§199A(e)(2) threshold)
    - §.07 Earned Income Credit (completed-phaseout amounts; pre-ARPA)
  - Pub. 596 (2021), Earned Income Credit — ARPA-expanded 2021 EITC income
    limits (the childless completed-phaseout amount that supersedes the
    pre-ARPA Rev. Proc. 2020-45 figure):
    https://www.irs.gov/pub/irs-prior/p596--2021.pdf
  - 2021 Instructions for Schedule A (Form 1040):
    https://www.irs.gov/pub/irs-prior/i1040sca--2021.pdf
    - Line 5 (SALT cap) and Line 1 medical worksheet (7.5% AGI floor)
  - Pub. 15 (Circular E), 2021 revision — Social Security wage base:
    https://www.irs.gov/pub/irs-prior/p15--2021.pdf
  - IRC §1401(b)(2) / §1411 — statutory (non-indexed) Additional Medicare
    thresholds.
  - IRC §164(b)(6) — statutory flat SALT cap (pre-OBBBA).
"""
import datetime
import math

from tenforty.models import FilingStatus
from tenforty.params.federal import FederalParams

_S = FilingStatus.SINGLE.value
_MFJ = FilingStatus.MARRIED_FILING_JOINTLY.value
_MFS = FilingStatus.MARRIED_FILING_SEPARATELY.value
_HOH = FilingStatus.HEAD_OF_HOUSEHOLD.value
_QSS = FilingStatus.QUALIFYING_WIDOW.value


PARAMS = FederalParams(
    year=2021,
    # Rev. Proc. 2020-45 §.16(1) Standard Deduction. QSS shares the
    # "Married Individuals Filing Joint Returns and Surviving Spouses" row.
    standard_deduction={
        _S: 12_550,    # Unmarried Individuals (other than SS and HoH)
        _MFJ: 25_100,  # Married Filing Jointly and Surviving Spouses
        _MFS: 12_550,  # Married Individuals Filing Separate Returns
        _HOH: 18_800,  # Heads of Households
        _QSS: 25_100,  # Surviving Spouses (== MFJ row)
    },
    # Rev. Proc. 2020-45 §.01, Table 3 — Section 1(j)(2)(C), Unmarried
    # Individuals (other than Surviving Spouses and Heads of Households).
    # Single-scoped rate spine: (upper_bound, marginal_rate), ascending.
    ordinary_brackets={_S: (
        (9_950.0, 0.10),     # Not over $9,950
        (40_525.0, 0.12),    # $9,950–$40,525
        (86_375.0, 0.22),    # $40,525–$86,375
        (164_925.0, 0.24),   # $86,375–$164,925
        (209_425.0, 0.32),   # $164,925–$209,425
        (523_600.0, 0.35),   # $209,425–$523,600
        (math.inf, 0.37),    # Over $523,600
    ),
        # Rev. Proc. 2020-45 §3.01 Table 1 (MFJ / surviving spouses),
        # cross-checked vs 2021 Instructions for Form 1040 Schedule Y-1 and
        # Tax Computation Worksheet Section B:
        # https://www.irs.gov/pub/irs-drop/rp-20-45.pdf
        # sha256 12cfb00115b86e3bb97937f1a5fc340cf98c0d61b7508c800b9a3a4674aac52d
        # https://www.irs.gov/pub/irs-prior/i1040gi--2021.pdf
        # sha256 7337e61fe50cd309c260817d23468cd557426c7e5f15cdbdc291f6d2c7c50d90
        _MFJ: (
            (19_900.0, 0.10),    # Not over $19,900
            (81_050.0, 0.12),    # $19,900–$81,050
            (172_750.0, 0.22),   # $81,050–$172,750
            (329_850.0, 0.24),   # $172,750–$329,850
            (418_850.0, 0.32),   # $329,850–$418,850
            (628_300.0, 0.35),   # $418,850–$628,300
            (math.inf, 0.37),    # Over $628,300
        ),
        # Rev. Proc. 2020-45 §3.01 Table 2 (heads of households),
        # cross-checked vs 2021 Instructions for Form 1040 Schedule Z and
        # Tax Computation Worksheet Section D (same two files/sha256 as above).
        _HOH: (
            (14_200.0, 0.10),    # Not over $14,200
            (54_200.0, 0.12),    # $14,200–$54,200
            (86_350.0, 0.22),    # $54,200–$86,350
            (164_900.0, 0.24),   # $86,350–$164,900
            (209_400.0, 0.32),   # $164,900–$209,400
            (523_600.0, 0.35),   # $209,400–$523,600
            (math.inf, 0.37),    # Over $523,600
        ),
    },
    # Rev. Proc. 2020-45 §.03 Maximum Capital Gains Rate.
    # (Maximum Zero-Rate Amount [§1(h)(1)(B)(i)],
    #  Maximum 15%-Rate Amount [§1(h)(1)(C)(ii)(I)]).
    # QSS shares the "joint return or surviving spouse" figures.
    qdcgt_breakpoints={
        _S: (40_400, 445_850),     # any other individual
        _MFJ: (80_800, 501_600),   # joint return or surviving spouse
        _MFS: (40_400, 250_800),   # married filing separately
        _HOH: (54_100, 473_750),   # head of household
        _QSS: (80_800, 501_600),   # surviving spouse (== MFJ)
    },
    # Statutory Additional Medicare Tax thresholds, IRC §1401(b)(2) /
    # §1411 — fixed by statute, NOT inflation-adjusted (unchanged for 2021).
    # QSS is grouped with "all other" (200,000), NOT with MFJ.
    addl_medicare_threshold={
        _S: 200_000,
        _MFJ: 250_000,
        _MFS: 125_000,
        _HOH: 200_000,
        _QSS: 200_000,
    },
    # Pub. 15 (2021), "The social security wage base limit is $142,800."
    ss_wage_base=142_800,
    # Rev. Proc. 2020-45 §.27 — §199A(e)(2) threshold amount.
    # "$329,800 for married filing joint returns, $164,925 for married
    #  filing separate returns, and $164,900 for all other returns."
    # QSS grouped with "All Other Returns" ($164,900), NOT MFJ.
    qbi_threshold={
        _S: 164_900,
        _MFJ: 329_800,
        _MFS: 164_925,
        _HOH: 164_900,
        _QSS: 164_900,
    },
    # 26 U.S.C. 199A(i) applies to tax years beginning after 2025.
    qbi_minimum_deduction=None,
    qbi_minimum_active_income=None,
    # 2021 Instructions for Schedule A, Line 5: SALT deduction "generally
    # limited to $10,000 ($5,000 if married filing separately)."
    # IRC §164(b)(6), pre-OBBBA flat cap.
    salt_cap_starting={
        _S: 10_000,
        _MFJ: 10_000,
        _MFS: 5_000,
        _HOH: 10_000,
        _QSS: 10_000,
    },
    # 2021 is a FLAT cap with no income-based phaseout (OBBBA phaseout is a
    # 2025+ construct). None = documented no-op sentinel; rate 0.0.
    salt_phaseout_threshold=None,
    salt_phaseout_rate=0.0,
    # For a flat-cap year the floor simply IS the flat cap (IRC §164(b)(6)).
    salt_cap_floor={
        _S: 10_000,
        _MFJ: 10_000,
        _MFS: 5_000,
        _HOH: 10_000,
        _QSS: 10_000,
    },
    # 2021 Instructions for Schedule A, Line 1 medical worksheet: deductible
    # medical/dental expenses are those exceeding 7.5% of AGI (IRC §213(a)).
    medical_agi_floor_pct=0.075,
    # CARES Act §2204 / CAA 2021 §212 (as extended): 2021 above-the-line
    # cash-charitable deduction for filers who do NOT itemize (Form 1040
    # line 12b). Certifies the single-filer $300 cap only (attested).
    # Non-single 12b exists in the IRS workbook but is uncertified in
    # tenforty and refuses at load; per-status support requires attestation
    # + verified workbook over-cap semantics. MFJ $600 unmodeled.
    # One-year-only provision, not extended past 2021.
    nonitemizer_charitable_cap=300,
    # 26 U.S.C. 170(b)(1)(I), the floor on itemized gifts, begins in 2026
    # (P.L. 119-21 section 70425(c)).
    charitable_agi_floor_pct=0.0,
    # 26 U.S.C. 170(b)(1)(G)(i): 60 percent of the contribution base, for tax
    # years from 2018 (P.L. 115-97 section 11023).
    # Not reflected here: for 2021 a filer could elect a limit of 100 percent
    # for cash gifts paid that year, except to supporting organizations and
    # donor advised funds (P.L. 116-136 section 2205, as amended by P.L.
    # 116-260 section 213). Issue 50 has to settle it.
    charitable_cash_agi_limit_pct=0.60,
    # The amended 26 U.S.C. 170(p) begins in 2026 (P.L. 119-21 section
    # 70424(b)).
    nonitemizer_gift_cap=None,
    # Former 26 U.S.C. 68 was suspended for 2018-2025 (section 68(f)); its
    # replacement begins in 2026 (P.L. 119-21 section 70111).
    itemized_limitation_threshold=None,
    # 2021 Instructions for Schedule A, line 8d, Mortgage Insurance Premiums
    # Deduction Worksheet, lines 3-6 (and 26 U.S.C. 163(h)(3)(E)(ii)). Line 5
    # divides by ten steps, so each step costs a tenth.
    # https://www.irs.gov/pub/irs-prior/i1040sca--2021.pdf
    # sha256 dabdcc727779b89caa2969cc5274b716ce7588855e1d8605bd81e195a6ef333d
    mortgage_insurance_phaseout_start={
        _S: 100_000, _MFJ: 100_000, _MFS: 50_000, _HOH: 100_000, _QSS: 100_000,
    },
    mortgage_insurance_phaseout_step={
        _S: 1_000, _MFJ: 1_000, _MFS: 500, _HOH: 1_000, _QSS: 1_000,
    },
    mortgage_insurance_phaseout_rate_per_step=0.10,
    # SALT cap that applied in the prior year (2020) for the state-refund
    # tax-benefit lookback. 2020 was also the pre-OBBBA flat cap
    # ($10,000; $5,000 MFS), IRC §164(b)(6).
    prior_year_salt_cap={
        _S: 10_000,
        _MFJ: 10_000,
        _MFS: 5_000,
        _HOH: 10_000,
        _QSS: 10_000,
    },
    # 26 U.S.C. 164(b)(6): the TY2020 cap was flat; income first reduced it
    # in TY2025.
    prior_year_salt_cap_floor=None,
    # EITC completed-phaseout amounts (highest AGI ceiling = MFJ column).
    # Pub. 596 (2021) income limits, which reflect the ARPA temporary
    # expansion of the childless (0-child) EITC for 2021 — $27,380 MFJ,
    # materially higher than the pre-ARPA Rev. Proc. 2020-45 figure
    # ($21,920 MFJ). The 1/2/3+ figures match both Pub. 596 (2021) and
    # Rev. Proc. 2020-45 §.07.
    eic_income_ceiling={
        0: 27_380,   # Pub. 596 (2021): $27,380 MFJ (ARPA-expanded)
        1: 48_108,   # Pub. 596 (2021) / Rev. Proc. 2020-45: $48,108 MFJ
        2: 53_865,   # Pub. 596 (2021) / Rev. Proc. 2020-45: $53,865 MFJ
        3: 57_414,   # Pub. 596 (2021) / Rev. Proc. 2020-45: $57,414 MFJ
    },
    # IRC §1211(b) net-capital-loss limitation: $3,000 ($1,500 MFS). This
    # figure is STATUTORY, NOT inflation-indexed — identical across every
    # supported year (2021-2025). No year-by-year table exists for it.
    capital_loss_limit={
        _S: 3_000,
        _MFJ: 3_000,
        _MFS: 1_500,
        _HOH: 3_000,
        _QSS: 3_000,
    },
    # IRC §461(l) excess-business-loss threshold: 2021 Form 461 line 15,
    # "Enter $262,000 (or $524,000 if married filing jointly)".
    excess_business_loss_threshold={
        _S: 262_000, _MFJ: 524_000, _MFS: 262_000, _HOH: 262_000,
        _QSS: 262_000,
    },
    # Rev. Proc. 2020-45, "Aged or blind" paragraph (per-box amount):
    # https://www.irs.gov/pub/irs-drop/rp-20-45.pdf
    # sha256 12cfb00115b86e3bb97937f1a5fc340cf98c0d61b7508c800b9a3a4674aac52d
    # Increased amount = unmarried and not a surviving spouse.
    additional_standard_deduction={
        _S: 1_700, _HOH: 1_700,
        _MFJ: 1_350, _MFS: 1_350, _QSS: 1_350,
    },
    # 2021 Instructions for Form 1040, Age/Blindness checkbox ("born before"):
    # https://www.irs.gov/pub/irs-prior/i1040gi--2021.pdf
    # sha256 7337e61fe50cd309c260817d23468cd557426c7e5f15cdbdc291f6d2c7c50d90
    aged_born_before=datetime.date(1957, 1, 2),
    # Childless EIC (§32, zero qualifying children): never computed for 2021;
    # EIC-possible 2021 returns refuse (ruling R-S8-21).
    eic_credit_pct=None,
    eic_phaseout_pct=None,
    eic_earned_income_amount=None,
    eic_max_credit=None,
    eic_phaseout_threshold=None,
    eic_completed_phaseout=None,
    eic_investment_income_limit=None,
    eic_min_earned_income=None,
    eic_min_age=None,
    eic_max_age=None,
)
