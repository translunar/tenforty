"""IRS-published 2025 federal parameters (Rev. Proc. 2024-40, Form 1040 instr.)."""
import datetime
import math

from tenforty.models import FilingStatus
from tenforty.params.federal import FederalParams

_S   = FilingStatus.SINGLE.value
_MFJ = FilingStatus.MARRIED_FILING_JOINTLY.value
_MFS = FilingStatus.MARRIED_FILING_SEPARATELY.value
_HOH = FilingStatus.HEAD_OF_HOUSEHOLD.value
_QW  = FilingStatus.QUALIFYING_WIDOW.value

# EIC income ceilings keyed by number of qualifying children (0, 1, 2, 3+).
# These are the 2025 MFJ EITC maximum-AGI limits (Rev. Proc. 2024-40) — the
# largest AGI at which any filing status can still claim EITC for that child
# count. Using the MFJ (largest) ceiling makes the orchestrator's gate
# (eic_possible) conservative: a scenario below the ceiling MIGHT be
# EIC-eligible. Gate threshold only; the native childless credit is figured
# from the eic_* fields below.
_EIC_CEILING = {0: 26_214, 1: 57_554, 2: 64_430, 3: 68_675}

PARAMS = FederalParams(
    year=2025,
    standard_deduction={
        _S: 15_750, _MFJ: 31_500, _MFS: 15_750, _HOH: 23_625, _QW: 31_500,
    },
    # 2025 single tax-rate schedule: (upper_bound, marginal_rate).
    ordinary_brackets={_S: (
        (11_925.0, 0.10),
        (48_475.0, 0.12),
        (103_350.0, 0.22),
        (197_300.0, 0.24),
        (250_525.0, 0.32),
        (626_350.0, 0.35),
        (math.inf, 0.37),
    ),
        # Source: Rev. Proc. 2024-40, https://www.irs.gov/pub/irs-drop/rp-24-40.pdf
        #   sha256 4de9db6b6662b5c305a59100a027051628823b42fd5817ea4e383ad4c302af1f
        # Cross-check: Instructions for Form 1040 (2025), https://www.irs.gov/pub/irs-pdf/i1040gi.pdf
        #   sha256 482e9c487c608f1bbeaceef35bc3c0933e8b35443cfff447e4279d590468364a
        # MFJ: Rev. Proc. 2024-40 sec. 2.01 Table 1; 1040 instr. TCW Section B.
        _MFJ: (
            (23_850.0, 0.10),
            (96_950.0, 0.12),
            (206_700.0, 0.22),
            (394_600.0, 0.24),
            (501_050.0, 0.32),
            (751_600.0, 0.35),
            (math.inf, 0.37),
        ),
        # HoH: Rev. Proc. 2024-40 sec. 2.01 Table 2; 1040 instr. TCW Section D.
        _HOH: (
            (17_000.0, 0.10),
            (64_850.0, 0.12),
            (103_350.0, 0.22),
            (197_300.0, 0.24),
            (250_500.0, 0.32),
            (626_350.0, 0.35),
            (math.inf, 0.37),
        ),
    },
    # Source: Rev. Proc. 2024-40, https://www.irs.gov/pub/irs-drop/rp-24-40.pdf
    #   sha256 4de9db6b6662b5c305a59100a027051628823b42fd5817ea4e383ad4c302af1f
    # Cross-check: Instructions for Form 1040 (2025), https://www.irs.gov/pub/irs-pdf/i1040gi.pdf
    #   sha256 482e9c487c608f1bbeaceef35bc3c0933e8b35443cfff447e4279d590468364a
    # Rev. Proc. 2024-40 sec. 2.03; 1040 instr. QDCGT Worksheet lines 6 and 13.
    qdcgt_breakpoints={
        _S: (48_350, 533_400),
        _MFJ: (96_700, 600_050),
        _HOH: (64_750, 566_700),
    },
    addl_medicare_threshold={_S: 200_000,
        # IRC §3101(b)(2), uscode.house.gov release point Pub. L. 119-120
        # (source credit: last amended 2018, subsec. (a) only):
        # https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip
        # sha256 (zip) 84af19d59b5b6ee347c14da510d4a97f6d1d4187e138481352aed0be139b796d
        # sha256 (usc26.xml) c929a4d2001b92dd50a79f04c68ea859dda09dfa186951ae4d38acf44ca19b6b
        _MFJ: 250_000,  # (A) joint return
        _MFS: 125_000,  # (B) ½ of (A)
        _HOH: 200_000,  # (C) any other case
        _QW: 200_000,   # (C) any other case
    },
    ss_wage_base=176_100,  # SSA 2025 OASDI wage base
    # Form 8995 simple-path threshold (Rev. Proc. 2024-40).
    # Single/MFS/HoH may use Form 8995; MFJ/QW threshold is exactly double.
    qbi_threshold={
        _S: 197_300, _MFS: 197_300, _HOH: 197_300,
        # QSS = Rev. Proc. 2024-40 "All Other Returns" (197_300), NOT the MFJ
        # amount — adjudicated by Juno 2026-07-11 (Layer-1 catch).
        _MFJ: 394_600, _QW: 197_300,
    },
    # 26 U.S.C. 199A(i) applies to tax years beginning after 2025.
    qbi_minimum_deduction=None,
    qbi_minimum_active_income=None,
    # OBBBA SALT cap structure for TY2025–2029 (IRC §164(b)(6) as amended).
    # Starting caps: $40k single/MFJ/HoH/QW; $20k MFS.
    # Phaseout: begins at $500k MAGI, rate 30%, floor at pre-OBBBA values.
    # V1: phaseout *calculation* is scoped out; forms.sch_a.compute raises
    # NotImplementedError when MAGI > salt_phaseout_threshold.
    salt_cap_starting={
        _S: 40_000, _MFJ: 40_000, _HOH: 40_000, _QW: 40_000, _MFS: 20_000,
    },
    salt_phaseout_threshold=500_000,
    salt_phaseout_rate=0.30,
    salt_cap_floor={
        _S: 10_000, _MFJ: 10_000, _HOH: 10_000, _QW: 10_000, _MFS: 5_000,
    },
    medical_agi_floor_pct=0.075,  # Rev. Proc. 2024-40 / IRC §213(a)
    # CARES/CAA above-the-line non-itemizer charitable deduction (Form 1040
    # line 12b) was a 2021-only provision, not extended to 2025.
    nonitemizer_charitable_cap=None,
    # 26 U.S.C. 170(b)(1)(I), the floor on itemized gifts, begins in 2026
    # (P.L. 119-21 section 70425(c)).
    charitable_agi_floor_pct=0.0,
    # 26 U.S.C. 170(b)(1)(G)(i): 60 percent of the contribution base, for tax
    # years from 2018 (P.L. 115-97 section 11023).
    charitable_cash_agi_limit_pct=0.60,
    # The amended 26 U.S.C. 170(p) begins in 2026 (P.L. 119-21 section
    # 70424(b)).
    nonitemizer_gift_cap=None,
    # Former 26 U.S.C. 68 was suspended for 2018-2025 (section 68(f)); its
    # replacement begins in 2026 (P.L. 119-21 section 70111).
    itemized_limitation_threshold=None,
    # 26 U.S.C. 163(h)(3)(E)(iv): no deduction for premiums paid after December
    # 31, 2021. P.L. 119-21 section 70108 lifts that from tax year 2026.
    mortgage_insurance_phaseout_start=None,
    mortgage_insurance_phaseout_step=None,
    mortgage_insurance_phaseout_rate_per_step=None,
    # Prior-year SALT cap: a 2025 return looks back at 2024 (pre-OBBBA).
    prior_year_salt_cap={
        _S: 10_000, _MFJ: 10_000, _HOH: 10_000, _QW: 10_000, _MFS: 5_000,
    },
    # 26 U.S.C. 164(b)(6): the TY2024 cap was flat; income first reduced it
    # in TY2025.
    prior_year_salt_cap_floor=None,
    eic_income_ceiling=_EIC_CEILING,
    # IRC §1211(b) net-capital-loss limitation: $3,000 ($1,500 MFS), NOT
    # inflation-indexed — identical across all supported years.
    capital_loss_limit={
        _S: 3_000, _MFJ: 3_000, _HOH: 3_000, _QW: 3_000, _MFS: 1_500,
    },
    # IRC §461(l) excess-business-loss threshold: 2025 Form 461 line 15,
    # "Enter $313,000 (or $626,000 if married filing jointly)".
    excess_business_loss_threshold={
        _S: 313_000, _MFJ: 626_000, _HOH: 313_000, _QW: 313_000,
        _MFS: 313_000,
    },
    # Rev. Proc. 2024-40, "Aged or blind" paragraph (per-box amount):
    # https://www.irs.gov/pub/irs-drop/rp-24-40.pdf
    # sha256 4de9db6b6662b5c305a59100a027051628823b42fd5817ea4e383ad4c302af1f
    # Increased amount = unmarried and not a surviving spouse.
    additional_standard_deduction={
        _S: 2_000, _HOH: 2_000,
        _MFJ: 1_600, _MFS: 1_600, _QW: 1_600,
    },
    # 2025 Instructions for Form 1040, Age/Blindness checkbox ("born before"):
    # https://www.irs.gov/pub/irs-prior/i1040gi--2025.pdf
    # sha256 482e9c487c608f1bbeaceef35bc3c0933e8b35443cfff447e4279d590468364a
    aged_born_before=datetime.date(1961, 1, 2),
    # Childless EIC (zero qualifying children). Statute first:
    # IRC §32(b)(1) table, "No qualifying children" row — credit percentage
    # 7.65, phaseout percentage 7.65 (no 2025 amendment: 2025 Pub. 596
    # "What's New" lists none); §32(c)(1)(A)(ii)(II) — "has attained age 25
    # but not attained age 65 before the close of the taxable year".
    # https://www.law.cornell.edu/uscode/text/26/32
    eic_credit_pct=0.0765,
    eic_phaseout_pct=0.0765,
    # Rev. Proc. 2024-40 §3.06(1) table, "None" column (sha256 above):
    # earned income amount, maximum amount of credit, threshold and
    # completed phaseout amounts (MFJ / all other filing statuses).
    eic_earned_income_amount=8_490,
    eic_max_credit=649,
    eic_phaseout_threshold={_S: 10_620, _MFJ: 17_730},
    eic_completed_phaseout={_S: 19_104, _MFJ: 26_214},
    # Rev. Proc. 2024-40 §3.06(2): not allowed if investment income
    # "exceeds $11,950" (§32(i)); 2025 Form 1040 instructions Step 2 Q2.
    eic_investment_income_limit=11_950,
    # 2025 EIC Table (Publication 1040 (2025), Cat. No. 46895T): the first
    # row is "At least 1, But less than 50"; Worksheets A/B stop at zero.
    eic_min_earned_income=1,
    eic_min_age=25,
    eic_max_age=65,
)
