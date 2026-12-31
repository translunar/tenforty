"""AIR-GAPPED oracle attestation for California (Form 540) tax year 2022.

Independently transcribed from the official FTB 2022 Personal Income Tax
Booklet (Form 540) by a transcriber who did NOT read tenforty/params/,
tenforty/forms/, tenforty/mappings/, or any California implementation module,
and who consulted no git history. Its sole purpose is to catch transcription
errors by being derived separately from the primary FTB source. One citation
comment per value.

California levies income tax via a rate SCHEDULE and grants personal/dependent
exemptions as nonrefundable CREDITS (dollar amounts), not deductions. The
exemption credits phase out above a federal-AGI threshold (Form 540 line 13).
Per-filing-status structures use the same status-key convention as the federal
attestation files. The rate schedule is encoded as (LOWER_BOUND, marginal_rate)
pairs starting at (0, 0.01), keyed per status because California publishes three
distinct schedules (X/Y/Z) covering the five statuses. For 2022 the FTB renamed
"qualifying widow(er)" to "qualifying surviving spouse/RDP"; the params status
key remains `qualifying_widow`.
"""

import datetime

SOURCES: tuple[str, ...] = (
    # Primary source for every 2022 value below: the FTB 2022 Personal Income
    # Tax Booklet (Form 540 + instructions), fetched directly from ftb.ca.gov.
    "FTB 2022 Personal Income Tax Booklet (Form 540), "
    "https://www.ftb.ca.gov/forms/2022/2022-540-booklet.pdf: "
    "'California Standard Deduction Chart for Most People' (standard_deduction); "
    "Form 540 Side 1 lines 7-10 exemptions boxes '× $140' / '× $433' "
    "(exemption_credit, dependent_exemption_amount); "
    "Line 32 'Exemption Credits' AGI-limitation table 'Is Form 540, line 13 "
    "more than:' (agi_phaseout_threshold); "
    "'2022 California Tax Rate Schedules', Page 93, Schedules X/Y/Z (rate_schedule); "
    "'Nonrefundable Renter's Credit Qualification Record', questions 2 & 11 "
    "(renter_credit_agi_threshold, renter_credit_amount).",
    # PROVENANCE PINNED 2026-10-15 (R-ca-provenance): the booklet edition is
    # sha256 e7ae8a0a8e4dadf973cdb702b8f9deb1574969d0cda5c6e08882e42e966c804c
    # — the SAME edition the agi_phaseout_threshold wave pinned, so every
    # per-status 2022 CA value rests on one file. MIXED-PRINTING PDF: REV
    # stamps appear only on booklet p.4 + Schedule CA instruction pages
    # (REV 06-23) and the FTB 3514 pages (REV 02-23); NONE of the pages the
    # values above come from (pp.12/13/14/23, Form 540 sides 1-2, p.93)
    # carries a stamp. The MFJ and HoH columns of all five fields were
    # RE-VERIFIED against this pinned edition by an isolated transcriber
    # (ca_2022_reverify.py, air-gapped from this file) and compared
    # mechanically by team-lead: FULL AGREEMENT, 12/12 comparisons, with the
    # rate schedules' base-tax chains internally consistent. Values unchanged.
    "FTB CalEITC 'Eligibility and credit information' page "
    "(https://www.ftb.ca.gov/file/personal/credits/caleitc/eligibility-and-credit-information.html, "
    "retrieved via curl, last updated 04/16/2026), '2022 CalEITC credit' table, "
    "column 'California maximum income' (caleitc_max_earned_income); and FTB 2022 "
    "FTB 3514 instructions (https://www.ftb.ca.gov/forms/2022/2022-3514-instructions.html), "
    "'B. Differences in California and Federal Law' / Step 1 (exclusive-bound wording "
    "cross-check) and Earned Income Tax Credit Table last bracket.",
    "FTB 2022 Schedule P (540) and its instructions "
    "(ftb.ca.gov/forms/2022/2022-540-p.pdf, 2022-540-p-instructions.html)",
)

