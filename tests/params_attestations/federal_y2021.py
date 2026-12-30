"""AIR-GAPPED oracle attestation for federal tax year 2021.

Independently transcribed from official IRS publications (see SOURCES) by a
transcriber who did NOT read tenforty/params/federal/y2021.py or any other
implementation module. Its sole purpose is to catch transcription errors by
being derived separately from the same primary sources. One citation comment
per value.
"""
import datetime
import math

SOURCES: tuple[str, ...] = (
    "IRS Form 461 (2021), Limitation on Business Losses (irs.gov/pub/irs-prior/"
    "f461--2021.pdf), line 15 — for excess_business_loss_threshold.",
    # 2021 inflation adjustments: standard deduction, tax-rate schedules,
    # capital-gains breakpoints, §199A/QBI threshold.
    "Rev. Proc. 2020-45, https://www.irs.gov/pub/irs-drop/rp-20-45.pdf",
    # Statutory SALT cap (Line 5) and 7.5% medical-expense AGI floor (Line 1).
    "2021 Instructions for Schedule A (Form 1040), "
    "https://www.irs.gov/pub/irs-prior/i1040sca--2021.pdf",
    # Social Security (OASDI) wage base for 2021.
    "IRS Pub. 15 (Circular E) 2021, https://www.irs.gov/pub/irs-prior/p15--2021.pdf",
    # Additional Medicare Tax filing-status thresholds (not inflation-indexed).
    "2021 Instructions for Form 8959, https://www.irs.gov/pub/irs-prior/i8959--2021.pdf",
    # ARPA-expanded 2021 EITC completed-phaseout (max AGI) limits.
    "IRS Pub. 596 (2021), https://www.irs.gov/pub/irs-prior/p596--2021.pdf",
    # §1211(b) capital-loss-against-ordinary-income limitation (STATUTORY,
    # NOT inflation-indexed; unchanged since Pub. L. 99-514 (1986)).
    "26 U.S.C. § 1211(b): 'losses ... shall be allowed only to the extent of "
    "the gains ..., plus (if such losses exceed such gains) the lower of — "
    "(1) $3,000 ($1,500 in the case of a married individual filing a separate "
    "return), or (2) the excess of such losses over such gains.' "
    "https://www.law.cornell.edu/uscode/text/26/1211",
    "2021 Schedule D (Form 1040), https://www.irs.gov/pub/irs-prior/"
    "f1040sd--2021.pdf, Line 21 (face of form): 'If line 16 is a loss, enter "
    "here and on Form 1040, 1040-SR, or 1040-NR, line 7, the smaller of: "
    "• The loss on line 16; or • ($3,000), or if married filing separately, "
    "($1,500)'.",
    "2021 Instructions for Schedule D (Form 1040), "
    "https://www.irs.gov/pub/irs-prior/i1040sd--2021.pdf, 'Capital Losses' "
    "(page 4): 'You can deduct capital losses up to the amount of your "
    "capital gains plus $3,000 ($1,500 if married filing separately).'",
    # 2021 non-itemizer charitable cash-contribution deduction (Line 12b cap).
    "2021 Instructions for Form 1040 (and 1040-SR), "
    "https://www.irs.gov/pub/irs-prior/i1040gi--2021.pdf: 'Line 12b' "
    "(page 32) — charitable deduction for cash contributions if you don't "
    "itemize: 'Don't enter more than $300 ($600 if married filing jointly).'",
    '26 U.S.C. 164(b)(6) '
    'https://www.law.cornell.edu/uscode/text/26/164',
    '26 U.S.C. 199A(i) '
    'https://www.law.cornell.edu/uscode/text/26/199A',
    '26 U.S.C. 170(b)(1)(I) as added by P.L. 119-21 sec. 70425(a), with '
    'effective-date note sec. 70425(c); '
    'https://www.law.cornell.edu/uscode/text/26/170',
    '26 U.S.C. 170(b)(1)(G)(i)(I), taxable years beginning after December '
    '31, 2017; https://www.law.cornell.edu/uscode/text/26/170',
    'P.L. 119-21 sec. 70424(b) (effective-date note under 26 U.S.C. 170); '
    'https://www.law.cornell.edu/uscode/text/26/170',
    '26 U.S.C. 68(f) before its 2025 amendment, quoted in the Amendments '
    'note, and P.L. 119-21 sec. 70111(c); '
    'https://www.law.cornell.edu/uscode/text/26/68',
    '2021 Instructions for Schedule A, p. A-10 (PDF p.10), line 8d '
    'limit text and worksheet line 3, https://www.irs.gov/pub/irs-'
    'prior/i1040sca--2021.pdf',
    '2021 Instructions for Schedule A, p. A-10 (PDF p.10), Mortgage '
    'Insurance Premiums Deduction Worksheet line 4, '
    'https://www.irs.gov/pub/irs-prior/i1040sca--2021.pdf',
    '2021 Instructions for Schedule A, p. A-10 (PDF p.10), worksheet '
    'line 5, https://www.irs.gov/pub/irs-prior/i1040sca--2021.pdf. The '
    'rate is derived, not printed: line 5 divides by $10,000 ($5,000 if'
    ' married filing separately), in steps of $1,000 ($500)',
)

