"""PDF field mapping for IRS Form 1040.

Maps computed result keys to the PDF form field names in the IRS's
fillable f1040.pdf. Field names are opaque (f1_47, f2_07, etc.) so this
mapping was built by filling each field with its name and visually
identifying which 1040 line it corresponds to.

Field names use the full path format:
    topmostSubform[0].Page1[0].f1_47[0]

LINE 24'S COMPUTE KEY WAS RENAMED, DELIBERATELY: `total_tax_liability` ->
`tax_liability_line24`. Both names existed at once and named the same quantity
— 1040 line 24, total tax — `total_tax_liability` here in the PDF mapping and
`tax_liability_line24` as the F1040 workbook-harvest OUTPUT key
(`mappings/f1040.py`, <- the `Tot_Tax` named range) and as `forms/f4868.py`'s
`_LINE_24_KEY`. A duplicate pair naming one quantity is how one name regrows
two meanings; the sibling key `total_tax_line16` was retired in this same unit
for exactly that shape, so minting a fresh instance of it here would have been
indefensible. `tax_liability_line24` is the survivor because it is the name the
harvest, `forms/f4868.py` and `tests/invariants.py` already use. THIS WAS
DECIDED, NOT OVERLOOKED.

Line 24 also printed blank on every emitted 1040 — but scope WHY, because the
unqualified version of that sentence is false. The NATIVE path had no line-24
producer of any kind. The WORKBOOK path DID: `mappings/f1040.py` has harvested
`tax_liability_line24` <- `Tot_Tax` since Form 4868 line 4 was fixed. Its box
was blank for a different reason — the PDF mapping keyed on the OTHER name, so
the harvested value had nothing to flow into. The rename above fixes the
workbook path's blank by itself; `get_derivations` below is what supplies the
missing native producer, and it also serves the workbook path so both go
through one function. See its docstring for where the value comes from and why
it is a derivation rather than a new spine output key.
"""

from collections.abc import Callable, Mapping

from tenforty.forms.f4868 import total_tax_liability_line_24
from tenforty.mappings.registry import PdfFormMapping


def _derive_line_32c(values: Mapping[str, object]) -> object:
    """2026 line 32c, "Subtract line 32b from line 32a". Line 32b is blank
    (tenforty has no Schedule 3-A), so this is 32a, and blank when 32a is."""
    return values.get("total_other_payments")


def _derive_line_24(values: Mapping[str, object]) -> object:
    """1040 line 24 for the derivation table below. A named adapter, not a
    bare reference to `total_tax_liability_line_24`, for one reason: the
    derivation contract `filing/pdf.py::PdfFiller.resolve_fields` declares is
    `Callable[[Mapping[str, object]], object]`, while the callee annotates its
    parameter `dict`. A `Mapping` is not a `dict`, so passing the callee
    straight through would have been a real (if currently inert — no type
    checker is configured, and every live caller passes a dict) annotation
    mismatch. Materializing a dict here makes the declared type honest without
    editing `forms/f4868.py`, and keeps ONE implementation of the arithmetic.
    """
    return total_tax_liability_line_24(dict(values))


# Checkbox on-states, year-keyed (probe-verified against each year's committed
# f1040.pdf). The filing-status tokens are NOT positional from 2023 on: the
# 2023/2024 templates number their five boxes in a different order than they
# sit on the page (HOH is /2), so the token table is per-year data, never a
# formula. Each box is its own /Btn field; "off" is written for the unchosen.

_CHECKBOX_STATES_BY_YEAR: dict[int, dict[str, str]] = {
    2021: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/2",
        "filing_status_mfs": "/3",
        "filing_status_hoh": "/4",
        "filing_status_qss": "/5",
        "sch_d_not_required": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "third_party_designee_no": "/2",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
    },
    2022: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/2",
        "filing_status_mfs": "/3",
        "filing_status_hoh": "/4",
        "filing_status_qss": "/5",
        "sch_d_not_required": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "third_party_designee_no": "/2",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
    },
    2023: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/3",
        "filing_status_mfs": "/4",
        "filing_status_hoh": "/2",
        "filing_status_qss": "/5",
        "sch_d_not_required": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "third_party_designee_no": "/2",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
    },
    2024: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/3",
        "filing_status_mfs": "/4",
        "filing_status_hoh": "/2",
        "filing_status_qss": "/5",
        "sch_d_not_required": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "third_party_designee_no": "/2",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
    },
    2025: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/2",
        "filing_status_mfs": "/3",
        "filing_status_hoh": "/4",
        "filing_status_qss": "/5",
        "sch_d_not_required": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "third_party_designee_no": "/2",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
        "hoh_lived_apart_from_spouse": "/1",
    },
    2026: {
        "filing_status_single": "/1",
        "filing_status_mfj": "/2",
        "filing_status_mfs": "/3",
        "filing_status_hoh": "/4",
        "filing_status_qss": "/5",
        "hoh_lived_apart_from_spouse": "/1",
        "digital_assets_yes": "/1",
        "digital_assets_no": "/2",
        "us_work_authorized_yes": "/1",
        "us_work_authorized_no": "/2",
        "spouse_us_work_authorized_yes": "/1",
        "spouse_us_work_authorized_no": "/2",
        "sch_d_not_required": "/1",
        "age_taxpayer_born_before": "/1",
        "age_spouse_born_before": "/1",
        "eic_declined": "/1",
        "refund_account_type_checking": "/1",
        "refund_account_type_savings": "/2",
        "third_party_designee_no": "/2",
    },
}


