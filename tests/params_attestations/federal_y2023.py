"""TY2023 federal tax-parameter ATTESTATION (Transcriber B, air-gapped).

Independently transcribed from official IRS/SSA publications, without reading
tenforty/params/federal/y2023.py (or any params/*/y*.py) or anything under
tests/. See tenforty/params/federal/__init__.py for the FederalParams schema
this mirrors field-for-field. Every value below carries an inline citation to
the specific document + section it was read from.

Primary source for inflation-adjusted amounts: IRS Rev. Proc. 2022-38 (the
annual inflation-adjustment revenue procedure for tax year 2023), fetched from
https://www.irs.gov/pub/irs-drop/rp-22-38.pdf and read with pdftotext (the
WebFetch HTML extractor cannot parse this PDF's compressed streams).

QSS ("qualifying_widow" in FilingStatus) mapping was read per each table's row
labels, not assumed equal to MFJ:
  - Standard deduction (Rev. Proc. 2022-38 §3.15): "Married Individuals Filing
    Joint Returns AND Surviving Spouses" is a single combined row -> QSS takes
    the MFJ value ($27,700).
  - Capital gains breakpoints (§3.03): "Married Individuals Filing Joint
    Returns and Surviving Spouse" is a single combined row -> QSS takes the
    MFJ value ((89250, 553850)).
  - QBI threshold (§3.27): rows are "Married Individuals Filing Joint
    Returns", "Married Individuals Filing Separate Returns", and "All Other
    Returns" -> QSS falls in "All Other Returns" ($182,100), NOT the MFJ
    value ($364,200).
  - Additional Medicare Tax threshold (statutory, IRC §3101(b)(2), confirmed
    against IRS's Additional Medicare Tax FAQ page): QSS is listed under
    "Qualifying widow(er) with dependent child" at $200,000, grouped with
    single/HoH, NOT the MFJ $250,000 value.

ssa.gov was unreachable from this environment for every path tried (root
domain, /oact/cola/cbb.html, /news/press/factsheets/colafacts2023.pdf,
robots.txt) -- all returned HTTP 403 "Access Denied" (Akamai edge block) via
both curl and WebFetch, with multiple user agents and HTTP/1.1 fallback.
ss_wage_base is instead sourced from an irs.gov document (2023 IRS Publication
15) that states the same statutory figure, satisfying the "official sources
only: irs.gov, ssa.gov" rule via the irs.gov leg.
"""
import datetime
import math

