"""Air-gapped attestation of CALIFORNIA params, tax year 2023.

Independently transcribed from official FTB publications ONLY (on-disk FTB
PDFs) — see SOURCES. Transcribed with no reference to tenforty's own params,
tests, or any derived tax table; the rate schedule is taken from the primary
2023 California Tax Rate Schedules, not from the binned tax table.
"""

import datetime

SOURCES: tuple[str, ...] = (
    "FTB 2023 Personal Income Tax Booklet (pdfs/california/2023/booklet.pdf), "
    "p. 13 (California Standard Deduction Chart for Most People, Form 540 line 18 instructions)",
    "FTB 2023 Personal Income Tax Booklet (pdfs/california/2023/booklet.pdf), "
    "p. 14 (Line 32 Exemption Credits — AGI Limitation Worksheet, per-status thresholds)",
    "FTB 2023 Personal Income Tax Booklet (pdfs/california/2023/booklet.pdf), "
    "p. 25 (Nonrefundable Renter's Credit Qualification Record: AGI limits Q2)",
    "FTB 2023 Personal Income Tax Booklet (pdfs/california/2023/booklet.pdf), "
    "p. 26 (Nonrefundable Renter's Credit Qualification Record continued, Q11: credit amounts)",
    "FTB 2023 Form 540 (pdfs/california/2023/f540.pdf), Side 1 line 7 (personal "
    "exemption credit, $144/exemption)",
    "FTB 2023 Form 540 (pdfs/california/2023/f540.pdf), Side 2 line 10 (dependent "
    "exemption, $446/dependent)",
    "2023 California Tax Rate Schedules (pdfs/california/2023/tax_rate_schedules.pdf), "
    "Schedules X, Y, Z (Personal Income Tax Booklet 2023 Page 75)",
    "FTB CalEITC 'Eligibility and credit information' page "
    "(https://www.ftb.ca.gov/file/personal/credits/caleitc/eligibility-and-credit-information.html, "
    "retrieved via curl, last updated 04/16/2026), '2023 CalEITC credit' table, "
    "column 'CalEITC max income' (caleitc_max_earned_income); and FTB 2023 "
    "FTB 3514 booklet (https://www.ftb.ca.gov/forms/2023/2023-3514-booklet.html), "
    "'B. Differences in California and Federal Law' / Step 1 (exclusive-bound wording "
    "cross-check) and Earned Income Tax Credit Table last bracket.",
    "FTB 2023 Schedule P (540) and its instructions "
    "(ftb.ca.gov/forms/2023/2023-540-p.pdf, 2023-540-p-instructions.html)",
)