ATTESTED: dict[str, object] = {
    "year": 2021,  # tax year of Rev. Proc. 2020-45 (§ 3.01, "beginning in 2021")
    "standard_deduction": {
        # Rev. Proc. 2020-45 § 3.16(1), § 63(c)(2):
        "single": 12550,           # Unmarried Individuals (§ 1(j)(2)(C)): $12,550
        "married_filing_jointly": 25100,  # MFJ and Surviving Spouses (§ 1(j)(2)(A)): $25,100
        "married_filing_separately": 12550,  # MFS (§ 1(j)(2)(D)): $12,550
        "head_of_household": 18800,   # Heads of Households (§ 1(j)(2)(B)): $18,800
        "qualifying_widow": 25100,    # Surviving Spouse takes MFJ row (§ 1(j)(2)(A)): $25,100
    },
    # 2021 Instr. Form 1040, Line 12b (page 32): a taxpayer who does NOT
    # itemize may deduct cash charitable contributions, "Don't enter more than
    # $300 ($600 if married filing jointly)." SINGLE-filer cap = $300.
    "nonitemizer_charitable_cap": 300,
    "charitable_agi_floor_pct": 0.0,
    "charitable_cash_agi_limit_pct": 0.6,
    "nonitemizer_gift_cap": None,
    "itemized_limitation_threshold": None,
    # "more than $100,000 ($50,000 if married filing separately)"
    "mortgage_insurance_phaseout_start": {
        "single": 100000,
        "married_filing_jointly": 100000,
        "married_filing_separately": 50000,
        "head_of_household": 100000,
        "qualifying_widow": 100000,
    },
    # "multiple of $1,000 ($500 if married filing separately)"
    "mortgage_insurance_phaseout_step": {
        "single": 1000,
        "married_filing_jointly": 1000,
        "married_filing_separately": 500,
        "head_of_household": 1000,
        "qualifying_widow": 1000,
    },
    # "Divide line 4 by $10,000 ($5,000 if married filing separately)"
    "mortgage_insurance_phaseout_rate_per_step": 0.1,
    # MFJ (§3.01 Table 1) and HoH (§3.01 Table 2) added 2026-10-15 by dual
    # transcription (A: worktree params fill; B: isolated scratch, pasted here
    # by team-lead; mechanical adjudication: full agreement, brackets 7/7 both
    # statuses). Both sides pinned identical editions:
    #   rp-20-45.pdf  sha256 12cfb00115b86e3bb97937f1a5fc340cf98c0d61b7508c800b9a3a4674aac52d
    #   i1040gi--2021.pdf  sha256 7337e61fe50cd309c260817d23468cd557426c7e5f15cdbdc291f6d2c7c50d90
    # No internal source inconsistency (base-tax arithmetic checked by both
    # transcribers independently).
    "ordinary_brackets": {
        # Rev. Proc. 2020-45 § 3.01, TABLE 3 — Unmarried Individuals (§ 1(j)(2)(C)),
        # the 2021 SINGLE rate schedule; (upper_bound, rate) ascending.
        "single": (
            (9950.0, 0.10),     # Not over $9,950 -> 10%
            (40525.0, 0.12),    # Over $9,950, not over $40,525 -> 12%
            (86375.0, 0.22),    # Over $40,525, not over $86,375 -> 22%
            (164925.0, 0.24),   # Over $86,375, not over $164,925 -> 24%
            (209425.0, 0.32),   # Over $164,925, not over $209,425 -> 32%
            (523600.0, 0.35),   # Over $209,425, not over $523,600 -> 35%
            (math.inf, 0.37),   # Over $523,600 -> 37%
        ),
        "married_filing_jointly": (
            (19900, 0.10),
            (81050, 0.12),
            (172750, 0.22),
            (329850, 0.24),
            (418850, 0.32),
            (628300, 0.35),
            (math.inf, 0.37),
        ),
        "head_of_household": (
            (14200, 0.10),
            (54200, 0.12),
            (86350, 0.22),
            (164900, 0.24),
            (209400, 0.32),
            (523600, 0.35),
            (math.inf, 0.37),
        ),
    },
    "qdcgt_breakpoints": {
        # MFJ and HoH RE-VERIFIED 2026-10-15 by fresh dual transcription from
        # the pinned editions cited at ordinary_brackets (R-attest-reuse):
        # fresh B == committed params == this attestation on both statuses;
        # citation upgraded, values unchanged. (This year's §3.03 is prose,
        # not a table; it maps one-to-one onto the pair shape.)
        # Rev. Proc. 2020-45 § 3.03 (Max Zero Rate Amt, Max 15% Rate Amt):
        "single": (40400, 445850),            # any other individual: $40,400 / $445,850
        "married_filing_jointly": (80800, 501600),   # joint return: $80,800 / $501,600
        "married_filing_separately": (40400, 250800),  # MFS: $40,400 / $250,800
        "head_of_household": (54100, 473750),   # head of household: $54,100 / $473,750
        "qualifying_widow": (80800, 501600),    # surviving spouse takes joint row: $80,800 / $501,600
    },
    "capital_loss_limit": {
        # IRC § 1211(b) — STATUTORY, NOT inflation-indexed (the section
        # contains no cost-of-living provision and has not been amended since
        # Pub. L. 99-514 (1986); § 1211 appears nowhere in Rev. Proc. 2020-45,
        # the 2021 inflation-adjustment revenue procedure). Confirmed on the
        # face of the 2021 Schedule D, Line 21: "($3,000), or if married
        # filing separately, ($1,500)".
        "single": 3000,
        "married_filing_jointly": 3000,
        "married_filing_separately": 1500,  # ONLY MFS differs: § 1211(b)(1) parenthetical
        "head_of_household": 3000,
        "qualifying_widow": 3000,
    },
    "addl_medicare_threshold": {
        # 2021 Instructions for Form 8959, "Threshold Amounts for Additional
        # Medicare Tax" chart (note: amounts aren't indexed for inflation):
        "single": 200000,            # Single: $200,000
        "married_filing_jointly": 250000,   # Married filing jointly: $250,000
        "married_filing_separately": 125000,  # Married filing separately: $125,000
        "head_of_household": 200000,   # Head of household: $200,000
        "qualifying_widow": 200000,    # Qualifying widow(er): $200,000
    },
    # IRS Pub. 15 (Circular E) 2021: "The social security wage base limit is
    # $142,800."
    "ss_wage_base": 142800,
    "qbi_threshold": {
        # Rev. Proc. 2020-45 § 3.27, § 199A(e)(2) threshold amount:
        "single": 164900,            # all other returns: $164,900
        "married_filing_jointly": 329800,   # married filing joint returns: $329,800
        "married_filing_separately": 164925,  # married filing separate returns: $164,925
        "head_of_household": 164900,   # all other returns: $164,900
        "qualifying_widow": 164900,    # QSS takes "all other returns" row: $164,900
    },
    "qbi_minimum_deduction": None,
    "qbi_minimum_active_income": None,
    "salt_cap_starting": {
        # Flat pre-OBBBA cap, IRC § 164(b)(6); 2021 Instr. Sch A, Line 5:
        # "generally limited to $10,000 ($5,000 if married filing separately)."
        # No phasedown in 2021, so the starting cap equals the floor.
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },
    # See NOT_APPLICABLE: 2021 SALT is the flat § 164(b)(6) cap with no
    # MAGI-based phaseout (the phaseout structure did not exist until OBBBA).
    "salt_phaseout_threshold": None,
    # No phaseout in 2021 -> rate is 0.0 (IRC § 164(b)(6), flat cap).
    "salt_phaseout_rate": 0.0,
    "salt_cap_floor": {
        # IRC § 164(b)(6); 2021 Instr. Sch A, Line 5: $10,000 flat cap,
        # $5,000 if married filing separately. Flat cap IS the floor in 2021.
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },
    # 2021 Instr. Sch A, Line 1: medical/dental in excess of 7.5% of AGI
    # (IRC § 213(a)).
    "medical_agi_floor_pct": 0.075,
    "prior_year_salt_cap_floor": None,
    "prior_year_salt_cap": {
        # A 2021 return's state-refund tax-benefit-rule looks back to 2020,
        # which was also under the flat TCJA § 164(b)(6) cap ($10,000;
        # $5,000 MFS), effective for tax years 2018-2025.
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },
    "eic_income_ceiling": {
        # IRS Pub. 596 (2021), "Income (AGI) Limits" — MFJ column (highest
        # ceiling; AGI must be LESS THAN these amounts). The 0-child ceiling
        # reflects the ARPA (2021-only) childless-EITC expansion, materially
        # higher than the pre-ARPA Rev. Proc. 2020-45 figure of $21,920.
        0: 27380,  # no qualifying child (MFJ): $27,380
        1: 48108,  # one qualifying child (MFJ): $48,108
        2: 53865,  # two qualifying children (MFJ): $53,865
        3: 57414,  # three or more qualifying children (MFJ): $57,414
    },

    # IRC §461(l) excess-business-loss threshold — 2021 Form 461, line 15:
    # "Enter $262,000 (or $524,000 if married filing jointly)". Supplied by
    # team-lead from an independent read (team-lead's own read of f461--2021.pdf),
    # NOT from the params author. Every status other than married filing
    # jointly takes the single amount.
    "excess_business_loss_threshold": {
        "single": 262000,
        "married_filing_jointly": 524000,
        "married_filing_separately": 262000,
        "head_of_household": 262000,
        "qualifying_widow": 262000,
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement, incl. team-lead third readings).
    # Amounts source 2021: Rev. Proc. 2020-45 — https://www.irs.gov/pub/irs-drop/rp-20-45.pdf — sha256 12cfb00115b86e3bb97937f1a5fc340cf98c0d61b7508c800b9a3a4674aac52d
    # Date source 2021: 2021 Instructions for Form 1040 (and 1040-SR) — https://www.irs.gov/pub/irs-prior/i1040gi--2021.pdf — sha256 7337e61fe50cd309c260817d23468cd557426c7e5f15cdbdc291f6d2c7c50d90
    "additional_standard_deduction": {
        "single": 1700,
        "married_filing_jointly": 1350,
        "married_filing_separately": 1350,
        "head_of_household": 1700,
        "qualifying_widow": 1350,
    },
    "aged_born_before": datetime.date(1957, 1, 2),
}

