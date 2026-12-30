"""AIR-GAPPED oracle attestation for California (Form 540) tax year 2021.

Independently transcribed from the official FTB 2021 Personal Income Tax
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
distinct schedules (X/Y/Z) covering the five statuses.
"""

import datetime

SOURCES: tuple[str, ...] = (
    # Primary source for every 2021 value below: the FTB 2021 Personal Income
    # Tax Booklet (Form 540 + instructions), fetched directly from ftb.ca.gov.
    "FTB 2021 Personal Income Tax Booklet (Form 540), "
    "https://www.ftb.ca.gov/forms/2021/2021-540-booklet.pdf: "
    "'California Standard Deduction Chart for Most People' (standard_deduction); "
    "Form 540 Side 1 lines 7-10 exemptions boxes '× $129' / '× $400' "
    "(exemption_credit, dependent_exemption_amount); "
    "Line 32 'Exemption Credits' AGI-limitation table 'Is Form 540, line 13 "
    "more than:' (agi_phaseout_threshold); "
    "'2021 California Tax Rate Schedules', Page 93, Schedules X/Y/Z (rate_schedule); "
    "'Nonrefundable Renter's Credit Qualification Record', Page 23, questions 2 & 11 "
    "(renter_credit_agi_threshold, renter_credit_amount).",
    # PROVENANCE PINNED 2026-10-15 (R-ca-provenance): the booklet edition is
    # sha256 88d1d720f72013beb9e6f6928a86fe783d143f760a455485a34bfe6424f52072
    # — the SAME edition the agi_phaseout_threshold wave pinned, so every
    # per-status 2021 CA value rests on one file. MIXED-PRINTING PDF: REV
    # stamps (02-22, 07-22, 02-23, 05-23) appear only on booklet pp.4-8 and
    # the Schedule CA (540) / FTB 3514 pages; NONE of the pages the values
    # above come from (pp.12/13/14/23, Form 540 sides 1-2, p.93) carries a
    # stamp (text layer + page renders; the PDF is an Acrobat Paper Capture
    # scan, caveat recorded in the reverify file). The MFJ and HoH columns of
    # all five fields were RE-VERIFIED against this pinned edition by an
    # isolated transcriber (ca_2021_reverify.py, air-gapped from this file)
    # and compared mechanically by team-lead: FULL AGREEMENT, 12/12
    # comparisons, with the rate schedules' base-tax chains internally
    # consistent. Values unchanged.
    "FTB CalEITC 'Eligibility and credit information' page "
    "(https://www.ftb.ca.gov/file/personal/credits/caleitc/eligibility-and-credit-information.html, "
    "retrieved via curl, last updated 04/16/2026), '2021 CalEITC credit' table, "
    "column 'California maximum income' (caleitc_max_earned_income); and FTB 2021 "
    "FTB 3514 instructions (https://www.ftb.ca.gov/forms/2021/2021-3514-instructions.html), "
    "'B. Differences in California and Federal Law' / Step 1 (exclusive-bound wording "
    "cross-check) and Earned Income Tax Credit Table last bracket.",
)