ATTESTED: dict[str, object] = {
    "year": 2022,  # 2022 Personal Income Tax Booklet, Form 540 tax year
    "standard_deduction": {
        # "California Standard Deduction Chart for Most People" (Enter On Line 18):
        "single": 5202,               # "1 - Single ... $5,202"
        "married_filing_jointly": 10404,     # "2 - Married/RDP filing jointly ... $10,404"
        "married_filing_separately": 5202,   # "3 - Married/RDP filing separately ... $5,202"
        "head_of_household": 10404,   # "4 - Head of household ... $10,404"
        "qualifying_widow": 10404,    # "5 - Qualifying surviving spouse/RDP ... $10,404"
    },
    "exemption_credit": {
        # SOURCE publishes a PER-PERSON personal exemption CREDIT of $140
        # (Form 540 Side 1, line 7 box multiplier "X $140"). Form 540 line 7
        # instructs entering the number of personal exemptions ("box 2 or 5,
        # enter 2" for MFJ / Qualifying Surviving Spouse; "1" for
        # single/MFS/HoH), so the attested per-status value is the LINE-7 TOTAL
        # = $140 × count.
        "single": 140,               # 1 personal exemption × $140
        "married_filing_separately": 140,   # 1 × $140
        "head_of_household": 140,    # 1 × $140
        "married_filing_jointly": 280,      # 2 personal exemptions × $140
        "qualifying_widow": 280,     # 2 × $140 (line 7 "box 2 or 5, enter 2")
    },
    # Form 540 Side 1, line 10 "Total dependent exemptions ... X $433".
    # Dependent exemption CREDIT = $433 per dependent.
    "dependent_exemption_amount": 433,
    # Line 32 "Exemption Credits": "If your federal AGI on line 13 is more than
    # the amount shown below for your filing status, your credits will be
    # limited." The SOURCE publishes per-status thresholds:
    #   Single or married/RDP filing separately ... $229,908
    #   Married/RDP filing jointly or qualifying surviving spouse/RDP ... $459,821
    #   Head of household ... $344,867
    # Per-status columns attested 2026-10-14 (Transcriber B paste; dual
    # transcription adjudicated vs Transcriber A with full agreement).
    # Source: Line 32 table, booklet p.14; REV: none printed on Line 32 page
    # (elsewhere 02-23, 06-23);
    # sha256 e7ae8a0a8e4dadf973cdb702b8f9deb1574969d0cda5c6e08882e42e966c804c
    "agi_phaseout_threshold": {
        "single": 229908,
        "married_filing_separately": 229908,
        "married_filing_jointly": 459821,
        "qualifying_widow": 459821,
        "head_of_household": 344867,
    },
    "rate_schedule": {
        # "2022 California Tax Rate Schedules", Page 93. Encoded as ascending
        # (LOWER_BOUND, marginal_rate) pairs starting at (0, 0.01). Rates from
        # the "+ n.nn%" marginal-rate column; lower bounds are the "over -"
        # column values.
        # Schedule X - Single or Married/RDP Filing Separately:
        "single": (
            (0, 0.01),         # $0 - $10,099 -> 1.00%
            (10099, 0.02),     # $10,099 - $23,942 -> 2.00%
            (23942, 0.04),     # $23,942 - $37,788 -> 4.00%
            (37788, 0.06),     # $37,788 - $52,455 -> 6.00%
            (52455, 0.08),     # $52,455 - $66,295 -> 8.00%
            (66295, 0.093),    # $66,295 - $338,639 -> 9.30%
            (338639, 0.103),   # $338,639 - $406,364 -> 10.30%
            (406364, 0.113),   # $406,364 - $677,275 -> 11.30%
            (677275, 0.123),   # $677,275 AND OVER -> 12.30%
        ),
        "married_filing_separately": (  # Schedule X (same as single)
            (0, 0.01),
            (10099, 0.02),
            (23942, 0.04),
            (37788, 0.06),
            (52455, 0.08),
            (66295, 0.093),
            (338639, 0.103),
            (406364, 0.113),
            (677275, 0.123),
        ),
        # Schedule Y - Married/RDP Filing Jointly or Qualifying Surviving Spouse/RDP:
        "married_filing_jointly": (
            (0, 0.01),         # $0 - $20,198 -> 1.00%
            (20198, 0.02),     # $20,198 - $47,884 -> 2.00%
            (47884, 0.04),     # $47,884 - $75,576 -> 4.00%
            (75576, 0.06),     # $75,576 - $104,910 -> 6.00%
            (104910, 0.08),    # $104,910 - $132,590 -> 8.00%
            (132590, 0.093),   # $132,590 - $677,278 -> 9.30%
            (677278, 0.103),   # $677,278 - $812,728 -> 10.30%
            (812728, 0.113),   # $812,728 - $1,354,550 -> 11.30%
            (1354550, 0.123),  # $1,354,550 AND OVER -> 12.30%
        ),
        "qualifying_widow": (  # Schedule Y (same as MFJ)
            (0, 0.01),
            (20198, 0.02),
            (47884, 0.04),
            (75576, 0.06),
            (104910, 0.08),
            (132590, 0.093),
            (677278, 0.103),
            (812728, 0.113),
            (1354550, 0.123),
        ),
        # Schedule Z - Head of Household:
        "head_of_household": (
            (0, 0.01),         # $0 - $20,212 -> 1.00%
            (20212, 0.02),     # $20,212 - $47,887 -> 2.00%
            (47887, 0.04),     # $47,887 - $61,730 -> 4.00%
            (61730, 0.06),     # $61,730 - $76,397 -> 6.00%
            (76397, 0.08),     # $76,397 - $90,240 -> 8.00%
            (90240, 0.093),    # $90,240 - $460,547 -> 9.30%
            (460547, 0.103),   # $460,547 - $552,658 -> 10.30%
            (552658, 0.113),   # $552,658 - $921,095 -> 11.30%
            (921095, 0.123),   # $921,095 AND OVER -> 12.30%
        ),
    },
    "renter_credit_agi_threshold": {
        # Nonrefundable Renter's Credit Qualification Record, Q2:
        # "Is your California adjusted gross income the amount on line 17:"
        "single": 49220,              # "$49,220 or less if single or married/RDP filing separately"
        "married_filing_separately": 49220,  # same clause: "$49,220 or less if single or married/RDP filing separately"
        "married_filing_jointly": 98440,     # "$98,440 or less if married/RDP filing jointly, head of household, or qualifying surviving spouse/RDP"
        "head_of_household": 98440,   # same clause: $98,440
        "qualifying_widow": 98440,    # same clause: $98,440
    },
    "renter_credit_amount": {
        # Nonrefundable Renter's Credit Qualification Record, Q11
        # ("If you are: ... enter $XX on Form 540, line 46"):
        "single": 60,               # "Single, enter $60"
        "married_filing_separately": 60,   # "Married/RDP filing separately ... each spouse/RDP may claim half the amount ($60 each)"
        "married_filing_jointly": 120,     # "Married/RDP filing jointly, enter $120"
        "head_of_household": 120,   # "Head of household or qualifying surviving spouse/RDP, enter $120"
        "qualifying_widow": 120,    # "Head of household or qualifying surviving spouse/RDP, enter $120"
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement incl. a third reading of the
    # amount). Amount: Form 540 line 9 "x $" box (box assigned by
    # rendered-page position). Date: team-lead words-to-date ruling from the
    # verbatim Line 9 wording + footnote (both transcribers deferred, as the
    # booklet prints no born-before date): exclusive cutoff January 2, 1958.
    "senior_exemption_credit": 140,
    "senior_born_before": datetime.date(1958, 1, 2),
    # Form 540 line 31 tax-table / rate-schedule boundary. Attested
    # 2026-10-17 by an air-gapped transcriber (never read tenforty source)
    # from the pinned FTB 2022 540 booklet pdfs/california/2022/booklet.pdf,
    # sha256 e7ae8a0a8e4dadf973cdb702b8f9deb1574969d0cda5c6e08882e42e966c804c.
    # Booklet p.13, "Line 31 – Tax": "Tax Table – If your taxable income on
    # line 19 is $100,000 or less, use the tax table beginning on page 87.
    # ... Tax Rate Schedules – If your taxable income on line 19 is over
    # $100,000, use the tax rate schedule for your filing status on page 93."
    # Restated on p.93 ("2022 California Tax Rate Schedules"): "Use only if
    # your taxable income on Form 540, line 19 is more than $100,000. If
    # $100,000 or less, use the Tax Table." The tax table's final row is
    # "At least 99,951 But not over 100,000". INCLUSIVE ceiling: line 19 <=
    # 100,000 uses the table; > 100,000 uses the schedules. One amount for
    # all filing statuses (the text is not status-keyed). REV: none on
    # p.13 or p.93.
    "tax_table_taxable_income_ceiling": 100000,
    # caleitc_max_earned_income: maximum earned income with which a taxpayer can
    # qualify for CalEITC. Attested by an air-gapped transcriber from FTB web pages
    # (fetched via curl; WebFetch was 403) and the FTB 3514 instructions. The
    # statute (R&TC 17052 / 17052.1) could NOT be read from leginfo (HTTP 403) and
    # was seen only via the third-party mirror california.public.law, which shows
    # a single (current) version and dropped the (m)/(n)/(o) table cells; no
    # statute text is relied on for this value. Same limit for every filing
    # status and number of children.
    # Source wording: FTB eligibility page 2022 table, column "California maximum
    # income" for all child counts; 3514 instructions: earned income and federal
    # AGI "must be less than" the next whole dollar (exclusive bound, so the
    # maximum qualifying amount is that bound minus $1); table's last bracket
    # ends at the same figure. Value attested = published maximum.
    "caleitc_max_earned_income": 30000,
    # Source: 2022/booklet.pdf, Personal Income Tax Booklet 2022, page 14, Form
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
    # Source: 2022/booklet.pdf, Personal Income Tax Booklet 2022, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line e. Quote: "Multiply line d by
    # $6".
    "exemption_credit_reduction_per_step": 6,
    # Source: 2022/booklet.pdf, Schedule CA (540) Instructions 2022, page 56,
    # line 29 Itemized Deductions Worksheet, line 4. Quote: "Multiply line 3 by
    # 80% (.80)".
    "itemized_limit_deduction_rate": 0.8,
    # Source: 2022/booklet.pdf, Schedule CA (540) Instructions 2022, page 56,
    # line 29 Itemized Deductions Worksheet, line 8. Quote: "Multiply line 7 by
    # 6% (.06)".
    "itemized_limit_agi_rate": 0.06,
    # Source: 2022/sch_ca.pdf, Schedule CA (540) 2022, Side 6 (pdf page 6), Part
    # II, line 24. Quote: "Multiply line 23 by 2% (0.02)". notes: Line 23 is
    # 'Enter amount from federal Form 1040 or 1040-SR, line 11'.
    "misc_deduction_agi_floor_rate": 0.02,
    # Source: 2022/booklet.pdf, Schedule CA (540) Instructions 2022, page 55
    # (line 11) and page 55 (line 12). Quote: "California limits the amount of
    # your deduction to 50% of your federal adjusted gross income". notes: Lines
    # 11 and 12 agree: both state the same 50% limit in the same words.
    "charitable_agi_limit_rate": 0.5,
    # Source: 2022/booklet.pdf, Personal Income Tax Booklet 2022, page 16, Form
    # 540 line 62 Mental Health Services Tax. Quote: "If your taxable income is
    # more than $1,000,000". tax_name: Mental Health Services Tax notes:
    # Worksheet: taxable income from Form 540 line 19, less $1,000,000, times 1%
    # (.01).
    "line_62_income_threshold": 1000000,
    # Source: 2022-540-p.pdf, page 1 (Side 1), line 2. Quote: "Medical and
    # dental expenses. Enter the smaller of federal Schedule A (Form 1040), line
    # 4, or 2½% (.025) of federal Form 1040 or 1040-SR, line 11".
    # Source: 2022-540-p-instructions.html, Part I, Line 2 - Medical and dental
    # expenses. Quote: "Do not include any adjustment for differences between
    # federal and California laws.". notes: no percentage restated.
    "amt_medical_agi_rate": 0.025,
    # Source: 2022-540-p-instructions.html, General Information G. Alternative
    # Minimum Taxable Income (AMTI) Exclusion. Quote: "Have aggregate gross
    # receipts (less returns and allowances) during the taxable year of less
    # than $1,000,000 from all trades or businesses for which you are the owner
    # or have an ownership interest.". notes: also: Apply the $1,000,000 test to
    # the return regardless of filing status. The threshold does not become
    # $2,000,000 for married /RDP taxpayers filing jointly..
    # Source: 2022-540-booklet.pdf, page 15, Line 61. Quote: "AMT income does
    # not include income, adjustments, and items of tax preference related to
    # any trade or business of a qualified taxpayer who has gross receipts, less
    # returns and allowances, during the taxable year of less than $1,000,000
    # from all trades or businesses.".
    "amt_business_receipts_limit": 1000000,
    # Source: 2022-540-p.pdf, page 1 (Side 1), line 22. Quote: "Enter on line
    # 22: (table column) Single or head of household $84,550; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $112,734; Married/RDP filing
    # separately $56,364".
    # Source: 2022-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Exemption Worksheet, line 1. Quote: "Enter $84,550 if single or head of
    # household; $112,734 if married/RDP filing jointly or qualifying surviving
    # spouse/RDP; $56,364 if married/RDP filing separately".
    # Source: 2022-540-booklet.pdf, page 15, Line 61 - Alternative Minimum Tax
    # (AMT). Quote: "may owe AMT if your total income is more than: $112,734
    # married/RDP filing jointly; $84,550 single or head of household; $56,364
    # married/RDP filing separately".
    "amt_exemption": {
        "single": 84550,
        "married_filing_jointly": 112734,
        "married_filing_separately": 56364,
        "head_of_household": 84550,
        "qualifying_widow": 112734,
    },
    # Source: 2022-540-p.pdf, page 1 (Side 1), line 22. Quote: "And line 21 is
    # not over: $317,062 / $422,750 / $211,371 (same row order as above)".
    # Source: 2022-540-p-instructions.html, Exemption Worksheet, line 3. Quote:
    # "Enter $317,062 if single or head of household; $422,750 if married/RDP
    # filing jointly or qualifying surviving spouse/RDP; $211,371 if married/RDP
    # filing separately".
    # Source: 2022-540-booklet.pdf, page 14, Box C (Is Form 540, line 17 more
    # than:). Quote: "Single or head of household $317,062; Married/RDP filing
    # jointly or qualifying surviving spouse/RDP $422,750; Married/RDP filing
    # separately $211,371". notes: same figures, printed for a different purpose
    # (credit-limit test on Form 540 line 17), not labelled as exemption
    # phaseout.
    "amt_exemption_reduction_start": {
        "single": 317062,
        "married_filing_jointly": 422750,
        "married_filing_separately": 211371,
        "head_of_household": 317062,
        "qualifying_widow": 422750,
    },
    # Source: 2022-540-p-instructions.html, Exemption Worksheet, line 5. Quote:
    # "Multiply line 4 by 25 percent (.25)".
    "amt_exemption_reduction_rate": 0.25,
    # Source: 2022-540-p-instructions.html, Exemption Worksheet, opening
    # paragraph. Quote: "If line 21 (AMTI) is equal to or more than $655,262 if
    # single or head of household; $873,686 if married/RDP filing jointly or
    # qualifying surviving spouse/RDP; $436,827 if married/RDP filing
    # separately, your exemption amount is zero.".
    "amt_exemption_gone_at": {
        "single": 655262,
        "married_filing_jointly": 873686,
        "married_filing_separately": 436827,
        "head_of_household": 655262,
        "qualifying_widow": 873686,
    },
    # Source: 2022-540-p.pdf, page 1, line 22. Quote: "22 Exemption Amount. (If
    # this schedule is for a certain child under age 24, see instructions.)".
    # Source: 2022-540-p-instructions.html, Part II, Line 22 - Exemption amount,
    # Certain Children Under Age 24 and Exemption Worksheet lines 7-10.
    # Source: 2022-540-booklet.pdf, page 15, Line 61. Quote: "A child under age
    # 19 or a student under age 24 may owe AMT if the sum of the amount on line
    # 19 (taxable income) and any preference items listed on Schedule P (540)
    # and included on the return is more than the sum of $8,300 and the child’s
    # earned income.". notes: booklet describes the test as child under age 19,
    # whereas instructions list conditions by age 18; not reconciled in the
    # documents.
    "amt_child_exemption_base": 8300,
    # Source: 2022-540-p.pdf, page 1 (Side 1), line 24. Quote: "Tentative
    # Minimum Tax. Multiply line 23 by 7.0% (.07)".
    "amt_rate": 0.07,
}

PENDING_TRANSCRIPTION: dict[str, str] = {
}
