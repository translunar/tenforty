# tenforty/params/california/y2025.py
"""FTB-published 2025 California parameters.

Migrated verbatim from tenforty/constants/california_y2025.py. Sources:
- STANDARD_DEDUCTION / EXEMPTION_CREDIT / DEPENDENT_EXEMPTION / AGI
  phaseout: FTB Form 540 (TY2025), pdfs/california/2025/f540.pdf
  (side 2 line 18 worksheet; side 1 lines 7-10 per-person multipliers
  (amounts: see exemption_credit provenance); side 2 line 10 at $475 each; side 2 line 32 threshold).
- Rate schedules: pdfs/california/2025/tax_rate_schedules.pdf
  (Schedules X / Y / Z; Schedule Z is FTB-published independently and
  does NOT equal Schedule X × 2 — e.g. HoH first non-zero threshold
  $22,173 vs SINGLE×2 = $22,158).
- Renter's credit: FTB 2025 540-2EZ Booklet p.13 Q2/Q11 (the regular
  TY2025 540 booklet was unpublished at extraction time; the credit is
  form-agnostic per FTB §17053.5 — re-source when the booklet lands).
"""
import datetime

from tenforty.models import FilingStatus
from tenforty.params.california import CaliforniaParams

_S   = FilingStatus.SINGLE.value
_MFJ = FilingStatus.MARRIED_FILING_JOINTLY.value
_MFS = FilingStatus.MARRIED_FILING_SEPARATELY.value
_HOH = FilingStatus.HEAD_OF_HOUSEHOLD.value
_QW  = FilingStatus.QUALIFYING_WIDOW.value

_SCHEDULE_X = (  # Single / MFS
    (0, 0.01), (11_079, 0.02), (26_264, 0.04), (41_452, 0.06),
    (57_542, 0.08), (72_724, 0.093), (371_479, 0.103),
    (445_771, 0.113), (742_953, 0.123),
)
_SCHEDULE_Y = (  # MFJ / QSS — thresholds exactly 2× Schedule X
    (0, 0.01), (22_158, 0.02), (52_528, 0.04), (82_904, 0.06),
    (115_084, 0.08), (145_448, 0.093), (742_958, 0.103),
    (891_542, 0.113), (1_485_906, 0.123),
)
_SCHEDULE_Z = (  # HoH — FTB-published independently; ≠ X × 2
    (0, 0.01), (22_173, 0.02), (52_530, 0.04), (67_716, 0.06),
    (83_805, 0.08), (98_990, 0.093), (505_208, 0.103),
    (606_251, 0.113), (1_010_417, 0.123),
)

