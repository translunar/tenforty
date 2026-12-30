"""Air-gapped attestation of CALIFORNIA params, tax year 2025.

Independently transcribed from official FTB publications ONLY — see SOURCES.
Transcribed with no reference to tenforty's own params, tests, or any derived
tax table; the rate schedule is taken from the primary 2025 California Tax Rate
Schedules, not from the binned tax table.

On-disk PDFs for 2025 are the Form 540 (f540.pdf), the Tax Rate Schedules,
Schedule CA (sch_ca.pdf), and the Form 540 2EZ Tax Booklet (booklet_2ez.pdf).
The 2EZ booklet does not cover Married/RDP filing separately (2EZ is unavailable
to MFS); each MFS-specific value was verbatim-sourced from an official document:
the MFS standard deduction from Schedule CA (540) line 30 worksheet and the
ftb.ca.gov 2025 Form 540 instructions, and the MFS renter's-credit AGI limit and
amount from the ftb.ca.gov Nonrefundable Renter's Credit page (both ftb.ca.gov
pages retrieved read-only via curl; nothing saved to disk).
"""

import datetime

SOURCES: tuple[str, ...] = (
    "FTB 2025 Form 540 2EZ Tax Booklet (pdfs/california/2025/booklet_2ez.pdf), "
    "2EZ table header notes ($5,706 std/$153 personal for Single; "
    "$11,412 std/$306 for MFJ-QSS; $11,412 std/$153 for HOH)",
    "FTB 2025 Form 540 (pdfs/california/2025/f540.pdf), Side 1 lines 7 & 10 "
    "(personal exemption credit $153/exemption; dependent exemption $475), "
    "line 32 (exemption-credit AGI phaseout threshold printed as $252,203)",
    "FTB 2025 California Tax Rate Schedules "
    "(pdfs/california/2025/tax_rate_schedules.pdf), Schedules X, Y, Z",
    "FTB 2025 Form 540 2EZ Tax Booklet, p. 13 (Nonrefundable Renter's Credit "
    "Qualification Record: AGI limits $53,994 single / $107,988 MFJ-HOH-QSS; "
    "amounts $60 single, $120 MFJ/HOH/QSS)",
    "FTB 2025 Schedule CA (540) (pdfs/california/2025/sch_ca.pdf), line 30 "
    "standard-deduction worksheet: 'Single or married/RDP filing separately "
    "... $5,706' (verbatim MFS standard deduction)",
    "ftb.ca.gov 2025 Form 540 instructions "
    "(https://www.ftb.ca.gov/forms/2025/2025-540-instructions.html, retrieved "
    "read-only via curl): 'Single or married/RDP filing separately, enter $5,706'",
    "ftb.ca.gov Nonrefundable Renter's Credit page "
    "(https://www.ftb.ca.gov/file/personal/credits/nonrefundable-renters-credit.html, "
    "retrieved read-only via curl, last updated 02/20/2026): verbatim "
    "'$53,994 or less if ... single or married/RDP filing separately' and "
    "'$60 credit if you are: Single, Married/RDP filing separately'",
    "FTB CalEITC 'Eligibility and credit information' page "
    "(https://www.ftb.ca.gov/file/personal/credits/caleitc/eligibility-and-credit-information.html, "
    "retrieved via curl, last updated 04/16/2026), '2025 CalEITC credit' table and "
    "requirements list (caleitc_max_earned_income); and FTB 2025 FTB 3514 booklet "
    "(https://www.ftb.ca.gov/forms/2025/2025-3514-booklet.html), 'B. Differences in "
    "California and Federal Law' / Step 1 (exclusive-bound wording cross-check) and "
    "Earned Income Tax Credit Table last bracket.",
    "FTB 2025 Schedule P (540) and its instructions "
    "(ftb.ca.gov/forms/2025/2025-540-p.pdf, 2025-540-p-instructions.html)",
)