# Fields that are None because they are DELIBERATELY NOT APPLICABLE for this
# tax year (as opposed to None = "could not source"). Lets the gate distinguish
# the two. TY2023 predates OBBBA, so the SALT deduction is a flat statutory cap
# (IRC §164(b)(6)) with no income-based phaseout — the phaseout regime begins
# in 2025. salt_phaseout_rate is a real 0.0 value (no reduction), not None, so
# it needs no not-applicable declaration.
NOT_APPLICABLE: dict[str, str] = {
    "mortgage_insurance_phaseout_start": (
        '26 U.S.C. 163(h)(3)(E)(iv)(I) ends the deduction for premiums paid '
        'after December 31, 2021. Sec. 163(h)(3)(F)(i)(III), which turns that '
        'off, was added by P.L. 119-21 sec. 70108 for taxable years beginning '
        'after December 31, 2025, so 2023 has no deduction.'
    ),
    "mortgage_insurance_phaseout_step":
        'As for mortgage_insurance_phaseout_start.',
    "mortgage_insurance_phaseout_rate_per_step":
        'As for mortgage_insurance_phaseout_start.',
    "nonitemizer_gift_cap": (
        'Sec. 70424(b) applies the amendment only to taxable years '
        'beginning after December 31, 2025, so it does not apply to 2023.'
    ),
    "itemized_limitation_threshold": (
        'Prior sec. 68(f) says the section does not apply to taxable years '
        'beginning after December 31, 2017 and before January 1, 2026, and '
        'the 2025 amendment applies only to years beginning after December '
        '31, 2025, so 2023 has no reduction.'
    ),
    "prior_year_salt_cap_floor": (
        'The limit for 2022 was a flat $10,000 ($5,000 MFS) with no '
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
    "salt_phaseout_threshold": "No SALT phaseout under the 2023 flat cap (IRC §164(b)(6)); the phaseout regime begins with OBBBA in 2025.",
    "nonitemizer_charitable_cap": (
        "No non-itemizer charitable cash deduction exists for TY2023. The "
        "temporary above-the-standard-deduction provision (Form 1040 line 12b, "
        "up to $300 single / $600 MFJ) applied only to 2020-2021 and expired. "
        "The 2023 Instructions for Form 1040 have no line 12b — Line 12 is "
        "'Itemized Deductions or Standard Deduction'. Attested None."
    ),
}

ATTESTED: dict[str, object] = {
    "year": 2023,

    # IRS Rev. Proc. 2022-38 §3.15 "Standard Deduction", table (1) "In
    # general". Rows: "Married Individuals Filing Joint Returns and Surviving
    # Spouses" $27,700; "Heads of Households" $20,800; "Unmarried Individuals
    # (other than Surviving Spouses and Heads of Households)" $13,850;
    # "Married Individuals Filing Separate Returns" $13,850. QSS takes the
    # combined MFJ/surviving-spouse row value ($27,700) per the row label.
    "standard_deduction": {
        "single": 13850,
        "married_filing_jointly": 27700,
        "married_filing_separately": 13850,
        "head_of_household": 20800,
        "qualifying_widow": 27700,
    },

    # Non-itemizer charitable cash-contribution deduction: NOT APPLICABLE for
    # TY2023 (see NOT_APPLICABLE). The 2020-2021-only line 12b provision expired.
    "nonitemizer_charitable_cap": None,
    "charitable_agi_floor_pct": 0.0,
    "charitable_cash_agi_limit_pct": 0.6,
    "nonitemizer_gift_cap": None,
    "itemized_limitation_threshold": None,
    "mortgage_insurance_phaseout_start": None,
    "mortgage_insurance_phaseout_step": None,
    "mortgage_insurance_phaseout_rate_per_step": None,

    # IRS Rev. Proc. 2022-38 §3.01, TABLE 3 - Section 1(j)(2)(C), "Unmarried
    # Individuals (other than Surviving Spouses and Heads of Households)"
    # (i.e. the SINGLE-filer schedule, as instructed). Upper bounds and
    # marginal rates read directly off the "If Taxable Income Is / The Tax
    # Is" table:
    #   not over 11,000            -> 10%
    #   11,000  - 44,725           -> 12%
    #   44,725  - 95,375           -> 22%
    #   95,375  - 182,100          -> 24%
    #   182,100 - 231,250          -> 32%
    #   231,250 - 578,125          -> 35%
    #   over 578,125               -> 37%
    # MFJ (§3.01 Table 1) and HoH (§3.01 Table 2) added 2026-10-15 by dual
    # transcription (A: worktree params fill; B: isolated scratch, pasted here
    # by team-lead; mechanical adjudication: full agreement, brackets 7/7 both
    # statuses). Both sides pinned identical editions:
    #   rp-22-38.pdf  sha256 6c20f8a6c9a3bdf4251fcf50dbf2e2382abc8cbeb1e5e2d3eecdc38b2cbf6bbf
    #   i1040gi--2023.pdf  sha256 90c8759c7a829d8c74296187cdbdb47bc9025480fffc41ff5e7225889c8fea7e
    # No internal source inconsistency this year (each row's base tax equals
    # the tax accumulated through the lower brackets; both transcribers and
    # team-lead checked).
    "ordinary_brackets": {
        "single": (
            (11000, 0.10),
            (44725, 0.12),
            (95375, 0.22),
            (182100, 0.24),
            (231250, 0.32),
            (578125, 0.35),
            (math.inf, 0.37),
        ),
        "married_filing_jointly": (
            (22000, 0.1),
            (89450, 0.12),
            (190750, 0.22),
            (364200, 0.24),
            (462500, 0.32),
            (693750, 0.35),
            (math.inf, 0.37),
        ),
        "head_of_household": (
            (15700, 0.1),
            (59850, 0.12),
            (95350, 0.22),
            (182100, 0.24),
            (231250, 0.32),
            (578100, 0.35),
            (math.inf, 0.37),
        ),
    },

    # MFJ and HoH RE-VERIFIED 2026-10-15 by fresh dual transcription from the
    # pinned editions cited at ordinary_brackets (R-attest-reuse): fresh B ==
    # committed params == this attestation on both statuses; citation
    # upgraded, values unchanged.
    # IRS Rev. Proc. 2022-38 §3.03 "Maximum Capital Gains Rate", table of
    # "Maximum Zero Rate Amount" / "Maximum 15% Rate Amount" by filing status:
    #   Married Filing Joint Returns and Surviving Spouse: 89,250 / 553,850
    #   Married Filing Separate Returns:                   44,625 / 276,900
    #   Heads of Household:                                59,750 / 523,050
    #   All Other Individuals (single):                    44,625 / 492,300
    # QSS takes the combined MFJ/surviving-spouse row value per the row
    # label (same as standard deduction's row grouping).
    "qdcgt_breakpoints": {
        "single": (44625, 492300),
        "married_filing_jointly": (89250, 553850),
        "married_filing_separately": (44625, 276900),
        "head_of_household": (59750, 523050),
        "qualifying_widow": (89250, 553850),
    },

    # STATUTORY, not inflation-adjusted: IRC §1211(b) (limitation on capital
    # losses of non-corporate taxpayers). The section contains no cost-of-
    # living/indexing provision and has not been amended since Pub. L. 99-514
    # (1986); it appears nowhere in Rev. Proc. 2022-38, the TY2023 inflation-
    # adjustment revenue procedure. §1211(b) allows losses "to the extent of
    # the gains ..., plus (if such losses exceed such gains) the lower of—
    # (1) $3,000 ($1,500 in the case of a married individual filing a separate
    # return), or (2) the excess of such losses over such gains."
    # Confirmed on the face of the 2023 Schedule D (Form 1040), Line 21:
    # "the smaller of: • The loss on line 16; or • ($3,000), or if married
    # filing separately, ($1,500)"; and in the 2023 Instructions for Schedule D,
    # "Capital Losses" (page 4). MFS is the ONLY status the statute halves;
    # single/HoH/MFJ/QSS all take the full $3,000.
    "capital_loss_limit": {
        "single": 3000,
        "married_filing_jointly": 3000,
        "married_filing_separately": 1500,
        "head_of_household": 3000,
        "qualifying_widow": 3000,
    },

    # STATUTORY, not inflation-adjusted: IRC §3101(b)(2) (Additional Medicare
    # Tax). Confirmed against IRS's "Questions and Answers for the Additional
    # Medicare Tax" FAQ page (irs.gov/businesses/small-businesses-self-employed/
    # questions-and-answers-for-the-additional-medicare-tax), "Basic FAQs"
    # section, table answering "When are individuals liable for Additional
    # Medicare Tax?":
    #   Married filing jointly: $250,000
    #   Married filing separately: $125,000
    #   Single: $200,000
    #   Head of household (with qualifying person): $200,000
    #   Qualifying widow(er) with dependent child: $200,000
    # QSS is grouped with single/HoH at $200,000, NOT the MFJ $250,000 value.
    "addl_medicare_threshold": {
        "single": 200000,
        "married_filing_jointly": 250000,
        "married_filing_separately": 125000,
        "head_of_household": 200000,
        "qualifying_widow": 200000,
    },

    # ssa.gov was unreachable (HTTP 403 "Access Denied" from every path
    # tried: www.ssa.gov/, /oact/cola/cbb.html, /news/press/factsheets/
    # colafacts2023.pdf, /robots.txt -- via curl with multiple user agents
    # and HTTP/1.1, and via WebFetch). Sourced instead from IRS Publication
    # 15 (Circular E), Employer's Tax Guide, 2023 revision (rev. Dec 13,
    # 2022; irs.gov/pub/irs-prior/p15--2023.pdf), "Social Security and
    # Medicare Taxes" section: "The social security wage base limit is
    # $160,200." This is the same SSA-set OASDI figure, cited via the
    # irs.gov leg of the "irs.gov, ssa.gov" official-sources rule.
    "ss_wage_base": 160200,

    # IRS Rev. Proc. 2022-38 §3.27 "Qualified Business Income" (§199A),
    # "Threshold amount" column:
    #   Married Individuals Filing Joint Returns: $364,200
    #   Married Individuals Filing Separate Returns: $182,100
    #   All Other Returns: $182,100
    # Per the QSS gloss, QBI groups QSS under "All Other Returns" ($182,100),
    # NOT the MFJ value ($364,200).
    "qbi_threshold": {
        "single": 182100,
        "married_filing_jointly": 364200,
        "married_filing_separately": 182100,
        "head_of_household": 182100,
        "qualifying_widow": 182100,
    },
    "qbi_minimum_deduction": None,
    "qbi_minimum_active_income": None,

    # IRC §164(b)(6), flat SALT cap (pre-OBBBA structure, unchanged 2018-2025):
    # $10,000 ($5,000 MFS). Confirmed against the 2023 Instructions for
    # Schedule A (Form 1040) (irs.gov/pub/irs-prior/i1040sca--2023.pdf), "Line
    # 5" section: "The deduction for state and local taxes is generally
    # limited to $10,000 ($5,000 if married filing separately)."
    "salt_cap_starting": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },

    # No income-based SALT phaseout existed under the pre-OBBBA IRC §164(b)(6)
    # flat-cap structure in effect for TY2023 -- flat cap, no phaseout.
    "salt_phaseout_threshold": None,
    "salt_phaseout_rate": 0.0,

    # Same flat cap as salt_cap_starting for TY2023 -- IRC §164(b)(6), $10,000
    # ($5,000 MFS); confirmed via the same 2023 Schedule A instructions "Line
    # 5" text cited above. The cap floor equals the flat cap because there is
    # no phaseout in this pre-OBBBA year.
    "salt_cap_floor": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },

    # IRC §213(a), permanent 7.5% AGI floor. Confirmed against the 2023
    # Instructions for Schedule A (Form 1040), "Medical and Dental Expenses"
    # section: "You can deduct only the part of your medical and dental
    # expenses that exceeds 7.5% of the amount of your adjusted gross income
    # on Form 1040 or 1040-SR, line 11."
    "medical_agi_floor_pct": 0.075,

    # TY2022 SALT cap (the year a TY2023 return's state-refund look-back would
    # reference) -- IRC §164(b)(6), same flat $10,000 ($5,000 MFS) structure.
    # Confirmed against the 2022 Instructions for Schedule A (Form 1040)
    # (irs.gov/pub/irs-prior/i1040sca--2022.pdf): "generally limited to
    # $10,000 ($5,000 if married filing separately)."
    "prior_year_salt_cap_floor": None,
    "prior_year_salt_cap": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },

    # IRS Rev. Proc. 2022-38 §3.06 "Earned Income Credit", table (1) "In
    # general": per the schema's docstring, this field holds the "completed
    # phaseout amount" -- the largest AGI at which the credit is still
    # allowed for ANY filing status -- i.e. the MFJ-column maximum by
    # construction (MFJ has the highest ceiling). Read the "Completed
    # Phaseout Amount ... (Married Filing Jointly)" row, by number of
    # qualifying children:
    #   0 children: $17,640 (Single/HoH/QSS row) / $24,210 (MFJ row)
    #   1 child:    $46,560 (Single/HoH/QSS row) / $53,120 (MFJ row)
    #   2 children: $52,918 (Single/HoH/QSS row) / $59,478 (MFJ row)
    #   3+ children:$56,838 (Single/HoH/QSS row) / $63,398 (MFJ row)
    # Values below are the MFJ-row maxima, per the docstring's instruction.
    "eic_income_ceiling": {
        0: 24210,
        1: 53120,
        2: 59478,
        3: 63398,
    },

    # IRC §461(l) excess-business-loss threshold — 2023 Form 461, line 15:
    # "Enter $289,000 (or $578,000 if married filing jointly)". Supplied by
    # team-lead from an independent read (blind transcription agent),
    # NOT from the params author. Every status other than married filing
    # jointly takes the single amount.
    "excess_business_loss_threshold": {
        "single": 289000,
        "married_filing_jointly": 578000,
        "married_filing_separately": 289000,
        "head_of_household": 289000,
        "qualifying_widow": 289000,
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement, incl. team-lead third readings).
    # Amounts source 2023: Rev. Proc. 2022-38 — https://www.irs.gov/pub/irs-drop/rp-22-38.pdf — sha256 6c20f8a6c9a3bdf4251fcf50dbf2e2382abc8cbeb1e5e2d3eecdc38b2cbf6bbf
    # Date source 2023: 2023 Instructions for Form 1040 (and 1040-SR) — https://www.irs.gov/pub/irs-prior/i1040gi--2023.pdf — sha256 90c8759c7a829d8c74296187cdbdb47bc9025480fffc41ff5e7225889c8fea7e
    "additional_standard_deduction": {
        "single": 1850,
        "married_filing_jointly": 1500,
        "married_filing_separately": 1500,
        "head_of_household": 1850,
        "qualifying_widow": 1500,
    },
    "aged_born_before": datetime.date(1959, 1, 2),
}