ATTESTED: dict[str, object] = {
    "year": 2023,
    "standard_deduction": {
        # Booklet p.13, "California Standard Deduction Chart for Most People"
        "single": 5363,              # 1 – Single: $5,363
        "married_filing_jointly": 10726,    # 2 – Married/RDP filing jointly: $10,726
        "married_filing_separately": 5363,  # 3 – Married/RDP filing separately: $5,363
        "head_of_household": 10726,  # 4 – Head of household: $10,726
        "qualifying_widow": 10726,   # 5 – Qualifying surviving spouse/RDP: $10,726
    },
    "exemption_credit": {
        # Form 540 Side 1, line 7: $144 per exemption. Single/MFS/HoH = 1x; MFJ/QSS = 2x.
        "single": 144,               # 1 exemption x $144
        "married_filing_separately": 144,   # 1 exemption x $144
        "head_of_household": 144,    # 1 exemption x $144
        "married_filing_jointly": 288,      # 2 exemptions x $144
        "qualifying_widow": 288,     # 2 exemptions x $144
    },
    "dependent_exemption_amount": 446,   # Form 540 Side 2, line 10: X $446 per dependent
    # Per-status columns attested 2026-10-14 (Transcriber B paste; dual
    # transcription adjudicated vs Transcriber A with full agreement).
    # Source: Line 32 table, booklet p.14; REV: none printed anywhere;
    # sha256 e2d8ef0ba279abf65eec7941a77de6604af9186226e1e79cc80a8ecd2a14d4b9
    "agi_phaseout_threshold": {
        "single": 237035,
        "married_filing_separately": 237035,
        "married_filing_jointly": 474075,
        "qualifying_widow": 474075,
        "head_of_household": 355558,
    },
    "rate_schedule": {
        # 2023 California Tax Rate Schedules, "over –" (lower bound) column + marginal rate.
        "single": (               # Schedule X (Single or MFS)
            (0, 0.01),
            (10412, 0.02),
            (24684, 0.04),
            (38959, 0.06),
            (54081, 0.08),
            (68350, 0.093),
            (349137, 0.103),
            (418961, 0.113),
            (698271, 0.123),
        ),
        "married_filing_separately": (   # Schedule X (same as Single)
            (0, 0.01),
            (10412, 0.02),
            (24684, 0.04),
            (38959, 0.06),
            (54081, 0.08),
            (68350, 0.093),
            (349137, 0.103),
            (418961, 0.113),
            (698271, 0.123),
        ),
        "married_filing_jointly": (      # Schedule Y (MFJ or QSS)
            (0, 0.01),
            (20824, 0.02),
            (49368, 0.04),
            (77918, 0.06),
            (108162, 0.08),
            (136700, 0.093),
            (698274, 0.103),
            (837922, 0.113),
            (1396542, 0.123),
        ),
        "qualifying_widow": (     # Schedule Y (same as MFJ)
            (0, 0.01),
            (20824, 0.02),
            (49368, 0.04),
            (77918, 0.06),
            (108162, 0.08),
            (136700, 0.093),
            (698274, 0.103),
            (837922, 0.113),
            (1396542, 0.123),
        ),
        "head_of_household": (    # Schedule Z (Head of Household)
            (0, 0.01),
            (20839, 0.02),
            (49371, 0.04),
            (63644, 0.06),
            (78765, 0.08),
            (93037, 0.093),
            (474824, 0.103),
            (569790, 0.113),
            (949649, 0.123),
        ),
    },
    "renter_credit_agi_threshold": {
        # Booklet p.25, Renter's Credit Qualification Record, Q2 (CA AGI on line 17).
        "single": 50746,              # $50,746 or less (single/MFS)
        "married_filing_separately": 50746,  # $50,746 or less (single/MFS)
        "married_filing_jointly": 101492,    # $101,492 or less (MFJ/HoH/QSS)
        "head_of_household": 101492,  # $101,492 or less (MFJ/HoH/QSS)
        "qualifying_widow": 101492,   # $101,492 or less (MFJ/HoH/QSS)
    },
    "renter_credit_amount": {
        # Booklet p.26, Renter's Credit Qualification Record continued, Q11.
        "single": 60,               # Single: $60
        "married_filing_separately": 60,   # MFS: half of $120 = $60 (per-filer)
        "married_filing_jointly": 120,     # MFJ: $120
        "head_of_household": 120,   # HoH: $120
        "qualifying_widow": 120,    # QSS: $120
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement incl. a third reading of the
    # amount). Amount: Form 540 line 9 "x $" box (box assigned by
    # rendered-page position). Date: team-lead words-to-date ruling from the
    # verbatim Line 9 wording + footnote (both transcribers deferred, as the
    # booklet prints no born-before date): exclusive cutoff January 2, 1959.
    "senior_exemption_credit": 144,
    "senior_born_before": datetime.date(1959, 1, 2),
    # Form 540 line 31 tax-table / rate-schedule boundary. Attested
    # 2026-10-17 by an air-gapped transcriber (never read tenforty source)
    # from the pinned FTB 2023 540 booklet pdfs/california/2023/booklet.pdf,
    # sha256 e2d8ef0ba279abf65eec7941a77de6604af9186226e1e79cc80a8ecd2a14d4b9.
    # Booklet p.13, "Line 31 – Tax": "Tax Table – If your taxable income on
    # line 19 is $100,000 or less, use the tax table beginning on page 69.
    # ... Tax Rate Schedules – If your taxable income on line 19 is over
    # $100,000, use the tax rate schedule for your filing status on page 75."
    # Restated on p.75 ("2023 California Tax Rate Schedules"): "Use only if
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
    # CONFLICT/AMBIGUITY FLAG: the FTB eligibility page publishes two figures for
    # 2023: column "CalEITC max income" and a separate column "YCTC/FYTC max
    # income" (one dollar lower). The 3514 instructions state the YCTC/FYTC
    # complete phase-out one dollar above the latter, consistent in effect, and
    # state the CalEITC limit as "less than" the next whole dollar (exclusive
    # bound, minus $1). Attested the CalEITC-column figure (the maximum earnings
    # with which a taxpayer can qualify for CalEITC), not the YCTC/FYTC figure.
    "caleitc_max_earned_income": 30950,
    # Source: 2023/booklet.pdf, Personal Income Tax Booklet 2023, page 14, Form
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
    # Source: 2023/booklet.pdf, Personal Income Tax Booklet 2023, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line e. Quote: "Multiply line d by
    # $6".
    "exemption_credit_reduction_per_step": 6,
    # Source: 2023/booklet.pdf, Schedule CA (540) Instructions 2023, page 67,
    # line 29 Itemized Deductions Worksheet, line 4. Quote: "Multiply line 3 by
    # 80% (.80)".
    "itemized_limit_deduction_rate": 0.8,
    # Source: 2023/booklet.pdf, Schedule CA (540) Instructions 2023, page 67,
    # line 29 Itemized Deductions Worksheet, line 8. Quote: "Multiply line 7 by
    # 6% (.06)".
    "itemized_limit_agi_rate": 0.06,
    # Source: 2023/sch_ca.pdf, Schedule CA (540) 2023, Side 6 (pdf page 6), Part
    # II, line 24. Quote: "Multiply line 23 by 2% (0.02)". notes: Line 23 is
    # 'Enter amount from federal Form 1040 or 1040-SR, line 11'.
    "misc_deduction_agi_floor_rate": 0.02,
    # Source: 2023/booklet.pdf, Schedule CA (540) Instructions 2023, page 66
    # (line 11) and page 66 (line 12). Quote: "California limits the amount of
    # your deduction to 50% of your federal AGI". notes: Lines 11 and 12 agree:
    # both state the same 50% limit in the same words.
    "charitable_agi_limit_rate": 0.5,
    # Source: 2023/booklet.pdf, Personal Income Tax Booklet 2023, page 16, Form
    # 540 line 62 Mental Health Services Tax. Quote: "If your taxable income is
    # more than $1,000,000". tax_name: Mental Health Services Tax notes:
    # Worksheet: taxable income from Form 540 line 19, less $1,000,000, times 1%
    # (.01).
    "line_62_income_threshold": 1000000,
    # Source: 2023-540-p.pdf, page 1 (Side 1), line 2. Quote: "Medical and
    # dental expenses. Enter the smaller of federal Schedule A (Form 1040), line
    # 4, or 2½% (.025) of federal Form 1040 or 1040-SR, line 11".
    # Source: 2023-540-p-instructions.html, Part I, Line 2 - Medical and dental
    # expenses. Quote: "Do not include any adjustment for differences between
    # federal and California laws.". notes: no percentage restated.
    "amt_medical_agi_rate": 0.025,
    # Source: 2023-540-p-instructions.html, General Information G. Alternative
    # Minimum Taxable Income (AMTI) Exclusion. Quote: "Have aggregate gross
    # receipts (less returns and allowances) during the taxable year of less
    # than $1,000,000 from all trades or businesses for which you are the owner
    # or have an ownership interest.". notes: also: Apply the $1,000,000 test to
    # the return regardless of filing status. The threshold does not become
    # $2,000,000 for married /RDP taxpayers filing jointly..
    # Source: 2023-540-booklet.pdf, page 16, Line 61. Quote: "AMT income does
    # not include income, adjustments, and items of tax preference related to
    # any trade or business of a qualified taxpayer who has gross receipts, less
    # returns and allowances, during the taxable year of less than $1,000,000
    # from all trades or businesses.".
    "amt_business_receipts_limit": 1000000,
    # Source: 2023-540-p.pdf, page 1 (Side 1), line 22. Quote: "Enter on line
    # 22: (table column) Single or head of household $87,171; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $116,229; Married/RDP filing
    # separately $58,111".
    # Source: 2023-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Exemption Worksheet, line 1. Quote: "Enter $87,171 if single or head of
    # household; $116,229 if married/RDP filing jointly or qualifying surviving
    # spouse/RDP; $58,111 if married/RDP filing separately".
    # Source: 2023-540-booklet.pdf, page 16, Line 61 - Alternative Minimum Tax
    # (AMT). Quote: "may owe AMT if your total income is more than: $116,229
    # married/RDP filing jointly; $87,171 single or head of household; $58,111
    # married/RDP filing separately".
    "amt_exemption": {
        "single": 87171,
        "married_filing_jointly": 116229,
        "married_filing_separately": 58111,
        "head_of_household": 87171,
        "qualifying_widow": 116229,
    },
    # Source: 2023-540-p.pdf, page 1 (Side 1), line 22. Quote: "And line 21 is
    # not over: $326,891 / $435,855 / $217,924 (same row order as above)".
    # Source: 2023-540-p-instructions.html, Exemption Worksheet, line 3. Quote:
    # "Enter $326,891 if single or head of household; $435,855 if married/RDP
    # filing jointly or qualifying surviving spouse/RDP; $217,924 if married/RDP
    # filing separately".
    # Source: 2023-540-booklet.pdf, page 14, Box C (Is Form 540, line 17 more
    # than:). Quote: "Single or head of household $326,891; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $435,855; Married/RDP filing
    # separately $217,924". notes: same figures, printed for a different purpose
    # (credit-limit test on Form 540 line 17), not labelled as exemption
    # phaseout.
    "amt_exemption_reduction_start": {
        "single": 326891,
        "married_filing_jointly": 435855,
        "married_filing_separately": 217924,
        "head_of_household": 326891,
        "qualifying_widow": 435855,
    },
    # Source: 2023-540-p-instructions.html, Exemption Worksheet, line 5. Quote:
    # "Multiply line 4 by 25% (.25)".
    "amt_exemption_reduction_rate": 0.25,
    # Source: 2023-540-p-instructions.html, Exemption Worksheet, opening
    # paragraph. Quote: "If line 21 (AMTI) is equal to or more than $675,575 if
    # single or head of household; $900,771 if married/RDP filing jointly or
    # qualifying surviving spouse/RDP; $450,368 if married/RDP filing
    # separately, your exemption amount is zero.".
    "amt_exemption_gone_at": {
        "single": 675575,
        "married_filing_jointly": 900771,
        "married_filing_separately": 450368,
        "head_of_household": 675575,
        "qualifying_widow": 900771,
    },
    # Source: 2023-540-p.pdf, page 1, line 22. Quote: "22 Exemption Amount. (If
    # this schedule is for a certain child under age 24, see instructions.)".
    # Source: 2023-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Certain Children Under Age 24 and Exemption Worksheet lines 7-10.
    # Source: 2023-540-booklet.pdf, page 16, Line 61. Quote: "A child under age
    # 19 or a student under age 24 may owe AMT if the sum of the amount on line
    # 19 (taxable income) and any preference items listed on Schedule P (540)
    # and included on the return is more than the sum of $8,950 and the child’s
    # earned income.". notes: booklet describes the test as child under age 19,
    # whereas instructions list conditions by age 18; not reconciled in the
    # documents.
    "amt_child_exemption_base": 8950,
    # Source: 2023-540-p.pdf, page 1 (Side 1), line 24. Quote: "Tentative
    # Minimum Tax. Multiply line 23 by 7.0% (.07)".
    "amt_rate": 0.07,
}

PENDING_TRANSCRIPTION: dict[str, str] = {
}