# rate_schedule canonical shape (per schema docstring +
# forms.f540._walk_rate_schedule): each status maps to an ASCENDING tuple of
# (threshold_low_inclusive, marginal_rate_at_or_above_that_threshold) pairs.
# The bracket starting at threshold[i] runs until threshold[i+1] (exclusive);
# the top bracket has no upper bound and there is NO math.inf terminator entry.
# Thresholds are the "over –" (lower-bound) column of the FTB Tax Rate Schedules.
ATTESTED: dict[str, object] = {
    "year": 2025,

    "standard_deduction": {
        "single": 5706,               # 2EZ Single table note ($5,706)
        "married_filing_jointly": 11412,      # 2EZ MFJ/QSS table note ($11,412)
        "married_filing_separately": 5706,    # sch_ca.pdf line 30 worksheet: "Single or married/RDP filing separately ... $5,706" (verbatim); + ftb.ca.gov 2025 540 instructions "enter $5,706"
        "head_of_household": 11412,    # 2EZ HOH table note ($11,412)
        "qualifying_widow": 11412,     # 2EZ MFJ/QSS table note ($11,412)
    },

    # Personal exemption credit. Form 540 line 7: $153 per exemption; statuses
    # 1/3/4 (single, MFS, HOH) claim 1 ($153); statuses 2/5 (MFJ, QSS) claim 2.
    "exemption_credit": {
        "single": 153,                 # f540 line 7: 1 x $153
        "married_filing_jointly": 306,        # f540 line 7: 2 x $153
        "married_filing_separately": 153,     # f540 line 7: 1 x $153
        "head_of_household": 153,      # f540 line 7: 1 x $153
        "qualifying_widow": 306,       # f540 line 7: 2 x $153
    },

    "dependent_exemption_amount": 475,  # f540 line 10: X $475 per dependent

    # Per-status columns attested 2026-10-14 (Transcriber B paste; dual
    # transcription adjudicated vs Transcriber A with full agreement).
    # Source: Line 32 table, booklet p.14; REV: none printed on Line 32 page
    # (elsewhere 02-26, 04-26);
    # sha256 b48ee24bd2f9b9e74fe9a5bbc548d15bae0bd1ce53306bef1ff33fc76f8078c1
    "agi_phaseout_threshold": {
        "single": 252203,
        "married_filing_separately": 252203,
        "married_filing_jointly": 504411,
        "qualifying_widow": 504411,
        "head_of_household": 378310,
    },

    # 2025 California Tax Rate Schedules (tax_rate_schedules.pdf).
    "rate_schedule": {
        # Schedule X – Single or Married/RDP filing separately
        "single": (
            (0, 0.01), (11079, 0.02), (26264, 0.04), (41452, 0.06),
            (57542, 0.08), (72724, 0.093), (371479, 0.103), (445771, 0.113),
            (742953, 0.123),
        ),  # tax_rate_schedules.pdf Schedule X
        # Schedule Y – Married/RDP filing jointly or Qualifying surviving spouse/RDP
        "married_filing_jointly": (
            (0, 0.01), (22158, 0.02), (52528, 0.04), (82904, 0.06),
            (115084, 0.08), (145448, 0.093), (742958, 0.103), (891542, 0.113),
            (1485906, 0.123),
        ),  # tax_rate_schedules.pdf Schedule Y
        # Schedule X – shared by MFS
        "married_filing_separately": (
            (0, 0.01), (11079, 0.02), (26264, 0.04), (41452, 0.06),
            (57542, 0.08), (72724, 0.093), (371479, 0.103), (445771, 0.113),
            (742953, 0.123),
        ),  # tax_rate_schedules.pdf Schedule X
        # Schedule Z – Head of household
        "head_of_household": (
            (0, 0.01), (22173, 0.02), (52530, 0.04), (67716, 0.06),
            (83805, 0.08), (98990, 0.093), (505208, 0.103), (606251, 0.113),
            (1010417, 0.123),
        ),  # tax_rate_schedules.pdf Schedule Z
        # Schedule Y – shared by QSS
        "qualifying_widow": (
            (0, 0.01), (22158, 0.02), (52528, 0.04), (82904, 0.06),
            (115084, 0.08), (145448, 0.093), (742958, 0.103), (891542, 0.113),
            (1485906, 0.123),
        ),  # tax_rate_schedules.pdf Schedule Y
    },

    # Nonrefundable Renter's Credit Qualification Record (2EZ booklet p. 13,
    # q.2). MFS confirmed to share the single limit via ftb.ca.gov 540 instr.
    "renter_credit_agi_threshold": {
        "single": 53994,              # "$53,994 or less if single"
        "married_filing_jointly": 107988,     # "$107,988 or less if MFJ, HOH, or QSS"
        "married_filing_separately": 53994,   # ftb.ca.gov renter's-credit page (curl, verbatim): "$53,994 or less if ... single or married/RDP filing separately"
        "head_of_household": 107988,   # "$107,988 ... MFJ, HOH, or QSS"
        "qualifying_widow": 107988,    # "$107,988 ... MFJ, HOH, or QSS"
    },

    # Renter's credit amount (2EZ booklet p. 13, q.11; MFS via ftb.ca.gov).
    "renter_credit_amount": {
        "single": 60,                  # "Single, enter $60"
        "married_filing_jointly": 120,        # "Married/RDP filing jointly, enter $120"
        "married_filing_separately": 60,      # ftb.ca.gov renter's-credit page (curl, verbatim): "$60 credit if you are: Single, Married/RDP filing separately"
        "head_of_household": 120,      # "Head of household ... enter $120"
        "qualifying_widow": 120,       # "qualifying surviving spouse/RDP ... $120"
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement incl. a third reading of the
    # amount). Amount: Form 540 line 9 "x $" box (box assigned by
    # rendered-page position). Date: team-lead words-to-date ruling from the
    # verbatim Line 9 wording + footnote (both transcribers deferred, as the
    # booklet prints no born-before date): exclusive cutoff January 2, 1961.
    "senior_exemption_credit": 153,
    "senior_born_before": datetime.date(1961, 1, 2),
    # Form 540 line 31 tax-table / rate-schedule boundary. Attested
    # 2026-10-17 by an air-gapped transcriber (never read tenforty source)
    # from the pinned FTB 2025 540 booklet pdfs/california/2025/booklet.pdf,
    # sha256 b48ee24bd2f9b9e74fe9a5bbc548d15bae0bd1ce53306bef1ff33fc76f8078c1.
    # Booklet p.13, "Line 31 – Tax": "Tax Table – If your taxable income on
    # line 19 is $100,000 or less, use the tax table beginning on page 69.
    # ... Tax Rate Schedules – If your taxable income on line 19 is over
    # $100,000, use the tax rate schedule for your filing status on page 75."
    # Restated on p.75 ("2025 California Tax Rate Schedules"): "Use only if
    # your taxable income on Form 540, line 19 is more than $100,000. If
    # $100,000 or less, use the Tax Table." The tax table's final row is
    # "At least 99,951 But not over 100,000". INCLUSIVE ceiling: line 19 <=
    # 100,000 uses the table; > 100,000 uses the schedules. One amount for
    # all filing statuses (the text is not status-keyed). REV: none on
    # p.13 or p.75.
    "tax_table_taxable_income_ceiling": 100000,
    # caleitc_max_earned_income: maximum earned income with which a taxpayer can
    # qualify for CalEITC. Attested by an air-gapped transcriber from FTB web pages
    # (fetched via curl; WebFetch was 403) and the FTB 3514 instructions. The
    # statute (R&TC 17052 / 17052.1) could NOT be read from leginfo (HTTP 403) and
    # was seen only via the third-party mirror california.public.law, which shows
    # a single (current) version and dropped the (m)/(n)/(o) table cells; no
    # statute text is relied on for this value. Same limit for every filing
    # status and number of children.
    # Source wording: FTB eligibility page requirements list "earned income of at
    # least $1 and not more than" the figure ("up to" on the overview page);
    # 3514 instructions: "must be less than" the next whole dollar (exclusive
    # bound, minus $1). Inclusive wording used as stated.
    "caleitc_max_earned_income": 32900,
    # Source: 2025/booklet.pdf, Personal Income Tax Booklet 2025, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line d. Quote: "Divide line c by
    # $2,500 ($1,250 if married/RDP filing separately)". notes: Worksheet gives
    # one figure, $2,500, with $1,250 for married/RDP filing separately; no
    # separate figure printed for qualifying surviving spouse/RDP, head of
    # household or married filing jointly, so those take $2,500.
    "exemption_credit_reduction_agi_step": {
        "single": 2500,
        "married_filing_jointly": 2500,
        "married_filing_separately": 1250,
        "head_of_household": 2500,
        "qualifying_widow": 2500,
    },
    # Source: 2025/booklet.pdf, Personal Income Tax Booklet 2025, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line e. Quote: "Multiply line d by
    # $6".
    "exemption_credit_reduction_per_step": 6,
    # Source: 2025/booklet.pdf, Schedule CA (540) Instructions 2025, page 68,
    # line 29 Itemized Deductions Worksheet, line 4. Quote: "Multiply line 3 by
    # 80% (.80)".
    "itemized_limit_deduction_rate": 0.8,
    # Source: 2025/booklet.pdf, Schedule CA (540) Instructions 2025, page 68,
    # line 29 Itemized Deductions Worksheet, line 8. Quote: "Multiply line 7 by
    # 6% (.06)".
    "itemized_limit_agi_rate": 0.06,
    # Source: 2025/sch_ca.pdf, Schedule CA (540) 2025, Side 6 (pdf page 6), Part
    # II, line 24. Quote: "Multiply line 23 by 2% (0.02)". notes: Line 23 is
    # 'Enter amount from federal Form 1040 or 1040-SR, line 11b'.
    "misc_deduction_agi_floor_rate": 0.02,
    # Source: 2025/booklet.pdf, Schedule CA (540) Instructions 2025, page 66
    # (line 11) and page 66 (line 12). Quote: "California limits the amount of
    # your deduction to 50% of your federal AGI". notes: Lines 11 and 12 agree:
    # both state the same 50% limit in the same words.
    "charitable_agi_limit_rate": 0.5,
    # Source: 2025/booklet.pdf, Personal Income Tax Booklet 2025, page 16, Form
    # 540 line 62 Behavioral Health Services Tax. Quote: "If your taxable income
    # is more than $1,000,000". tax_name: Behavioral Health Services Tax notes:
    # Worksheet: taxable income from Form 540 line 19, less $1,000,000, times 1%
    # (.01).
    "line_62_income_threshold": 1000000,
    # Source: 2025-540-p.pdf, page 1 (Side 1), line 2. Quote: "Medical and
    # dental expenses. Enter the smaller of federal Schedule A (Form 1040), line
    # 4, or 2½% (.025) of federal Form 1040 or 1040-SR, line 11b".
    # Source: 2025-540-p-instructions.html, Part I, Line 2 - Medical and dental
    # expenses. Quote: "Do not include any adjustment for differences between
    # federal and California laws.". notes: no percentage restated.
    "amt_medical_agi_rate": 0.025,
    # Source: 2025-540-p-instructions.html, General Information G. Alternative
    # Minimum Taxable Income (AMTI) Exclusion. Quote: "Have aggregate gross
    # receipts (less returns and allowances) during the taxable year of less
    # than $1,000,000 from all trades or businesses for which you are the owner
    # or have an ownership interest.". notes: also: Apply the $1,000,000 test to
    # the return regardless of filing status. The threshold does not become
    # $2,000,000 for married /RDP taxpayers filing jointly..
    # Source: 2025-540-booklet.pdf, page 16, Line 61. Quote: "AMT income does
    # not include income, adjustments, and items of tax preference related to
    # any trade or business of a qualified taxpayer who has gross receipts, less
    # returns and allowances, during the taxable year of less than $1,000,000
    # from all trades or businesses.".
    "amt_business_receipts_limit": 1000000,
    # Source: 2025-540-p.pdf, page 2 (Side 2), line 22. Quote: "Enter on line
    # 22: (table column) Single or head of household $92,749; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $123,667; Married/RDP filing
    # separately $61,830".
    # Source: 2025-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Exemption Worksheet, line 1. Quote: "Enter $92,749 if single or head of
    # household; $123,667 if married/RDP filing jointly or qualifying surviving
    # spouse/RDP; $61,830 if married/RDP filing separately".
    # Source: 2025-540-booklet.pdf, page 16, Line 61 - Alternative Minimum Tax
    # (AMT). Quote: "may owe AMT if your total income is more than: $123,667
    # married/RDP filing jointly; $92,749 single or head of household; $61,830
    # married/RDP filing separately".
    "amt_exemption": {
        "single": 92749,
        "married_filing_jointly": 123667,
        "married_filing_separately": 61830,
        "head_of_household": 92749,
        "qualifying_widow": 123667,
    },
    # Source: 2025-540-p.pdf, page 2 (Side 2), line 22. Quote: "And line 21 is
    # not over: $347,808 / $463,745 / $231,868 (same row order as above)".
    # Source: 2025-540-p-instructions.html, Exemption Worksheet, line 3. Quote:
    # "Enter $347,808 if single or head of household; $463,745 if married/RDP
    # filing jointly or qualifying surviving spouse/RDP; $231,868 if married/RDP
    # filing separately".
    # Source: 2025-540-booklet.pdf, page 14, Box C (Is Form 540, line 17 more
    # than:). Quote: "Single or head of household $347,808; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $463,745; Married/RDP filing
    # separately $231,868". notes: same figures, printed for a different purpose
    # (credit-limit test on Form 540 line 17), not labelled as exemption
    # phaseout.
    "amt_exemption_reduction_start": {
        "single": 347808,
        "married_filing_jointly": 463745,
        "married_filing_separately": 231868,
        "head_of_household": 347808,
        "qualifying_widow": 463745,
    },
    # Source: 2025-540-p-instructions.html, Exemption Worksheet, line 5. Quote:
    # "Multiply line 4 by 25% (.25)".
    "amt_exemption_reduction_rate": 0.25,
    # Source: 2025-540-p-instructions.html, Exemption Worksheet, opening
    # paragraph. Quote: "If line 21 (AMTI) is equal to or more than $718,804 if
    # single or head of household; $958,413 if married/RDP filing jointly or
    # qualifying surviving spouse/RDP; $479,188 if married/RDP filing
    # separately, your exemption amount is zero.".
    "amt_exemption_gone_at": {
        "single": 718804,
        "married_filing_jointly": 958413,
        "married_filing_separately": 479188,
        "head_of_household": 718804,
        "qualifying_widow": 958413,
    },
    # Source: 2025-540-p.pdf, page 2, line 22. Quote: "22 Exemption Amount. (If
    # this schedule is for a certain child under age 24, see instructions.)".
    # Source: 2025-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Certain Children Under Age 24 and Exemption Worksheet lines 7-10.
    # Source: 2025-540-booklet.pdf, page 16, Line 61. Quote: "A child under age
    # 19 or a full-time student under age 24 may owe AMT if the sum of the
    # amount on line 19 (taxable income) and any preference items listed on
    # Schedule P (540) and included on the return is more than the sum of $9,750
    # and the child’s earned income.". notes: booklet describes the test as
    # child under age 19, whereas instructions list conditions by age 18; not
    # reconciled in the documents.
    "amt_child_exemption_base": 9750,
    # Source: 2025-540-p.pdf, page 2 (Side 2), line 24. Quote: "Tentative
    # Minimum Tax. Multiply line 23 by 7.0% (.07)".
    "amt_rate": 0.07,
}

PENDING_TRANSCRIPTION: dict[str, str] = {
}