SOURCES: tuple[str, ...] = (
    "IRS Form 461 (2023), Limitation on Business Losses (irs.gov/pub/irs-prior/"
    "f461--2023.pdf), line 15 — for excess_business_loss_threshold.",
    "IRS Rev. Proc. 2022-38, https://www.irs.gov/pub/irs-drop/rp-22-38.pdf "
    "-- SECTION 3.01 Table 3 (Unmarried Individuals other than Surviving "
    "Spouses and Heads of Households) for ordinary_brackets; SECTION 3.03 "
    "(Maximum Capital Gains Rate) for qdcgt_breakpoints; SECTION 3.06 "
    "(Earned Income Credit) for eic_income_ceiling; SECTION 3.15 (Standard "
    "Deduction) for standard_deduction; SECTION 3.27 (Qualified Business "
    "Income, IRC section 199A) for qbi_threshold.",
    "IRC section 1211(b) (limitation on capital losses), statutory, not "
    "inflation-indexed (no cost-of-living provision in the section; unamended "
    "since Pub. L. 99-514, 1986; absent from Rev. Proc. 2022-38) -- "
    "https://www.law.cornell.edu/uscode/text/26/1211 -- confirmed against the "
    "2023 Schedule D (Form 1040), https://www.irs.gov/pub/irs-prior/"
    "f1040sd--2023.pdf, Line 21 ('($3,000), or if married filing separately, "
    "($1,500)'), and the 2023 Instructions for Schedule D (Form 1040), "
    "https://www.irs.gov/pub/irs-prior/i1040sd--2023.pdf, 'Capital Losses' "
    "section (page 4), for capital_loss_limit.",
    "IRC section 3101(b)(2) (Additional Medicare Tax), statutory, not "
    "inflation-adjusted -- confirmed against IRS 'Questions and Answers for "
    "the Additional Medicare Tax', "
    "https://www.irs.gov/businesses/small-businesses-self-employed/"
    "questions-and-answers-for-the-additional-medicare-tax , 'Basic FAQs' "
    "table, for addl_medicare_threshold.",
    "IRS Publication 15 (Circular E), Employer's Tax Guide, 2023 revision, "
    "https://www.irs.gov/pub/irs-prior/p15--2023.pdf -- 'Social Security "
    "and Medicare Taxes' section, for ss_wage_base. (ssa.gov was "
    "unreachable from this environment: HTTP 403 'Access Denied' on every "
    "path tried, both curl and WebFetch; irs.gov leg of the official-"
    "sources rule used instead, same statutory SSA-set figure.)",
    "IRC section 164(b)(6) (SALT cap, pre-OBBBA flat structure), confirmed "
    "against the 2023 Instructions for Schedule A (Form 1040), "
    "https://www.irs.gov/pub/irs-prior/i1040sca--2023.pdf -- 'Line 5' "
    "section ($10,000/$5,000 cap) and 'Medical and Dental Expenses' "
    "section (7.5% AGI floor), for salt_cap_starting, salt_cap_floor, "
    "medical_agi_floor_pct.",
    "IRC section 164(b)(6), confirmed against the 2022 Instructions for "
    "Schedule A (Form 1040), "
    "https://www.irs.gov/pub/irs-prior/i1040sca--2022.pdf -- 'Line 5' "
    "section ($10,000/$5,000 cap), for prior_year_salt_cap.",
    "2023 Instructions for Form 1040 (and 1040-SR), "
    "https://www.irs.gov/pub/irs-prior/i1040gi--2023.pdf -- Line 12 is "
    "'Itemized Deductions or Standard Deduction' with no line 12b non-itemizer "
    "charitable cash deduction (nonitemizer_charitable_cap None; the 2020-2021 "
    "provision expired).",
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
    '26 U.S.C. 163(h)(3)(E) and (F), and the 2025 amendment note; '
    'https://www.law.cornell.edu/uscode/text/26/163',
)