class Pdf1040(PdfFormMapping[dict[str, str]]):
    """PDF field mapping for IRS Form 1040."""

    _FORM_NAME = "Form 1040"

    _MAPPINGS: dict[int, dict[str, str]] = {
        2021: {
            # Built by a fresh air-gapped marker-probe of the 2021 template
            # (pdfs/federal/2021/f1040.probe.pdf): every field stamped with its
            # own name, rendered, and each placement read against the printed
            # 2021 line labels — then render-verified by the controller's
            # verifier (all 57 keys land on the 2021 template, no collisions).
            # The 2021 layout is NOT a 2022 field-name renumbering you can
            # inherit — the whole income block (lines 1-11) nests in
            # Lines1-11_ReadOrder[0], and 2021 has a SINGLE line-1 wages box
            # (f1_28) with NO 1a-1z sub-lines (those were added in 2022). Per
            # team-lead ruling, `wages` (= ΣW-2 box 1) maps to that single box.
            #
            # DELIBERATELY UNMAPPED (2021): compute-DEAD (no forms/ module emits
            # these; the spine emits only 'wages' = ΣW-2 box1) AND the 2021 form
            # lacks the 1a-1z sub-lines (single line-1 box). Mapping
            # total_w2_income would print line 1 blank. The merged-year
            # 1z-blank/dead-sub-line hygiene is a separate queued follow-up.
            #   total_w2_income, household_employee_income, tip_income,
            #   medicaid_waiver, dependent_care_benefits, adoption_benefits,
            #   form_8919_wages, other_earned_income
            #
            # NOT MAPPED (on template, intentionally): line 12b charitable
            # non-itemizer (StandardDeductionBubble f1_45) — owned by the
            # small-channels workstream, wire after it merges (follow-up); line
            # 30 Recovery Rebate Credit (f2_21) — out of spine scope; line 27c
            # prior-year earned income (f2_18) — out of scope.

            # === Page 1: Header ===
            "first_name": "topmostSubform[0].Page1[0].f1_02[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_03[0]",
            "ssn": "topmostSubform[0].Page1[0].YourSocial[0].f1_04[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_05[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_06[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].SpousesSocial[0].f1_07[0]",
            "address": "topmostSubform[0].Page1[0].Address[0].f1_08[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address[0].f1_09[0]",
            "city": "topmostSubform[0].Page1[0].Address[0].f1_10[0]",
            "state": "topmostSubform[0].Page1[0].Address[0].f1_11[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address[0].f1_12[0]",
            # Checkboxes (key -> /Btn field; on-tokens in _CHECKBOX_STATES_BY_YEAR).
            "filing_status_single": "topmostSubform[0].Page1[0].FilingStatus[0].c1_01[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].FilingStatus[0].c1_01[1]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].FilingStatus[0].c1_01[2]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].FilingStatus[0].c1_01[3]",
            "filing_status_qss": "topmostSubform[0].Page1[0].FilingStatus[0].c1_01[4]",
            "sch_d_not_required": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].c1_21[0]",
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_04[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_04[1]",
            # Third party designee "No" (page 2; Yes is /1 at [0], No /2 at [1]).
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_7[1]",
            # Age boxes (page 1 Age/Blindness row): marker-probed per year on this
            # template -- each its own /Btn, on-token /1. The blind boxes
            # (c1_09[0] / c1_11[0]) stay unmapped: no input exists for blindness.
            "age_taxpayer_born_before": "topmostSubform[0].Page1[0].c1_08[0]",
            "age_spouse_born_before": "topmostSubform[0].Page1[0].c1_10[0]",
            # HoH child-name line ("If you checked the HOH or QW box, enter
            # the child's name if the qualifying person is a child but not
            # your dependent"). Geometry, 2021 template: widget [252,690,576,
            # 702] right of the printed "dependent" (x 200.7-238.7, y 692.6-
            # 701.9), same row. One line shared with the MFS spouse name
            # (no MFS key maps it); emitted only for HoH.
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].FilingStatus[0].f1_01[0]",

            # === Page 1: Income (Lines 1-11) — all nest in Lines1-11_ReadOrder[0] ===
            # Line 1: Wages, salaries, tips — SINGLE box in 2021 (no 1a-1z).
            "wages": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_28[0]",
            # Line 2a: Tax-exempt interest
            "tax_exempt_interest": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_29[0]",
            # Line 2b: Taxable interest
            "taxable_interest": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_30[0]",
            # Line 3a: Qualified dividends
            "qualified_dividends": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_31[0]",
            # Line 3b: Ordinary dividends
            "ordinary_dividends": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_32[0]",
            # Line 4a: IRA distributions
            "ira_distributions": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_33[0]",
            # Line 4b: IRA taxable amount
            "ira_taxable": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_34[0]",
            # Line 5a: Pensions and annuities
            "pensions": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_35[0]",
            # Line 5b: Pensions taxable amount
            "pensions_taxable": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_36[0]",
            # Line 6a: Social security benefits
            "social_security": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_37[0]",
            # Line 6b: Social security taxable amount
            "social_security_taxable": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_38[0]",
            # Line 7: Capital gain or (loss)
            "capital_gain_loss": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_39[0]",
            # Line 8: Additional income from Schedule 1, line 10 (full Sch 1
            # line-10 total — see the 2023 note below on the footing fix).
            "sch_1_line_10": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_40[0]",
            # Line 9: Total income
            "total_income": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_41[0]",
            # Line 10: Adjustments to income from Schedule 1, line 26
            "adjustments": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_42[0]",
            # Line 11: Adjusted gross income
            "agi": "topmostSubform[0].Page1[0].Lines1-11_ReadOrder[0].f1_43[0]",

            # === Page 1: Deduction & taxable income (Lines 12-15) ===
            # Line 12a: deduction actually applied — nests in StandardDeductionBubble.
            "applied_deduction": "topmostSubform[0].Page1[0].StandardDeductionBubble[0].f1_44[0]",
            # Line 12b: above-the-line cash-charitable deduction for
            # non-itemizers (CARES §2204 / CAA 2021 §212). f1_45 nests in
            # StandardDeductionBubble alongside 12a (f1_44).
            "charitable_nonitemizer": "topmostSubform[0].Page1[0].StandardDeductionBubble[0].f1_45[0]",
            # Line 12c: 12a + 12b. Equals the spine's `total_deductions`
            # (12a std/itemized + 12b charitable, by construction) — NOT the
            # same as line 14, except when line 13 (QBI) is 0.
            "total_deductions": "topmostSubform[0].Page1[0].StandardDeductionBubble[0].f1_46[0]",
            # Line 13: Qualified business income deduction (single line, 2021)
            "qbi_deduction": "topmostSubform[0].Page1[0].f1_47[0]",
            # Line 14: Add lines 12c and 13 = deduction (12c) + QBI (13).
            # `total_deductions` above is 12c ONLY (excludes QBI) — use the
            # spine's dedicated `deductions_plus_qbi` key here instead.
            "deductions_plus_qbi": "topmostSubform[0].Page1[0].f1_48[0]",
            # Line 15: Taxable income (line 11 minus line 14)
            "taxable_income": "topmostSubform[0].Page1[0].f1_49[0]",

            # === Page 2: Tax and Credits (Lines 16-24) ===
            # f2_01 is the line-16 "from Form 8814/4972/…" checkbox amount.
            # Line 16: Tax
            "total_tax": "topmostSubform[0].Page2[0].f2_02[0]",
            # Line 17: Amount from Schedule 2, line 3
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_03[0]",
            # Line 18: Add lines 16 and 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_04[0]",
            # Line 19: Child tax credit / credit for other dependents
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_05[0]",
            # Line 20: Amount from Schedule 3, line 8
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_06[0]",
            # Line 21: Add lines 19 and 20
            "total_credits": "topmostSubform[0].Page2[0].f2_07[0]",
            # Line 22: Subtract line 21 from line 18
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_08[0]",
            # Line 23: Other taxes from Schedule 2, line 21
            "other_taxes": "topmostSubform[0].Page2[0].f2_09[0]",
            # Line 24: Total tax (add lines 22 and 23). Key renamed from
            # `total_tax_liability` — see the module docstring.
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_10[0]",

            # === Page 2: Payments (Lines 25-33) ===
            # Line 25a: Federal income tax withheld from W-2
            "federal_withheld_w2": "topmostSubform[0].Page2[0].f2_11[0]",
            # Line 25b: Federal income tax withheld from 1099
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_12[0]",
            # Line 25c: Other forms (see instructions)
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_13[0]",
            # Line 25d: Total (add 25a through 25c)
            "federal_withheld": "topmostSubform[0].Page2[0].f2_14[0]",
            # Line 26: Estimated tax payments (2021 est. + 2020 applied)
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_15[0]",
            # Line 27a: Earned income credit (EIC)
            "eic": "topmostSubform[0].Page2[0].f2_16[0]",
            # Line 27b: Nontaxable combat pay election (2021 EIC lookback)
            "combat_pay_election": "topmostSubform[0].Page2[0].f2_17[0]",
            # f2_18 is line 27c prior-year earned income (not mapped).
            # Line 28: Additional child tax credit from Schedule 8812
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_19[0]",
            # Line 29: American opportunity credit from Form 8863
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_20[0]",
            # f2_21 is line 30 Recovery Rebate Credit (not mapped).
            # Line 31: Amount from Schedule 3, line 13
            "schedule3_payments": "topmostSubform[0].Page2[0].f2_22[0]",
            # Line 32: Total other payments and refundable credits
            "total_other_payments": "topmostSubform[0].Page2[0].f2_23[0]",
            # Line 33: Total payments (add lines 25d, 26, and 32)
            "total_payments": "topmostSubform[0].Page2[0].f2_24[0]",

            # === Page 2: Refund / Amount You Owe (Lines 34-38) ===
            # Line 34: Overpaid (if line 33 > line 24)
            "overpaid": "topmostSubform[0].Page2[0].f2_25[0]",
            # Line 35a: Amount of line 34 you want refunded to you
            "refund": "topmostSubform[0].Page2[0].f2_26[0]",
            # Lines 35b-35d: direct deposit. Filled only when the scenario
            # states it AND line 35a shows a refund (orchestrator).
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_27[0]",
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_06[0]",
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_06[1]",
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_28[0]",
            # Line 36: Applied to next year (2022) estimated tax
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_29[0]",
            # Line 37: Amount you owe (if line 24 > line 33)
            "amount_owed": "topmostSubform[0].Page2[0].f2_30[0]",
            # Line 38: Estimated tax penalty
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_31[0]",
        },
        2022: {
            # Built by marker-probe: every field on the 2022 template was
            # stamped with its own name (scripts/probe_pdf_fields.py), rendered
            # (pdfs/federal/2022/f1040.probe.pdf), and each marker read against
            # the printed 2022 line labels on BOTH pages. 2022 shares 2023's
            # structural layout (lines 11-15 on page 1; page 2 starts at line
            # 16), but the field NAMES renumber in two uniform blocks relative
            # to 2023 — the renumbering trap: a diff/inherit would silently
            # mis-map, so every path below was read from the render, then its
            # full container path resolved against the 2022 template inventory.
            #   * Header block: 2023 f1_04..f1_14 -> 2022 f1_02..f1_12 (-2).
            #     Also different containers: SSNs nest in YourSocial[0] /
            #     SpousesSocial[0], and the address block is Address[0] (2023
            #     used a flat SSN and Address_ReadOrder[0]).
            #   * Income block: 2023 f1_31..f1_59 -> 2022 f1_28..f1_56 (-3).
            #     Lines 4a-11 nest in Lines4a-11_ReadOrder[0] (note the plural,
            #     vs 2023's Line4a-11_ReadOrder[0]); line 12 nests in
            #     StandardDeductionBubble[0]; lines 13-15 are flat on Page1.
            #   * Page 2 (lines 16-38) is byte-identical to 2023 (same field
            #     names, same positions — render-confirmed line by line).

            # === Page 1: Header ===
            "first_name": "topmostSubform[0].Page1[0].f1_02[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_03[0]",
            "ssn": "topmostSubform[0].Page1[0].YourSocial[0].f1_04[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_05[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_06[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].SpousesSocial[0].f1_07[0]",
            # Address fields live inside Address[0] in 2022.
            "address": "topmostSubform[0].Page1[0].Address[0].f1_08[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address[0].f1_09[0]",
            "city": "topmostSubform[0].Page1[0].Address[0].f1_10[0]",
            "state": "topmostSubform[0].Page1[0].Address[0].f1_11[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address[0].f1_12[0]",
            # Checkboxes (key -> /Btn field; on-tokens in _CHECKBOX_STATES_BY_YEAR).
            "filing_status_single": "topmostSubform[0].Page1[0].c1_01[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].c1_01[1]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].c1_01[2]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].c1_01[3]",
            "filing_status_qss": "topmostSubform[0].Page1[0].c1_01[4]",
            "sch_d_not_required": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].c1_22[0]",
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_04[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_04[1]",
            # Third party designee "No" (page 2; Yes is /1 at [0], No /2 at [1]).
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_06[1]",
            # Age boxes (page 1 Age/Blindness row): marker-probed per year on this
            # template -- each its own /Btn, on-token /1. The blind boxes
            # (c1_09[0] / c1_11[0]) stay unmapped: no input exists for blindness.
            "age_taxpayer_born_before": "topmostSubform[0].Page1[0].c1_08[0]",
            "age_spouse_born_before": "topmostSubform[0].Page1[0].c1_10[0]",
            # HoH child-name line. Geometry, 2022 template: widget [244.8,
            # 684,576,696] right of the printed "dependent:" (x 199.9-239.9,
            # y 686.6-695.9), same row; shared with the MFS spouse name (no
            # MFS key maps it); emitted only for HoH.
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].f1_01[0]",

            # === Page 1: Income (Lines 1-11) ===
            # Lines 1a-3b sit directly on Page1 at f1_28-f1_41.
            # Line 1a: Wages, salaries, tips (W-2 box 1)
            "wages": "topmostSubform[0].Page1[0].f1_28[0]",
            # Lines 1b-1h (f1_29-f1_35 — household_employee_income,
            # tip_income, medicaid_waiver, dependent_care_benefits,
            # adoption_benefits, form_8919_wages, other_earned_income):
            # DELIBERATELY UNMAPPED — compute-dead (no forms/ module emits
            # any of these; W-2 box-1 is the only modeled line-1 component).
            # Retired to kill the trust-the-name failure class that let a
            # dead `total_w2_income` mapping print line 1z blank.
            # Line 1i: Nontaxable combat pay election
            "combat_pay_election": "topmostSubform[0].Page1[0].f1_36[0]",
            # Line 1z: Total of 1a through 1h
            "total_w2_income": "topmostSubform[0].Page1[0].f1_37[0]",
            # Line 2a: Tax-exempt interest
            "tax_exempt_interest": "topmostSubform[0].Page1[0].f1_38[0]",
            # Line 2b: Taxable interest
            "taxable_interest": "topmostSubform[0].Page1[0].f1_39[0]",
            # Line 3a: Qualified dividends
            "qualified_dividends": "topmostSubform[0].Page1[0].f1_40[0]",
            # Line 3b: Ordinary dividends
            "ordinary_dividends": "topmostSubform[0].Page1[0].f1_41[0]",

            # Lines 4a-11 live inside Lines4a-11_ReadOrder[0] (plural in 2022).
            # Line 4a: IRA distributions
            "ira_distributions": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_42[0]",
            # Line 4b: IRA taxable amount
            "ira_taxable": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_43[0]",
            # Line 5a: Pensions and annuities
            "pensions": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_44[0]",
            # Line 5b: Pensions taxable amount
            "pensions_taxable": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_45[0]",
            # Line 6a: Social security benefits
            "social_security": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_46[0]",
            # Line 6b: Social security taxable amount
            "social_security_taxable": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_47[0]",
            # Line 7: Capital gain or (loss)
            "capital_gain_loss": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_48[0]",
            # Line 8: Additional income from Schedule 1, line 10 (full Sch 1
            # line-10 total — see the 2023 note below on the footing fix).
            "sch_1_line_10": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_49[0]",
            # Line 9: Total income
            "total_income": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_50[0]",
            # Line 10: Adjustments to income from Schedule 1, line 26
            "adjustments": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_51[0]",
            # Line 11: Adjusted gross income
            "agi": "topmostSubform[0].Page1[0].Lines4a-11_ReadOrder[0].f1_52[0]",

            # === Page 1: Deduction & taxable income (Lines 12-15) ===
            # Line 12: deduction actually applied — nests in StandardDeductionBubble.
            "applied_deduction": "topmostSubform[0].Page1[0].StandardDeductionBubble[0].f1_53[0]",
            # Line 13: Qualified business income deduction (single line, 2022)
            "qbi_deduction": "topmostSubform[0].Page1[0].f1_54[0]",
            # Line 14: Add lines 12 and 13 = deduction (line 12) + QBI (13).
            # `total_deductions` is line 12 ONLY (excludes QBI) — 2022-2025
            # print it via line 12 (`applied_deduction`, mapped above); line
            # 14 uses the spine's dedicated `deductions_plus_qbi` key here.
            "deductions_plus_qbi": "topmostSubform[0].Page1[0].f1_55[0]",
            # Line 15: Taxable income (line 11 minus line 14)
            "taxable_income": "topmostSubform[0].Page1[0].f1_56[0]",

            # === Page 2: Tax and Credits (Lines 16-24) — identical to 2023 ===
            # f2_01 is the line-16 "from Form 8814/4972/…" checkbox amount.
            # Line 16: Tax
            "total_tax": "topmostSubform[0].Page2[0].f2_02[0]",
            # Line 17: Amount from Schedule 2, line 3
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_03[0]",
            # Line 18: Add lines 16 and 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_04[0]",
            # Line 19: Child tax credit / credit for other dependents
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_05[0]",
            # Line 20: Amount from Schedule 3, line 8
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_06[0]",
            # Line 21: Add lines 19 and 20
            "total_credits": "topmostSubform[0].Page2[0].f2_07[0]",
            # Line 22: Subtract line 21 from line 18
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_08[0]",
            # Line 23: Other taxes from Schedule 2, line 21
            "other_taxes": "topmostSubform[0].Page2[0].f2_09[0]",
            # Line 24: Total tax (add lines 22 and 23). Key renamed from
            # `total_tax_liability` — see the module docstring.
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_10[0]",

            # === Page 2: Payments (Lines 25-33) ===
            # Line 25a: Federal income tax withheld from W-2
            "federal_withheld_w2": "topmostSubform[0].Page2[0].f2_11[0]",
            # Line 25b: Federal income tax withheld from 1099
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_12[0]",
            # Line 25c: Other forms (see instructions)
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_13[0]",
            # Line 25d: Total (add 25a through 25c)
            "federal_withheld": "topmostSubform[0].Page2[0].f2_14[0]",
            # Line 26: Estimated tax payments (2022 est. + 2021 applied)
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_15[0]",
            # Line 27: Earned income credit (EIC)
            "eic": "topmostSubform[0].Page2[0].f2_16[0]",
            # Line 28: Additional child tax credit from Schedule 8812
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_17[0]",
            # Line 29: American opportunity credit from Form 8863
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_18[0]",
            # Line 30: Reserved for future use (f2_19, not mapped)
            # Line 31: Amount from Schedule 3, line 15
            "schedule3_payments": "topmostSubform[0].Page2[0].f2_20[0]",
            # Line 32: Total other payments and refundable credits
            "total_other_payments": "topmostSubform[0].Page2[0].f2_21[0]",
            # Line 33: Total payments (add lines 25d, 26, and 32)
            "total_payments": "topmostSubform[0].Page2[0].f2_22[0]",

            # === Page 2: Refund / Amount You Owe (Lines 34-38) ===
            # Line 34: Overpaid (if line 33 > line 24)
            "overpaid": "topmostSubform[0].Page2[0].f2_23[0]",
            # Line 35a: Amount of line 34 you want refunded to you
            "refund": "topmostSubform[0].Page2[0].f2_24[0]",
            # Lines 35b-35d: direct deposit. Filled only when the scenario
            # states it AND line 35a shows a refund (orchestrator).
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_25[0]",
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_05[0]",
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_05[1]",
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_26[0]",
            # Line 36: Applied to next year (2023) estimated tax
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_27[0]",
            # Line 37: Amount you owe (if line 24 > line 33)
            "amount_owed": "topmostSubform[0].Page2[0].f2_28[0]",
            # Line 38: Estimated tax penalty
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_29[0]",
        },
        2023: {
            # Built by marker-probe: every field on the 2023 template was
            # stamped with its own field name (scripts/probe_pdf_fields.py),
            # rendered (pdfs/federal/2023/f1040.probe.pdf), and each marker
            # read against the printed 2023 line labels. The 2023 layout
            # differs structurally from 2024 — NOT a field-name renumbering
            # you can inherit:
            #   * Lines 11–15 (AGI, deduction, QBI, total ded., taxable
            #     income) sit on PAGE 1 (f1_55–f1_59); 2024 moved 11b–15 to
            #     page 2. So there is no `agi_page2` on 2023, and page 2
            #     starts at line 16.
            #   * The 1a–1z block has one fewer field (no line-1h "type"
            #     text field), so income f-numbers run f1_31–f1_44 flat.
            #   * Line 13 is a single QBI line (no 13a/13b Schedule 1-A
            #     split → no `additional_deductions`).
            #   * Line 7 has no 7b "child's capital gain" amount field, and
            #     line 5c is a checkbox (no `pensions_other_explanation`
            #     text field). These 2024-only keys are omitted; the filler
            #     simply skips result keys with no field on this year's form.
            #   * State/ZIP are Address_ReadOrder f1_13/f1_14 (2024 used
            #     f1_16/f1_17 — the foreign-address fields reorder).

            # === Page 1: Header ===
            "first_name": "topmostSubform[0].Page1[0].f1_04[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_05[0]",
            "ssn": "topmostSubform[0].Page1[0].f1_06[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_07[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_08[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].f1_09[0]",
            # Address fields live inside Address_ReadOrder in 2023.
            "address": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_10[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_11[0]",
            "city": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_12[0]",
            "state": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_13[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_14[0]",
            # Checkboxes (key -> /Btn field; on-tokens in _CHECKBOX_STATES_BY_YEAR).
            "filing_status_single": "topmostSubform[0].Page1[0].c1_3[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].c1_3[2]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].c1_3[3]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].c1_3[1]",
            "filing_status_qss": "topmostSubform[0].Page1[0].c1_3[4]",
            "sch_d_not_required": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].c1_22[0]",
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_4[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_4[1]",
            # Third party designee "No" (page 2; Yes is /1 at [0], No /2 at [1]).
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_6[1]",
            # Age boxes (page 1 Age/Blindness row): marker-probed per year on this
            # template -- each its own /Btn, on-token /1. The blind boxes
            # (c1_9[0] / c1_11[0]) stay unmapped: no input exists for blindness.
            "age_taxpayer_born_before": "topmostSubform[0].Page1[0].c1_8[0]",
            "age_spouse_born_before": "topmostSubform[0].Page1[0].c1_10[0]",
            # HoH child-name line. Geometry, 2023 template: widget [288,534,
            # 568.8,546] right of the printed "dependent:" (x 243.6-284.4,
            # y 535.6-544.9), same row.
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].f1_18[0]",

            # === Page 1: Income (Lines 1-11) ===
            # Lines 1a–3b sit directly on Page1 at f1_31–f1_44.
            # Line 1a: Wages, salaries, tips (W-2 box 1)
            "wages": "topmostSubform[0].Page1[0].f1_31[0]",
            # Lines 1b-1h (f1_32-f1_38 — household_employee_income,
            # tip_income, medicaid_waiver, dependent_care_benefits,
            # adoption_benefits, form_8919_wages, other_earned_income):
            # DELIBERATELY UNMAPPED — compute-dead (no forms/ module emits
            # any of these; W-2 box-1 is the only modeled line-1 component).
            # Retired to kill the trust-the-name failure class that let a
            # dead `total_w2_income` mapping print line 1z blank.
            # Line 1i: Nontaxable combat pay election
            "combat_pay_election": "topmostSubform[0].Page1[0].f1_39[0]",
            # Line 1z: Total of 1a through 1h
            "total_w2_income": "topmostSubform[0].Page1[0].f1_40[0]",
            # Line 2a: Tax-exempt interest
            "tax_exempt_interest": "topmostSubform[0].Page1[0].f1_41[0]",
            # Line 2b: Taxable interest
            "taxable_interest": "topmostSubform[0].Page1[0].f1_42[0]",
            # Line 3a: Qualified dividends
            "qualified_dividends": "topmostSubform[0].Page1[0].f1_43[0]",
            # Line 3b: Ordinary dividends
            "ordinary_dividends": "topmostSubform[0].Page1[0].f1_44[0]",

            # Lines 4a-11 live inside Line4a-11_ReadOrder[0].
            # Line 4a: IRA distributions
            "ira_distributions": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_45[0]",
            # Line 4b: IRA taxable amount
            "ira_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_46[0]",
            # Line 5a: Pensions and annuities
            "pensions": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_47[0]",
            # Line 5b: Pensions taxable amount
            "pensions_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_48[0]",
            # Line 6a: Social security benefits
            "social_security": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_49[0]",
            # Line 6b: Social security taxable amount
            "social_security_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_50[0]",
            # Line 7: Capital gain or (loss)
            "capital_gain_loss": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_51[0]",
            # Line 8: Additional income from Schedule 1, line 10. Sources the
            # FULL Schedule 1 line-10 total (`sch_1_line_10`), not the
            # rental-only `other_income` key — otherwise line 8 understates
            # additional income (e.g. omits 1099-G unemployment) and the return
            # fails to foot against line 9 / the attached Schedule 1.
            "sch_1_line_10": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_52[0]",
            # Line 9: Total income
            "total_income": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_53[0]",
            # Line 10: Adjustments to income from Schedule 1, line 26
            "adjustments": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_54[0]",
            # Line 11: Adjusted gross income
            "agi": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_55[0]",

            # === Page 1: Deduction & taxable income (Lines 12-15) ===
            # These are on PAGE 1 in 2023 (f1_56–f1_59), directly on Page1.
            # Line 12: Standard deduction OR itemized deductions — the
            # deduction actually applied (reads `applied_deduction`).
            "applied_deduction": "topmostSubform[0].Page1[0].f1_56[0]",
            # Line 13: Qualified business income deduction (single line, 2023)
            "qbi_deduction": "topmostSubform[0].Page1[0].f1_57[0]",
            # Line 14: Add lines 12 and 13 = deduction (line 12) + QBI (13).
            # `total_deductions` is line 12 ONLY (excludes QBI) — 2022-2025
            # print it via line 12 (`applied_deduction`, mapped above); line
            # 14 uses the spine's dedicated `deductions_plus_qbi` key here.
            "deductions_plus_qbi": "topmostSubform[0].Page1[0].f1_58[0]",
            # Line 15: Taxable income (line 11 minus line 14)
            "taxable_income": "topmostSubform[0].Page1[0].f1_59[0]",

            # === Page 2: Tax and Credits (Lines 16-24) ===
            # Page 2 starts at line 16 in 2023 (no line 11b-15 repeat).
            # f2_01 is the line-16 "from Form 8814/4972/…" checkbox amount.
            # Line 16: Tax
            "total_tax": "topmostSubform[0].Page2[0].f2_02[0]",
            # Line 17: Amount from Schedule 2, line 3
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_03[0]",
            # Line 18: Add lines 16 and 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_04[0]",
            # Line 19: Child tax credit / credit for other dependents
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_05[0]",
            # Line 20: Amount from Schedule 3, line 8
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_06[0]",
            # Line 21: Add lines 19 and 20
            "total_credits": "topmostSubform[0].Page2[0].f2_07[0]",
            # Line 22: Subtract line 21 from line 18
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_08[0]",
            # Line 23: Other taxes from Schedule 2, line 21
            "other_taxes": "topmostSubform[0].Page2[0].f2_09[0]",
            # Line 24: Total tax (add lines 22 and 23). Key renamed from
            # `total_tax_liability` — see the module docstring.
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_10[0]",

            # === Page 2: Payments (Lines 25-33) ===
            # Line 25a: Federal income tax withheld from W-2
            "federal_withheld_w2": "topmostSubform[0].Page2[0].f2_11[0]",
            # Line 25b: Federal income tax withheld from 1099
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_12[0]",
            # Line 25c: Other forms (see instructions)
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_13[0]",
            # Line 25d: Total (add 25a through 25c)
            "federal_withheld": "topmostSubform[0].Page2[0].f2_14[0]",
            # Line 26: Estimated tax payments (2023 est. + 2022 applied)
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_15[0]",
            # Line 27: Earned income credit (EIC)
            "eic": "topmostSubform[0].Page2[0].f2_16[0]",
            # Line 28: Additional child tax credit from Schedule 8812
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_17[0]",
            # Line 29: American opportunity credit from Form 8863
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_18[0]",
            # Line 30: Reserved for future use (f2_19, not mapped)
            # Line 31: Amount from Schedule 3, line 15
            "schedule3_payments": "topmostSubform[0].Page2[0].f2_20[0]",
            # Line 32: Total other payments and refundable credits
            "total_other_payments": "topmostSubform[0].Page2[0].f2_21[0]",
            # Line 33: Total payments (add lines 25d, 26, and 32)
            "total_payments": "topmostSubform[0].Page2[0].f2_22[0]",

            # === Page 2: Refund / Amount You Owe (Lines 34-38) ===
            # Line 34: Overpaid (if line 33 > line 24)
            "overpaid": "topmostSubform[0].Page2[0].f2_23[0]",
            # Line 35a: Amount of line 34 you want refunded to you
            "refund": "topmostSubform[0].Page2[0].f2_24[0]",
            # Lines 35b-35d: direct deposit. Filled only when the scenario
            # states it AND line 35a shows a refund (orchestrator).
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_25[0]",
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_5[0]",
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_5[1]",
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_26[0]",
            # Line 36: Applied to next year (2024) estimated tax
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_27[0]",
            # Line 37: Amount you owe (if line 24 > line 33)
            "amount_owed": "topmostSubform[0].Page2[0].f2_28[0]",
            # Line 38: Estimated tax penalty
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_29[0]",
        },
        2024: {
            # Built by marker-probe: every text field on the 2024 template was
            # stamped with its own field name (scripts/probe_pdf_fields.py),
            # rendered, and each marker read against the printed 2024 line
            # labels via `pdftotext -layout`. The prior 2024 block was authored
            # against the 2025 form's field layout (2025 added a page-2 AGI
            # repeat "11b", a line-13b additional-deductions split, and a
            # refundable line-30 adoption credit — all of which shift 2025's
            # field numbers). The 2024 form has NONE of those: it uses the
            # pre-2025 structure, structurally identical to 2023 —
            #   * Lines 11–15 (AGI, deduction, QBI, add-12+13, taxable income)
            #     sit on PAGE 1 (f1_56–f1_60), NOT page 2. There is no
            #     `agi_page2`; page 2 starts at line 16.
            #   * Line 13 is a single QBI line (no 13a/13b split → no
            #     `additional_deductions`).
            #   * Line 30 is "Reserved for future use" (no refundable adoption
            #     credit → no `adoption_credit_8839`).
            # 2024 differs from 2023 ONLY by a +1 shift of the page-1 income
            # f-numbers (2024 added the line-1h "Other earned income" amount
            # field f1_39). Page-2 f-numbers are IDENTICAL to 2023.

            # === Page 1: Header ===
            "first_name": "topmostSubform[0].Page1[0].f1_04[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_05[0]",
            "ssn": "topmostSubform[0].Page1[0].f1_06[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_07[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_08[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].f1_09[0]",
            # Address fields live inside Address_ReadOrder in 2024.
            "address": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_10[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_11[0]",
            "city": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_12[0]",
            # State/ZIP are Address_ReadOrder f1_13/f1_14; f1_16/f1_17 are the
            # foreign province/postal fields (the prior block wrote state/ZIP
            # into those foreign-address boxes).
            "state": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_13[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_14[0]",
            # Checkboxes (key -> /Btn field; on-tokens in _CHECKBOX_STATES_BY_YEAR).
            "filing_status_single": "topmostSubform[0].Page1[0].FilingStatus_ReadOrder[0].c1_3[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].FilingStatus_ReadOrder[0].c1_3[1]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].FilingStatus_ReadOrder[0].c1_3[2]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].c1_3[0]",
            "filing_status_qss": "topmostSubform[0].Page1[0].c1_3[1]",
            "sch_d_not_required": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].c1_23[0]",
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_5[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_5[1]",
            # Third party designee "No" (page 2; Yes is /1 at [0], No /2 at [1]).
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_6[1]",
            # Age boxes (page 1 Age/Blindness row): marker-probed per year on this
            # template -- each its own /Btn, on-token /1. The blind boxes
            # (c1_10[0] / c1_12[0]) stay unmapped: no input exists for blindness.
            "age_taxpayer_born_before": "topmostSubform[0].Page1[0].c1_9[0]",
            "age_spouse_born_before": "topmostSubform[0].Page1[0].c1_11[0]",
            # HoH child-name line. Geometry, 2024 template: widget [288,534,
            # 568.8,546] right of the printed "dependent:" (x 244.6-285.4,
            # y 536.6-545.9), same row. NOT f1_01: on 2024 that is the
            # tax-year "beginning" field at the top of the page.
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].f1_18[0]",

            # === Page 1: Income (Lines 1-11) ===
            # Lines 1a–3b sit directly on Page1 at f1_32–f1_45.
            # Line 1a: Wages, salaries, tips (W-2 box 1)
            "wages": "topmostSubform[0].Page1[0].f1_32[0]",
            # Lines 1b-1h (f1_33-f1_39 — household_employee_income,
            # tip_income, medicaid_waiver, dependent_care_benefits,
            # adoption_benefits, form_8919_wages, other_earned_income):
            # DELIBERATELY UNMAPPED — compute-dead (no forms/ module emits
            # any of these; W-2 box-1 is the only modeled line-1 component).
            # Line 1i: Nontaxable combat pay election
            "combat_pay_election": "topmostSubform[0].Page1[0].f1_40[0]",
            # Line 1z: Total of 1a through 1h
            "total_w2_income": "topmostSubform[0].Page1[0].f1_41[0]",
            # Line 2a: Tax-exempt interest
            "tax_exempt_interest": "topmostSubform[0].Page1[0].f1_42[0]",
            # Line 2b: Taxable interest
            "taxable_interest": "topmostSubform[0].Page1[0].f1_43[0]",
            # Line 3a: Qualified dividends
            "qualified_dividends": "topmostSubform[0].Page1[0].f1_44[0]",
            # Line 3b: Ordinary dividends
            "ordinary_dividends": "topmostSubform[0].Page1[0].f1_45[0]",

            # Lines 4a-11 live inside Line4a-11_ReadOrder[0].
            # Line 4a: IRA distributions
            "ira_distributions": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_46[0]",
            # Line 4b: IRA taxable amount
            "ira_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_47[0]",
            # Line 5a: Pensions and annuities
            "pensions": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_48[0]",
            # Line 5b: Pensions taxable amount
            "pensions_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_49[0]",
            # Line 6a: Social security benefits
            "social_security": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_50[0]",
            # Line 6b: Social security taxable amount
            "social_security_taxable": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_51[0]",
            # Line 7: Capital gain or (loss)
            "capital_gain_loss": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_52[0]",
            # Line 8: Additional income from Schedule 1, line 10 — the full Sch 1
            # line-10 total (`sch_1_line_10`), not the rental-only `other_income`
            # key (see the 2023 note above; footing fix, all years).
            "sch_1_line_10": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_53[0]",
            # Line 9: Total income
            "total_income": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_54[0]",
            # Line 10: Adjustments to income from Schedule 1, line 26
            "adjustments": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_55[0]",
            # Line 11: Adjusted gross income
            "agi": "topmostSubform[0].Page1[0].Line4a-11_ReadOrder[0].f1_56[0]",

            # === Page 1: Deduction & taxable income (Lines 12-15) ===
            # These are on PAGE 1 in 2024 (f1_57–f1_60), directly on Page1.
            # Line 12: Standard deduction OR itemized deductions — the
            # deduction actually applied (reads `applied_deduction`, not
            # `standard_deduction`, which is 0 when itemizing).
            "applied_deduction": "topmostSubform[0].Page1[0].f1_57[0]",
            # Line 13: Qualified business income deduction (single line, 2024)
            "qbi_deduction": "topmostSubform[0].Page1[0].f1_58[0]",
            # Line 14: Add lines 12 and 13 = deduction (line 12) + QBI (13).
            # `total_deductions` is line 12 ONLY (excludes QBI); line 14 uses
            # the spine's dedicated `deductions_plus_qbi` key.
            "deductions_plus_qbi": "topmostSubform[0].Page1[0].f1_59[0]",
            # Line 15: Taxable income (line 11 minus line 14)
            "taxable_income": "topmostSubform[0].Page1[0].f1_60[0]",

            # === Page 2: Tax and Credits (Lines 16-24) ===
            # Page 2 starts at line 16 in 2024 (no line 11b-15 repeat).
            # f2_01 is the line-16 "from Form 8814/4972/…" checkbox amount.
            # Line 16: Tax
            "total_tax": "topmostSubform[0].Page2[0].f2_02[0]",
            # Line 17: Amount from Schedule 2, line 3
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_03[0]",
            # Line 18: Add lines 16 and 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_04[0]",
            # Line 19: Child tax credit / credit for other dependents
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_05[0]",
            # Line 20: Amount from Schedule 3, line 8
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_06[0]",
            # Line 21: Add lines 19 and 20
            "total_credits": "topmostSubform[0].Page2[0].f2_07[0]",
            # Line 22: Subtract line 21 from line 18
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_08[0]",
            # Line 23: Other taxes from Schedule 2, line 21
            "other_taxes": "topmostSubform[0].Page2[0].f2_09[0]",
            # Line 24: Total tax (add lines 22 and 23). Key renamed from
            # `total_tax_liability` — see the module docstring.
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_10[0]",

            # === Page 2: Payments (Lines 25-33) ===
            # Line 25a: Federal income tax withheld from W-2
            "federal_withheld_w2": "topmostSubform[0].Page2[0].f2_11[0]",
            # Line 25b: Federal income tax withheld from 1099
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_12[0]",
            # Line 25c: Other forms (see instructions)
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_13[0]",
            # Line 25d: Total (add 25a through 25c)
            "federal_withheld": "topmostSubform[0].Page2[0].f2_14[0]",
            # Line 26: Estimated tax payments (2024 est. + 2023 applied)
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_15[0]",
            # Line 27: Earned income credit (EIC)
            "eic": "topmostSubform[0].Page2[0].f2_16[0]",
            # Line 28: Additional child tax credit from Schedule 8812
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_17[0]",
            # Line 29: American opportunity credit from Form 8863
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_18[0]",
            # Line 30: Reserved for future use (f2_19, not mapped)
            # Line 31: Amount from Schedule 3, line 15
            "schedule3_payments": "topmostSubform[0].Page2[0].f2_20[0]",
            # Line 32: Total other payments and refundable credits
            "total_other_payments": "topmostSubform[0].Page2[0].f2_21[0]",
            # Line 33: Total payments (add lines 25d, 26, and 32)
            "total_payments": "topmostSubform[0].Page2[0].f2_22[0]",

            # === Page 2: Refund / Amount You Owe (Lines 34-38) ===
            # Line 34: Overpaid (if line 33 > line 24)
            "overpaid": "topmostSubform[0].Page2[0].f2_23[0]",
            # Line 35a: Amount of line 34 you want refunded to you
            "refund": "topmostSubform[0].Page2[0].f2_24[0]",
            # Lines 35b-35d: direct deposit. Filled only when the scenario
            # states it AND line 35a shows a refund (orchestrator).
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_25[0]",
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_5[0]",
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_5[1]",
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_26[0]",
            # Line 36: Applied to next year (2025) estimated tax
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_27[0]",
            # Line 37: Amount you owe (if line 24 > line 33)
            "amount_owed": "topmostSubform[0].Page2[0].f2_28[0]",
            # Line 38: Estimated tax penalty
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_29[0]",
        },
        2025: {
            # === Page 1: Header ===
            # Re-probed 2025 (render-verified): f1_01..f1_03 are the "tax year
            # beginning / ending / 20__" fields, f1_04 combat zone, f1_05..f1_10
            # the deceased-date fields — the identity block starts at f1_14.
            "first_name": "topmostSubform[0].Page1[0].f1_14[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_15[0]",
            "ssn": "topmostSubform[0].Page1[0].f1_16[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_17[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_18[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].f1_19[0]",
            "address": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_20[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_21[0]",
            "city": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_22[0]",
            "state": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_23[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_24[0]",
            # Checkboxes (key -> /Btn field; on-tokens in _CHECKBOX_STATES_BY_YEAR).
            "filing_status_single": "topmostSubform[0].Page1[0].Checkbox_ReadOrder[0].c1_8[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].Checkbox_ReadOrder[0].c1_8[1]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].Checkbox_ReadOrder[0].c1_8[2]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].c1_8[0]",
            "filing_status_qss": "topmostSubform[0].Page1[0].c1_8[1]",
            "sch_d_not_required": "topmostSubform[0].Page1[0].c1_43[0]",
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_10[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_10[1]",
            # Third party designee "No" (page 2; Yes is /1 at [0], No /2 at [1]).
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_17[1]",
            # Age boxes (page 2 line 12d, stacked You/Spouse rows):
            # marker-probed per year on this template -- each its own /Btn,
            # on-token /1. The blind boxes
            # (c2_6[0] / c2_8[0]) stay unmapped: no input exists for blindness.
            "age_taxpayer_born_before": "topmostSubform[0].Page2[0].c2_5[0]",
            "age_spouse_born_before": "topmostSubform[0].Page2[0].c2_7[0]",
            # HoH child-name line. Geometry, 2025 template: widget [362,534,
            # 576,546] on the row directly under the clause, whose last line
            # ends "...not your dependent:" (x 524.7-565.5, y 546.0-555.3),
            # inside the clause's right column. f1_28 [180,540,324,552] left
            # of it is the MFS "full name here" box.
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].f1_29[0]",
            # Lived-apart box ("Check if your filing status is MFS or HOH and
            # you lived apart from your spouse for the last 6 months of
            # 2025, or you are legally separated ..."). Geometry: widget
            # [95.6,359.5,103.6,367.5], on-state /1, immediately left of the
            # printed "Check" (x 108.0-131.0, y 359.2-368.5) of that caption.
            "hoh_lived_apart_from_spouse": "topmostSubform[0].Page1[0].c1_32[0]",

            # === Page 1: Income (Lines 1-11) ===
            # Line 1a: Wages, salaries, tips (W-2 box 1)
            "wages": "topmostSubform[0].Page1[0].f1_47[0]",
            # Lines 1b-1g (f1_48-f1_53 — household_employee_income,
            # tip_income, medicaid_waiver, dependent_care_benefits,
            # adoption_benefits, form_8919_wages) and 1h's amount
            # (other_earned_income, f1_55): DELIBERATELY UNMAPPED —
            # compute-dead (no forms/ module emits any of these; W-2 box-1
            # is the only modeled line-1 component). Retired to kill the
            # trust-the-name failure class that let a dead `total_w2_income`
            # mapping print line 1z blank.
            # Line 1h "type" text field — not a dollar sub-line, out of scope
            # for this retirement; left mapped (also compute-dead, unchanged).
            "other_earned_income_type": "topmostSubform[0].Page1[0].f1_54[0]",
            # Line 1i: Nontaxable combat pay election
            "combat_pay_election": "topmostSubform[0].Page1[0].f1_56[0]",
            # Line 1z: Total of 1a through 1h
            "total_w2_income": "topmostSubform[0].Page1[0].f1_57[0]",
            # Line 2a: Tax-exempt interest
            "tax_exempt_interest": "topmostSubform[0].Page1[0].f1_58[0]",
            # Line 2b: Taxable interest
            "taxable_interest": "topmostSubform[0].Page1[0].f1_59[0]",
            # Line 3a: Qualified dividends
            "qualified_dividends": "topmostSubform[0].Page1[0].f1_60[0]",
            # Line 3b: Ordinary dividends
            "ordinary_dividends": "topmostSubform[0].Page1[0].f1_61[0]",
            # Line 4a: IRA distributions
            "ira_distributions": "topmostSubform[0].Page1[0].f1_62[0]",
            # Line 4b: IRA taxable amount
            "ira_taxable": "topmostSubform[0].Page1[0].f1_63[0]",
            # Line 5a: Pensions and annuities
            "pensions": "topmostSubform[0].Page1[0].f1_65[0]",
            # Line 5b: Pensions taxable amount
            "pensions_taxable": "topmostSubform[0].Page1[0].f1_66[0]",
            # Line 5c: "Other" explanation (for the 3rd checkbox; 1=rollover, 2=PSO, 3=other)
            "pensions_other_explanation": "topmostSubform[0].Page1[0].f1_67[0]",
            # Line 6a: Social security benefits
            "social_security": "topmostSubform[0].Page1[0].f1_68[0]",
            # Line 6b: Social security taxable amount
            "social_security_taxable": "topmostSubform[0].Page1[0].f1_69[0]",
            # Line 7a: Capital gain or (loss)
            "capital_gain_loss": "topmostSubform[0].Page1[0].f1_70[0]",
            # Line 7b: Amount for the "includes child's capital gain or (loss)" checkbox
            "child_capital_gain": "topmostSubform[0].Page1[0].f1_71[0]",
            # Line 8: Additional income from Schedule 1, line 10 — the full Sch 1
            # line-10 total (`sch_1_line_10`), not the rental-only `other_income`
            # key (see the 2023 note above; footing fix, all years).
            "sch_1_line_10": "topmostSubform[0].Page1[0].f1_72[0]",
            # Line 9: Total income
            "total_income": "topmostSubform[0].Page1[0].f1_73[0]",
            # Line 10: Adjustments to income from Schedule 1, line 26
            "adjustments": "topmostSubform[0].Page1[0].f1_74[0]",
            # Line 11a: Adjusted gross income
            "agi": "topmostSubform[0].Page1[0].f1_75[0]",

            # === Page 2: Tax and Credits (Lines 11b-24) ===
            # Line 11b (AGI repeated at top of page 2)
            "agi_page2": "topmostSubform[0].Page2[0].f2_01[0]",
            # Line 12: Standard deduction OR itemized deductions — the
            # deduction actually applied. Reads `applied_deduction` (not
            # `standard_deduction`, which is 0 when itemizing → would render
            # line 12 = 0 for itemizers).
            "applied_deduction": "topmostSubform[0].Page2[0].f2_02[0]",
            # Line 13a: Qualified business income deduction
            "qbi_deduction": "topmostSubform[0].Page2[0].f2_03[0]",
            # Line 13b: Additional deductions from Schedule 1-A
            "additional_deductions": "topmostSubform[0].Page2[0].f2_04[0]",
            # Line 14: Add lines 12, 13a, and 13b = deduction (12) + QBI
            # (13a) + Sch 1-A additional deductions (13b). `total_deductions`
            # is line 12 ONLY (excludes QBI) — 2022-2025 print it via line 12
            # (`applied_deduction`, mapped above); line 14 uses the spine's
            # dedicated `deductions_plus_qbi` key here.
            "deductions_plus_qbi": "topmostSubform[0].Page2[0].f2_05[0]",
            # Line 15: Taxable income (line 11b minus line 14)
            "taxable_income": "topmostSubform[0].Page2[0].f2_06[0]",
            # Line 16: Tax (f2_07 is the 8814/4972 checkbox value on this line)
            "total_tax": "topmostSubform[0].Page2[0].f2_08[0]",
            # Line 17: Amount from Schedule 2, line 3
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_09[0]",
            # Line 18: Add lines 16 and 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_10[0]",
            # Line 19: Child tax credit / credit for other dependents
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_11[0]",
            # Line 20: Amount from Schedule 3, line 8
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_12[0]",
            # Line 21: Add lines 19 and 20
            "total_credits": "topmostSubform[0].Page2[0].f2_13[0]",
            # Line 22: Subtract line 21 from line 18
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_14[0]",
            # Line 23: Other taxes from Schedule 2, line 21
            "other_taxes": "topmostSubform[0].Page2[0].f2_15[0]",
            # Line 24: Total tax (add lines 22 and 23). Key renamed from
            # `total_tax_liability` — see the module docstring.
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_16[0]",

            # === Page 2: Payments (Lines 25-33) ===
            # Line 25a: Federal income tax withheld from W-2
            "federal_withheld_w2": "topmostSubform[0].Page2[0].f2_17[0]",
            # Line 25b: Federal income tax withheld from 1099
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_18[0]",
            # Line 25c: Other forms (see instructions)
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_19[0]",
            # Line 25d: Total (add 25a through 25c)
            "federal_withheld": "topmostSubform[0].Page2[0].f2_20[0]",
            # Line 26: Estimated tax payments
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_21[0]",
            # f2_22 is the EIC-spouse-SSN field
            # Line 27a: Earned income credit (EIC)
            "eic": "topmostSubform[0].Page2[0].f2_23[0]",
            # Line 28: Additional child tax credit from Schedule 8812
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_24[0]",
            # Line 29: American opportunity credit from Form 8863
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_25[0]",
            # Line 30: Refundable adoption credit from Form 8839
            "adoption_credit_8839": "topmostSubform[0].Page2[0].f2_26[0]",
            # Line 31: Amount from Schedule 3, line 15
            "schedule3_payments": "topmostSubform[0].Page2[0].f2_27[0]",
            # Line 32: Total other payments and refundable credits
            "total_other_payments": "topmostSubform[0].Page2[0].f2_28[0]",
            # Line 33: Total payments (add lines 25d, 26, and 32)
            "total_payments": "topmostSubform[0].Page2[0].f2_29[0]",

            # === Page 2: Refund / Amount You Owe (Lines 34-38) ===
            # Line 34: Overpaid (if line 33 > line 24)
            "overpaid": "topmostSubform[0].Page2[0].f2_30[0]",
            # Line 35a: Amount of line 34 you want refunded to you
            "refund": "topmostSubform[0].Page2[0].f2_31[0]",
            # Lines 35b-35d: direct deposit. Filled only when the scenario
            # states it AND line 35a shows a refund (orchestrator).
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_32[0]",
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_16[0]",
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_16[1]",
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_33[0]",
            # f2_31 is "If Form 8888 is attached, check here"
            # Line 36: Applied to next year estimated tax
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_34[0]",
            # Line 37: Amount you owe (if line 24 > line 33)
            "amount_owed": "topmostSubform[0].Page2[0].f2_35[0]",
            # Line 38: Estimated tax penalty
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_36[0]",
        },
        2026: {
            # Read from the probe render, pdfs/federal/2026/f1040.probe.pdf.
            # Left blank, because tenforty has no input for them or refuses
            # the return: tax-year dates, the boxes above the name, foreign
            # address, main-home and campaign boxes, MFS spouse name,
            # nonresident-spouse election, dependents, 1b-1h amounts, 3c, 4c,
            # the 5c boxes, 6c, 6d, the 7b child box, 12a-12c, the blind
            # boxes, the line 16 boxes and write-in (f2_08), 24b (f2_18),
            # former spouse's SSN, 27b, 32b (f2_32), the 35a Form 8888 box,
            # designee details, and the signature and preparer blocks.

            # === Page 1 ===
            # Header
            "first_name": "topmostSubform[0].Page1[0].f1_14[0]",
            "last_name": "topmostSubform[0].Page1[0].f1_15[0]",
            "ssn": "topmostSubform[0].Page1[0].f1_16[0]",
            "spouse_first_name": "topmostSubform[0].Page1[0].f1_17[0]",
            "spouse_last_name": "topmostSubform[0].Page1[0].f1_18[0]",
            "spouse_ssn": "topmostSubform[0].Page1[0].f1_19[0]",
            "address": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_20[0]",
            "apt_no": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_21[0]",
            "city": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_22[0]",
            "state": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_23[0]",
            "zip_code": "topmostSubform[0].Page1[0].Address_ReadOrder[0].f1_24[0]",
            # Filing status. HOH and QSS sit under their own parent; the 2025 HOH
            # path is the Single box here.
            "filing_status_single": "topmostSubform[0].Page1[0].c1_8[0]",
            "filing_status_mfj": "topmostSubform[0].Page1[0].c1_8[1]",
            "filing_status_mfs": "topmostSubform[0].Page1[0].c1_8[2]",
            "filing_status_hoh": "topmostSubform[0].Page1[0].HOH-QSS_ReadOrder[0].c1_8[0]",
            "filing_status_qss": "topmostSubform[0].Page1[0].HOH-QSS_ReadOrder[0].c1_8[1]",
            "hoh_qualifying_child_name": "topmostSubform[0].Page1[0].f1_29[0]",
            "hoh_lived_apart_from_spouse": "topmostSubform[0].Page1[0].c1_34[0]",
            # Questions
            "digital_assets_yes": "topmostSubform[0].Page1[0].c1_10[0]",
            "digital_assets_no": "topmostSubform[0].Page1[0].c1_10[1]",
            "us_work_authorized_yes": "topmostSubform[0].Page1[0].c1_11[0]",
            "us_work_authorized_no": "topmostSubform[0].Page1[0].c1_11[1]",
            "spouse_us_work_authorized_yes": "topmostSubform[0].Page1[0].c1_12[0]",
            "spouse_us_work_authorized_no": "topmostSubform[0].Page1[0].c1_12[1]",
            # Lines 1-6
            "wages": "topmostSubform[0].Page1[0].f1_47[0]",  # 1a
            "other_earned_income_type": "topmostSubform[0].Page1[0].f1_54[0]",  # 1h, type
            "combat_pay_election": "topmostSubform[0].Page1[0].f1_56[0]",  # 1i
            "total_w2_income": "topmostSubform[0].Page1[0].f1_57[0]",  # 1z
            "tax_exempt_interest": "topmostSubform[0].Page1[0].f1_58[0]",  # 2a
            "taxable_interest": "topmostSubform[0].Page1[0].f1_59[0]",  # 2b
            "qualified_dividends": "topmostSubform[0].Page1[0].f1_60[0]",  # 3a
            "ordinary_dividends": "topmostSubform[0].Page1[0].f1_61[0]",  # 3b
            "ira_distributions": "topmostSubform[0].Page1[0].f1_62[0]",  # 4a
            "ira_taxable": "topmostSubform[0].Page1[0].f1_63[0]",  # 4b
            "pensions": "topmostSubform[0].Page1[0].f1_65[0]",  # 5a
            "pensions_taxable": "topmostSubform[0].Page1[0].f1_66[0]",  # 5b
            "pensions_other_explanation": "topmostSubform[0].Page1[0].f1_67[0]",  # 5c, box 3
            "social_security": "topmostSubform[0].Page1[0].f1_68[0]",  # 6a
            "social_security_taxable": "topmostSubform[0].Page1[0].f1_69[0]",  # 6b
            # Lines 7-11a. The 2025 line 7b field is the line 6c box here.
            "capital_gain_loss": "topmostSubform[0].Page1[0].f1_70[0]",  # 7a
            "sch_d_not_required": "topmostSubform[0].Page1[0].c1_45[0]",  # 7b
            "child_capital_gain": "topmostSubform[0].Page1[0].f1_71[0]",  # 7b
            "sch_1_line_10": "topmostSubform[0].Page1[0].f1_72[0]",  # 8
            "total_income": "topmostSubform[0].Page1[0].f1_73[0]",  # 9
            "adjustments": "topmostSubform[0].Page1[0].f1_74[0]",  # 10
            "agi": "topmostSubform[0].Page1[0].f1_75[0]",  # 11a

            # === Page 2 ===
            # Deductions. 13a and 13b swapped places in 2026.
            "agi_page2": "topmostSubform[0].Page2[0].f2_01[0]",  # 11b
            "age_taxpayer_born_before": "topmostSubform[0].Page2[0].c2_5[0]",  # 12d
            "age_spouse_born_before": "topmostSubform[0].Page2[0].c2_7[0]",  # 12d
            "applied_deduction": "topmostSubform[0].Page2[0].f2_02[0]",  # 12e
            "charitable_nonitemizer": "topmostSubform[0].Page2[0].f2_03[0]",  # 12f
            "additional_deductions": "topmostSubform[0].Page2[0].f2_04[0]",  # 13a
            "qbi_deduction": "topmostSubform[0].Page2[0].f2_05[0]",  # 13b
            "deductions_plus_qbi": "topmostSubform[0].Page2[0].f2_06[0]",  # 14
            "taxable_income": "topmostSubform[0].Page2[0].f2_07[0]",  # 15
            # Tax. 24c repeats 24a: line 24b (Form 1062) is always blank.
            "total_tax": "topmostSubform[0].Page2[0].f2_09[0]",  # 16
            "schedule2_tax": "topmostSubform[0].Page2[0].f2_10[0]",  # 17
            "tax_plus_schedule2": "topmostSubform[0].Page2[0].f2_11[0]",  # 18
            "child_tax_credit": "topmostSubform[0].Page2[0].f2_12[0]",  # 19
            "schedule3_credits": "topmostSubform[0].Page2[0].f2_13[0]",  # 20
            "total_credits": "topmostSubform[0].Page2[0].f2_14[0]",  # 21
            "tax_after_credits": "topmostSubform[0].Page2[0].f2_15[0]",  # 22
            "other_taxes": "topmostSubform[0].Page2[0].f2_16[0]",  # 23
            "tax_liability_line24": "topmostSubform[0].Page2[0].f2_17[0]",  # 24a
            "total_tax_with_form_1062": "topmostSubform[0].Page2[0].f2_19[0]",  # 24c
            # Payments. 32c repeats 32a: line 32b (Schedule 3-A) is always blank.
            "federal_withheld_w2": "topmostSubform[0].Page2[0].Line25_ReadOrder[0].f2_20[0]",  # 25a
            "federal_withheld_1099": "topmostSubform[0].Page2[0].f2_21[0]",  # 25b
            "federal_withheld_other": "topmostSubform[0].Page2[0].f2_22[0]",  # 25c
            "federal_withheld": "topmostSubform[0].Page2[0].f2_23[0]",  # 25d
            "estimated_tax_payments": "topmostSubform[0].Page2[0].f2_24[0]",  # 26
            "eic": "topmostSubform[0].Page2[0].f2_26[0]",  # 27a
            "eic_declined": "topmostSubform[0].Page2[0].c2_13[0]",  # 27c
            "additional_child_tax_credit": "topmostSubform[0].Page2[0].f2_27[0]",  # 28
            "american_opportunity_credit": "topmostSubform[0].Page2[0].f2_28[0]",  # 29
            "adoption_credit_8839": "topmostSubform[0].Page2[0].f2_29[0]",  # 30
            "schedule3_payments": "topmostSubform[0].Page2[0].Line31-32_ReadOrder[0].f2_30[0]",  # 31
            "total_other_payments": "topmostSubform[0].Page2[0].Line31-32_ReadOrder[0].f2_31[0]",  # 32a
            "other_payments_after_schedule_3a": "topmostSubform[0].Page2[0].f2_33[0]",  # 32c
            "total_payments": "topmostSubform[0].Page2[0].f2_34[0]",  # 33
            # Refund and amount owed
            "overpaid": "topmostSubform[0].Page2[0].f2_35[0]",  # 34
            "refund": "topmostSubform[0].Page2[0].f2_36[0]",  # 35a
            "refund_routing_number": "topmostSubform[0].Page2[0].RoutingNo[0].f2_37[0]",  # 35b
            "refund_account_type_checking": "topmostSubform[0].Page2[0].c2_15[0]",  # 35c
            "refund_account_type_savings": "topmostSubform[0].Page2[0].c2_15[1]",  # 35c
            "refund_account_number": "topmostSubform[0].Page2[0].AccountNo[0].f2_38[0]",  # 35d
            "applied_to_next_year": "topmostSubform[0].Page2[0].f2_39[0]",  # 36
            "amount_owed": "topmostSubform[0].Page2[0].f2_40[0]",  # 37
            "estimated_tax_penalty": "topmostSubform[0].Page2[0].f2_41[0]",  # 38
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_16[1]",
        },
    }

    @classmethod
    def get_checkbox_states(cls, year: int) -> dict[str, str]:
        """Compute key -> PDF "on" appearance state for the 1040's bool
        checkbox keys (filing status, line 7 "Schedule D not required", the
        digital-assets Yes/No pair). Year-keyed data, no year dispatch."""
        if year not in cls._MAPPINGS:
            raise ValueError(
                f"No {cls._FORM_NAME} checkbox states for year {year}")
        return _CHECKBOX_STATES_BY_YEAR[year]

    @classmethod
    def get_derivations(
        cls, year: int,
    ) -> dict[str, Callable[[Mapping[str, object]], object]]:
        """PDF field path -> lambda(values) for cells no result key fills.

        1040 line 24, total tax (24a in 2026), and from 2026 lines 24c and
        32c, which repeat 24a and 32a. Line 24 is a derivation rather than a
        new spine output key, and the choice was between exactly those two:

        - The single implementation of line-24 arithmetic already exists, as
          `forms/f4868.py::total_tax_liability_line_24`, and it already serves
          BOTH paths: it returns the workbook's harvested `tax_liability_line24`
          when present and otherwise composes from the native spine's parts via
          `compose_line_24` (whose zero floor sits on line 18 minus credits,
          BEFORE Schedule 2 Part II is added — get that order backwards and the
          result UNDERSTATES; the shape is pinned in the workbook itself by
          tests/test_f1040_mapping.py::TestF1040TotalTaxLiabilityLine24).
          Calling it here leaves that one implementation one implementation.
          Re-deriving the sum in the spine would have made two copies of the
          floor-order trap, one of which would eventually be fixed alone.

        - Emitting `tax_liability_line24` from the native spine INSTEAD would
          have broken a live discriminator: `forms/f4868.py` and
          `tests/invariants.py` both test that key's PRESENCE to tell the
          workbook path from the native one. Publishing it on the native path
          too would silently route native returns down the harvest branch and
          turn the invariant's independent-oracle comparison into a comparison
          of our own answer with itself.

        A derivation is applied AFTER the 1:1 mapping pass and overwrites it
        (`filing/pdf.py::PdfFiller.resolve_fields`), so the mapped
        `tax_liability_line24` entry above and this derivation cannot disagree:
        on the workbook path the function returns that very harvested value.
        The mapping entry is kept so line 24's box stays enumerable as a mapped
        field, and so the workbook path still fills it if a caller renders
        without derivations.

        WHAT LINE 24 IS AND IS NOT, on the native path: the composition omits
        AMT (no Form 6251 in `tenforty/forms/` — the always-required
        `acknowledges_no_federal_amt` attestation is the guard) and NIIT (no
        Form 8960; ticket (s); `orchestrator.refuse_unmodeled_niit` is the
        guard). The workbook harvest has neither gap. That
        asymmetry is documented at the composition site too; see
        `total_tax_liability_line_24`.

        Keyed off `_MAPPINGS` rather than a literal field path so the
        derivation cannot drift from the box the same key maps to — the line-24
        field path is f2_10 in 2021-2023, f2_15 in 2024, f2_16 in 2025 and
        f2_17 in 2026.
        """
        mapping = cls.get_mapping(year)
        derive = {
            "tax_liability_line24": _derive_line_24,
            # 2026: 24a plus 24b, which is blank (Form 1062 returns refuse).
            "total_tax_with_form_1062": _derive_line_24,
            "other_payments_after_schedule_3a": _derive_line_32c,
        }
        return {mapping[key]: fn for key, fn in derive.items()
                if key in mapping}