NOT_APPLICABLE: dict[str, str] = {
    "nonitemizer_gift_cap": (
        'Sec. 70424(b) applies the amendment only to taxable years '
        'beginning after December 31, 2025, so it does not apply to 2021.'
    ),
    "itemized_limitation_threshold": (
        'Prior sec. 68(f) says the section does not apply to taxable years '
        'beginning after December 31, 2017 and before January 1, 2026, and '
        'the 2025 amendment applies only to years beginning after December '
        '31, 2025, so 2021 has no reduction.'
    ),
    "prior_year_salt_cap_floor": (
        'The limit for 2020 was a flat $10,000 ($5,000 MFS) with no '
        'income dependence; the income phasedown applies only to '
        'years beginning after 12/31/2024.'
    ),
    "qbi_minimum_deduction": (
        'Section 199A(i) minimum deduction applies only to taxable '
        'years beginning after 12/31/2025 (Pub. L. 119-21 sec. '
        '70105(c)); none for this year.'
    ),
    "qbi_minimum_active_income": (
        'Section 199A(i) minimum active income requirement applies '
        'only to taxable years beginning after 12/31/2025; none for '
        'this year.'
    ),
    "salt_phaseout_threshold": (
        "2021 SALT is the flat pre-OBBBA IRC § 164(b)(6) cap ($10,000; "
        "$5,000 MFS) with NO MAGI-based phaseout. The income-based phaseout "
        "structure did not exist for 2021 — it was introduced by OBBBA for "
        "tax years 2025 and later. Attested as None (not a sourced value)."
    ),
}

PENDING_TRANSCRIPTION: dict[str, str] = {}


# Childless earned income credit fields (zero qualifying children): not yet
# transcribed for this year. They land, attested, with this year's EIC cells
# (childless-EITC per-year ladder); until then both sides hold None.
_EIC_PENDING = (
    "eic_credit_pct", "eic_phaseout_pct", "eic_earned_income_amount",
    "eic_max_credit", "eic_phaseout_threshold", "eic_completed_phaseout",
    "eic_investment_income_limit", "eic_min_earned_income", "eic_min_age",
    "eic_max_age",
)
ATTESTED.update({name: None for name in _EIC_PENDING})
PENDING_TRANSCRIPTION.update({
    name: "childless EIC: lands with this year's EIC cells" for name in _EIC_PENDING})