PENDING_TRANSCRIPTION: dict[str, str] = {}


# Childless earned income credit fields (zero qualifying children), attested
# from an independent free-form transcription (see the SOURCES entries for
# the EIC). Precedence: statute > 2023 Form 1040 instructions > Pub. 596 >
# Rev. Proc. 2022-38; the transcription found no numeric conflict among them.
ATTESTED.update({
    # IRC section 32(b)(1) table, row "No qualifying children": credit
    # percentage 7.65 (statutory, not indexed). Stored as a decimal fraction.
    "eic_credit_pct": 0.0765,
    # IRC section 32(b)(1) table, same row: phaseout percentage 7.65.
    "eic_phaseout_pct": 0.0765,
    # Rev. Proc. 2022-38 section 3.06(1), "Earned Income Amount", None column.
    # Statute base ($4,220) is unindexed; the 2023 value is the Rev. Proc.'s.
    "eic_earned_income_amount": 7840,
    # Rev. Proc. 2022-38 section 3.06(1), "Maximum Amount of Credit", None
    # column. NOTE: unrounded credit pct x earned income amount is 599.76; the
    # Rev. Proc. and the EIC Table show the rounded whole-dollar figure.
    "eic_max_credit": 600,
    # Rev. Proc. 2022-38 section 3.06(1), "Threshold Phaseout Amount", None
    # column: row "Single, Surviving Spouse, or Head of Household" and row
    # "Married Filing Jointly" (includes the section 32(b)(2)(B) increase).
    "eic_phaseout_threshold": {
        "single": 9800,
        "married_filing_jointly": 16370,
    },
    # Rev. Proc. 2022-38 section 3.06(1), "Completed Phaseout Amount", None
    # column; same figures repeated in the 1040 instructions (Step 1 q.1,
    # Step 5 q.3) and Pub. 596 Table 1.
    "eic_completed_phaseout": {
        "single": 17640,
        "married_filing_jointly": 24210,
    },
    # Rev. Proc. 2022-38 section 3.06(2) (investment income not allowed above
    # this amount); 1040 instructions Step 2 q.2; Pub. 596 Rule 6.
    "eic_investment_income_limit": 11000,
    # 2023 Form 1040 instructions EIC Table: first row of the 0-children
    # columns is "At least 1 / But less than 50" (lower bound of first row).
    "eic_min_earned_income": 1,
    # IRC section 32(c)(1)(A)(ii)(II): "has attained age 25 but not attained
    # age 65 before the close of the taxable year"; matches 1040 instructions
    # Step 4 q.2 and Pub. 596 Rule 11. Section 32(n) (ARPA 2021-only) does not
    # apply to 2023.
    "eic_min_age": 25,
    # Upper bound as the statute states it (the age that must NOT have been
    # attained), same citation as eic_min_age.
    "eic_max_age": 65,
})