ATTESTED: dict[str, object] = {
    "year": 2021,  # 2021 Personal Income Tax Booklet, Form 540 tax year
    "standard_deduction": {
        # "California Standard Deduction Chart for Most People" (Enter On Line 18):
        "single": 4803,              # "1 - Single ... $4,803"
        "married_filing_jointly": 9606,     # "2 - Married/RDP filing jointly ... $9,606"
        "married_filing_separately": 4803,  # "3 - Married/RDP filing separately ... $4,803"
        "head_of_household": 9606,   # "4 - Head of household ... $9,606"
        "qualifying_widow": 9606,    # "5 - Qualifying widow(er) ... $9,606"
    },
    "exemption_credit": {
        # SOURCE publishes a PER-PERSON personal exemption CREDIT of $129
        # (Form 540 Side 1, line 7 box multiplier "X $129"). Form 540 line 7
        # instructs entering the number of personal exemptions ("box 2 or 5,
        # enter 2" for MFJ / Qualifying Widow(er); "1" for single/MFS/HoH), so
        # the attested per-status value is the LINE-7 TOTAL = $129 × count.
        "single": 129,               # 1 personal exemption × $129
        "married_filing_separately": 129,   # 1 × $129
        "head_of_household": 129,    # 1 × $129
        "married_filing_jointly": 258,      # 2 personal exemptions × $129
        "qualifying_widow": 258,     # 2 × $129 (line 7 "box 2 or 5, enter 2")
    },
    # Form 540 Side 1, line 10 "Total dependent exemptions ... X $400".
    # Dependent exemption CREDIT = $400 per dependent.
    "dependent_exemption_amount": 400,
    # Line 32 "Exemption Credits": "If your federal AGI on line 13 is more than
    # the amount shown below for your filing status, your credits will be
    # limited." The SOURCE publishes per-status thresholds:
    #   Single or married/RDP filing separately ... $212,288
    #   Married/RDP filing jointly or qualifying widow(er) ... $424,581
    #   Head of household ... $318,437
    # Per-status columns attested 2026-10-14 (Transcriber B paste; dual
    # transcription adjudicated vs Transcriber A with full agreement).
    # Source: Line 32 table, booklet p.14; REV: none printed on Line 32 page
    # (elsewhere 02-22, 07-22, 02-23, 05-23);
    # sha256 88d1d720f72013beb9e6f6928a86fe783d143f760a455485a34bfe6424f52072
    "agi_phaseout_threshold": {
        "single": 212288,
        "married_filing_separately": 212288,
        "married_filing_jointly": 424581,
        "qualifying_widow": 424581,
        "head_of_household": 318437,
    },
    "rate_schedule": {
        # "2021 California Tax Rate Schedules", Page 93. Encoded as ascending
        # (LOWER_BOUND, marginal_rate) pairs starting at (0, 0.01). Rates from
        # the "+ n.nn%" marginal-rate column; lower bounds are the "over -"
        # column values.
        # Schedule X - Single or Married/RDP Filing Separately:
        "single": (
            (0, 0.01),         # $0 - $9,325 -> 1.00%
            (9325, 0.02),      # $9,325 - $22,107 -> 2.00%
            (22107, 0.04),     # $22,107 - $34,892 -> 4.00%
            (34892, 0.06),     # $34,892 - $48,435 -> 6.00%
            (48435, 0.08),     # $48,435 - $61,214 -> 8.00%
            (61214, 0.093),    # $61,214 - $312,686 -> 9.30%
            (312686, 0.103),   # $312,686 - $375,221 -> 10.30%
            (375221, 0.113),   # $375,221 - $625,369 -> 11.30%
            (625369, 0.123),   # $625,369 AND OVER -> 12.30%
        ),
        "married_filing_separately": (  # Schedule X (same as single)
            (0, 0.01),
            (9325, 0.02),
            (22107, 0.04),
            (34892, 0.06),
            (48435, 0.08),
            (61214, 0.093),
            (312686, 0.103),
            (375221, 0.113),
            (625369, 0.123),
        ),
        # Schedule Y - Married/RDP Filing Jointly or Qualifying Widow(er):
        "married_filing_jointly": (
            (0, 0.01),         # $0 - $18,650 -> 1.00%
            (18650, 0.02),     # $18,650 - $44,214 -> 2.00%
            (44214, 0.04),     # $44,214 - $69,784 -> 4.00%
            (69784, 0.06),     # $69,784 - $96,870 -> 6.00%
            (96870, 0.08),     # $96,870 - $122,428 -> 8.00%
            (122428, 0.093),   # $122,428 - $625,372 -> 9.30%
            (625372, 0.103),   # $625,372 - $750,442 -> 10.30%
            (750442, 0.113),   # $750,442 - $1,250,738 -> 11.30%
            (1250738, 0.123),  # $1,250,738 AND OVER -> 12.30%
        ),
        "qualifying_widow": (  # Schedule Y (same as MFJ)
            (0, 0.01),
            (18650, 0.02),
            (44214, 0.04),
            (69784, 0.06),
            (96870, 0.08),
            (122428, 0.093),
            (625372, 0.103),
            (750442, 0.113),
            (1250738, 0.123),
        ),
        # Schedule Z - Head of Household:
        "head_of_household": (
            (0, 0.01),         # $0 - $18,663 -> 1.00%
            (18663, 0.02),     # $18,663 - $44,217 -> 2.00%
            (44217, 0.04),     # $44,217 - $56,999 -> 4.00%
            (56999, 0.06),     # $56,999 - $70,542 -> 6.00%
            (70542, 0.08),     # $70,542 - $83,324 -> 8.00%
            (83324, 0.093),    # $83,324 - $425,251 -> 9.30%
            (425251, 0.103),   # $425,251 - $510,303 -> 10.30%
            (510303, 0.113),   # $510,303 - $850,503 -> 11.30%
            (850503, 0.123),   # $850,503 AND OVER -> 12.30%
        ),
    },
    "renter_credit_agi_threshold": {
        # Nonrefundable Renter's Credit Qualification Record, Page 23, Q2:
        # "Is your California adjusted gross income the amount on line 17:"
        "single": 45448,              # "$45,448 or less if single or married/RDP filing separately"
        "married_filing_separately": 45448,  # same clause: "$45,448 or less if single or married/RDP filing separately"
        "married_filing_jointly": 90896,     # "$90,896 or less if married/RDP filing jointly, head of household, or qualifying widow(er)"
        "head_of_household": 90896,   # same clause: $90,896
        "qualifying_widow": 90896,    # same clause: $90,896
    },
    "renter_credit_amount": {
        # Nonrefundable Renter's Credit Qualification Record, Page 23, Q11
        # ("If you are: ... enter $XX on Form 540, line 46"):
        "single": 60,               # "Single, enter $60"
        "married_filing_separately": 60,   # "Married/RDP filing separately ... each spouse/RDP may claim half the amount ($60 each)"
        "married_filing_jointly": 120,     # "Married/RDP filing jointly, enter $120"
        "head_of_household": 120,   # "Head of household or qualifying widow(er), enter $120"
        "qualifying_widow": 120,    # "Head of household or qualifying widow(er), enter $120"
    },
    # Attested 2026-10-14 (Transcriber B paste; dual transcription adjudicated
    # vs Transcriber A with full agreement incl. a third reading of the
    # amount). Amount: Form 540 line 9 "x $" box (box assigned by
    # rendered-page position). Date: team-lead words-to-date ruling from the
    # verbatim Line 9 wording + footnote (both transcribers deferred, as the
    # booklet prints no born-before date): exclusive cutoff January 2, 1957.
    "senior_exemption_credit": 129,
    "senior_born_before": datetime.date(1957, 1, 2),
    # Form 540 line 31 tax-table / rate-schedule boundary. Attested
    # 2026-10-17 by an air-gapped transcriber (never read tenforty source)
    # from the pinned FTB 2021 540 booklet pdfs/california/2021/booklet.pdf,
    # sha256 88d1d720f72013beb9e6f6928a86fe783d143f760a455485a34bfe6424f52072.
    # Booklet p.13, "Line 31 – Tax": "Tax Table – If your taxable income on
    # line 19 is $100,000 or less, use the tax table beginning on page 87.
    # ... Tax Rate Schedules – If your taxable income on line 19 is over
    # $100,000, use the tax rate schedule for your filing status on page 93."
    # Restated on p.93 ("2021 California Tax Rate Schedules"): "Use only if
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
    # Source wording: FTB eligibility page 2021 table, column "California maximum
    # income" for all child counts; 3514 instructions: earned income and federal
    # AGI "must be less than" the next whole dollar (exclusive bound, so the
    # maximum qualifying amount is that bound minus $1); table's last bracket
    # ends at the same figure. Value attested = published maximum.
    "caleitc_max_earned_income": 30000,
    # Source: 2021/booklet.pdf, Personal Income Tax Booklet 2021, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line d. Quote: "Divide line c by
    # $2,500 ($1,250 if married/RDP filing separately)". notes: Worksheet gives
    # one figure, $2,500, with $1,250 for married/RDP filing separately; no
    # separate figure printed for qualifying widow(er), head of household or
    # married filing jointly, so those take $2,500.
    "exemption_credit_reduction_agi_step": {
        "single": 2500,
        "married_filing_jointly": 2500,
        "married_filing_separately": 1250,
        "head_of_household": 2500,
        "qualifying_widow": 2500,
    },
    # Source: 2021/booklet.pdf, Personal Income Tax Booklet 2021, page 14, Form
    # 540 line 32 AGI Limitation Worksheet, line e. Quote: "Multiply line d by
    # $6".
    "exemption_credit_reduction_per_step": 6,
    # Source: 2021/booklet.pdf, Schedule CA (540) Instructions 2021, page 54,
    # line 29 Itemized Deductions Worksheet, line 4. Quote: "Multiply line 3 by
    # 80% (.80)".
    "itemized_limit_deduction_rate": 0.8,
    # Source: 2021/booklet.pdf, Schedule CA (540) Instructions 2021, page 54,
    # line 29 Itemized Deductions Worksheet, line 8. Quote: "Multiply line 7 by
    # 6% (.06)".
    "itemized_limit_agi_rate": 0.06,
    # Source: 2021/sch_ca.pdf, Schedule CA (540) 2021, Side 5 (pdf page 5), Part
    # II, line 24. Quote: "Multiply line 23 by 2% (0.02)". notes: Line 23 is
    # 'Enter amount from federal Form 1040 or 1040-SR, line 11'.
    "misc_deduction_agi_floor_rate": 0.02,
    # Source: 2021/booklet.pdf, Schedule CA (540) Instructions 2021, page 52
    # (line 11) and page 53 (line 12). Quote: "California limits the amount of
    # your deduction to 50% of your federal adjusted gross income". notes: Lines
    # 11 and 12 agree: both state the same 50% limit in the same words.
    "charitable_agi_limit_rate": 0.5,
    # Source: 2021/booklet.pdf, Personal Income Tax Booklet 2021, page 16, Form
    # 540 line 62 Mental Health Services Tax. Quote: "If your taxable income is
    # more than $1,000,000". tax_name: Mental Health Services Tax notes:
    # Worksheet: taxable income from Form 540 line 19, less $1,000,000, times 1%
    # (.01).
    "line_62_income_threshold": 1000000,
    "amt_medical_agi_rate": None,
    "amt_business_receipts_limit": None,
    "amt_exemption": None,
    "amt_exemption_reduction_start": None,
    "amt_exemption_reduction_rate": None,
    "amt_exemption_gone_at": None,
    "amt_child_exemption_base": None,
    "amt_rate": None,
}

PENDING_TRANSCRIPTION: dict[str, str] = {
    "amt_medical_agi_rate": "Schedule P (540) check, issue #48",
    "amt_business_receipts_limit": "Schedule P (540) check, issue #48",
    "amt_exemption": "Schedule P (540) check, issue #48",
    "amt_exemption_reduction_start": "Schedule P (540) check, issue #48",
    "amt_exemption_reduction_rate": "Schedule P (540) check, issue #48",
    "amt_exemption_gone_at": "Schedule P (540) check, issue #48",
    "amt_child_exemption_base": "Schedule P (540) check, issue #48",
    "amt_rate": "Schedule P (540) check, issue #48",
}
