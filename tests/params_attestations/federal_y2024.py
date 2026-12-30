"""Air-gapped attestation of FEDERAL params, tax year 2024.

Independently transcribed from official IRS/SSA publications ONLY — see SOURCES.
This module exists to cross-check tenforty's own federal params; it was written
without reading any tenforty param value, test, tax-table CSV, or git history.

Notes on judgment calls / air-gap gaps (flagged for controller adjudication):
- `ordinary_brackets` is status-keyed (schema re-keyed 2026-10 in the
  filing-statuses round; the original transcription was the SINGLE schedule as
  a bare tuple, values unchanged under the "single" key).
- `eic_income_ceiling` (dict keyed by children only): per the clarified schema,
  this field is the LARGEST AGI at which ANY filing status can still claim the
  EITC = the MFJ-column maximum by construction. Transcribed the MFJ column of
  the official EITC completed-phaseout amounts.
- Childless EIC (TY2024) transcription notes: IRC §32 was read from Cornell LII
  (unofficial) and the govinfo 2023 edition; uscode.house.gov returned 404 and the
  govinfo 2024 edition was NOT verified, so no 2024 amendment of §32 could be
  ruled out against an official current source. Indexed (§32(j)) amounts were
  not recomputed from CPI. Page numbers for the IRS PDFs were approximate.
- `qualifying_widow` (qualifying surviving spouse, QSS): sources explicitly give
  QSS = MFJ amounts for standard deduction, tax brackets, and QDCGT breakpoints.
  For QBI (§199A) the official Form 8995 text puts QSS under "all other returns"
  (single amount), NOT the MFJ amount — transcribed accordingly and flagged.
"""
import datetime
import math