PARAMS = CaliforniaParams(
    year=2025,
    standard_deduction={
        _S: 5_706, _MFS: 5_706, _MFJ: 11_412, _HOH: 11_412, _QW: 11_412,
    },
    exemption_credit={
        _S: 153, _MFS: 153, _HOH: 153, _MFJ: 306, _QW: 306,
    },
    dependent_exemption_amount=475,
    # 2025 Personal Income Tax Booklet (Form 540), Line 32 – Exemption
    # Credits table, p.14.
    # https://www.ftb.ca.gov/forms/2025/2025-540-booklet.pdf
    # REV stamp: none printed on Line 32 page; elsewhere: REV 02-26,
    # REV 04-26.
    # sha256 b48ee24bd2f9b9e74fe9a5bbc548d15bae0bd1ce53306bef1ff33fc76f8078c1
    agi_phaseout_threshold={
        _S: 252_203,
        _MFJ: 504_411,
        _MFS: 252_203,
        _HOH: 378_310,
        _QW: 504_411,
    },
    rate_schedule={
        _S: _SCHEDULE_X, _MFS: _SCHEDULE_X,
        _MFJ: _SCHEDULE_Y, _QW: _SCHEDULE_Y,
        _HOH: _SCHEDULE_Z,
    },
    renter_credit_agi_threshold={
        _S: 53_994, _MFS: 53_994,
        _MFJ: 107_988, _HOH: 107_988, _QW: 107_988,
    },
    renter_credit_amount={
        _S: 60, _MFS: 60, _MFJ: 120, _HOH: 120, _QW: 120,
    },
    # 2025 Personal Income Tax Booklet (Form 540).
    # https://www.ftb.ca.gov/forms/2025/2025-540-booklet.pdf
    # sha256 b48ee24bd2f9b9e74fe9a5bbc548d15bae0bd1ce53306bef1ff33fc76f8078c1
    # REV stamp: none printed on the senior-exemption pages (instructions p.12, form
    # side 1); elsewhere: REV 02-26, REV 04-26.
    # senior_exemption_credit: Form 540 side 1 (booklet PDF page 39),
    # line 9 "X $" box; box assigned by rendered-page position (same row as the line 9
    # label; text layer detaches the boxes from their labels).
    # The Line 9 instructions (p.12) print no amount.
    # senior_born_before: no born-before date printed; condition recorded
    # verbatim below, date left for adjudication.
    # Line 9 – Senior Exemptions (instructions p.12), verbatim:
    # If you were 65 years of age or older by December 31, 2025*, you should
    # claim an additional exemption credit on line 9. If you are married/or
    # an RDP, each spouse/RDP 65 years of age or older should claim an
    # additional credit.
    # *If your 65th birthday is on January 1, 2026, you are considered to be
    # age 65 on December 31, 2025.
    # form-page label:
    # 9 Senior: If you (or your spouse/RDP) are 65 or older, enter 1;
    # if both are 65 or older, enter 2. See instructions.
    # Excluded: the Voluntary Contribution Fund Descriptions (code 400) also
    # restate an age condition; that is a different provision, not a source.
    senior_exemption_credit=153,
    # senior_born_before RULED by team-lead 2026-10-14 (words-to-date
    # adjudication per plan: both transcribers deferred): the booklet's
    # "65 years of age or older by December 31, 2025" plus its footnote
    # (65th birthday on January 1, 2026 counts as 65 on December 31,
    # 2025) means born on or before January 1, 1961 -- exclusive
    # born-before cutoff January 2, 1961. Verbatim wording above.
    senior_born_before=datetime.date(1961, 1, 2),
    # Form 540 line 31: FTB 2025 booklet p.13, "Line 31 - Tax": "Tax Table -
    # If your taxable income on line 19 is $100,000 or less, use the tax
    # table beginning on page 69. ... Tax Rate Schedules - If your taxable
    # income on line 19 is over $100,000, use the tax rate schedule"
    # (restated p.75). Inclusive: line 19 <= ceiling uses the table.
    tax_table_taxable_income_ceiling=100_000,
    # CalEITC (FTB 3514 instructions, 2025):
    # "... must be less than $32,901 to qualify for the California
    # credit."
    # https://www.ftb.ca.gov/forms/2025/2025-3514-booklet.pdf
    # sha256 9096ff0ec8a240717753f3f0345f2fa85a7bfaba4a8bcb194f316394a4e15538
    # Inclusive maximum = that bound less $1.
    caleitc_max_earned_income=32_900,
    # 2025 booklet, AGI Limitation Worksheet lines d and e: "Divide line c by
    # $2,500 ($1,250 if married/RDP filing separately)", rounded up; "Multiply
    # line d by $6".
    exemption_credit_reduction_agi_step={
        "single": 2_500,
        "married_filing_jointly": 2_500,
        "married_filing_separately": 1_250,
        "head_of_household": 2_500,
        "qualifying_widow": 2_500,
    },
    exemption_credit_reduction_per_step=6,
    # 2025 booklet, Itemized Deductions Worksheet line 4 (80%) and line 8 (6%).
    itemized_limit_deduction_rate=0.80,
    itemized_limit_agi_rate=0.06,
    # 2025 Schedule CA (540) line 24: "Multiply line 23 by 2% (0.02)".
    misc_deduction_agi_floor_rate=0.02,
    # 2025 booklet, Schedule CA lines 11 and 12: "50% of your federal" AGI.
    charitable_agi_limit_rate=0.50,
    # 2025 booklet, Form 540 line 62: "more than $1,000,000".
    line_62_income_threshold=1_000_000,
    # 2025 Schedule P (540) and its instructions, both in
    # pdfs/california/2025: sch_p_540.pdf and sch_p_540-instructions.txt.
    # Form line 2: "2½% (.025) of federal Form 1040 or 1040-SR, line 11b".
    amt_medical_agi_rate=0.025,
    # Instructions G: "aggregate gross receipts (less returns and allowances)
    # during the taxable year of less than $1,000,000".
    amt_business_receipts_limit=1_000_000,
    # Exemption Worksheet line 1, and form line 22 last column.
    amt_exemption={
        _S: 92_749, _HOH: 92_749,
        _MFJ: 123_667, _QW: 123_667,
        _MFS: 61_830,
    },
    # Exemption Worksheet line 3, and form line 22 middle column.
    amt_exemption_reduction_start={
        _S: 347_808, _HOH: 347_808,
        _MFJ: 463_745, _QW: 463_745,
        _MFS: 231_868,
    },
    # Exemption Worksheet line 5: "Multiply line 4 by 25% (.25)".
    amt_exemption_reduction_rate=0.25,
    # Above the Exemption Worksheet: "If line 21 (AMTI) is equal to or more
    # than" this, "your exemption amount is zero".
    amt_exemption_gone_at={
        _S: 718_804, _HOH: 718_804,
        _MFJ: 958_413, _QW: 958_413,
        _MFS: 479_188,
    },
    # Exemption Worksheet line 7: "Minimum exemption amount for certain
    # children under age 24".
    amt_child_exemption_base=9_750,
    # Form line 24: "Multiply line 23 by 7.0% (.07)".
    amt_rate=0.07,
)