SOURCES += (
    "IRC section 32 (earned income credit), United States Code 2023 Edition, "
    "govinfo.gov (USCODE-2023-title26, sec. 32) -- section 32(b)(1) for "
    "eic_credit_pct, eic_phaseout_pct; section 32(c)(1)(A)(ii)(II) for "
    "eic_min_age, eic_max_age; section 32(i)(1) base for the investment income "
    "limit. Edition notes amendments only through Pub. L. 117-2 (2021); it is "
    "the 2023 compilation, not a point-in-time 'as of Dec 31 2023' print, so "
    "no later-2023 enactment could be independently excluded. Section 32(n) "
    "(2021-only) is inapplicable to 2023.",
    "IRS Rev. Proc. 2022-38 section 3.06(1)-(2), "
    "https://www.irs.gov/pub/irs-drop/rp-22-38.pdf -- for eic_earned_income_"
    "amount, eic_max_credit, eic_phaseout_threshold, eic_completed_phaseout, "
    "eic_investment_income_limit.",
    "2023 Instructions for Form 1040 and 1040-SR, line 27 and EIC Table, "
    "https://www.irs.gov/pub/irs-prior/i1040gi--2023.pdf -- Steps 1-5 and "
    "EIC Table first row, for eic_min_earned_income, eic_min_age, eic_max_age "
    "and cross-check of the Rev. Proc. amounts.",
    "IRS Publication 596 (2023), Earned Income Credit (rev. Dec 12, 2023), "
    "https://www.irs.gov/pub/irs-prior/p596--2023.pdf -- Table 1, Rules 1-7, "
    "11-15, ch. 4 (not all table pages read). Cross-check only. Not fetched or "
    "checked for the EIC: the Federal Register and any IRS erratum or later "
    "revision of the above.",
)