SOURCES: tuple[str, ...] = (
    "IRS Form 461 (2024), Limitation on Business Losses (irs.gov/pub/irs-prior/"
    "f461--2024.pdf), line 15 — for excess_business_loss_threshold.",
    "IRS Rev. Proc. 2023-34 (Internal Revenue Bulletin 2023-48, "
    "irs.gov/irb/2023-48_IRB): Tax Rate Tables, Maximum Capital Gains Rate, "
    "Qualified Business Income (§199A) threshold, Earned Income Credit, "
    "Standard Deduction — TY2024 inflation-adjusted amounts.",
    "26 U.S.C. §1211(b) (law.cornell.edu/uscode/text/26/1211): capital-loss "
    "limitation — '$3,000 ($1,500 in the case of a married individual filing "
    "a separate return)'. Statutory, NOT inflation-indexed (no cost-of-living "
    "provision; unamended since Pub. L. 99-514, 1986; absent from Rev. Proc. "
    "2023-34).",
    "IRS 2024 Schedule D (Form 1040) (irs.gov/pub/irs-prior/f1040sd--2024.pdf), "
    "Line 21 on the face of the form: '($3,000), or if married filing "
    "separately, ($1,500)'; and IRS 2024 Instructions for Schedule D (Form "
    "1040) (irs.gov/pub/irs-prior/i1040sd--2024.pdf), 'Capital Losses' (page "
    "4) — for capital_loss_limit.",
    "IRS Topic no. 560, Additional Medicare Tax (irs.gov/taxtopics/tc560): "
    "0.9% Additional Medicare Tax filing-status thresholds (statutory, not "
    "inflation-adjusted).",
    "IRS Topic no. 502, Medical and Dental Expenses (irs.gov/taxtopics/tc502): "
    "7.5%-of-AGI medical expense floor (§213(a), statutory).",
    "IRS 2024 Instructions for Schedule A (Form 1040) "
    "(irs.gov/pub/irs-prior/i1040sca--2024.pdf): TY2024 SALT deduction cap "
    "$10,000 ($5,000 MFS).",
    "IRS 2024 Instructions for Form 1040 (and 1040-SR) "
    "(irs.gov/pub/irs-prior/i1040gi--2024.pdf): Line 12 is 'Itemized "
    "Deductions or Standard Deduction' with no line 12b non-itemizer "
    "charitable cash deduction — the 2020-2021-only provision expired "
    "(for nonitemizer_charitable_cap = None).",
    "IRS 2023 Instructions for Schedule A (Form 1040) "
    "(irs.gov/pub/irs-prior/i1040sca--2023.pdf): TY2023 SALT deduction cap "
    "$10,000 ($5,000 MFS) — for prior_year_salt_cap lookback.",
    "IRC §164(b)(6): SALT deduction cap floor of $10,000 ($5,000 MFS), the "
    "flat cap for 2024 (Schedule A line 5e) — for salt_cap_floor.",
    "SSA OASDI contribution and benefit base 2024 = $168,600; human-verified "
    "by Juno via browser 2026-07-11 (ssa.gov blocks automated WebFetch/curl "
    "access) — for ss_wage_base.",
    "26 U.S.C. §32 (law.cornell.edu/uscode/text/26/32; govinfo USCODE-2023 "
    "edition): credit/phaseout percentages, age test; IRS 2024 Instructions for "
    "Form 1040 line 27 and EIC Table (irs.gov/pub/irs-prior/i1040gi--2024.pdf); "
    "IRS Publication 596 (2024) (irs.gov/pub/irs-prior/p596--2024.pdf) — for the "
    "childless eic_* fields.",
    "QSS QBI (§199A) threshold adjudicated by Juno against Rev. Proc. 2023-34 "
    "§3.27 verbatim, 2026-07-11: QSS falls under 'All Other Returns' "
    "($191,950), not the MFJ row — a Layer-1 attestation catch of a params bug.",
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

# Fields that are None because they are DELIBERATELY NOT APPLICABLE for this
# tax year (as opposed to None = "could not source"). Lets the gate distinguish
# the two. (ss_wage_base was a couldn't-source None; it is now human-verified
# by Juno and carries a real value.)
NOT_APPLICABLE: dict[str, str] = {
    "mortgage_insurance_phaseout_start": (
        '26 U.S.C. 163(h)(3)(E)(iv)(I) ends the deduction for premiums paid '
        'after December 31, 2021. Sec. 163(h)(3)(F)(i)(III), which turns that '
        'off, was added by P.L. 119-21 sec. 70108 for taxable years beginning '
        'after December 31, 2025, so 2024 has no deduction.'
    ),
    "mortgage_insurance_phaseout_step":
        'As for mortgage_insurance_phaseout_start.',
    "mortgage_insurance_phaseout_rate_per_step":
        'As for mortgage_insurance_phaseout_start.',
    "nonitemizer_gift_cap": (
        'Sec. 70424(b) applies the amendment only to taxable years '
        'beginning after December 31, 2025, so it does not apply to 2024.'
    ),
    "itemized_limitation_threshold": (
        'Prior sec. 68(f) says the section does not apply to taxable years '
        'beginning after December 31, 2017 and before January 1, 2026, and '
        'the 2025 amendment applies only to years beginning after December '
        '31, 2025, so 2024 has no reduction.'
    ),
    "prior_year_salt_cap_floor": (
        'The limit for 2023 was a flat $10,000 ($5,000 MFS) with no '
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
    "salt_phaseout_threshold": "No SALT phaseout under the 2024 flat cap (IRC §164(b)(6)); the phaseout regime begins with OBBBA in 2025.",
    "salt_phaseout_rate": "No phaseout rate under the 2024 flat cap — no income-based reduction exists to rate-limit.",
    "nonitemizer_charitable_cap": (
        "No non-itemizer charitable cash deduction exists for TY2024. The "
        "temporary above-the-standard-deduction provision (Form 1040 line 12b, "
        "up to $300 single / $600 MFJ) applied only to tax years 2020 and 2021 "
        "and expired thereafter. The 2024 Instructions for Form 1040 have no "
        "line 12b — Line 12 is 'Itemized Deductions or Standard Deduction'. "
        "Attested None (provision not in effect)."
    ),
}

ATTESTED: dict[str, object] = {
    "year": 2024,

    # Rev. Proc. 2023-34, Standard Deduction section (§3.15). QSS = MFJ.
    # (Section number corrected 2026-10-15: rp-23-34 puts the 2024 adjusted
    # items in SECTION 3; the §2.xx numbering belongs to rp-24-40 / TY2025.)
    "standard_deduction": {
        "single": 14600,
        "married_filing_jointly": 29200,
        "married_filing_separately": 14600,
        "head_of_household": 21900,
        "qualifying_widow": 29200,  # QSS = MFJ standard deduction
    },

    # Non-itemizer charitable cash-contribution deduction: NOT APPLICABLE for
    # TY2024 (see NOT_APPLICABLE). The 2020-2021-only line 12b provision expired.
    "nonitemizer_charitable_cap": None,
    "charitable_agi_floor_pct": 0.0,
    "charitable_cash_agi_limit_pct": 0.6,
    "nonitemizer_gift_cap": None,
    "itemized_limitation_threshold": None,
    "mortgage_insurance_phaseout_start": None,
    "mortgage_insurance_phaseout_step": None,
    "mortgage_insurance_phaseout_rate_per_step": None,

    # Rev. Proc. 2023-34, Tax Rate Tables (§3.01). Status-keyed; single
    # column transcribed — the SINGLE-filer 2024 schedule.
    # See module docstring note. (upper_bound, marginal_rate).
    # MFJ (§3.01 Table 1) and HoH (§3.01 Table 2) added 2026-10-15 by
    # dual transcription (A: worktree params fill; B: isolated scratch,
    # pasted here by team-lead; mechanical adjudication: full agreement,
    # 4/4 fields). Both sides pinned identical editions:
    #   rp-23-34.pdf  sha256 544ba41c7ba64f77da521e0d174a7b7394dc72b5c7c73d10adb19952d5aaae57
    #   i1040gi--2024.pdf  sha256 0ae53ed5020d69e6571d40cd7955b7735f44a28df483626d128628d2810e93d4
    # Known SOURCE TYPO (team-lead-verified in the PDF text 2026-10-15, both
    # transcribers flagged independently): §3.01 Table 2's 32% row prints
    # "excess over $191,150" against its own $191,950 lower bound; the bounds
    # and base-tax figures are internally consistent with $191,950 and the
    # 1040 instructions agree. The typo column is not part of this schema.
    "ordinary_brackets": {
        "single": (
            (11600.0, 0.10),
            (47150.0, 0.12),
            (100525.0, 0.22),
            (191950.0, 0.24),
            (243725.0, 0.32),
            (609350.0, 0.35),
            (math.inf, 0.37),
        ),
        "married_filing_jointly": (
            (23200.0, 0.1),
            (94300.0, 0.12),
            (201050.0, 0.22),
            (383900.0, 0.24),
            (487450.0, 0.32),
            (731200.0, 0.35),
            (math.inf, 0.37),
        ),
        "head_of_household": (
            (16550.0, 0.1),
            (63100.0, 0.12),
            (100500.0, 0.22),
            (191950.0, 0.24),
            (243700.0, 0.32),
            (609350.0, 0.35),
            (math.inf, 0.37),
        ),
    },

    # Rev. Proc. 2023-34, Maximum Capital Gains Rate (§3.03).
    # (0%-rate maximum taxable income, 15%-rate maximum taxable income).
    # MFJ and HoH RE-VERIFIED 2026-10-15 by fresh dual transcription from the
    # pinned editions cited at ordinary_brackets (R-attest-reuse): both sides
    # agree with the values below; citation upgraded, values unchanged.
    "qdcgt_breakpoints": {
        "single": (47025, 518900),
        "married_filing_jointly": (94050, 583750),
        "married_filing_separately": (47025, 291850),
        "head_of_household": (63000, 551350),
        "qualifying_widow": (94050, 583750),  # QSS = MFJ
    },

    # IRC §1211(b) — STATUTORY, NOT inflation-indexed. The section has no
    # cost-of-living provision, has not been amended since Pub. L. 99-514
    # (1986), and does not appear in Rev. Proc. 2023-34 (the TY2024
    # inflation-adjustment revenue procedure). Statute: losses allowed to the
    # extent of gains "plus (if such losses exceed such gains) the lower of—
    # (1) $3,000 ($1,500 in the case of a married individual filing a separate
    # return), or (2) the excess of such losses over such gains." Confirmed on
    # the face of the 2024 Schedule D (Form 1040), Line 21. MFS is the only
    # halved status.
    "capital_loss_limit": {
        "single": 3000,
        "married_filing_jointly": 3000,
        "married_filing_separately": 1500,
        "head_of_household": 3000,
        "qualifying_widow": 3000,  # QSS is not MFS -> full $3,000
    },

    # IRS Topic no. 560 — statutory 0.9% Additional Medicare Tax thresholds
    # (NOT inflation-adjusted): $250k MFJ, $125k MFS, $200k all others.
    # Citation UPGRADED 2026-10-14 (R-attest-reuse): fresh dual transcription
    # from IRC §3101(b)(2), United States Code 2024 Edition (govinfo),
    # USCODE-2024-title26-...-sec3101.htm, sha256 605deeac4af4495e76016a67
    # 1d9bdb610f935f985ac71d94a423db83275cec0d — A/B adjudicated with full
    # agreement, and both agree with this pre-existing Topic-560 attestation.
    "addl_medicare_threshold": {
        "single": 200000,
        "married_filing_jointly": 250000,
        "married_filing_separately": 125000,
        "head_of_household": 200000,
        "qualifying_widow": 200000,  # "all other" case
    },

    # SSA OASDI contribution & benefit base for 2024. ssa.gov blocked all
    # automated retrieval (WebFetch + browser-UA curl both 403 on cbb.html /
    # cbbdet.html / maxtax.html); human-verified by Juno via browser
    # 2026-07-11 — see the SOURCES entry.
    "ss_wage_base": 168_600,

    # Rev. Proc. 2023-34, §199A QBI "threshold amount": $383,900 MFJ,
    # $191,950 all other returns. Per Form 8995 text, QSS/HoH/MFS/single all
    # fall under "all other returns" ($191,950); only MFJ gets $383,900.
    "qbi_threshold": {
        "single": 191950,
        "married_filing_jointly": 383900,
        "married_filing_separately": 191950,
        "head_of_household": 191950,
        "qualifying_widow": 191950,  # QSS = "all other returns" per Form 8995
    },
    "qbi_minimum_deduction": None,
    "qbi_minimum_active_income": None,

    # TY2024 SALT cap (TCJA): flat $10,000 ($5,000 MFS). No income-based
    # phaseout in 2024. Source: 2024 Instructions for Schedule A (line 5e).
    "salt_cap_starting": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },
    # 2024 had a FLAT SALT cap with no MAGI-based phase-down. Per the schema
    # comment, salt_phaseout_threshold = None means "flat cap" — positively
    # correct for 2024.
    "salt_phaseout_threshold": None,
    # No statutory phase-down rate exists for the 2024 flat-cap regime; the
    # official law does not publish a rate for this field as the schema defines
    # it. Air-gap rule: unattestable -> None with note (not a guessed 0.0).
    "salt_phaseout_rate": None,
    # SALT cap floor = the officially published cap amount (IRC §164(b)(6)).
    # For 2024 this simply IS the flat cap: $10,000 ($5,000 MFS).
    # Source: 2024 Instructions for Schedule A (line 5e).
    "salt_cap_floor": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },

    # IRS Topic no. 502 / §213(a): 7.5% of AGI. Unchanged for 2024.
    "medical_agi_floor_pct": 0.075,

    # prior_year_salt_cap: a 2024 return looks back to the 2023 SALT cap.
    # TY2023 cap = $10,000 ($5,000 MFS). Source: 2023 Instructions for Sch A.
    "prior_year_salt_cap_floor": None,
    "prior_year_salt_cap": {
        "single": 10000,
        "married_filing_jointly": 10000,
        "married_filing_separately": 5000,
        "head_of_household": 10000,
        "qualifying_widow": 10000,
    },

    # EIC income ceiling = LARGEST AGI at which ANY status can claim the EITC =
    # the MFJ-column completed-phaseout maximum (per clarified schema). TY2024
    # MFJ column, Rev. Proc. 2023-34 Earned Income Credit section.
    "eic_income_ceiling": {
        0: 25511,
        1: 56004,
        2: 62688,
        3: 66819,  # 3 or more qualifying children
    },

    # IRC §461(l) excess-business-loss threshold — 2024 Form 461, line 15:
    # "Enter $305,000 (or $610,000 if married filing jointly)". Supplied by
    # team-lead from an independent read (blind transcription agent),
    # NOT from the params author. Every status other than married filing
    # jointly takes the single amount.
    "excess_business_loss_threshold": {
        "single": 305000,
        "married_filing_jointly": 610000,
        "married_filing_separately": 305000,
        "head_of_household": 305000,
        "qualifying_widow": 305000,
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement, incl. team-lead third readings).
    # Amounts source 2024: Rev. Proc. 2023-34 — https://www.irs.gov/pub/irs-drop/rp-23-34.pdf — sha256 544ba41c7ba64f77da521e0d174a7b7394dc72b5c7c73d10adb19952d5aaae57
    # Date source 2024: 2024 Instructions for Form 1040 (and 1040-SR) — https://www.irs.gov/pub/irs-prior/i1040gi--2024.pdf — sha256 0ae53ed5020d69e6571d40cd7955b7735f44a28df483626d128628d2810e93d4
    "additional_standard_deduction": {
        "single": 1950,
        "married_filing_jointly": 1550,
        "married_filing_separately": 1550,
        "head_of_household": 1950,
        "qualifying_widow": 1550,
    },
    "aged_born_before": datetime.date(1960, 1, 2),
    # Childless (zero qualifying children) earned income credit, TY2024.
    # Percentages: IRC §32(b)(1) (statutory, not indexed). Dollar amounts:
    # Rev. Proc. 2023-34 §3.06 (Earned Income Credit), "None" column, corroborated
    # by 2024 Form 1040 Instructions (line 27) and Pub. 596 (2024); statute
    # (§32(a)/(b)/(i), (c)(1)(A)(ii)(II)) for ages. No source conflict reported.
    "eic_credit_pct": 0.0765,
    "eic_phaseout_pct": 0.0765,
    "eic_earned_income_amount": 8260,
    "eic_max_credit": 632,
    # §3.06: "All other filing statuses" -> single; "Married Filing Jointly".
    "eic_phaseout_threshold": {
        "single": 10330,
        "married_filing_jointly": 17250,
    },
    "eic_completed_phaseout": {
        "single": 18591,
        "married_filing_jointly": 25511,
    },
    # Rev. Proc. 2023-34 §3.06(2) / §32(i); Instructions Step 2; Pub. 596 Rule 6.
    "eic_investment_income_limit": 11600,
    # Lower bound of the first row of the 2024 EIC Table (0 children).
    "eic_min_earned_income": 1,
    # §32(c)(1)(A)(ii)(II): "has attained age 25 but not attained age 65".
    # eic_max_age is the statute's age that must NOT have been attained.
    "eic_min_age": 25,
    "eic_max_age": 65,
}

PENDING_TRANSCRIPTION: dict[str, str] = {}
