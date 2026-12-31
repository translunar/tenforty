import dataclasses
import datetime
import logging
import math
import re
from collections.abc import Mapping
from pathlib import Path

import yaml

from tenforty import ca_minimum_tax, charitable, mortgage_insurance
from tenforty.attestations import (
    enforce_compute_time, enforce_form_3115_refusals,
    enforce_named_refusal, enforce_scoped_refusals, refund_direct_deposit,
)
from tenforty.forms.depreciation.resolver import (
    mid_quarter_applies,
    recon_keys as depreciation_recon_keys,
    resolve as resolve_depreciation,
)
from tenforty.oracle.engine import SpreadsheetEngine
from tenforty.pdf_packet import (
    FEDERAL_INDIVIDUAL, STANDALONE_KEYS, ordered_members)
from tenforty.rounding import irs_round, irs_round_product
from tenforty.tax_exempt_interest import tax_exempt_interest_total
from tenforty.forms import f1040 as form_1040
from tenforty.forms import f4868 as form_4868
from tenforty.forms import f8949 as form_f8949
from tenforty.forms import sch_1 as form_sch_1
from tenforty.forms import sch_2 as form_sch_2
from tenforty.forms import sch_a as form_sch_a
from tenforty.forms import sch_b as form_sch_b
from tenforty.forms import sch_c as form_sch_c
from tenforty.forms import sch_d as form_sch_d
from tenforty.forms import sch_e as form_sch_e
from tenforty.forms import sch_e_part_ii as form_sch_e_part_ii
from tenforty.forms import sch_se as form_sch_se
from tenforty.audit import depreciation_workbook
from tenforty.forms import f4562 as form_4562
from tenforty.forms.depreciation import resolver as depreciation_resolver
from tenforty.forms import f8959 as form_8959
from tenforty.forms import f8962 as form_f8962
from tenforty.forms.f8962 import tax_family_size
from tenforty.forms import f8995 as form_f8995
from tenforty.forms import f8582 as form_f8582
from tenforty.params import f8962 as params_f8962
from tenforty.forms import f1120s as form_f1120s
from tenforty.forms import f100s as form_f100s
from tenforty.forms import f100s_k1 as form_f100s_k1
from tenforty.forms import sch_ca as form_sch_ca
from tenforty.ca_minimum_tax_items import refuse_minimum_tax_answers
from tenforty.california_answers import refuse_problem_answers
from tenforty.ca_divergences import (
    check_unaddressed_divergences,
    place_depreciation,
    entry_citation,
    check_reclassified_premiums,
    resolve_divergence_id,
)
from tenforty.models import (
    DivergenceSource, validate_sche_1099_answers, validate_tax_year_dates,
    validate_third_party_designee, parse_filing_status,
    validate_unclaimed_property)
from tenforty.forms import sch_d_540 as form_sch_d_540
from tenforty.forms import f540 as form_f540
from tenforty.forms import ftb3532 as form_ftb3532
from tenforty.filing.names import names_on_return, printed_names
from tenforty.filing.pdf import PdfFiller
from tenforty.form_1040_sources import (
    FIRST_YEAR as FORM_1040_SOURCES_FIRST_YEAR)
from tenforty.form_1040_sources import (
    LineSource, forms_owed_to_lines, needs_schedule_d)
from tenforty.verification.fill import (
    FillSpec, fill as chokepoint_fill, fill_spec_for)
from tenforty.verification.record import (
    EmitRecord, EmitRecorder, EmitResult)
from tenforty.params import ca_scorp
from tenforty.params import california as params_california
from tenforty.oracle.flattener import flatten_scenario
from tenforty.mappings.f1040 import (
    EIC_FORM_4797_NO_KEY, EIC_NO_CREDIT_DECLARED_KEY, EIC_Q4_NO_CELL,
    EIC_Q4_NO_KEY, F1040, eic_form_4797_no_answer, eic_q4_no_answer)
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_4868 import Pdf4868
from tenforty.mappings.pdf_sch_b import PdfSchB
from tenforty.mappings.pdf_sch_d import PdfSchD
from tenforty.mappings.pdf_sch_1 import PdfSch1
from tenforty.mappings.pdf_sch_2 import PdfSch2
from tenforty.mappings.pdf_sch_a import PdfSchA
from tenforty.mappings.pdf_sch_c import PdfSchC
from tenforty.mappings.pdf_sch_se import PdfSchSe
from tenforty.mappings.pdf_sch_e import PdfSchE
from tenforty.mappings.pdf_4562 import Pdf4562
from tenforty.mappings.pdf_8959 import Pdf8959
from tenforty.mappings.pdf_f8995 import PdfF8995
from tenforty.mappings.pdf_f8582 import PdfF8582
from tenforty.mappings.pdf_f8962 import PdfF8962
from tenforty.mappings.pdf_f8949 import BoxLetter, PdfF8949
from tenforty.mappings.pdf_f1120s import PdfF1120S
from tenforty.mappings.pdf_f1120s_k1 import PdfF1120SK1
from tenforty.filing.statement_199a import render_199a_statement_a
from tenforty.filing.statement_sch_1_8z import render_sch_1_8z_statement
from tenforty.filing.statement_sch_ca import render_sch_ca_statement
from tenforty.filing.statement_other_deductions import (
    render_ca_100s_other_deductions_statement,
    render_other_deductions_statement,
)
from tenforty.mappings.pdf_f100s import PdfF100S
from tenforty.mappings.pdf_f100s_k1 import PdfF100SK1
from tenforty.mappings.pdf_f540 import PdfF540
from tenforty.mappings.pdf_f540 import AMENDED_RETURN_KEY, AMENDED_RETURN_ON
from tenforty.mappings.pdf_f1040x import PdfF1040X
from tenforty.mappings.pdf_f3115 import PdfF3115
from tenforty.filing.statement_f3115_assets import (
    render_f3115_asset_statement,
)
from tenforty.forms import f3115 as form_f3115
from tenforty import positions as _positions
from tenforty import pdf_packet
from tenforty.mappings.pdf_schedule_x import PdfScheduleX
from tenforty.mappings.pdf_sch_ca import PdfSchCa
from tenforty.mappings.pdf_sch_d_540 import PdfSchD540
from tenforty.mappings.pdf_ftb3532 import PdfFtb3532
from tenforty.scenario import validate_head_of_household
from tenforty.models import (
    AmendmentCase,
    CA540Return,
    EntityType,
    FilingStatus,
    CASchCAAdjustment,
    ItemizedDeductions,
    K1Allocation,
    K1AllocationEntity,
    K1AllocationShareholder,
    K1FanoutData,
    RentalProperty,
    Scenario,
    ScheduleK1,
    TaxReturnConfig,
)
from tenforty.types import UpstreamState

log = logging.getLogger(__name__)

_PDFS_ROOT = Path(__file__).parent.parent / "pdfs"


# CA-state PDF emit table: (basename, mapping_class). Drives the
# uniform fill loop in `_emit_ca_pdfs_internal` — each entry produces
# `<basename>_<year>.pdf` from the year-keyed mapping/aggregations/
# derivations/checkbox_states on the mapping class. `sch_d_540` is
# conditional: it is skipped unless `form_sch_d_540.is_required`. `ftb3532`
# (Head of Household Filing Status Schedule) is emitted iff the return is
# head of household (`form_ftb3532.is_required`): FTB denies HoH status to a
# return that does not attach it.
_CA_FORMS_BY_BASENAME: tuple[tuple[str, type], ...] = (
    ("f540", PdfF540),
    ("sch_ca", PdfSchCa),
    ("sch_d_540", PdfSchD540),
    ("ftb3532", PdfFtb3532),
)


def refuse_incomplete_ftb3532_payload(values: dict, year: int) -> None:
    """Refuse a FTB 3532 payload missing any field this scenario's branch of
    the form requires (``PdfFtb3532.required_pdf_fields``): header name and
    SSN, one Part I and one Part II selection, the line 1f periods when 1f,
    the qualifying person's name/SSN/DOB, 3a and 3b when the qualifying
    person is 19 or older, line 4 and line 5."""
    payload = PdfFiller.resolve_fields(
        PdfFtb3532.get_mapping(year), values,
        derivations=PdfFtb3532.get_derivations(year),
        checkbox_states=PdfFtb3532.get_checkbox_states(year))
    missing = PdfFtb3532.required_pdf_fields(values, year) - set(payload)
    if missing:
        raise ValueError(
            "California FTB 3532 (Head of Household Filing Status Schedule) "
            f"for tax year {year} would print incomplete: no value for PDF "
            f"field(s) {', '.join(sorted(missing))}. FTB may disallow head "
            "of household on an incomplete FTB 3532, so tenforty will not "
            "emit it. Complete `config.head_of_household` (every line the "
            "form asks for on this return's branch).")


def _flatten_sch_b_rows(sch_b_values: dict) -> dict:
    """Convert sch_b.compute's payer-lists into the flat row slots that the
    Sch B PDF mapping expects (interest_payer_{i}, interest_amount_{i}, and
    the matching dividend_* keys). All scalar keys pass through unchanged."""
    flat = {
        k: v for k, v in sch_b_values.items()
        if k not in ("interest_payers", "dividend_payers")
    }
    for i, row in enumerate(sch_b_values.get("interest_payers", []), start=1):
        flat[f"interest_payer_{i}"] = row["payer"]
        flat[f"interest_amount_{i}"] = row["amount"]
    for i, row in enumerate(sch_b_values.get("dividend_payers", []), start=1):
        flat[f"dividend_payer_{i}"] = row["payer"]
        flat[f"dividend_amount_{i}"] = row["amount"]
    return flat


def _schedule_b_total_mismatch(
        sch_b_values: dict, results: dict) -> str | None:
    """The refusal for a Schedule B whose totals are not the Form 1040 lines
    they are carried to, or None."""
    wrong = [
        f"Schedule B line {line} is {sch_b_values[key]}, but Form 1040 line "
        f"{f1040_line} is {results.get(f1040_key)}"
        for line, key, f1040_line, f1040_key in (
            ("4", "taxable_interest", "2b", "taxable_interest"),
            ("6", "total_ordinary_dividends", "3b", "ordinary_dividends"))
        if sch_b_values[key] != results.get(f1040_key)]
    if not wrong:
        return None
    return (f"schedule_b_total_mismatch: {'; '.join(wrong)}. The two must "
            f"agree, so this is an error in tenforty, not in your scenario.")


def _names_or_refusal(config: TaxReturnConfig, template: Path,
                      field_path: str, form: str) -> tuple[str, str | None]:
    """The name line, and the refusal when the names do not fit its box."""
    try:
        return printed_names(config, template, field_path, form), None
    except NotImplementedError as refusal:
        return " & ".join(names_on_return(config)), str(refusal)


def _make_k1_from_1120s_allocation(alloc: K1Allocation) -> ScheduleK1:
    """Build a ScheduleK1 instance from a 1120-S computed allocation.

    The 1120-S pipeline produces typed `K1Allocation` dataclasses; the
    1040 pipeline's Sch E Part II compute consumes `ScheduleK1` dataclass
    instances. This is the bridge.

    Carries box 1 (ordinary business income) and box 17 code V (QBI). All
    other ScheduleK1 fields are zero because K1Allocation has no source
    for them — the v1 Schedule K compute is line-1-only — not because the
    bridge drops them.
    """
    answer = alloc.shareholder.material_participation
    return ScheduleK1(
        entity_name=alloc.entity.name,
        entity_ein=alloc.entity.ein,
        entity_type=EntityType.S_CORP,
        # Unanswered is treated as active, as it always has been, and marked
        # as unstated.
        material_participation=answer is not False,
        material_participation_stated=isinstance(answer, bool),
        ordinary_business_income=alloc.box_1_ordinary_business_income,
        # Box 17 code V. Without this the emitted K-1 and its §199A
        # Statement A report QBI of $X while the shareholder's Form 8995
        # sees $0 — the same filing contradicting itself. `box_17v_qbi` is
        # an int (irs_round); qbi_amount is typed float, so convert
        # explicitly rather than letting an int land in a float field.
        qbi_amount=float(alloc.box_17v_qbi),
    )


def _flatten_k1_party(
    prefix: str,
    party: K1AllocationEntity | K1AllocationShareholder,
) -> dict:
    """Flatten a typed K-1-allocation party (entity or shareholder) into
    the prefixed flat keys the K-1 PDF mapping expects.

    The IRS Schedule K-1 PDF combines name, street, city, state, and ZIP
    into a single multi-line text area per party (Part I field B for the
    corporation, Part II field F1 for the shareholder). This helper
    pre-assembles the combined string here so the PDF mapping can stay a
    flat 1:1 dict (one compute key, one PDF cell) instead of needing a
    multi-key string-aggregation pattern in the mapping registry.

    Disambiguation between entity and shareholder uses `isinstance`
    (not `hasattr`): if a future shareholder gains an EIN field — some
    shareholders are entities themselves (trusts, ESOPs) — `hasattr`
    would emit both keys silently. `isinstance` dispatch on the typed
    discriminator surfaces design changes as type errors.

    Render note: the assembled string is

        Name
        Street
        City, ST ZIP

    (newline-separated). After the first end-to-end PDF emit
    succeeds, eyeball the rendered K-1 against the IRS form to confirm
    the cell wraps this format cleanly. If the cell is single-line or
    the form expects a different separator, change the joiner here —
    the mapping shape stays the same.
    """
    name_and_address = (
        f"{party.name}\n"
        f"{party.address.street}\n"
        f"{party.address.city}, {party.address.state} {party.address.zip_code}"
    )
    flat: dict = {
        f"{prefix}_name_and_address": name_and_address,
    }
    if isinstance(party, K1AllocationEntity):
        flat[f"{prefix}_ein"] = party.ein
    elif isinstance(party, K1AllocationShareholder):
        flat[f"{prefix}_ssn_or_ein"] = party.ssn_or_ein
    else:
        raise TypeError(
            f"_flatten_k1_party received unexpected party type: "
            f"{type(party).__name__}"
        )
    return flat


_MFJ_SPOUSE_IDENTITY_FIELDS: tuple[str, ...] = (
    "spouse_first_name", "spouse_last_name", "spouse_ssn")


def refuse_blank_mfj_spouse_identity(config, form: str) -> None:
    """Refuse to print a joint return whose spouse identity is incomplete.

    A married-filing-jointly return names both spouses; printing it with a
    blank spouse first name, last name or SSN would produce a signed joint
    return that identifies only one filer. Pure decision over ``config``
    (whitespace counts as blank); ``form`` names the form in the message.
    Non-joint statuses are not this refusal's business (Single and Head of
    Household spouse fields are refused at load, in the scenario loader).
    """
    if parse_filing_status(config.filing_status) is not (
            FilingStatus.MARRIED_FILING_JOINTLY):
        return
    blank = [f for f in _MFJ_SPOUSE_IDENTITY_FIELDS
             if not str(getattr(config, f) or "").strip()]
    if blank:
        raise ValueError(
            f"{form} PDF emission for a married_filing_jointly return needs "
            "the spouse's identity: "
            + ", ".join(f"`{f}`" for f in blank)
            + " is blank in the scenario config. A joint return is printed "
            "with both spouses' names and SSNs, never half-blank; set the "
            "missing field(s), or change `filing_status` if this is not a "
            "joint return."
        )


def refuse_unanswered_work_authorization(config: TaxReturnConfig) -> None:
    """Refuse to print a Form 1040 whose citizenship and work-authorization
    question is unanswered: by the filer, and by the spouse on a joint return.
    Years whose form has no such question pass. Never consulted by compute."""
    from tenforty import years
    if config.year < years.WORK_AUTHORIZATION_QUESTION_FIRST_YEAR:
        return
    asked = ["us_work_authorized"]
    if parse_filing_status(config.filing_status) is (
            FilingStatus.MARRIED_FILING_JOINTLY):
        asked.append("spouse_us_work_authorized")
    unanswered = [key for key in asked if getattr(config, key) is None]
    if unanswered:
        raise ValueError(
            f"Form 1040 PDF emission for tax year {config.year} needs "
            + " and ".join(f"`{key}`" for key in unanswered)
            + " set to true or false in the scenario config. The form asks: "
            "'At the time you file your return, are you, and your spouse if "
            "filing jointly, a U.S. citizen, U.S. national, or an alien "
            "lawfully authorized to work in the U.S.? (see instructions)'. "
            "Either answer prints; tenforty never answers it for you.")


def _foreign_answers_not_no(config: TaxReturnConfig) -> str | None:
    """The refusal for a return whose foreign account or foreign trust
    question is not answered "no", or None. The loader asks first; this covers
    a return built in code, and a 2021-2025 file with no trust answer."""
    not_no = [key for key in ("has_foreign_accounts", "has_foreign_trust")
              if getattr(config, key) is not False]
    if not not_no:
        return None
    return ("foreign_questions_not_no: Schedule B lines 7a and 8 ask about "
            "foreign accounts and foreign trusts, and tenforty supports only "
            "a return that answers no to both. Not answered false in the "
            "scenario config: " + ", ".join(f"`{key}`" for key in not_no)
            + ".")


def refuse_unless_foreign_answers_are_no(config: TaxReturnConfig) -> None:
    """From the year every return must answer, refuse to print any form
    without both. Earlier years refuse only Schedule B itself."""
    from tenforty import years
    if config.year < years.FOREIGN_TRUST_QUESTION_FIRST_YEAR:
        return
    if refusal := _foreign_answers_not_no(config):
        raise NotImplementedError(refusal)


# First tax year with the Schedule 1-A seniors deduction, which tenforty
# does not model: aged returns from this year on are refused (ruling
# R-senior-1a, ruled 2026-10-14; see the native-filing-statuses ledger).
_SCHEDULE_1A_FIRST_YEAR = 2025


# Schedule R (credit for the elderly or the disabled) AGI limits, keyed by
# (filing status, Form 1040 age boxes checked): at or above these AGIs the
# credit cannot be taken. GUARD-ONLY constants (never computed with; the
# credit is unmodeled): the aged native filer at or under the limit is
# refused. Source: Schedule R instructions, Table 1, team-lead-verified
# 2026-10-14 from the official instructions; statutory IRC §22 amounts,
# not inflation-indexed, so one table serves 2021-2025 (ledger row
# R-sched-r, amended 2026-10-14). Married filing separately is not tabled
# (not on the native grid): an aged MFS filer on the spine is refused.
_SCHEDULE_R_AGI_LIMITS: dict[tuple[str, int], int] = {
    (FilingStatus.SINGLE.value, 1): 17_500,
    (FilingStatus.HEAD_OF_HOUSEHOLD.value, 1): 17_500,
    (FilingStatus.QUALIFYING_WIDOW.value, 1): 17_500,
    (FilingStatus.MARRIED_FILING_JOINTLY.value, 1): 20_000,
    (FilingStatus.MARRIED_FILING_JOINTLY.value, 2): 25_000,
}


# Net investment income tax (Form 8960): the rate and the modified-AGI
# thresholds, IRC §1411(a)(1) and (b). GUARD-ONLY constants: they bound a tax
# the native spine does not compute, and never enter a tax total. Neither is
# indexed for inflation, so one table serves every year.
_NIIT_RATE = 0.038
_NIIT_AGI_THRESHOLDS: dict[str, int] = {
    FilingStatus.SINGLE.value: 200_000,
    FilingStatus.HEAD_OF_HOUSEHOLD.value: 200_000,
    FilingStatus.MARRIED_FILING_JOINTLY.value: 250_000,
    FilingStatus.QUALIFYING_WIDOW.value: 250_000,
    FilingStatus.MARRIED_FILING_SEPARATELY.value: 125_000,
}

# Results key: the most NIIT a native return may owe on top of its computed
# figures, whole dollars. Absent when it can owe none.
NIIT_NOT_COMPUTED_KEY = "niit_not_computed_ceiling"


def form_1040_age_box_values(
        config, aged_born_before: datetime.date) -> dict[str, bool]:
    """The Form 1040 age checkboxes ("You: Were born before ..." / "Spouse:
    Was born before ..."), as a pure decision over ``config``.

    Delegates to ``f1040_spine.age_box_values``, the one implementation of
    the age test, which the native spine's aged standard deduction
    (``f1040_spine.age_boxes``) also reads -- so the printed boxes and the
    deduction cannot disagree. ``aged_born_before`` is the year's exclusive
    cutoff; a joint return without ``spouse_birthdate`` is refused.
    """
    from tenforty.forms import f1040_spine
    return f1040_spine.age_box_values(config, aged_born_before)


def _refuse_unmapped_w2_inputs(flat_inputs: dict, year: int) -> None:
    """FAIL-CLOSED: every flattened W-2 key must have a cell in the year's
    workbook map. The engine skips unmapped input keys, so an unmapped W-2
    (a seventh employer, or -- outside the years whose spouse block is
    mapped -- any spouse W-2 or second employer) would silently drop out of
    the workbook's wage and withholding totals: a partial total presented
    as the whole. Refuse instead, naming the keys."""
    mapped = F1040.INPUTS.get(year, {})
    unmapped = sorted(k for k in flat_inputs
                      if k.startswith("w2_") and k not in mapped)
    if unmapped:
        taxpayer = sum(1 for k in mapped if re.fullmatch(r"w2_wages_\d+", k))
        spouse = sum(1 for k in mapped
                     if re.fullmatch(r"w2_spouse_wages_\d+", k))
        raise NotImplementedError(
            f"This return's W-2s cannot all be written to the tax year "
            f"{year} 1040 workbook: no workbook cell is mapped for "
            f"{', '.join(unmapped)}. The {year} workbook mapping covers "
            f"{taxpayer} employer(s) for the taxpayer and {spouse} for the "
            f"spouse, so these W-2s would silently drop out of the wage and "
            f"withholding totals; the return is refused rather than computed "
            f"on a partial total.")


def _format_mmddyyyy(d) -> str:
    """A date as the IRS printed-form convention MM/DD/YYYY (2020-01-01 ->
    "01/01/2020"), for the 1120-S header items A and E."""
    return d.strftime("%m/%d/%Y")


def _entity_header_values(r) -> dict:
    """Entity identity values for the Form 1120-S page-1 header block, keyed by
    the ``f1120s_entity_*`` names ``PdfF1120S.get_entity_header_fields`` maps.

    Injected at emit from the SCorpReturn (like the CA 100S identity block),
    not produced by ``f1120s.compute``. A superset is returned: the 2021-2024
    forms print one combined "City, ST ZIP" cell while 2025 splits city / state
    / ZIP, and each year's mapping consumes only the keys it has a cell for."""
    a = r.address
    return {
        "f1120s_entity_name": r.name,
        "f1120s_entity_street": a.street,
        "f1120s_entity_city_state_zip": f"{a.city}, {a.state} {a.zip_code}",
        "f1120s_entity_city": a.city,
        "f1120s_entity_state": a.state,
        "f1120s_entity_zip": a.zip_code,
        "f1120s_entity_ein": r.ein,
        "f1120s_entity_s_election_date":
            _format_mmddyyyy(r.s_election_effective_date),
        "f1120s_entity_date_incorporated": _format_mmddyyyy(r.date_incorporated),
        "f1120s_entity_total_assets": r.total_assets,
        "f1120s_entity_shareholder_count": len(r.shareholders),
        "f1120s_officer_title": r.officer_title,
        **_tax_year_header_values(r),
    }


def _unclaimed_property_values(ca) -> dict:
    """Item U(2) date and U(3) dollars / cents, only after a stated "Yes"
    (``validate_unclaimed_property`` has already enforced the dependency)."""
    if ca.filed_unclaimed_property_report is not True:
        return {}
    total_cents = round(ca.unclaimed_property_amount_remitted * 100)
    return {
        "f100s_entity_unclaimed_date": ca.unclaimed_property_report_date,
        "f100s_entity_unclaimed_dollars": total_cents // 100,
        "f100s_entity_unclaimed_cents": f"{total_cents % 100:02d}",
    }


def _k1_tax_year_header_values(r) -> dict:
    """Schedule K-1 (1120-S) header month / day / four-digit-year boxes."""
    b, e = r.tax_year_beginning, r.tax_year_ending
    if b is None or e is None:
        return {}
    return {
        "k1_tax_year_begin_month": b.strftime("%m"),
        "k1_tax_year_begin_day": b.strftime("%d"),
        "k1_tax_year_end_month": e.strftime("%m"),
        "k1_tax_year_end_day": e.strftime("%d"),
        "k1_tax_year_end_year": e.strftime("%Y"),
    }


def _tax_year_header_values(r) -> dict:
    """Short-year header date values for the 1120-S page 1 header cells
    (month/day strings plus the two-digit ending year); {} for a calendar year."""
    b, e = r.tax_year_beginning, r.tax_year_ending
    if b is None or e is None:
        return {}
    return {
        "f1120s_tax_year_begin_md": b.strftime("%m/%d"),
        "f1120s_tax_year_end_md": e.strftime("%m/%d"),
        "f1120s_tax_year_end_yy": e.strftime("%y"),
    }


def _format_rate_percent(rate: float) -> str:
    """Franchise-tax rate as the Form 100S line-21 percentage box prints it:
    0.015 -> "1.5"."""
    return f"{rate * 100:g}"


def _split_ownership_percent(fraction: float) -> tuple[str, str]:
    """Schedule K-1 (100S) Item A renders the allocation % as two boxes,
    "<whole>.<frac>%". Split an ownership fraction (0-1) into the integer part
    and a two-digit fractional part: 1.0 -> ("100", "00"); 0.6 -> ("60", "00");
    0.29 -> ("29", "00"). Uses integer arithmetic on hundredths-of-a-percent
    (rather than float truncation) so the fractional box is structurally
    always two digits in 00-99, never "100"."""
    hundredths = round(fraction * 10000)  # total hundredths of a percent
    whole, frac = divmod(hundredths, 100)
    return str(whole), f"{frac:02d}"


def _ca540_to_yaml_dict(ca540: CA540Return) -> dict:
    """Serialize a CA540Return to a plain dict suitable for YAML emission.

    Called only by ``_emit_ca_resolved_snapshot``; not intended for use
    outside the resolved-snapshot writer path.
    """
    return {
        "estimated_payments": ca540.estimated_payments,
        "use_tax": ca540.use_tax,
        "estimated_tax_penalty": ca540.estimated_tax_penalty,
        "interest_and_penalties": ca540.interest_and_penalties,
        "ptet_credit": ca540.ptet_credit,
        "rrb_tier_1_2_amount": ca540.rrb_tier_1_2_amount,
        "pfl_amount": ca540.pfl_amount,
        "spouse_itemizes": ca540.spouse_itemizes,
        "both_parents_deceased": ca540.both_parents_deceased,
        "full_time_student": ca540.full_time_student,
        "earned_over_half_of_support": ca540.earned_over_half_of_support,
        "business_receipts_under_limit": ca540.business_receipts_under_limit,
        "other_minimum_tax_items": ca540.other_minimum_tax_items,
        "typed_depreciation_old_or_accelerated":
            ca540.typed_depreciation_old_or_accelerated,
        "voluntary_contributions": [
            # Same keys the CA YAML loader reads, so the snapshot's list can
            # be pasted back into a `ca540:` block.
            {"fund_code": v.fund_code, "amount": v.amount}
            for v in ca540.voluntary_contributions
        ],
        "divergences": [
            {
                "source": d.source.name,
                "sch_ca_line": d.sch_ca_line,
                "direction": d.direction.name,
                "amount": d.amount,
                "description": d.description,
                "federal_source": d.federal_source,
                "pub1001_ref": d.pub1001_ref,
                "catalog_id": d.catalog_id,
                "activity": d.activity,
                "note": d.note,
            }
            for d in ca540.divergences
        ],
    }


def _w2_state_tax_could_itemize(scenario: Scenario) -> bool:
    """Whether state tax withheld on W-2s, up to the SALT cap, beats the
    standard deduction by itself. Only then does a filer who entered no
    itemized amounts need a Schedule A. Computing one for any state tax would
    refuse returns that are right today: its refusals cover the SALT phase-out
    and states without an income tax."""
    state_tax = irs_round(sum(w.state_tax_withheld for w in scenario.w2s))
    if not state_tax:
        return False
    from tenforty.forms.f1040_spine import standard_deduction_for
    from tenforty.params.federal import load as _load_federal_params
    params = _load_federal_params(scenario.config.year)
    cap = params.for_status(scenario.config.filing_status).salt_cap_starting
    return min(state_tax, cap) > standard_deduction_for(
        scenario.config, params)


def _scenario_with_effective_itemized(scenario: Scenario) -> Scenario:
    """Return a Scenario whose itemized_deductions field is populated.

    YAML fixtures use ``form1098s`` (a list of Form1098 objects) to carry
    mortgage interest and property tax.  ``forms.sch_a.compute`` reads from
    ``scenario.itemized_deductions`` (an ItemizedDeductions dataclass).  This
    helper bridges the two representations so the native sch_a compute path
    works for both fixture styles without mutating the caller's scenario.

    Merging rules:
    - If ``scenario.itemized_deductions`` is already set, return the scenario
      unchanged (direct itemized_deductions takes precedence; callers that set
      both are already signalling their intent).
    - If ``scenario.form1098s`` is non-empty, synthesize an ItemizedDeductions
      from the summed mortgage_interest and property_tax across all 1098s,
      and their mortgage insurance premiums in a year that deducts them.
      Other ItemizedDeductions fields (medical, state income tax, charity) are
      left at 0.0 — they are not carried on Form 1098.
    - If neither is set, W-2 state tax alone can still itemize: synthesize an
      all-zero ItemizedDeductions, to which forms.sch_a adds that tax
      (``_w2_state_tax_could_itemize``).
    - Otherwise return the scenario unchanged (no itemized deductions).
    """
    if scenario.itemized_deductions is not None:
        return scenario
    if not scenario.form1098s and not _w2_state_tax_could_itemize(scenario):
        return scenario
    total_mortgage = sum(f.mortgage_interest for f in scenario.form1098s)
    total_property_tax = sum(f.property_tax for f in scenario.form1098s)
    effective_itemized = ItemizedDeductions(
        mortgage_interest=total_mortgage,
        property_tax=total_property_tax,
        mortgage_insurance_premiums=(
            mortgage_insurance.form_1098_premiums(scenario)
            if mortgage_insurance.deduction_allowed(scenario.config.year)
            else 0.0),
    )
    return dataclasses.replace(scenario, itemized_deductions=effective_itemized)


def _k1_positive_income(k1: ScheduleK1) -> float:
    """Sum of a K-1's income boxes, each clamped at 0 — a loss in one box never
    lowers the estimate. Used only by the cheap EIC-ceiling gate, where an
    overestimate is safe (see _scenario_in_spine_scope)."""
    return sum(max(0.0, v) for v in (
        k1.ordinary_business_income,
        k1.net_rental_real_estate,
        k1.other_net_rental,
        k1.interest_income,
        k1.ordinary_dividends,
        k1.royalties,
        k1.net_short_term_capital_gain,
        k1.net_long_term_capital_gain,
        k1.other_income,
    ))


def _rental_net_income(r: RentalProperty, tax_year: int, *,
                       mid_quarter: bool) -> float:
    """Net rental income (rents received − all deductible Schedule E expenses).
    Depreciation is the resolved figure for ``tax_year``, never a raw field."""
    return r.rents_received - (
        r.advertising + r.auto_and_travel + r.cleaning_and_maintenance
        + r.commissions + r.insurance + r.legal_and_professional_fees
        + r.management_fees + r.mortgage_interest + r.other_interest
        + r.repairs + r.supplies + r.taxes + r.utilities
        + resolve_depreciation(r, tax_year, mid_quarter=mid_quarter).amount
        + r.other_expenses
    )


# The K-1 boxes that carry business income or loss onto Schedule E Part II.
_K1_BUSINESS_BOXES = (
    "ordinary_business_income", "net_rental_real_estate", "other_net_rental",
    "royalties", "other_income",
)


def ss_withholding_maximum(year: int) -> float:
    """One person's maximum Social Security withholding for ``year``: the
    OASDI wage base times the employee rate, to the cent."""
    from tenforty.params.federal import load as load_params
    return round(load_params(year).ss_wage_base * form_sch_se.SS_EMPLOYEE_RATE,
                 2)


def aggregate_business_losses(scenario: Scenario) -> int:
    """Sum of every LOSS-positioned business item on the return, as a
    positive whole-dollar number, with NO netting of business income against
    it: each Schedule C business's net loss, each K-1 business box that is
    negative, and each Schedule E rental property's net loss.

    This is the quantity the IRC §461(l) guard compares to the threshold. It
    is a deliberate SUPERSET of the true excess-business-loss base (which
    nets business income and gains against the deductions): leaving the
    income out can only make the sum larger, so the guard can over-refuse
    but can never pass a return whose loss the limitation would cut. Inputs
    are read before the passive-loss and at-risk rules for the same reason.

    WHOLE DOLLARS, never below what the forms print. The forms round entry
    lines one by one, so a printed loss can exceed the raw arithmetic by a
    dollar or more; summing raw floats would let a return through whose
    printed loss is over the threshold. So: a Schedule C business contributes
    its PRINTED line 31, a rental property its PRINTED Schedule E line 21,
    and each K-1 loss box is rounded UP (the K-1 row prints its boxes netted
    and its two rental boxes combined, so no per-box rounding matches the
    page; the ceiling is never less than what any of those prints)."""
    mid_quarter = mid_quarter_applies(scenario)
    sch_c = sum(
        max(0, -form_sch_c.printed_net_profit(
            biz, scenario.config.year, mid_quarter=mid_quarter))
        for biz in scenario.schedule_c_businesses)
    k1 = sum(math.ceil(max(0.0, -getattr(k, box)))
             for k in scenario.schedule_k1s for box in _K1_BUSINESS_BOXES)
    rental = sum(
        max(0, -form_sch_e.printed_rental_net(
            r, scenario.config.year, mid_quarter=mid_quarter))
        for r in scenario.rental_properties)
    return sch_c + k1 + rental


def _enforce_refusal_ledger(scenario: Scenario) -> None:
    """Run the scoped-refusal ledger at compute entry: the load-stage entries
    again (a Scenario built in code never passed `load_scenario`, so compute
    does not trust that the loader ran), then the compute-stage entries."""
    enforce_scoped_refusals(scenario, "load")
    enforce_scoped_refusals(scenario, "compute")


@dataclasses.dataclass(frozen=True)
class _FederalFormSpec:
    """One federal individual-return form's fully-prepared emit unit, WITHOUT
    rendering. Built by ``_federal_individual_emit_specs`` so both the full-set
    emit (``_emit_pdfs_internal``) and the selective amendment emit
    (``run_amendment_packet``) drive the SAME per-form path — one fills every
    spec, the other fills only the selector-chosen subset.

    ``name`` is the stable form identifier used both as the ``emit`` dict key
    (preserving the historic keys the emit tests assert) AND as the changed-forms
    selector's form name. ``kind`` is ``"flat"`` (PdfFiller.fill / resolve_fields)
    or ``"repeater"`` (fill_with_repeaters / _expand_repeaters); ``mapping`` and
    ``values`` are that form's already-computed emit inputs.
    """

    name: str
    template: Path
    output_name: str
    values: dict
    # How the form fills: the mapping class's canonical spec
    # (verification.fill.fill_spec_for), flattened or extended as the form
    # needs. Both the render and the changed-forms-selector payload read it,
    # so they see the same fields.
    fill_spec: FillSpec
    # Catalog identity and year for the emit record; copy_id names one of
    # several copies (a Schedule C's business number, a Form 4562's activity).
    form: tuple[str, str]
    key: int
    copy_id: str | None = None
    # Set when this form must not be rendered: the refusal text, raised
    # (NotImplementedError) at render. Building the spec stays allowed, so
    # paths that never print the form (an amendment that does not mail it)
    # are unaffected.
    refusal: str | None = None

    @property
    def kind(self) -> str:  # "flat" | "repeater"
        return self.fill_spec.kind

    @property
    def mapping(self) -> dict:
        return self.fill_spec.mapping

    @property
    def checkbox_states(self) -> dict:
        return self.fill_spec.checkbox_states

    @property
    def derivations(self) -> dict:
        return self.fill_spec.derivations

    @property
    def field_formats(self) -> dict:
        return self.fill_spec.field_formats


def refuse_waiting_forms(year: int, waiting: dict[str, str]) -> None:
    """Refuse a return that needs forms tenforty cannot print yet, naming
    them all at once."""
    if not waiting:
        return
    from tenforty.mappings.catalog import CATALOG
    names = "; ".join(
        f"{CATALOG['federal', form].mapping_cls._FORM_NAME} ({why})"
        for form, why in waiting.items())
    raise NotImplementedError(
        f"federal_forms_not_ready: this tax year {year} return needs forms "
        f"that tenforty cannot print yet: {names}. The return was not "
        "printed and nothing was written. compute_federal still works.")


def refuse_lines_without_their_form(
        year: int, owed: list[LineSource]) -> None:
    """Refuse a Form 1040 line whose amount comes from a form that is not in
    the return."""
    if not owed:
        return
    lines = "; ".join(f"line {s.line} needs {s.title}" for s in owed)
    raise NotImplementedError(
        f"form_1040_line_without_its_form: on this tax year {year} return, "
        f"Form 1040 takes an amount from a form that would not be printed "
        f"with it: {lines}. The return was not printed and nothing was "
        "written.")


def _net_ptc_without_schedule_3(scenario: Scenario,
                                results: dict) -> str | None:
    """The Form 1040 refusal for a net premium tax credit (Juno's ruling):
    line 33 includes it, but it reaches line 33 through Schedule 3 and
    lines 31/32, which tenforty does not produce. None when there is no net
    credit or the scenario states the acknowledgment — which no longer lets
    the return emit: the payments-footing guard (_line_32_unfooted, ruling
    R-P1) refuses it instead. The key stays accepted (removing it is a
    schema break, queued for a 0.3.0 decision); its message must not
    advertise it (ruling R-S4-2)."""
    net_ptc = results.get("f8962_net_ptc") or 0
    if net_ptc <= 0 or scenario.acknowledges_schedule_3_not_produced is True:
        return None
    return (
        f"This return has a net premium tax credit of {net_ptc} (Form 8962 "
        "line 26). Form 1040 line 33 includes it, but the credit reaches "
        "line 33 through Schedule 3 (line 9) and Form 1040 line 31 (and so "
        "line 32), and tenforty does not produce Schedule 3: lines 31 and "
        "32 would print blank, the page will not foot (line 33 would not "
        "equal lines 25d + 26 + 32 as printed), and the Schedule 3 that "
        "line 31 references is not attached. A return with a net premium "
        "tax credit cannot be emitted until tenforty produces Schedule 3 "
        "and carries Form 8962 through to line 31 (that port is in "
        "progress). No acknowledgment bypasses the printed arithmetic: the "
        "1040 must foot as printed.")


# The Form 1040 line-32 components ("total other payments and refundable
# credits", lines 27-31) as result keys. A year prints only the ones its PDF
# maps; the 2021 recovery rebate credit (line 30) has no key at all.
_LINE_32_COMPONENT_KEYS = (
    "eic", "additional_child_tax_credit", "american_opportunity_credit",
    "adoption_credit_8839", "schedule3_payments",
)


def _line_32_unfooted(year: int, results: dict) -> str | None:
    """The Form 1040 payments-footing refusal: ONE implementation, both
    paths, no acknowledgment bypass (ruling R-P1). Two checks, on the
    amounts as they print (a key the year's PDF does not map, or a None,
    prints nothing and counts 0):

    1. line 32 equals the line-32 components tenforty prints — else the
       computation summed in a payment or refundable credit (lines 27-31)
       that tenforty cannot print;
    2. line 33 equals 25d + 26 + 32 — else line 33 carries an amount no
       printed line holds (on the native path, a net premium tax credit,
       which is line-31 content behind Schedule 3).

    None when the page foots."""
    mapped = Pdf1040.get_mapping(year)

    def printed(key: str) -> int:
        value = results.get(key)
        return irs_round(value) if key in mapped and value is not None else 0

    line_32 = results.get("total_other_payments")
    components = {key: irs_round(results[key]) for key in _LINE_32_COMPONENT_KEYS
                  if key in mapped and results.get(key) is not None}
    if line_32 is not None and irs_round(line_32) != sum(components.values()):
        shown = ", ".join(f"{key} {value}" for key, value in components.items())
        return (
            f"Form 1040 line 32 (total other payments and refundable credits) "
            f"is {irs_round(line_32)} as computed, but the line-32 components "
            f"tenforty prints add up to {sum(components.values())} "
            f"({shown or 'none'}). The computation included a payment or "
            "refundable credit (Form 1040 lines 27-31) that tenforty cannot "
            "print, so the page would not foot (line 32 would not equal the "
            "lines above it as printed). tenforty does not yet support this "
            "return.")
    line_33 = results.get("total_payments")
    if line_33 is None:
        return None
    # 2026 adds line 32c, which repeats 32a, to line 33 in place of line 32.
    added = "32c" if "other_payments_after_schedule_3a" in mapped else "32"
    parts = (printed("federal_withheld"), printed("estimated_tax_payments"),
             printed("total_other_payments"))
    if irs_round(line_33) == sum(parts):
        return None
    net_ptc = results.get("f8962_net_ptc") or 0
    cause = (
        f" The difference includes a net premium tax credit of {net_ptc} "
        "(Form 8962 line 26), which reaches line 33 through Schedule 3 line 9 "
        "and Form 1040 line 31; tenforty does not produce Schedule 3, so "
        "line 31 cannot print. The Schedule 3 / Form 8962 emit leg is the "
        "path forward; until it lands this return is refused, with or "
        "without `acknowledges_schedule_3_not_produced`."
        if net_ptc else "")
    return (
        f"Form 1040 line 33 (total payments) is {irs_round(line_33)}, but "
        f"lines 25d + 26 + {added} as printed are {parts[0]} + {parts[1]} + "
        f"{parts[2]} = {sum(parts)}: the page would not foot.{cause}")


@dataclasses.dataclass(frozen=True)
class _FederalEmitPlan:
    """What ``_federal_individual_emit_plan`` prepared: the per-form specs,
    plus the facts about the Form 4562 copies that the depreciation audit
    workbook is handed exactly as the copies were handed them."""

    specs: list[_FederalFormSpec]
    # The return's mid-quarter 40% answer: worked out ONCE, handed to every
    # Form 4562 copy, and handed on unchanged to the audit workbook.
    mid_quarter: bool
    # Every depreciation activity's share of that test's two totals, in
    # whole cents (`resolver.mid_quarter_bases_by_activity`).
    activity_bases: tuple
    # recon key -> the values that activity's Form 4562 copy is filled from
    # (keyed by recon key also when the return has one copy).
    form_4562_copies: dict[str, dict]


# Standing caveat (spec §4): the changed-forms selector compares two
# tenforty-computed pictures, so it structurally CANNOT see a form the filed
# return carried that tenforty does not model. Always printed on the manifest.
_ERRONEOUS_INCLUSION_CAVEAT: str = (
    "Selection compares tenforty-computed as-filed vs corrected; a form the "
    "filed return included that tenforty does not model cannot be detected "
    "here — preparer must confirm."
)

# Why the corrected Form 1040 is in every packet, changed or not.
_FORM_1040_REQUIRED: str = "required by the Form 1040-X instructions"

# Federal compute-only year (years.FEDERAL_COMPUTE_ONLY_YEARS): the 1040-X
# emits, but no year-keyed individual-form PDFs exist to attach.
_FEDERAL_COMPUTE_ONLY_NOTE: str = (
    "compute-only year: individual-form attachment emit unavailable; "
    "preparer supplies the corrected Form 1040 and the changed forms."
)

# CA compute-only year (years.CALIFORNIA_COMPUTE_ONLY_YEARS): Schedule X emits
# (year packs exist for every amendable CA year), but the COMPLETE amended 540
# — which per spec §3 IS the CA amendment — cannot emit (540 emit needs a
# CALIFORNIA_YEARS pack). A materially bigger hole than the federal note, so it
# gets its own distinct line.
_CA_COMPUTE_ONLY_NOTE: str = (
    "amended Form 540 must be prepared separately; only Schedule X emitted."
)

# §4a: a flagged CA S-corp run marks the corrected 100S + K-1(100S) as amended,
# but the CA S-corp AMENDMENT itself files on Form 100X — which tenforty does
# not emit. This LOUD note is dropped into the output dir so the preparer can
# never mistake the emitted corrected return for the whole filing.
_CA_SCORP_100X_NOTE: str = (
    "CA S-CORP AMENDMENT — READ FIRST\n"
    "================================\n\n"
    "CA S-corp amendment files on Form 100X, which tenforty does not emit; "
    "the amended-marked Form 100S + K-1(100S) emitted here are the complete "
    "corrected return that accompanies a preparer-completed 100X.\n"
)


@dataclasses.dataclass(frozen=True)
class MailedFile:
    """One file in the amendment mailing packet: its filename, a short
    human description, and WHY it is included ("changed" / "new" /
    "amendment form" / "complete amended return" / ``_FORM_1040_REQUIRED``)."""

    filename: str
    description: str
    reason: str


@dataclasses.dataclass(frozen=True)
class CADivergenceRow:
    """One rendered Schedule CA divergence line for the packet manifest: the
    catalog id, its description, its source citation, and — when applicable —
    the applied amount and the filer's provenance note."""

    catalog_id: str
    description: str
    citation: str
    amount: float | None = None
    note: str | None = None


@dataclasses.dataclass(frozen=True)
class CADivergenceTrail:
    """The three-bucket audit trail of Schedule CA divergences on a return
    (spec §2.6): what the catalog auto-applied, what the filer supplied, and
    what the filer examined and dismissed as not applicable."""

    auto_applied: tuple[CADivergenceRow, ...] = ()
    user_supplied: tuple[CADivergenceRow, ...] = ()
    reviewed_not_applicable: tuple[CADivergenceRow, ...] = ()

    @classmethod
    def build(
        cls, ca540: CA540Return, federal_results: dict, year: int,
    ) -> "CADivergenceTrail":
        """Materialize the trail from a resolved CA return.

        - Auto-applied: the CATALOG_AUTO divergences that fired
          (``derive_auto_divergences``), each with its amount + catalog citation.
        - User-supplied: the id-keyed USER divergences on ``ca540``, each with
          its amount, citation, and note.
        - Reviewed-not-applicable: ``ca540.reviewed_divergence_ids``, resolved to
          catalog entries for description + citation.
        """
        auto = tuple(
            CADivergenceRow(
                catalog_id=d.catalog_id,
                description=d.description,
                citation=entry_citation(resolve_divergence_id(year, d.catalog_id)),
                amount=d.amount,
            )
            for d in form_sch_ca.derive_auto_divergences(
                federal_results, year, ca540=ca540)
        )
        user = tuple(
            CADivergenceRow(
                catalog_id=d.catalog_id,
                description=d.description,
                citation=(
                    entry_citation(resolve_divergence_id(year, d.catalog_id))
                    if d.catalog_id is not None else (d.pub1001_ref or "")
                ),
                amount=d.amount,
                note=d.note,
            )
            for d in ca540.divergences
            if d.source is DivergenceSource.USER
        )
        reviewed = tuple(
            CADivergenceRow(
                catalog_id=entry.id,
                description=entry.description,
                citation=entry_citation(entry),
            )
            for entry in (
                resolve_divergence_id(year, rid)
                for rid in ca540.reviewed_divergence_ids
            )
        )
        return cls(
            auto_applied=auto,
            user_supplied=user,
            reviewed_not_applicable=reviewed,
        )


@dataclasses.dataclass(frozen=True)
class PacketManifest:
    """The printed contents of an amendment mailing packet (spec §6).

    ``mailed_files`` is every file that mails, each tagged with why. ``dropped``
    is the team-lead-ruled class of forms the FILED return carried that the
    corrected return no longer needs (not attached — noted for the preparer's
    explanation). ``caveats`` always carries the spec §4 erroneous-inclusion
    caveat, plus any compute-only notes and the empty-selection note. ``render``
    produces the human-readable ``packet_manifest.txt`` body.
    """

    year: int
    mailed_files: tuple[MailedFile, ...]
    dropped: tuple[str, ...]
    caveats: tuple[str, ...]
    ca_divergences: CADivergenceTrail = dataclasses.field(
        default_factory=CADivergenceTrail)
    # The assembled amendment-form values the packet was filled from: every
    # ``forms.f1040x.assemble`` key and, when the packet has a CA side, every
    # ``forms.schedule_x.assemble_ca`` key, in one flat dict (the two key sets
    # are disjoint by prefix). For callers that summarize a packet; NOT part of
    # the printed manifest, nor of equality or hashing.
    values: Mapping[str, object] = dataclasses.field(
        default_factory=dict, compare=False, repr=False)
    # Every form the packet filled (verification.record; ruling A6): read it
    # from the returned manifest itself. NOT part of the printed manifest,
    # nor of equality or hashing.
    record: EmitRecord = dataclasses.field(
        default_factory=EmitRecord, compare=False, repr=False)

    def render(self) -> str:
        lines: list[str] = [
            f"Amendment packet manifest — tax year {self.year}",
            "=" * 60,
            "",
            "Files to mail:",
        ]
        for mf in self.mailed_files:
            lines.append(f"  - {mf.filename}: {mf.description} [{mf.reason}]")
        lines.append("")
        lines.append("Forms no longer applicable (NOT attached):")
        if self.dropped:
            for form in self.dropped:
                lines.append(
                    f"  - {form}: no longer applies — not attached; preparer "
                    f"notes in explanation."
                )
        else:
            lines.append("  (none)")
        lines.append("")
        lines.append("Caveats:")
        for caveat in self.caveats:
            lines.append(f"  - {caveat}")
        lines.append("")
        lines.extend(self._render_ca_divergences())
        return "\n".join(lines)

    def _render_ca_divergences(self) -> list[str]:
        """The CA Schedule CA divergences section (spec §2.6): three buckets,
        each row carrying its citation. Rendered deterministically; an empty
        bucket prints ``(none)`` so the trail is auditable even when a return
        has no divergence in a given bucket (or no CA side at all)."""
        trail = self.ca_divergences
        lines = ["California Schedule CA divergences:"]

        lines.append("  Auto-applied (catalog-derived):")
        if trail.auto_applied:
            for r in trail.auto_applied:
                lines.append(
                    f"    - {r.catalog_id}: {r.description} "
                    f"— ${r.amount:,.2f} [{r.citation}]"
                )
        else:
            lines.append("    (none)")

        lines.append("  User-supplied:")
        if trail.user_supplied:
            for r in trail.user_supplied:
                note = f" — note: {r.note}" if r.note else ""
                lines.append(
                    f"    - {r.catalog_id}: {r.description} "
                    f"— ${r.amount:,.2f} [{r.citation}]{note}"
                )
        else:
            lines.append("    (none)")

        lines.append("  Reviewed and not applicable:")
        if trail.reviewed_not_applicable:
            for r in trail.reviewed_not_applicable:
                lines.append(
                    f"    - {r.catalog_id}: {r.description} [{r.citation}]"
                )
        else:
            lines.append("    (none)")

        lines.append("")
        return lines


def refuse_joint_schedule_c(scenario: Scenario) -> None:
    """FAIL-CLOSED: a married-filing-jointly return with any Schedule C.

    Schedule SE is figured PER PERSON: each spouse's self-employment
    earnings are coordinated with THAT spouse's own Social Security wages
    (line 8a) against the wage base. tenforty computes one Schedule SE and
    ``ScheduleCBusiness`` has no owner, so on a joint return it can neither
    attribute a business to a spouse nor keep the other spouse's W-2 wages
    out of line 8a -- a spouse's wages would consume the wage base and
    understate the self-employment tax (and with it the half-SE deduction
    and QBI). There is no acknowledge-and-proceed: the correct figures need
    the unmodeled per-person computation.
    """
    if (parse_filing_status(scenario.config.filing_status)
            is FilingStatus.MARRIED_FILING_JOINTLY
            and scenario.schedule_c_businesses):
        raise NotImplementedError(
            "This married_filing_jointly return has Schedule C business "
            "income. Schedule SE is figured per person -- each spouse's "
            "self-employment earnings against that spouse's own Social "
            "Security wages -- and tenforty computes only one Schedule SE. "
            "A Schedule C business also has no owner field, so tenforty "
            "cannot tell which spouse the business belongs to. Per-person "
            "Schedule SE and Schedule C owner attribution are not modeled, "
            "so the self-employment tax (and the half-SE deduction and QBI "
            "that follow from it) cannot be computed correctly. File this "
            "return by hand.")


# Not on the native grid in any year, and never will be routed elsewhere: the
# vendor workbook refuses both itself, and is only a cross-check in tests.
_UNSUPPORTED_STATUSES = {
    FilingStatus.MARRIED_FILING_SEPARATELY: "married filing separately",
    FilingStatus.QUALIFYING_WIDOW: "qualifying surviving spouse",
}


def refuse_unsupported_filing_status(scenario: Scenario) -> None:
    """FAIL-CLOSED, before anything else is asked or calculated."""
    label = _UNSUPPORTED_STATUSES.get(
        parse_filing_status(scenario.config.filing_status))
    if label is not None:
        raise NotImplementedError(
            f"tenforty cannot prepare a {label} return yet, for any tax "
            f"year. No part of this return was calculated. Prepare it "
            f"another way. Do not pick a different filing status to get past "
            f"this.")


# The dependents refusal, ONE string: later lanes extend it here (e.g. a
# head-of-household qualifying-person clause), never at a call site.
DEPENDENTS_REFUSAL = (
    "This return lists {count} dependent{plural}, and tenforty does not "
    "model dependents on any compute path yet. The Child Tax Credit / Credit "
    "for Other Dependents (Schedule 8812, Form 1040 line 19) is not computed, "
    "so the tax would be overstated. No dependents input reaches the "
    "workbook path either, so it figures the return as childless: no Child "
    "Tax Credit, and any Earned Income Credit figured without qualifying "
    "children. And the Form 1040 PDF mapping has no fields for the "
    "Dependents section (names, SSNs, relationships, credit checkboxes), so "
    "the printed return could not be facially complete. There is no "
    "acknowledge-and-proceed. File this return by hand, or wait for the "
    "dependents release, which adds Schedule 8812 and the Dependents "
    "section.")

# Appended to DEPENDENTS_REFUSAL when the return carries a head_of_household
# block (spec §7): it names which fact to correct and never invites deleting
# a real claim. The spec text's closing remedy sentence ("File this return by
# hand or wait for 0.2.1.") is dropped (team-lead ruling 2026-10-16): the
# base message already ends with that remedy, so the filer reads it once.
DEPENDENTS_REFUSAL_HOH_CLAUSE = (
    "Your head-of-household qualifying person "
    "(`head_of_household.qualifying_person`) is separate from `dependents`: "
    "if you are NOT claiming that person as a dependent — for example, a "
    "child whose exemption you released to the other parent on Form 8332 "
    "— remove them from `dependents`; the qualifying person alone "
    "completes FTB 3532. If you ARE claiming them, do not remove them to get "
    "past this refusal: the return would understate your credits.")


def refuse_dependents(scenario: Scenario) -> None:
    """FAIL-CLOSED: any return with claimed dependents, on every path.

    tenforty does not model dependents: Schedule 8812 (Form 1040 line 19) is
    never computed on the native spine, the workbook path receives no
    dependents input (it computes the return as childless), and the Form
    1040 PDF mapping has no Dependents-section fields. A non-empty
    ``dependents`` list refuses, with no acknowledge-and-proceed, until the
    dependents release. Called from the compute core
    (``_compute_1040_pipeline_core``, after the other pre-split refusals and
    before the native/workbook split) and the shared emit chokepoint
    (``_federal_individual_emit_plan``, before any form is prepared).
    """
    count = len(scenario.config.dependents)
    if count:
        message = DEPENDENTS_REFUSAL.format(
            count=count, plural="" if count == 1 else "s")
        if scenario.config.head_of_household is not None:
            message = f"{message} {DEPENDENTS_REFUSAL_HOH_CLAUSE}"
        raise NotImplementedError(message)


def _niit_income_bound(scenario: Scenario, results: dict) -> int:
    """The most net investment income the return can have, whole dollars.

    A SUPERSET of Form 8960 line 12, for the same reason
    `aggregate_business_losses` is one: no investment expense is taken and no
    loss offsets anything. Whether a loss counts turns on facts the scenario
    does not carry. Even a loss on a stock sale might not: the shares may be a
    stake in an active business, whose loss Form 8960 line 5c takes out.

    A state refund is investment income to the extent the refunded tax was
    deducted on an earlier year's Form 8960. That can be more than the part
    taxed on Schedule 1 line 1, so once any of it is taxed, all of it counts.

    Entries are rounded UP one by one, because the forms round line by line:
    the bound is never under what any of them prints. Read from the scenario,
    since emit accepts a results dict with keys missing.

    NOT counted, and the limits of the guard:

      * Schedule C income. Every modeled business is one the filer materially
        participates in (line G); a stated "no" refuses.
      * Ordinary business income of a K-1 marked `material_participation`.
        The K-1 of the return's own S corporation is marked so unless the
        shareholder answers no.
      * A business of trading in securities or commodities, whose income is
        investment income even with material participation (IRC §1411(c)(2)).
        No scenario field says a business is one.
    """
    year = scenario.config.year
    mid_quarter = mid_quarter_applies(scenario)
    sources = [
        *(f.interest for f in scenario.form1099_int),
        *(d.ordinary_dividends for d in scenario.form1099_div),
        *(d.capital_gain_distributions for d in scenario.form1099_div),
        # The adjustment is a Form 8949 column of its own, rounded apart.
        *(math.ceil(lot.proceeds - lot.cost_basis)
          + math.ceil(lot.other_basis_adjustment
                      + lot.wash_sale_loss_disallowed)
          for lot in scenario.form1099_b),
        *(form_sch_e.printed_rental_net(r, year, mid_quarter=mid_quarter)
          for r in scenario.rental_properties),
        *(box for k in scenario.schedule_k1s for box in (
            k.interest_income, k.ordinary_dividends, k.royalties,
            k.net_short_term_capital_gain, k.net_long_term_capital_gain,
            k.net_rental_real_estate, k.other_net_rental, k.other_income)),
        *(k.ordinary_business_income for k in scenario.schedule_k1s
          if not k.material_participation),
    ]
    if results.get("sch_1_line_1_taxable_refunds") != 0:
        sources += [g.state_tax_refund for g in scenario.form1099_g]
    return sum(math.ceil(max(0, source)) for source in sources)


def unmodeled_niit_ceiling(scenario: Scenario, results: dict) -> int:
    """The most net investment income tax (Form 8960) missing from a computed
    return, in whole dollars; 0 when, within the limits `_niit_income_bound`
    states, it can owe none.

    ``scenario`` must be the EFFECTIVE scenario (synthesized K-1s appended).

    NIIT is 3.8% of the smaller of net investment income and the excess of
    modified AGI over the status threshold. Modified AGI is AGI here: what the
    two differ by (foreign earned income, foreign corporations and funds) is
    not modeled. Net investment income is not computed; `_niit_income_bound`
    stands in for it. So a nonzero ceiling may sit on a return whose exact
    NIIT is zero.

    The workbook path computes its own Form 8960, so its results have nothing
    missing. The harvested ``tax_liability_line24`` is what marks them, read
    as `f4868.total_tax_liability_line_24` reads it.
    """
    if results.get("tax_liability_line24") is not None:
        return 0
    investment_income = _niit_income_bound(scenario, results)
    if not investment_income:
        return 0
    agi = results.get("agi")
    if agi is None:
        # Emit accepts a results dict with keys missing. A missing AGI read as
        # 0 would pass every return, so bound it by gross income instead.
        year = scenario.config.year
        mid_quarter = mid_quarter_applies(scenario)
        agi = investment_income + sum(math.ceil(max(0, amount)) for amount in (
            *(w.wages for w in scenario.w2s),
            *(form_sch_c.printed_net_profit(biz, year, mid_quarter=mid_quarter)
              for biz in scenario.schedule_c_businesses),
            *(k.ordinary_business_income for k in scenario.schedule_k1s
              if k.material_participation),
            *(amount for g in scenario.form1099_g for amount in (
                g.unemployment_compensation, g.rtaa_payments, g.taxable_grants,
                g.agriculture_payments, g.market_gain)),
        ))
    status = parse_filing_status(scenario.config.filing_status).value
    excess_agi = agi - _NIIT_AGI_THRESHOLDS[status]
    if excess_agi <= 0:
        return 0
    return irs_round_product(min(investment_income, excess_agi), _NIIT_RATE)


def refuse_unmodeled_niit(scenario: Scenario, results: dict, *,
                          subject: str = "This return") -> None:
    """FAIL-CLOSED at emit: a native return that may owe the net investment
    income tax. Its Form 1040 line 24 would be too low and its refund too
    high, on the 1040, the 4868 and the 1040-X alike.

    Emit rather than compute. The Form 540 is derived from the federal compute
    and no line of it depends on NIIT; and every return with gains taxed at
    20% is over the threshold, so a compute refusal would leave that bracket
    out of the parity battery. Compute states the ceiling in its results
    instead (``NIIT_NOT_COMPUTED_KEY``). It is recomputed here, because emit
    may be handed results that did not come from ``compute_federal``.
    """
    ceiling = unmodeled_niit_ceiling(scenario, results)
    if ceiling:
        raise NotImplementedError(
            f"{subject} may owe up to ${ceiling:,} of net investment income "
            f"tax (Form 8960, Schedule 2 line 12), which applies to investment "
            f"income when AGI is over a threshold for the filing status. "
            f"tenforty does not compute that tax here, so every line that "
            f"includes it (Form 1040 line 24, the refund or amount owed, Form "
            f"1040-X line 10) could be wrong. The estimate is an upper limit: "
            f"it takes no deductions and offsets no losses, so the true tax "
            f"may be less, or zero. There is no acknowledge-and-proceed: "
            f"prepare the federal return by hand.")


def eic_gate_child_count(config: TaxReturnConfig) -> int:
    """The number of qualifying children the EIC-ceiling gate assumes.

    Claimed dependents, plus one for every head-of-household return
    (ruling R-eic-count-by-status). Its qualifying person (schema rule 13:
    the qualifying-child path only) may be the filer's EIC qualifying child
    without being claimed as a dependent -- under a Form 8332 release the
    custodial parent keeps the EIC (IRS Pub. 596, Rule 9). Keyed on the
    status, not on ``config.head_of_household``, so a directly built config
    without the block is never under-counted. Over-counting raises the
    ceiling, the safe direction for the gate."""
    hoh = (parse_filing_status(config.filing_status)
           is FilingStatus.HEAD_OF_HOUSEHOLD)
    return len(config.dependents) + (1 if hoh else 0)


def eic_possible(effective_scenario: Scenario) -> bool:
    """The CHEAP published-threshold EIC test — it never computes the
    credit. True when the return has positive earned income (W-2 wages plus
    the Schedule C estimate) and an AGI estimate below the year's EIC income
    ceiling for its child-candidate count (``eic_gate_child_count``). The
    ceiling is the MFJ (largest) column and the estimate errs high, as the
    comments below explain. Moved verbatim out of the routing gate
    (childless-EITC spec §7.1): it now feeds the pre-split child-candidate
    refusal and the transitional routing clause."""
    from tenforty.params.federal import load as load_params
    cfg = effective_scenario.config
    earned_income = sum(w.wages for w in effective_scenario.w2s)
    # Earned income for the EIC gate includes Schedule C net profit (the
    # same non-raising estimates the AGI estimate below uses): a filer
    # with no W-2 but a small business is the EIC's core population.
    sch_c_profit = 0.0
    if effective_scenario.schedule_c_businesses:
        sch_c_profit = sum(
            form_sch_c.net_profit_estimate(
                biz, cfg.year,
                mid_quarter=mid_quarter_applies(effective_scenario))
            for biz in effective_scenario.schedule_c_businesses)
    if earned_income + sch_c_profit <= 0:
        # No earned income → no EIC possible.
        return False

    params = load_params(cfg.year)
    ceilings = params.eic_income_ceiling or {}
    if not ceilings:
        # No ceiling data → cannot cheaply rule EIC in or out; as before the
        # move, the return is treated as not EIC-possible.
        return False

    # Cheap AGI estimate for the EIC-ceiling gate — include ALL scenario
    # income components, not wages + interest + ordinary dividends only. A
    # filer whose income is K-1 / rental / capital-gain rather than wages is
    # still high-AGI and EIC-INELIGIBLE, and must stay on the validated
    # native spine; the old wages-only estimate mis-routed such a filer to
    # the workbook (real AGI 133k read as 15k during the 2022 reconcile).
    # Every component here EXCEPT Schedule C (see its own note below) is
    # clamped at 0, so this estimate only ever RISES
    # vs the old wages-only value: it can route MORE scenarios native, never
    # fewer, and leaves a genuinely low-income filer (no other income)
    # unchanged. Overestimating is safe for the gate — it rules EIC OUT
    # only when the estimate CLEARS the ceiling; a possibly-eligible
    # low-income filer stays below it, and the callers then refuse the
    # return or, on a cell without a native credit, keep it off the spine.
    # (Adjustments are ignored, which can only make the estimate higher than
    # true AGI — same safe direction.)
    mid_quarter = mid_quarter_applies(effective_scenario)
    agi_estimate = (
        earned_income
        + sum(f.interest for f in effective_scenario.form1099_int)
        + sum(f.ordinary_dividends + f.capital_gain_distributions
              for f in effective_scenario.form1099_div)
        + sum(g.unemployment_compensation + g.state_tax_refund
              + g.rtaa_payments + g.taxable_grants
              + g.agriculture_payments + g.market_gain
              for g in effective_scenario.form1099_g)
        + sum(_k1_positive_income(k)
              for k in effective_scenario.schedule_k1s)
        + sum(max(0.0, _rental_net_income(
                  r, cfg.year, mid_quarter=mid_quarter))
              for r in effective_scenario.rental_properties)
        + max(0.0, sum(b.proceeds - b.cost_basis
                       for b in effective_scenario.form1099_b))
        # Schedule C net profit OR LOSS, netted across businesses and NOT
        # clamped. Every other component above is clamped at 0 (an
        # overestimate), but a Schedule C loss is now a real, allowed
        # reduction of AGI: clamping it would let a filer whose WAGES
        # clear the ceiling but whose wages-less-loss do not read as not
        # EIC-possible, skipping the refusals this test feeds (a
        # child-candidate return, tax year 2021). Counting the loss keeps
        # that possibly-eligible filer under them (fail-closed).
        # This estimate runs BEFORE sch_c.compute's refusals, so it uses
        # the non-raising estimate (summed once above, for earned income).
        + sch_c_profit
    )
    num_children = min(eic_gate_child_count(cfg), max(ceilings))
    ceiling = ceilings.get(num_children, max(ceilings.values()))
    # Below the ceiling → possibly EIC-eligible.
    return agi_estimate < ceiling


def refuse_eic_with_child_candidate(scenario: Scenario) -> None:
    """FAIL-CLOSED, pre-split and unconditional (childless-EITC spec §7.1;
    replaces refuse_hoh_possible_eic): an EIC-possible return with a
    qualifying-child CANDIDATE refuses. tenforty computes only the childless
    credit, so such a return must never compute — natively it would get the
    childless credit (zero for head of household, which the childless
    credit excludes), a silent drop of a credit the filer may be owed
    (spec §7.2's hazard box; HohEicEquivalenceTests pin this).

    Candidate count = ``eic_gate_child_count`` (claimed dependents, plus one
    for head of household). Called after ``refuse_dependents`` in the
    compute core and the emit chokepoint, so a dependent-bearing return
    names its real cause; today only head of household reaches this."""
    config = scenario.config
    if eic_gate_child_count(config) == 0 or not eic_possible(scenario):
        return
    if (parse_filing_status(config.filing_status)
            is not FilingStatus.HEAD_OF_HOUSEHOLD):
        raise NotImplementedError(
            "This return may be eligible for the Earned Income Credit with a "
            "qualifying child, which tenforty does not compute. File this "
            "return by hand.")
    raise NotImplementedError(
        "This head_of_household return may be eligible for the Earned Income "
        "Credit with a qualifying child: its earned income and estimated AGI "
        "are below the tax year's EIC income ceiling for one qualifying "
        "child, counting the head-of-household qualifying person. tenforty "
        "does not compute the EIC with a qualifying child on any path: the "
        "native 1040 path computes only the childless credit, and the workbook "
        "path would compute the credit as if you had no qualifying child. A "
        "qualifying child whose dependency exemption you released to the "
        "other parent "
        "on Form 8332 still counts for your EIC as the custodial parent (IRS "
        "Pub. 596, Rule 9). There is no acknowledge-and-proceed: the return "
        "would miss a refundable credit you may be owed. File this return by "
        "hand.")


# Tax years whose EIC-possible returns refuse, and why. 2021 (ruling R-S8-21):
# feature-frozen, its native EIC will never be built, so the transitional
# workbook route is closed for it.
_EIC_NOT_MODELED: dict[int, str] = {
    2021: (
        "eic_2021_not_modeled: this return may qualify for the Earned Income "
        "Credit: its earned income and estimated AGI are below the 2021 EIC "
        "income ceiling. That test is deliberately conservative, so the "
        "return may not actually qualify. tenforty does not model the 2021 "
        "Earned Income Credit: the American Rescue Plan Act's one-year rules "
        "are permanently out of scope. Computing without the credit could "
        "understate the refund, so this return is refused. File this return "
        "by hand."),
    2026: (
        "eic_2026_schedule_3a_not_modeled: this return may qualify for the "
        "Earned Income Credit (EIC). For 2026 the credit requires Schedule "
        "3-A, which is not final and which tenforty does not support. This "
        "test is deliberately broad, so you may not qualify. You have two "
        "choices. (1) If you may want the credit, wait until tenforty "
        "supports Schedule 3-A. (2) If you do not want the credit, or know "
        "that you do not qualify, set `declines_eic: true` under `config` in "
        "the scenario. That checks Form 1040 line 27c and claims no credit. "
        "If you do qualify, declining may give up money you are owed."),
}


def declines_eic(config: TaxReturnConfig) -> bool:
    """The filer declined the EIC, in a year whose Form 1040 lets them.
    Exactly True: a scenario built in code skips the loader's type check."""
    from tenforty import years as year_manifest
    return (config.declines_eic is True
            and config.year in year_manifest.EIC_DECLINABLE_YEARS)


def refuse_eic_not_modeled(scenario: Scenario) -> None:
    """FAIL-CLOSED, pre-split: in a year listed in ``_EIC_NOT_MODELED``, a
    return that may qualify for the EIC refuses on every filing status, rather
    than reach the workbook or compute natively with no credit. Keys on
    ``eic_possible``, which leans toward refusing. Runs after
    ``refuse_dependents`` and ``refuse_eic_with_child_candidate`` in the
    compute core and the emit chokepoint, so a return those refuse names that
    year-independent cause. A filer who declined the credit is let through."""
    message = _EIC_NOT_MODELED.get(scenario.config.year)
    if (message is None or declines_eic(scenario.config)
            or not eic_possible(scenario)):
        return
    raise NotImplementedError(message)


_EIC_FACT_LABELS = {
    "ssn_valid_for_employment": "has no SSN valid for the EIC",
    "nonresident_alien_any_part_of_year":
        "was a nonresident alien for part of the year",
    "main_home_in_us_more_than_half_year":
        "did not have a main home in the United States for more than half "
        "the year",
    "could_be_qualifying_child_of_another":
        "could be the qualifying child of another person",
    "can_be_claimed_as_dependent":
        "can be claimed as a dependent on someone else's return",
}
_EIC_FAVORABLE = {
    "ssn_valid_for_employment": True,
    "nonresident_alien_any_part_of_year": False,
    "main_home_in_us_more_than_half_year": True,
    "could_be_qualifying_child_of_another": False,
    "can_be_claimed_as_dependent": False,
}


# Net SE earnings factor (IRC §1402(a)(12): 100% less half of 15.3%),
# constant 2021-2025 (ruling R-S8-17).
_SE_NET_EARNINGS_FACTOR = 0.9235


def refuse_caleitc_not_modeled(scenario: Scenario) -> None:
    """FAIL-CLOSED (spec §12.11; rulings R-S8-12, R-S8-14, R-S8-17):
    tenforty does not compute Form 540 line 75 (CalEITC) or line 76 (YCTC),
    so a CA return that could claim either refuses rather than file with
    the credit silently omitted. The FTB 3514 earned-income definition is
    not modeled, so the reading is the most inclusive one: the W-2 term is
    the lesser of total wages and the CA box-16 wages — the CA reading only
    when some W-2 is attributed to CA — plus Schedule C profit and
    partnership SE earnings, a positive amount as net SE earnings (x
    0.9235), a loss in full: both lean toward refusing. Refuse when 0 <
    earned <= the year's ceiling (inclusive), or earned <= 0 with any
    dependent (YCTC needs no earned income); earned <= 0 with no dependent
    is ineligible for both."""
    from tenforty.params import california as ca_params
    cfg = scenario.config
    ceiling = ca_params.load(cfg.year).caleitc_max_earned_income
    wages = sum(w.wages for w in scenario.w2s)
    attributed = [w for w in scenario.w2s if w.state == "CA"]
    if attributed:
        wages = min(wages, sum(w.state_wages for w in attributed))
    amounts = [form_sch_c.net_profit_estimate(
        biz, cfg.year, mid_quarter=mid_quarter_applies(scenario))
        for biz in scenario.schedule_c_businesses]
    amounts += [k1.partnership_self_employment_earnings
                for k1 in scenario.schedule_k1s]
    earned = wages + sum(a * _SE_NET_EARNINGS_FACTOR if a > 0 else a
                         for a in amounts)
    if 0 < earned <= ceiling or (earned <= 0 and cfg.dependents):
        raise NotImplementedError(
            f"caleitc_not_modeled: this California return may qualify for "
            f"the California Earned Income Tax Credit or the Young Child Tax "
            f"Credit (FTB 3514; Form 540 line 75 and line 76), which tenforty "
            f"does not compute: its earned income (${earned:,.0f}) is at or "
            f"under the {cfg.year} CalEITC maximum of ${ceiling:,}"
            + (" with a dependent" if earned <= 0 else "")
            + ". Refusing rather than file the return with a credit the "
            f"filer may be owed left off.")


class WorkbookEicInconsistent(NotImplementedError):
    """Ruling R-S7-10: the recalculated workbook declares no earned income
    credit (NoEICredit TRUE) yet its line 27 carries one. `harvested` is the
    engine's output for the refused return, kept for diagnosis."""

    def __init__(self, message: str, harvested: dict):
        super().__init__(message)
        self.harvested = harvested


def refuse_inconsistent_workbook_eic(raw: dict) -> None:
    """FAIL-CLOSED (rulings R-S7-10, R-S7-10a). In every workbook year the
    EIC sheet's Step 2 stop (investment income over the limit) is
    display-only: NoEICredit turns TRUE but line 27 never reads it, so the
    table credit is printed anyway. When line 27 is positive, the only
    harvested verdict that lets the credit through is exactly bool False:
    TRUE refuses (the sheet contradicts itself), and so does anything else
    — 1, None, a missing key — because a verdict that cannot be read is not
    a "credit allowed". With no credit the verdict is irrelevant. Pops the
    verdict from `raw` (it never reaches the results)."""
    declared = raw.pop(EIC_NO_CREDIT_DECLARED_KEY, None)
    eic = round(raw.get("eic") or 0)
    if eic <= 0 or declared is False:
        return
    harvested = {**raw, EIC_NO_CREDIT_DECLARED_KEY: declared}
    if declared is True:
        raise WorkbookEicInconsistent(
            f"workbook_eic_inconsistent: the workbook declares that this "
            f"return cannot take the earned income credit (its NoEICredit "
            f"verdict is TRUE), yet its line 27 carries ${eic}. The "
            f"workbook's line 27 does not honor that verdict, so this return "
            f"is refused rather than filed with a credit the workbook itself "
            f"disallows.", harvested)
    raise WorkbookEicInconsistent(
        f"workbook_eic_inconsistent: the workbook's line 27 carries ${eic} "
        f"of earned income credit, but its NoEICredit verdict could not be "
        f"read as TRUE or FALSE (harvested: {declared!r}), so whether the "
        f"workbook itself allows that credit is unknown and this return is "
        f"refused.", harvested)


def refuse_workbook_eic_facts(scenario: Scenario) -> None:
    """FAIL-CLOSED (ruling R-S7-2): an `eic_eligibility` block the workbook
    path cannot honor. Production never writes the workbook's EIC answers;
    with every answer input blank its derived answers are exactly the
    all-favorable facts (pinned per year by the formula-text pins in
    tests/test_eic_workbook_health.py). So the workbook is right for an
    all-favorable block and silently wrong for any other: refuse a stated
    unfavorable fact, Form 8862 applying, or a block on a filing status
    that is not single / married filing jointly (spec §10.1). The 2025
    joint wording skips the qualifying-child-of-another and claimable-
    dependent questions on a joint return, so those facts are not checked
    there, as on the native path."""
    block = scenario.eic_eligibility
    if block is None:
        return
    status = parse_filing_status(scenario.config.filing_status)
    joint = status is FilingStatus.MARRIED_FILING_JOINTLY

    def refuse(why: str) -> None:
        raise NotImplementedError(
            f"workbook_eic_fact_not_modeled: this return is computed on the "
            f"workbook path, where tenforty does not write the earned income "
            f"credit's eligibility answers — the workbook assumes every fact "
            f"is favorable. {why} So this return cannot be computed: the "
            f"workbook would ignore that and could grant a credit the filer "
            f"is not allowed.")
    if status not in (FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY):
        refuse(f"The scenario states `eic_eligibility` facts on a "
               f"{status.value} return, which tenforty does not compute the "
               f"earned income credit for.")
    if block.prior_eic_disallowance_requires_8862:
        refuse("The scenario states prior_eic_disallowance_requires_8862: "
               "true (Form 8862 is required to claim the credit).")
    people = [("taxpayer", block.taxpayer)] + (
        [("spouse", block.spouse)] if joint else [])
    for who, person in people:
        for fact, favorable in _EIC_FAVORABLE.items():
            if joint and fact in ("could_be_qualifying_child_of_another",
                                  "can_be_claimed_as_dependent"):
                continue
            if getattr(person, fact) != favorable:
                refuse(f"The scenario states that the {who} "
                       f"{_EIC_FACT_LABELS[fact]} ({fact}: "
                       f"{getattr(person, fact)}).")


class ReturnOrchestrator:
    """Coordinates computation across forms in dependency order."""

    def __init__(self, spreadsheets_dir: Path, work_dir: Path) -> None:
        self.spreadsheets_dir = spreadsheets_dir
        self.work_dir = work_dir
        self.engine = SpreadsheetEngine()

    def _build_effective_scenario(
        self, scenario: Scenario,
    ) -> tuple[Scenario, dict[str, object]]:
        """Build the effective scenario for the 1040 pipeline.

        When `scenario.s_corp_return` is set, runs the corporate pipeline and
        appends the synthesized K-1(s) to a copy of the input scenario. The
        caller's scenario is never mutated. Returns a tuple of
        (effective_scenario, corp_results). For non-S-corp scenarios returns
        (scenario, {}) unchanged.
        """
        if scenario.s_corp_return is None:
            _enforce_refusal_ledger(scenario)
            return scenario, {}

        corp_results = self.compute_corporate(scenario)
        extra_k1s = [
            _make_k1_from_1120s_allocation(alloc)
            for alloc in corp_results.get("f1120s_sch_k1_allocations", [])
        ]
        effective_scenario = dataclasses.replace(
            scenario,
            schedule_k1s=list(scenario.schedule_k1s) + extra_k1s,
        )
        # Re-run compute-time gates against the effective scenario.
        # Any K-1-related gate (e.g., the >4 K-1s scope-out from
        # Plan D's Sch E Part II) must see the FULL list including
        # the just-appended computed K-1s, not just the original.
        enforce_compute_time(effective_scenario)
        _enforce_refusal_ledger(effective_scenario)
        _positions.validate_elections(effective_scenario, exact=True)
        return effective_scenario, corp_results

    def _scenario_in_spine_scope(self, effective_scenario: Scenario) -> bool:
        """Return True iff the native 1040 spine (v1) can compute this scenario.

        The spine's scope is the (year, filing status) pairs declared in
        ``years.NATIVE_SPINE_STATUSES``. The pairs in
        ``years.NATIVE_EIC_STATUSES`` (single and joint, 2022-2025) compute
        the childless Earned Income Credit (line 27a) on the spine; on any
        other pair a possibly EIC-eligible return is out of scope. Anything
        out of scope is routed to the XLSX oracle.

        The EIC check is a CHEAP published-threshold gate only — it never
        computes the credit. A scenario is treated as *possibly* EIC-eligible
        when it has positive earned income and an AGI estimate below the
        year's EIC income ceiling for its child count. The ceiling uses the
        MFJ (largest) phase-out-end amount, so the gate is conservative: it
        may hold back a not-actually-eligible low-income filer, but never lets
        an eligible one through a spine cell that computes no credit. In
        production no declared pair is held back here: the 2021 and
        head-of-household returns it would catch refuse earlier.
        """
        from tenforty import years as year_manifest

        # (year × status) membership in the native-spine support grid; an
        # undeclared status is out of scope exactly as non-single was before.
        # parse_filing_status: config.filing_status may have been assigned a
        # raw value string after construction (it accepts enum or string).
        status = parse_filing_status(
            effective_scenario.config.filing_status).value
        year = effective_scenario.config.year
        if not year_manifest.native_spine_supports(year, status):
            return False
        # TRANSITIONAL CLAUSE (ruling R-S6-1): an EIC-possible return on a
        # cell whose childless credit is not native yet keeps the workbook
        # route, which computes and prints the credit. Without it the native
        # spine would compute such a return with no credit at all. It
        # retires cell by cell as years.NATIVE_EIC_STATUSES grows, and is
        # deleted when that grid covers every SINGLE/MFJ spine cell
        # (TransitionalRoutingEndpointTests goes red then). 2021's row stays
        # empty for good (ruling R-S8-21): those returns refuse ahead of this
        # predicate (refuse_eic_not_modeled), so that row is
        # refusal-terminal, never native, and takes no workbook route.
        # A declined credit needs no native EIC. This replaces the EIC clause
        # only: the status check above still decides who is on the spine.
        return (year_manifest.native_eic_supports(year, status)
                or declines_eic(effective_scenario.config)
                or not eic_possible(effective_scenario))


    def _refuse_possible_excess_business_loss(self, scenario: Scenario) -> None:
        """FAIL-CLOSED GUARD -- IRC §461(l) excess business loss (Form 461).

        A noncorporate taxpayer's aggregate business loss is deductible only
        up to a yearly threshold; the excess is disallowed and carried
        forward. tenforty does not model Form 461. Rather than deduct a loss
        the limitation would cut, refuse whenever the un-netted sum of
        business losses (``aggregate_business_losses``) exceeds the year's
        threshold for the filing status. There is no acknowledge-and-proceed:
        above the threshold the correct deduction needs the unmodeled form.
        """
        from tenforty.params.federal import load as load_params
        view = load_params(scenario.config.year).for_status(
            scenario.config.filing_status)
        status = view.status.value
        threshold = view.excess_business_loss_threshold
        losses = aggregate_business_losses(scenario)
        if losses > threshold:
            raise NotImplementedError(
                f"Business losses on this return total {losses:,.0f} (Schedule "
                f"C net losses + K-1 business loss boxes + rental property "
                f"losses, with no business income netted against them), which "
                f"exceeds the IRC §461(l) excess-business-loss threshold of "
                f"{threshold:,} for filing status {status} in tax year "
                f"{scenario.config.year}. Form 461 (Limitation on Business "
                f"Losses) is not modeled in tenforty v1, so the allowed loss "
                f"cannot be determined and this return cannot be produced. "
                f"The comparison is deliberately conservative: it may refuse "
                f"a return whose true excess business loss is zero."
            )

    def _refuse_unmodeled_senior_deduction(self, scenario: Scenario) -> None:
        """FAIL-CLOSED GUARD -- the TY2025 seniors deduction (ruling
        R-senior-1a, 2026-10-14).

        From TY2025 a filer who meets the Form 1040 age condition may claim
        the seniors deduction on Schedule 1-A, which tenforty does not
        model (on either path: the workbook has no Schedule 1-A either).
        Computing only the aged standard deduction would leave the return
        silently wrong, so any return with an age box checked
        (``f1040_spine.age_boxes`` > 0) is refused. Any later year inherits
        the refusal until Schedule 1-A is modeled (fail-closed).
        """
        from tenforty.forms import f1040_spine
        from tenforty.params.federal import load as load_params
        year = scenario.config.year
        if year < _SCHEDULE_1A_FIRST_YEAR:
            return
        boxes = f1040_spine.age_boxes(scenario.config, load_params(year))
        if boxes > 0:
            raise NotImplementedError(
                f"This tax year {year} return has {boxes} Form 1040 age "
                f"box(es) checked (a filer born before the year's age "
                f"cutoff). From tax year {_SCHEDULE_1A_FIRST_YEAR} such a "
                f"filer may claim the seniors deduction on Schedule 1-A, "
                f"which tenforty does not model, so this return cannot be "
                f"produced: computing only the aged standard deduction "
                f"would omit that deduction silently."
            )

    @staticmethod
    def _refuse_possible_schedule_r(scenario: Scenario, params,
                                    agi: float) -> None:
        """FAIL-CLOSED GUARD -- Schedule R, credit for the elderly (ledger
        row R-sched-r, amended 2026-10-14). Native spine only.

        The credit is age-keyed and unmodeled. An aged filer (``age_boxes``
        > 0) whose AGI is at or under the Schedule R limit for their status
        and box count may be owed it, so the return is refused. The EIC
        routing gate does not keep these filers off the spine: a filer with
        no W-2 wages (the typical retiree) routes native before the EIC
        ceiling is ever checked.

        ``agi`` must be the exact AGI (the shared income preamble's), never
        an overestimate: a refusal keyed on AGI <= limit fails OPEN on any
        estimate that runs above true AGI.
        """
        from tenforty.forms import f1040_spine
        boxes = f1040_spine.age_boxes(scenario.config, params)
        if boxes == 0:
            return
        status = parse_filing_status(scenario.config.filing_status).value
        limit = _SCHEDULE_R_AGI_LIMITS.get((status, boxes))
        if limit is None:
            raise NotImplementedError(
                f"No Schedule R (credit for the elderly) AGI limit is "
                f"recorded for filing status {status!r} with {boxes} age "
                f"box(es) checked, so whether this aged filer is owed the "
                f"credit cannot be ruled out; Schedule R is not modeled in "
                f"tenforty, and this return is refused.")
        if agi <= limit:
            raise NotImplementedError(
                f"This return's AGI ({agi:,.0f}) is at or under the "
                f"Schedule R AGI limit of {limit:,} for filing status "
                f"{status!r} with {boxes} Form 1040 age box(es) checked, so "
                f"the filer may be owed the credit for the elderly "
                f"(Schedule R). Schedule R is not modeled in tenforty; "
                f"refusing rather than omit a credit the filer may be owed.")

    def _refuse_excess_social_security(self, scenario: Scenario) -> None:
        """FAIL-CLOSED GUARD -- excess Social Security withholding (ruling
        R-excess-ss).

        A person whose W-2s together withheld more Social Security tax than
        the year's maximum is owed the excess as a credit on Schedule 3 line
        11, which tenforty does not compute. Withholding is summed per
        `W2.owner`, because on a joint return each spouse has their own
        maximum. A W-2 with no owner counts toward the taxpayer: load
        requires `owner` on a joint return, and on any other return the
        taxpayer is the only owner. One W-2 over the maximum is employer
        over-withholding and refuses the same way.
        """
        maximum = ss_withholding_maximum(scenario.config.year)
        totals: dict[str, float] = {}
        for w2 in scenario.w2s:
            owner = w2.owner or "taxpayer"
            totals[owner] = totals.get(owner, 0.0) + w2.ss_tax_withheld
        for owner, total in sorted(totals.items()):
            # Withholding is whole cents: compare the cent total, so a float
            # residue from summing several W-2s never refuses a return whose
            # withholding is exactly the maximum.
            total = round(total, 2)
            if total > maximum:
                raise NotImplementedError(
                    f"The {owner}'s W-2s withheld {total:,.2f} of Social "
                    f"Security tax, more than the tax year "
                    f"{scenario.config.year} maximum of {maximum:,.2f} for one "
                    f"person. The excess is a credit on Schedule 3 line 11 "
                    f"(excess social security tax withheld), which tenforty "
                    f"does not compute, so this return cannot be produced "
                    f"without dropping a refund-bearing credit."
                )

    def _compute_1040_pipeline(
        self, effective_scenario: Scenario,
    ) -> dict[str, object]:
        """The 1040 pipeline plus the depreciation recon keys.

        The recon keys (engine-computed vs used depreciation, one group per
        asset-mode activity) ride in the results dict on BOTH compute paths,
        so they reach the results snapshot and the CLI on every run. So does
        the run's record of contested positions consulted, when there is one
        (tenforty.positions.RESULTS_KEY; absent when none was reached), and
        the net investment income tax the native spine may have left out
        (NIIT_NOT_COMPUTED_KEY; absent when it can be none)."""
        with _positions.recording() as consulted:
            results = self._compute_1040_pipeline_core(effective_scenario)
        results = {**results, **depreciation_recon_keys(effective_scenario)}
        form_8959.warn_of_uncounted_withholding(
            effective_scenario, bool(results.get("f8959_required")))
        if consulted:
            results[_positions.RESULTS_KEY] = consulted
        niit_ceiling = unmodeled_niit_ceiling(effective_scenario, results)
        if niit_ceiling:
            results[NIIT_NOT_COMPUTED_KEY] = niit_ceiling
        return results

    def _compute_1040_pipeline_core(
        self, effective_scenario: Scenario,
    ) -> dict[str, object]:
        """The native 1040 spine (gather native schedule computes →
        compute_spine), after the refusals that apply to every return.

        The branch to ``_compute_1040_via_workbook`` below is unreachable in
        production: both filing statuses off the native grid refuse on the
        first line, and the EIC-possible returns
        ``_scenario_in_spine_scope`` holds back refuse before it. Pinned by
        tests/test_filing_status_refusal.py."""
        refuse_unsupported_filing_status(effective_scenario)
        from tenforty.params.federal import load as load_params
        from tenforty.forms import f1040_spine
        params = load_params(effective_scenario.config.year)
        # Before the native/workbook split, so BOTH paths are covered.
        self._refuse_possible_excess_business_loss(effective_scenario)
        self._refuse_excess_social_security(effective_scenario)
        self._refuse_unmodeled_senior_deduction(effective_scenario)
        if effective_scenario.form_1095a is not None:
            # Ruling R-hoh-ptc, ahead of routing so the refusal names its
            # real cause (unknown tax-family size) on every path, including
            # statuses the spine grid does not declare yet.
            tax_family_size(effective_scenario.config)
        # Every path, before the split: no compute path models dependents,
        # and none computes the EIC with a qualifying child (spec §7.1).
        refuse_dependents(effective_scenario)
        refuse_eic_with_child_candidate(effective_scenario)
        refuse_eic_not_modeled(effective_scenario)
        if not self._scenario_in_spine_scope(effective_scenario):
            if effective_scenario.form_1095a is not None:
                # Form 8962 is supported only on the native spine. A 1095-A
                # scenario whose filer class is outside the declared native
                # grid is refused, never routed to the workbook.
                cfg = effective_scenario.config
                raise NotImplementedError(
                    "Scenario carries a Form 1095-A (Premium Tax Credit) but is "
                    "out of native-1040-spine scope: its filer class is outside "
                    "the declared native grid. (Tax year, filing status) "
                    f"= ({cfg.year}, "
                    f"{parse_filing_status(cfg.filing_status).value!r}) is not "
                    "declared in years.NATIVE_SPINE_STATUSES. Form 8962 is "
                    "supported only on the native spine, so this return is "
                    "refused. Declare the filer class on the native grid before "
                    "enabling 8962 for it."
                )
            workbook_result = self._compute_1040_via_workbook(effective_scenario)
            # The native spine's f8995.compute refuses (NotImplementedError)
            # when QBI > 0 and taxable income before the QBI deduction exceeds
            # the Form 8995 simple-path threshold, because Form 8995-A (the
            # above-threshold form) is not implemented in v1. That guard lives
            # inside f8995.py, which only runs on the spine path — every
            # filer class outside the declared native grid routes here
            # instead, to the XLSX workbook. The 2025 workbook has an `8995`
            # sheet (simple path) and NO `8995A` sheet, so an above-threshold
            # scenario routed here would silently get a workbook-computed
            # result with no refusal — a wrong number, silently, exactly the
            # failure mode the 1095-A guard above exists to prevent for PTC.
            # Mirror it for QBI: validate the already-computed workbook result
            # against the same threshold and refuse after the fact, since
            # taxable income does not exist before the workbook runs. This
            # leaves the below-threshold path (where the workbook's `8995`
            # sheet IS valid) completely untouched.
            qbi_total = sum(
                k1.qbi_amount for k1 in effective_scenario.schedule_k1s
            )
            # HONOR THE ATTESTATION ON BOTH PATHS. f8995.compute's
            # native-spine guard reads
            # `not scenario.config.acknowledges_qbi_below_threshold` as the
            # third conjunct of its refusal condition. If this workbook-path
            # guard omitted it, the same attestation would admit a scenario
            # on the spine path and be ignored here -- so whether the filer
            # can invoke the escape hatch would depend on filer class (which
            # is what picks the route), not on anything the filer attested
            # to. Same refusal condition as f8995.py, deliberately.
            #
            # ONE DELIBERATE DIFFERENCE from f8995.py: there, the strict
            # `qualified_dividends` read sits OUTSIDE the guard and fires
            # unconditionally, because that figure is needed to compute the
            # form no matter what the guard decides. Here the strict
            # `taxable_income_before_qbi_deduction` read sits INSIDE, so a
            # workbook result missing that key goes undetected when QBI <= 0
            # or when the attestation is set. That is acceptable because,
            # unlike f8995's, this figure is used for NOTHING but the
            # threshold comparison below -- on both of those branches no
            # comparison happens, so there is no decision a missing key
            # could corrupt, and the workbook result passes through exactly
            # as it would have. Reading it unconditionally would instead
            # turn a key this call never needed into a hard failure. The key
            # is read strictly on precisely the path whose correctness
            # depends on it. Pinned by WorkbookQbiThresholdGuardUnitTests::
            # test_missing_taxable_income_key_raises_rather_than_defaulting_to_zero.
            if (qbi_total > 0
                    and not effective_scenario.config
                    .acknowledges_qbi_below_threshold):
                threshold = params.for_status(
                    effective_scenario.config.filing_status).qbi_threshold
                # Same figure f8995.compute gates on: taxable income BEFORE
                # the QBI deduction (form_1040.compute adds the deduction
                # back onto its own "taxable_income" output under this key).
                #
                # STRICT read (no silent default): a `.get(..., 0)` default
                # here would mean that if the workbook path ever stopped
                # producing this key, `0 > threshold` is False and this
                # guard would silently no-op -- routing an above-threshold,
                # nonzero-QBI scenario straight through to a workbook-
                # computed result with the wrong QBI deduction formula,
                # exactly the silent-wrong-number failure this guard exists
                # to prevent. The sole legitimate producer of this key is
                # `_compute_1040_via_workbook` (the XLSX workbook path,
                # bound to `workbook_result` above); if it is ever missing,
                # that is a bug in the workbook path itself and must surface
                # loudly here, not be papered over with a default of 0.
                if "taxable_income_before_qbi_deduction" not in workbook_result:
                    raise KeyError(
                        "workbook_result is missing "
                        "\"taxable_income_before_qbi_deduction\", which this "
                        "QBI above-threshold guard requires to compare "
                        "against the Form 8995 simple-path threshold. The "
                        "expected producer is "
                        "_compute_1040_via_workbook (the XLSX workbook "
                        "path). Do not default this to 0 -- a silent "
                        "default would make `0 > threshold` false and let "
                        "this guard silently no-op, routing an "
                        "above-threshold, nonzero-QBI scenario through to a "
                        "workbook-computed result that used the wrong QBI "
                        "deduction formula."
                    )
                taxable_income_before_qbi = float(
                    workbook_result["taxable_income_before_qbi_deduction"]
                )
                if taxable_income_before_qbi > threshold:
                    raise NotImplementedError(
                        f"Taxable income before QBI ({taxable_income_before_qbi:.0f}) "
                        f"exceeds the Form 8995 simple-path threshold ({threshold}) "
                        f"for filing status "
                        f"{effective_scenario.config.filing_status.value}, and the "
                        f"scenario has {qbi_total:.0f} of QBI. This scenario is out "
                        "of native-1040-spine scope (a filer "
                        "class not declared in years.NATIVE_SPINE_STATUSES), so "
                        "it routes to the XLSX workbook path, which has "
                        "an `8995` (simple-path) sheet but no `8995A` sheet. Form "
                        "8995-A is not implemented in tenforty v1. Refusing rather "
                        "than silently returning a workbook-computed result that "
                        "used the wrong QBI deduction formula. Set "
                        "`acknowledges_qbi_below_threshold: true` ONLY if you "
                        "have confirmed that the simple-path formula is "
                        "correct for your return; otherwise extend the native "
                        "spine to cover this filer class (or implement Form "
                        "8995-A) before enabling this scenario."
                    )
            return workbook_result
        schedule_results, k1_fanout = self._compute_native_schedules(effective_scenario)
        spine_result = f1040_spine.compute_spine(
            effective_scenario, params, schedule_results, k1_fanout=k1_fanout,
        )
        # Forward f8949 box-total keys into the final result dict so oracle
        # cross-check consumers (e.g. test_f8949_oracle.py) can read them
        # from compute_federal — mirroring the workbook path which exposed
        # these as named-range OUTPUTS.
        f8949_result = schedule_results.get("f8949", {})
        return {**f8949_result, **spine_result}

    def _compute_sch_c_and_se(self, scenario: Scenario) -> tuple[dict, dict]:
        """Schedule C (net profit) then Schedule SE (self-employment tax).

        ONE implementation of this wiring, shared by the native compute path
        (_compute_native_schedules) and the PDF emit path
        (_federal_individual_emit_specs), so the two cannot hand their
        consumers different upstream: sch_c is a pure leaf (upstream={}),
        sch_se consumes sch_c's net profit. With no business both are {}.

        A joint return with any Schedule C business REFUSES here, before any
        Schedule C or SE math (see ``refuse_joint_schedule_c``).
        """
        refuse_joint_schedule_c(scenario)
        sch_c_results = form_sch_c.compute(scenario, upstream={})
        sch_se_results = form_sch_se.compute(
            scenario, upstream={"sch_c": sch_c_results},
        )
        return sch_c_results, sch_se_results

    def _compute_native_schedules(
        self, effective_scenario: Scenario,
    ) -> tuple[dict[str, dict], K1FanoutData]:
        """Run each native schedule compute in dependency order.

        Returns a dict keyed by schedule name, each value being that
        schedule's raw compute dict.  The spine consumes these via
        ``schedule_results[name][key]``.

        Ordering mirrors _emit_pdfs_internal:
        1. Sch E Part II (K-1 fanout) — provides K1FanoutData sidecar used
           by sch_d, f8995, and f8582.
        2. Sch E (Part I rental, merged with Part II fields under "sch_e").
        3. Sch 1 — needs sch_e.
        4. Sch D — needs k1_fanout (via f8949 if applicable).
        5. F8959 — standalone (W-2 Medicare wages only at v1 scope).
        6. Income preamble — provides agi/magi/net_capital_gain from parts
           already computed; seeds a partial f1040 stub (no
           taxable_income_before_qbi_deduction yet).
        7. Sch A — needs only agi from the partial stub (QBI is below-the-line
           on 1040 line 13, so this has no circularity with QBI).
        8. Resolve deductions (std vs. itemized) via the actual Sch A result,
           then finalize the stub's taxable_income_before_qbi_deduction with
           the ACTUAL (itemized-aware) figure.
        9. F8962 — needs agi.
        10. F8995 — needs k1_fanout + f1040 stub (taxable_income_before_qbi,
            now the actual figure).
        11. F8582 — needs k1_fanout + sch_e + f1040 stub (magi).
        """
        from tenforty.forms import f1040_spine
        from tenforty.params.federal import load as _load_params

        # --- Step 1: Sch E Part II (K-1 fanout) ---
        if self._should_emit_sch_e_part_ii(effective_scenario):
            part_ii_fields, k1_fanout = form_sch_e_part_ii.compute(
                effective_scenario, upstream={},
            )
        else:
            part_ii_fields = {}
            k1_fanout = K1FanoutData.empty()

        upstream: UpstreamState = {"k1_fanout": k1_fanout}

        # --- Step 2: F8949 (needed by sch_d) ---
        if self._should_compute_8949(effective_scenario):
            upstream["f8949"] = form_f8949.compute(effective_scenario, upstream)

        # --- Step 3: Sch E Part I (rental), merged with Part II fields ---
        # Merge so the spine can read both sch_e_line_26_total (Part I) and
        # sch_e_line_41_total_pte (Part II) from the same "sch_e" slot; the
        # helper also emits the line-41 grand total for the PDF line-41 box.
        sch_e_part_i = form_sch_e.compute(effective_scenario, upstream={})
        sch_e_combined = form_sch_e_part_ii.merge_with_part_i(
            sch_e_part_i, part_ii_fields)

        # --- Step 3b: Sch C (net profit) then Sch SE (self-employment tax) ---
        # sch_c is a pure leaf (upstream={}); sch_se consumes sch_c net profit.
        # Both feed Schedule 1: line 3 (business income) ← sch_c net profit,
        # line 15 (half-SE-tax deduction) ← sch_se line 13. With no business,
        # both return {} → the Sch 1 reads default 0 → AGI unchanged.
        sch_c_results, sch_se_results = self._compute_sch_c_and_se(
            effective_scenario)

        # --- Step 4: Sch 1 (needs sch_e, sch_c, sch_se) ---
        sch_1_results = form_sch_1.compute(
            effective_scenario,
            upstream={
                "sch_e": sch_e_combined,
                "sch_c": sch_c_results,
                "sch_se": sch_se_results,
            },
        )

        # --- Step 5: Sch D (needs k1_fanout + f8949) ---
        sch_d_results = form_sch_d.compute(effective_scenario, upstream=upstream)

        # --- Step 6: F8959 (W-2 wages + Schedule SE net earnings for Part II) ---
        # Runs after Step 3b (sch_se_results), so Part II line 8 sees the SE
        # base. No business → sch_se_results returns {} → Part II stays 0.
        f8959_results = form_8959.compute(
            effective_scenario, upstream={"sch_se": sch_se_results},
        )

        # --- Step 7: AGI pre-compute stub (shared preamble) ---
        # F8995 and F8582 need upstream["f1040"]. Build from the SHARED income
        # preamble so the AGI/total-income math has a single source of truth
        # with compute_spine (they cannot drift).
        _params = _load_params(effective_scenario.config.year)
        _preamble = f1040_spine.compute_income_preamble(
            effective_scenario,
            _params,
            {"sch_1": sch_1_results, "sch_d": sch_d_results},
            k1_fanout=k1_fanout,
        )
        # Schedule R guard on the EXACT AGI (never the routing gate's
        # rising estimate): ledger row R-sched-r.
        self._refuse_possible_schedule_r(
            effective_scenario, _params, _preamble.agi)
        # Partial stub for Schedule A, which reads only agi/magi. QBI is
        # below-the-line (1040 line 13), so Schedule A (line 12, depends on AGI
        # only) can be computed now — no circularity.
        f1040_stub: dict = {
            "agi": _preamble.agi,
            "magi": _preamble.magi,
            # Form 8582 line 6 adds these back.
            **{key: sch_1_results[key]
               for key in form_f8582.DEDUCTIONS_ADDED_BACK},
            "net_capital_gain": _preamble.net_capital_gain,
            # 1040 line 3a TOTAL (1099-DIV + K-1). Form 8995 line 12 reads this
            # rather than the K-1-only fanout aggregate, so the form sees the
            # whole figure the IRS instructions call for.
            "qualified_dividends": _preamble.qualified_divs_total,
        }

        # --- Step 8: Sch A (needs agi from the stub) ---
        # Build an effective scenario with itemized_deductions populated from
        # form1098s when itemized_deductions is not set directly. This bridges
        # the YAML fixture model (which uses form1098s for mortgage/property-tax)
        # to forms.sch_a.compute, which reads from scenario.itemized_deductions.
        # BC-3: Sch A now runs before the Form 8962 and Form 8995 refusal
        # gates, so for a scenario that would trip more than one gate, Sch
        # A's own NotImplementedError surfaces first. This is not merely a
        # precedence shift among identical refusal types: the deduction-
        # resolution step below calls resolve_deductions, which can itself
        # raise ValueError (the 2021 charitable-nonitemizer line-12b guard)
        # for an itemizer with charitable_cash_nonitemizer set — a scenario
        # that previously hit the Form 8995 threshold gate's
        # NotImplementedError first. So the surfaced exception TYPE can now
        # differ, not just which of two NotImplementedErrors fires first.
        # The ValueError's type and message text are byte-identical to
        # main's in that case — no standing ruling is violated, and it is
        # arguably a better outcome (a more specific, actionable diagnosis
        # that can no longer be masked) — but callers relying on
        # NotImplementedError specifically for that combination will now
        # see ValueError instead. See BC-3 in the plan's behavior-change log.
        sch_a_scenario = _scenario_with_effective_itemized(effective_scenario)
        sch_a_results = (
            form_sch_a.compute(
                sch_a_scenario,
                upstream={"f1040": f1040_stub},
            )
            if sch_a_scenario.itemized_deductions is not None
            else {}
        )

        # --- Step 9: finalize the stub with the ACTUAL deduction ---
        # taxable-income-before-QBI now uses the taxpayer's actual deduction
        # (itemized when itemizing), so Form 8995's line-14 income limit binds
        # correctly and the threshold gate reads the correct figure. Uses the
        # SAME resolve_deductions helper as compute_spine (no drift).
        _ded = f1040_spine.resolve_deductions(
            effective_scenario, _params, _preamble.agi, sch_a_results,
        )
        f1040_stub["taxable_income_before_qbi_deduction"] = (
            _ded.taxable_income_before_qbi
        )
        # Unfloored companion for Form 8995 line 11 only (the floored value
        # above keeps feeding the threshold/income-limit gates).
        f1040_stub["taxable_income_before_qbi_deduction_unfloored"] = (
            _ded.taxable_income_before_qbi_unfloored
        )

        # --- Step 10: Form 8962 (Premium Tax Credit) ---
        # Computed here because it consumes AGI (now known from the shared
        # preamble) and its outputs feed the totals downstream (net PTC →
        # total_payments, excess-APTC repayment → overpaid) — mirroring how
        # f8959 is sequenced ahead of the totals in the spine call chain.
        # MAGI SEAM: Form 8962 MAGI is AGI + tax-exempt interest, NOT the
        # spine's "magi" key (which equals AGI and excludes tax-exempt
        # interest). Only computed when a 1095-A is present; when absent, the
        # "f8962" key is omitted so the detail keys stay absent (mirroring how
        # f8959 detail is only present when computed).
        # SE-HEALTH × PTC GUARD lives at the sch_1_line_17_se_health read in
        # forms/f1040_spine.py: if that (currently hardcoded-0) channel is ever
        # nonzero while a 1095-A is present, the spine raises NotImplementedError
        # (Rev. Proc. 2014-41 iterative reconciliation is unmodeled).
        f8962_results = None
        if effective_scenario.form_1095a is not None:
            f8962_results = form_f8962.compute(
                block=effective_scenario.form_1095a,
                magi=(_preamble.agi
                      + tax_exempt_interest_total(effective_scenario)),
                year=effective_scenario.config.year,
                params=params_f8962.load(effective_scenario.config.year),
                filing_status=effective_scenario.config.filing_status,
                family_size=tax_family_size(effective_scenario.config),
            )

        # --- Step 11: F8995 (needs k1_fanout + f1040 stub) ---
        f8995_results = form_f8995.compute(
            effective_scenario,
            upstream={
                "k1_fanout": k1_fanout,
                "f1040": f1040_stub,
                "sch_c": sch_c_results,
                "sch_se": sch_se_results,
            },
        )

        # --- Step 12: F8582 (needs k1_fanout + sch_e + f1040 stub) ---
        f8582_results = form_f8582.compute(
            effective_scenario,
            upstream={
                **upstream,
                "sch_e": sch_e_combined,
                "f1040": f1040_stub,
            },
        )

        results: dict[str, dict] = {
            "sch_1": sch_1_results,
            "sch_a": sch_a_results,
            "sch_c": sch_c_results,
            "sch_d": sch_d_results,
            "sch_e": sch_e_combined,
            "sch_se": sch_se_results,
            "f8959": f8959_results,
            "f8995": f8995_results,
            "f8582": f8582_results,
            # f8949 included so _compute_1040_pipeline can forward box totals
            # into the final result for oracle cross-check consumers.
            "f8949": upstream.get("f8949", {}),
        }
        # Only present when a 1095-A was computed — the spine reads it via
        # schedule_results.get("f8962", {}) and defaults every value to 0.
        if f8962_results is not None:
            results["f8962"] = f8962_results
        # FAIL-CLOSED: Form 8582's allowed loss is computed above but nothing
        # downstream applies it (Schedule 1 line 5 takes Schedule E as it
        # stands). Refuse when the limitation binds rather than hand the
        # spine a loss the limitation cuts.
        enforce_scoped_refusals(results, "schedules")
        return results, k1_fanout

    def _compute_1040_via_workbook(
        self, effective_scenario: Scenario,
    ) -> dict[str, object]:
        """Run the 1040 pipeline via the XLSX oracle (spreadsheet evaluation + f1040.compute).

        Accepts the already-resolved effective scenario (with any synthesized
        K-1s already appended). Returns the 1040 results dict only — corp keys
        are merged by the caller. This is the single source of truth for the
        spreadsheet evaluation step, the 1099-G withholding supplement, and
        the form_1040.compute step.

        A test cross-check only: no production return reaches it.
        """
        # The oracle-only EIC answer adapter (tests/eic_oracle_adapter.py,
        # the sole writer of the workbook's EIC answers) marks the
        # orchestrator; nothing in production sets the mark.
        if not getattr(self, "_eic_answers_adapter", False):
            refuse_workbook_eic_facts(effective_scenario)
        # FAIL-CLOSED GUARD — Schedule C / Schedule SE on the workbook path.
        # The native spine wires Schedule C (net profit) and Schedule SE
        # (self-employment tax) into the 1040. This XLSX workbook path (taken
        # by filer classes outside the declared native grid) does NOT wire
        # them:
        # a workbook-path return carrying a Schedule C business would silently
        # emit a 1040 WITHOUT the business income and SE tax, understating both
        # income and liability. There is NO acknowledge-and-proceed (that would
        # fail-open into a wrong number — the U-1 anti-pattern): Schedule C / SE
        # are honored ONLY on the native spine, and the message
        # points the user there. Wiring Schedule C into the workbook path is a
        # deferred follow-on; this task FAILS CLOSED, it does not implement it.
        if effective_scenario.schedule_c_businesses:
            # On the declared grid, the only reason a return could reach the
            # workbook is the EIC gate: name THAT cause. The generic remedy
            # ("use a declared filer class") is impossible for this filer.
            from tenforty import years as year_manifest
            if (year_manifest.native_spine_supports(
                    effective_scenario.config.year,
                    parse_filing_status(
                        effective_scenario.config.filing_status).value)
                    and not self._scenario_in_spine_scope(effective_scenario)):
                raise NotImplementedError(
                    "This return has Schedule C business income and is "
                    "possibly eligible for the Earned Income Credit: its "
                    "earned income and estimated AGI are below the tax "
                    "year's EIC income ceiling. tenforty does not compute the "
                    "EIC on the native 1040 spine for this tax year and "
                    "filing status, and the workbook path that does compute "
                    "it cannot carry Schedule C / Schedule SE. "
                    "There is no acknowledge-and-proceed: the return would "
                    "either miss a credit you may be owed or leave out the "
                    "business income and self-employment tax. File this "
                    "return by hand."
                )
            raise NotImplementedError(
                "Schedule C / self-employment income is set on a scenario that "
                "routes to the workbook (XLSX) compute path (a filer class not "
                "declared in years.NATIVE_SPINE_STATUSES). "
                "tenforty has NOT wired Schedule C / Schedule SE into the "
                "workbook path; they are supported only on the NATIVE 1040 "
                "spine. There is no acknowledge-and-proceed — the workbook "
                "would silently emit a return WITHOUT the business income and "
                "SE tax. Use a filer class declared on the native grid or file "
                "by hand."
            )

        # FAIL-CLOSED GUARD — deferred ticket (dd) (the SE-health
        # workbook-input-wiring ticket in the tenforty series). The native
        # spine (Task 1) honors
        # config.self_employed_health_insurance_deduction (Schedule 1 line 17),
        # but this XLSX workbook path has NO INPUTS entry for it (the wiring is
        # deferred under (dd) — a per-year named-range asymmetry makes it unsafe
        # off the critical path; the ledger holds the recon). Without this guard
        # a workbook-path return carrying the deduction would compute line 17 as
        # 0 and silently overstate AGI. Refuse loudly rather than emit a wrong
        # (too-high) number. There is NO acknowledge-and-proceed (that would
        # fail-open into a wrong number — the U-1 anti-pattern): the field is
        # honored ONLY on the native path, and the message points
        # the user there.
        if effective_scenario.config.self_employed_health_insurance_deduction:
            raise NotImplementedError(
                "The self-employed health-insurance deduction (Schedule 1 "
                "line 17) is not wired into the XLSX workbook compute path, so "
                "a workbook-path return carrying it would silently drop the "
                "deduction and overstate AGI. There is no acknowledge-and-"
                "proceed: this deduction is honored only on the NATIVE 1040 "
                "spine. A workbook-path scenario (a filer class not declared in "
                "years.NATIVE_SPINE_STATUSES) with "
                "self_employed_health_insurance_deduction set cannot be "
                "computed until the deferred workbook input wiring (ticket "
                "(dd)) lands. Use the native path, which supports the field."
            )

        # FAIL-CLOSED: the workbook is never handed the itemized_deductions
        # block, so premiums stated there would vanish.
        block = effective_scenario.itemized_deductions
        if block is not None and block.mortgage_insurance_premiums:
            raise NotImplementedError(
                f"You stated ${block.mortgage_insurance_premiums:,.2f} of "
                f"mortgage insurance premiums in `itemized_deductions`. For "
                f"your filing status, tenforty reads them only from "
                f"`form1098s`, and it would leave these off the return. If "
                f"your Form 1098 and W-2 entries hold every itemized amount, "
                f"remove the `itemized_deductions` block. Otherwise prepare "
                f"this return another way.")

        # FAIL-CLOSED: the workbook is never handed Form 1040 line 2a, and
        # its handling of the line (its own EIC test included) is unconfirmed.
        tax_exempt = tax_exempt_interest_total(effective_scenario)
        if tax_exempt:
            raise NotImplementedError(
                f"workbook_tax_exempt_interest: this return reports "
                f"${tax_exempt:,} of tax-exempt interest (Form 1099-INT "
                f"`tax_exempt_interest` plus Form 1099-DIV "
                f"`exempt_interest_dividends`; Form 1040 line 2a), and its "
                f"filing status is computed on the workbook path, which "
                f"tenforty has not wired for that line. Refusing rather than "
                f"leave the interest off the return.")

        # FAIL-CLOSED: the workbook is never handed the special-rate part of a
        # fund's or a K-1's gain. Schedule D asks about it, or refuses.
        if any(getattr(entry, field, None)
               for entry in (*effective_scenario.form1099_div,
                             *effective_scenario.schedule_k1s)
               for field in (
                   "capital_gain_distributions", "net_long_term_capital_gain",
                   "section_1231_gain", "unrecaptured_section_1250_gain",
                   "section_1202_gain", "collectibles_gain")):
            upstream: UpstreamState = {}
            if self._should_emit_sch_e_part_ii(effective_scenario):
                _, upstream["k1_fanout"] = form_sch_e_part_ii.compute(
                    effective_scenario, upstream={})
            if self._should_compute_8949(effective_scenario):
                upstream["f8949"] = form_f8949.compute(
                    effective_scenario, upstream)
            form_sch_d.compute(effective_scenario, upstream=upstream)

        year = effective_scenario.config.year
        spreadsheet = self.spreadsheets_dir / "federal" / str(year) / "1040.xlsx"
        if not spreadsheet.exists():
            raise FileNotFoundError(
                f"Federal spreadsheet not found: {spreadsheet}"
            )

        flat_inputs = flatten_scenario(effective_scenario)
        _refuse_unmapped_w2_inputs(flat_inputs, year)
        # EIC Step 2 Q3 (Form 4797): answered "No" whenever the sheet asks
        # (ruling R-S7-6a; see mappings.f1040.EIC_FORM_4797_QUESTION).
        flat_inputs[EIC_FORM_4797_NO_KEY] = eic_form_4797_no_answer(year)
        # 2022's inverted Q4 default (catalog #10, ruling R-S8-11): restore
        # the "No" derive (see mappings.f1040.EIC_Q4_NO_CELL). Runs after the
        # R-S7-2 refusal at the top of this method.
        if year in EIC_Q4_NO_CELL:
            flat_inputs[EIC_Q4_NO_KEY] = eic_q4_no_answer(year)
        raw = self.engine.compute(
            spreadsheet_path=spreadsheet,
            mapping=F1040,
            year=year,
            inputs=flat_inputs,
            work_dir=self.work_dir / "federal",
        )
        refuse_inconsistent_workbook_eic(raw)

        # Supplement: the oracle's OUTPUTS only read W-2 withholding
        # (W2_FedTaxWH) into "federal_withheld". 1099-G box 4 withholding
        # flows into the workbook's total_payments but is not exposed as a
        # separate named range. Inject it here so f1040.compute's
        # federal_withheld_1099 slot picks it up for line 25b.
        g_withheld = sum(
            g.federal_tax_withheld for g in effective_scenario.form1099_g
        )
        if g_withheld:
            raw["federal_withheld_1099"] = (
                (raw.get("federal_withheld_1099") or 0) + g_withheld
            )

        # PTC money outputs: blank means zero. The workbook leaves PTC_Net
        # (net PTC) blank when net PTC is 0, and PTC_Excess blank when there
        # is no excess-APTC repayment; the engine reads a blank cell as None.
        # The native spine emits 0 in those cases, so normalize these two keys
        # None -> 0 for parity. Scoped DELIBERATELY to the PTC money keys only:
        # any OTHER output going blank should surface loudly as None rather
        # than be silently zeroed.
        # (Sibling scoped normalizations: f8959_tax_total and schedule2_tax are
        # normalized in forms/f1040.compute — a new scoped normalization should
        # find both sites and choose its location deliberately. See the
        # schedule2_tax block there for the test that separates a coercible
        # definitional blank from a diagnostic refusal that must NOT be zeroed.)
        for _ptc_key in ("f8962_net_ptc", "f8962_repayment"):
            if raw.get(_ptc_key) is None:
                raw[_ptc_key] = 0

        # The workbook knows nothing of the 1040 header block; add it from
        # config so the printed header cannot depend on which pipeline
        # computed the return (the native spine emits the same block).
        from tenforty.forms import f1040_spine
        return {
            **f1040_spine.header_values(effective_scenario.config),
            **form_1040.compute(raw_1040=raw, upstream={}),
        }

    def compute_federal(self, scenario: Scenario) -> dict[str, object]:
        """Compute the federal return (1120-S waterfall + 1040 + schedules).

        When `scenario.s_corp_return` is set, runs the corporate pipeline
        first; the computed K-1s are merged with any user-supplied K-1s
        on a *copy* of the scenario (the caller's input is not mutated).
        The corporate output keys (prefixed `f1120s_`) are merged into the
        returned 1040 output dict.

        Delegates to `_build_effective_scenario` and `_compute_1040_pipeline`
        — see those for waterfall and pipeline contracts.
        """
        refuse_unsupported_filing_status(scenario)
        effective_scenario, corp_results = self._build_effective_scenario(scenario)
        results_1040 = self._compute_1040_pipeline(effective_scenario)
        return {**corp_results, **results_1040}

    def compute_corporate(self, scenario: Scenario) -> dict[str, object]:
        """Compute the federal corporate return (Form 1120-S pipeline).

        Returns {} when scenario.s_corp_return is None (no corporate work
        needed for a pure personal 1040 scenario).
        """
        if scenario.s_corp_return is None:
            return {}
        return form_f1120s.compute(scenario, upstream={})

    def compute_california_corporate(self, scenario: Scenario) -> dict[str, object]:
        """Compute the California S-corp return (Form 100S + Schedule K-1 (100S)).

        Returns {} unless BOTH ``scenario.s_corp_return`` and
        ``s_corp_return.ca`` are set. Runs the federal 1120-S pipeline first
        and feeds its results in as upstream, so the CA net-income base is
        exactly the federal ordinary business income (spec §3 interlock); the
        CA franchise tax never recomputes federal figures.
        """
        if scenario.s_corp_return is None or scenario.s_corp_return.ca is None:
            return {}
        federal = form_f1120s.compute(scenario, upstream={})
        f100s_results = form_f100s.compute(scenario, {"f1120s": federal})
        k1_results = form_f100s_k1.compute(
            scenario, {"f1120s": federal, "f100s": f100s_results})
        return {**f100s_results, **k1_results}

    def emit_pdfs(
        self,
        scenario: Scenario,
        results: dict[str, object],
        output_dir: Path,
    ) -> EmitResult:
        """Fill PDFs and write them to output_dir.

        Returns an ``EmitResult``: the ``{form name: path}`` dict, carrying
        ``.record`` (every form filled, verification.record).

        Raises ValueError when scenario.s_corp_return is not None — callers
        must use run_full_return() instead, which builds the effective scenario
        internally so the synthesized 1120-S K-1 is visible in Sch E. Calling
        this method directly with an S-corp scenario would silently produce an
        incomplete Sch E (missing the corp-pipeline K-1).

        For non-S-corp scenarios, delegates to _emit_pdfs_internal.
        Returns a dict mapping form name to the filled PDF path.
        """
        if scenario.s_corp_return is not None:
            raise ValueError(
                "Scenario has s_corp_return set — use "
                "ReturnOrchestrator.run_full_return() to produce PDFs that "
                "include the synthesized 1120-S K-1 in Sch E. Calling "
                "emit_pdfs() directly skips the K-1 waterfall and produces "
                "incomplete Sch E output."
            )
        return self._emit_pdfs_internal(scenario, results, output_dir)

    def _emit_pdfs_internal(
        self,
        scenario: Scenario,
        results: dict[str, object],
        output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> EmitResult:
        """Fill PDFs and write them to output_dir (unguarded internal API).

        Does not check whether scenario.s_corp_return is set. Callers are
        responsible for passing the effective scenario (with any synthesized
        K-1s already appended) when operating on S-corp returns.
        Returns a dict mapping form name to the filled PDF path.
        """
        validate_third_party_designee(scenario.config)
        # Before anything is written: this method may be handed a Scenario
        # that never passed the loader or the compute entry.
        enforce_form_3115_refusals(scenario)
        filler = PdfFiller()
        recorder = recorder if recorder is not None else EmitRecorder()

        # Build the per-form emit specs (identical gates/order/values to the
        # historic inline body — the specs just defer rendering), then fill
        # EVERY one. run_amendment_packet drives the same specs but fills only
        # the selector-chosen subset.
        plan = self._federal_individual_emit_plan(scenario, results)
        # A return that will not print leaves the disk as it was.
        for spec in plan.specs:
            if spec.refusal is not None:
                raise NotImplementedError(spec.refusal)
        output_dir.mkdir(parents=True, exist_ok=True)
        emitted: dict[str, Path] = {
            spec.name: self._render_federal_spec(
                filler, spec, output_dir, recorder)
            for spec in plan.specs
        }

        # Schedule 1 line 8z statement (two or more Form 1099-G types).
        emitted.update(self._emit_sch_1_8z_statement(plan, output_dir))

        # Form 3115 (only when the scenario carries a `form_3115:` block).
        emitted.update(
            self._emit_form_3115(scenario, filler, output_dir, recorder))

        # 1120-S emit (only when scenario.s_corp_return is populated).
        emitted.update(
            self._emit_federal_corporate_pdfs_internal(
                scenario, results, output_dir, recorder))

        # Depreciation audit workbook (only when the return computes
        # depreciation from `depreciable_assets`). After the forms are
        # filled: its tie-outs target the values just printed.
        emitted.update(
            self._emit_depreciation_audit(scenario, plan, output_dir))

        return EmitResult(emitted, recorder.record())

    @staticmethod
    def _emit_sch_1_8z_statement(
        plan: "_FederalEmitPlan", output_dir: Path,
    ) -> dict[str, Path]:
        """The Schedule 1 line 8z statement, rendered from the SAME values
        the Schedule 1 fill used (one producer: forms/sch_1.line_8z decides
        the write-in text and the rows). Attached only with two or more
        rows; then the write-in reads "See statement" (Juno's 8z ruling)."""
        spec = next((s for s in plan.specs if s.name == "sch_1"), None)
        rows = (spec.values.get("sch_1_line_8z_statement_rows", ())
                if spec else ())
        if len(rows) < 2:
            return {}
        path = output_dir / f"f1040s1_8z_stmt_{spec.key}.pdf"
        render_sch_1_8z_statement(
            spec.values["taxpayer_name"], spec.values["taxpayer_ssn"],
            spec.key, rows, path)
        return {"sch_1_8z_stmt": path}

    @staticmethod
    def _refuse_unattached_8z_statement(changed_specs) -> None:
        """Fail closed: a changed Schedule 1 whose line 8z write-in reads
        "See statement" (two or more rows) would mail on an amendment with
        no statement attached, because the amendment path renders only the
        selected specs. Refused until the follow-up lane wires the statement
        into the amendment packet (team-lead ruling on the 8z lane)."""
        for spec in changed_specs:
            if (spec.name == "sch_1" and len(spec.values.get(
                    "sch_1_line_8z_statement_rows", ())) >= 2):
                raise NotImplementedError(
                    "amendment packet: the changed Schedule 1 line 8z reads "
                    "\"See statement\" (two or more Form 1099-G types), but "
                    "the amendment path does not yet attach the line 8z "
                    "statement; refused rather than mail a dangling "
                    "reference (follow-up lane: sch_1-8z-amendment-statement). "
                    "The output directory may already hold a partial "
                    "Form 1040-X with no manifest: the absence of "
                    "packet_manifest.txt marks the packet incomplete")

    @staticmethod
    def _printed_depreciation_figures(
        scenario: Scenario, plan: _FederalEmitPlan,
    ) -> depreciation_workbook.PrintedFigures:
        """The depreciation figures on the forms, read from the very values
        each prepared spec was filled from (never recomputed), one bundle
        per Form 4562 copy; and the return's 40% test as the copies were
        handed it -- the per-activity bases and the SAME boolean, passed on
        from the plan, not worked out again here."""
        specs = plan.specs
        values = {spec.name: spec.values for spec in specs}
        year = scenario.config.year
        f4562_copies = {
            recon_key: depreciation_workbook.CopyFigures(
                line_17=copy.get(form_4562.LINE_17_KEY),
                # Keyed by the row letter as PRINTED on this year's form,
                # which before 2025 differs from the compute key's for real
                # property.
                line_19={
                    form_4562.printed_row_label(row["recovery_class"], year):
                        copy[f"f4562_line_19{row['row_label']}_deduction"]
                    for row in copy["f4562_part_iii_section_b_rows"]},
                line_22=copy["f4562_line_22_total_depreciation"])
            for recon_key, copy in plan.form_4562_copies.items()}
        activity_lines: dict[tuple[str, int], int] = {}
        for index, letter in enumerate(form_sch_e.COLUMN_LETTERS):
            line_18 = values.get("sch_e", {}).get(
                form_sch_e.line_18_key(letter))
            if line_18 is not None:
                activity_lines[("rental_properties", index)] = line_18
        for index in range(len(scenario.schedule_c_businesses)):
            line_13 = values.get(f"sch_c_{index + 1}", {}).get(
                form_sch_c.LINE_13_KEY)
            if line_13 is not None:
                activity_lines[("schedule_c_businesses", index)] = line_13
        form_3115 = None
        if scenario.form_3115 is not None:
            form = scenario.form_3115
            form_3115 = depreciation_workbook.Form3115Figures(
                line_26=form_f3115.printed_adjustment(form),
                year_of_change=form.year_of_change,
                assets=tuple(
                    (a.description, a.date_placed_in_service,
                     a.depreciation_claimed_present_method)
                    for a in form.assets))
        return depreciation_workbook.PrintedFigures(
            f4562_copies=f4562_copies,
            activity_lines=activity_lines,
            convention=depreciation_workbook.ConventionInputs(
                activities=plan.activity_bases,
                mid_quarter=plan.mid_quarter),
            form_3115=form_3115)

    def _emit_depreciation_audit(
        self, scenario: Scenario, plan: _FederalEmitPlan,
        output_dir: Path,
    ) -> dict[str, Path]:
        """Write `depreciation_audit_<year>.xlsx` beside the forms. No flag
        turns it on or off: an asset-mode return always gets one, and a
        return with no asset-mode depreciation never does. A workbook that
        cannot be written refuses the emit
        (`depreciation_audit_unbuildable`)."""
        resolved = depreciation_resolver.audit_trail(scenario)
        if not resolved:
            return {}
        path = depreciation_workbook.write_depreciation_audit(
            resolved, self._printed_depreciation_figures(scenario, plan),
            output_dir / f"depreciation_audit_{scenario.config.year}.xlsx")
        return {depreciation_workbook.EMITTED_KEY: path}

    @staticmethod
    def _emit_form_3115(
        scenario: Scenario, filler: PdfFiller, output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> dict[str, Path]:
        """Emit Form 3115, its Schedule E asset statement, the two together
        as the duplicate copy to sign, and the filing manifest.

        NOT a ``_FederalFormSpec``: the specs feed the amendment packet's
        changed-forms selector, and an amendment packet does not carry a Form
        3115 (``run_amendment_packet`` refuses one). The caller has already
        run ``enforce_form_3115_refusals``. The form and statement
        join the federal individual packet (the original is attached to the
        return); the duplicate copy stays a standalone file because it is
        signed and filed separately. The manifest is a text file beside them,
        not an emitted form key.
        """
        if scenario.form_3115 is None:
            return {}
        from tenforty import years
        year = scenario.config.year
        revision = years.REVISION_KEYED_FORM_REVISIONS["f3115"]
        header = scenario.config.pdf_header()

        form_path = chokepoint_fill(
            ("federal", "f3115"), revision, fill_spec_for(PdfF3115, revision),
            _PDFS_ROOT / "federal" / "revision_keyed" / "f3115.pdf",
            output_dir / f"f3115_{year}.pdf",
            form_f3115.presentation_values(scenario),
            recorder if recorder is not None else EmitRecorder(),
            filler=filler,
        )
        statement_path = render_f3115_asset_statement(
            scenario.form_3115, header["taxpayer_name"],
            header["taxpayer_ssn"],
            output_dir / f"f3115_asset_statement_{year}.pdf")
        duplicate_path = pdf_packet.assemble_packet(
            [form_path, statement_path],
            output_dir / f"f3115_{year}_duplicate_copy_to_sign.pdf")
        (output_dir / f"f3115_filing_manifest_{year}.txt").write_text(
            form_f3115.filing_manifest(
                scenario, form_file=form_path.name,
                statement_file=statement_path.name,
                duplicate_file=duplicate_path.name))
        return {
            "f3115": form_path,
            "f3115_asset_stmt": statement_path,
            "f3115_duplicate_copy": duplicate_path,
        }

    def _federal_individual_emit_specs(
        self, scenario: Scenario, results: dict,
    ) -> list[_FederalFormSpec]:
        """The prepared per-form emit specs (see
        ``_federal_individual_emit_plan``, which builds them)."""
        return self._federal_individual_emit_plan(scenario, results).specs

    def _federal_individual_emit_plan(
        self, scenario: Scenario, results: dict,
    ) -> _FederalEmitPlan:
        """Prepare each federal individual-return form's emit spec WITHOUT
        rendering — the reusable per-form path shared by ``_emit_pdfs_internal``
        (fill all) and ``run_amendment_packet`` (fill the selector-chosen
        subset). Gates, ordering, upstream wiring, and per-form value prep are
        byte-for-byte the historic inline body; only the ``filler.fill`` calls
        are deferred to the caller. The federal EMIT tests are the regression
        guard for this extraction.
        """
        # Year floor for Schedule C returns. This method is the SHARED
        # chokepoint for both public emit entries (emit_pdfs and
        # run_amendment_packet). Schedule C / Schedule SE / Schedule 2 have
        # templates and mappings for years.SCHEDULE_C_FAMILY_YEARS only
        # (the family's own policy floor, years.SCHEDULE_C_FAMILY_FLOOR_YEAR),
        # so a year outside it refuses here, rather than failing later
        # on a missing mapping. Native compute is not year-restricted. The
        # compute layer's own refusals (unmodeled Schedule C features, a net
        # loss without the at-risk attestation) are the real guards for everything else and fire below, in
        # _compute_sch_c_and_se, before any PDF is rendered.
        from tenforty import years as year_manifest
        # Dependents and EIC child candidates refuse before any form is
        # prepared (the same refusals the compute core runs).
        refuse_dependents(scenario)
        refuse_eic_with_child_candidate(scenario)
        refuse_eic_not_modeled(scenario)
        refuse_unmodeled_niit(scenario, results)
        if (scenario.schedule_c_businesses
                and not year_manifest.schedule_c_family_prints_or_waits(
                    scenario.config.year)):
            raise NotImplementedError(
                "PDF emission for a return with a Schedule C business is "
                "supported for tax years "
                f"{year_manifest.describe(year_manifest.SCHEDULE_C_FAMILY_YEARS)} "
                f"only; this return is tax year {scenario.config.year}. "
                "tenforty's year-coverage policy floors the Schedule C "
                "family there, so there is no Schedule C, Schedule SE or "
                "Schedule 2 template or mapping for this year. The native "
                "compute path "
                "(compute_federal) still produces the numbers; file the PDF "
                "by hand."
            )

        year = scenario.config.year
        # Digital-assets question (Form 1040, TY2022+). An unanswered question
        # cannot be printed as a blank on a return that gets signed, so emit
        # refuses; the native COMPUTE path never asks (no PDF, no question).
        # 2021's virtual-currency wording is the same field but pre-dates the
        # refusal: answered -> box checked, unanswered -> left blank.
        if year >= 2022 and scenario.config.digital_assets is None:
            raise ValueError(
                "Form 1040 PDF emission needs the digital-assets question "
                f"answered for tax year {year}: set `digital_assets` in the "
                "scenario config to true or false ('At any time during "
                f"{year}, did you: (a) receive (as a reward, award, or payment "
                "for property or services); or (b) sell, exchange, or "
                "otherwise dispose of a digital asset (or a financial "
                "interest in a digital asset)?'). It is left unanswered "
                "(null) in this scenario."
            )
        refuse_unanswered_work_authorization(scenario.config)
        refuse_unless_foreign_answers_are_no(scenario.config)
        # Joint return with a blank spouse name/SSN: refuse before any form
        # is prepared (shared chokepoint for emit_pdfs and amendments).
        refuse_blank_mfj_spouse_identity(scenario.config, "Form 1040")
        # Emit-stage refusal ledger: returns whose numbers compute but whose
        # printed forms tenforty cannot complete. Run here, at the shared
        # chokepoint, before any form is prepared.
        enforce_scoped_refusals(scenario, "emit")
        specs: list[_FederalFormSpec] = []
        waiting = year_manifest.FEDERAL_FORMS_WAITING.get(year, {})
        needed: set[str] = set()

        def _prepare(form: str) -> bool:
            """Record that the return needs ``form``; say whether to prepare
            it. Once one needed form is waiting the return will refuse, so
            nothing more is computed or mapped, only named."""
            needed.add(form)
            return not needed & waiting.keys()

        def _fed(basename: str) -> Path:
            return _PDFS_ROOT / "federal" / str(year) / basename

        # Hoist sch_e_part_ii.compute to run at most once. All downstream
        # consumers (sch_b, sch_d, sch_e, f8995, f8582) share a single fanout
        # result rather than each recomputing from scratch.
        if self._should_emit_sch_e_part_ii(scenario):
            part_ii_fields, k1_fanout = form_sch_e_part_ii.compute(scenario, upstream={})
        else:
            part_ii_fields = {}
            k1_fanout = K1FanoutData.empty()

        upstream: UpstreamState = {"f1040": results, "k1_fanout": k1_fanout}
        # Schedule C / Schedule SE upstream — the same helper the native
        # compute path uses, so the Schedule 1 (lines 3 and 15), Form 8959
        # (Part II) and Form 8995 (Schedule C QBI component) fill computes
        # below receive exactly what the native computes received.
        sch_c_results, sch_se_results = self._compute_sch_c_and_se(scenario)
        upstream["sch_c"] = sch_c_results
        upstream["sch_se"] = sch_se_results

        if self._should_compute_8949(scenario):
            upstream["f8949"] = form_f8949.compute(scenario, upstream)

        # f1040 — results is already PDF-ready (forms.f1040.compute produced it).
        if _prepare("1040"):
            specs.append(self._form_1040_spec(scenario, results))

        if _prepare("4868"):
            f4868_values = form_4868.compute(scenario, upstream=upstream)
            f4868_values["full_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f4868.pdf"),
                Pdf4868.get_mapping(year)["full_name"], "Form 4868")
            specs.append(_FederalFormSpec(
                name="4868", template=_fed("f4868.pdf"),
                output_name=f"f4868_{year}.pdf",
                form=("federal", "4868"), key=year,
                fill_spec=fill_spec_for(Pdf4868, year),
                values=f4868_values,
                refusal=names_refusal,
            ))

        if self._should_emit_sch_b(scenario, results) and _prepare("sch_b"):
            sch_b_values = form_sch_b.compute(scenario, upstream=upstream)
            sch_b_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040sb.pdf"),
                PdfSchB.get_mapping(year)["taxpayer_name"], "Schedule B")
            specs.append(_FederalFormSpec(
                name="sch_b", template=_fed("f1040sb.pdf"),
                output_name=f"f1040sb_{year}.pdf",
                form=("federal", "sch_b"), key=year,
                fill_spec=fill_spec_for(PdfSchB, year),
                values=_flatten_sch_b_rows(sch_b_values),
                refusal=(_foreign_answers_not_no(scenario.config)
                         or _schedule_b_total_mismatch(sch_b_values, results)
                         or names_refusal),
            ))

        if self._should_emit_sch_d(scenario) and _prepare("sch_d"):
            sch_d_values = form_sch_d.compute(scenario, upstream=upstream)
            sch_d_fill = fill_spec_for(PdfSchD, year).flattened()
            sch_d_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040sd.pdf"),
                sch_d_fill.mapping["taxpayer_name"], "Schedule D")
            fund = scenario.config.disposed_of_qualified_opportunity_fund
            if fund is None:
                log.warning(
                    "Schedule D's question about disposing of an investment "
                    "in a qualified opportunity fund is not answered, so its "
                    "boxes print blank. If you did not, add "
                    "config.disposed_of_qualified_opportunity_fund: false. "
                    "Otherwise answer it by hand before you file.")
            specs.append(_FederalFormSpec(
                name="sch_d", template=_fed("f1040sd.pdf"),
                output_name=f"f1040sd_{year}.pdf",
                form=("federal", "sch_d"), key=year,
                fill_spec=sch_d_fill,
                refusal=names_refusal,
                values={
                    **PdfSchD.presentation_values(sch_d_values),
                    **PdfSchD.answer_values({
                        "sch_d_opportunity_fund": fund,
                        **form_sch_d.routing_answers(
                            sch_d_values,
                            results.get("qualified_dividends") or 0)})},
            ))

        if self._should_emit_8949_pdf(scenario, upstream) and _prepare("f8949"):
            # PdfF8949 keeps per-box repeater groups (box_a_rows, box_b_rows, …)
            # rather than the single-repeater {template, rows} shape, because
            # boxes A/B share page-1 PDF fields and D/E share page-2 fields. Each
            # row dict already bakes its row index and PDF field path into its
            # keys, so a flat merge onto one field_mapping resolves all per-box
            # keys correctly for a FLAT fill.
            # Page 2 needs no name: page 1 is the other side of the sheet.
            f8949_fill = fill_spec_for(PdfF8949, year).flattened()
            name, names_refusal = _names_or_refusal(
                scenario.config, _fed("f8949.pdf"),
                f8949_fill.mapping["taxpayer_name"], "Form 8949")
            specs.append(_FederalFormSpec(
                name="f8949", template=_fed("f8949.pdf"),
                output_name=f"f8949_{year}.pdf",
                form=("federal", "f8949"), key=year,
                fill_spec=f8949_fill,
                values={**upstream["f8949"], "taxpayer_name": name},
                refusal=names_refusal,
            ))

        sch_e_values: dict = {}
        if self._should_emit_sch_e(scenario) and _prepare("sch_e"):
            part_i = form_sch_e.compute(scenario, upstream=upstream)
            # Merge: Part I scalars win for shared keys (e.g. taxpayer_name);
            # helper also emits sch_e_line_41_total_income (the line-41 grand
            # total = line 26 + line 32) for the PDF line-41 box.
            merged = form_sch_e_part_ii.merge_with_part_i(part_i, part_ii_fields)
            # Derive page-2 header fields for the mapping layer without
            # polluting compute outputs with PDF-template structure.
            merged["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040se.pdf"),
                PdfSchE.get_mapping(year)["scalars"]["taxpayer_name"],
                "Schedule E")
            merged["taxpayer_name_page2"] = merged["taxpayer_name"]
            merged["taxpayer_ssn_page2"] = merged.get("taxpayer_ssn")
            sch_e_values = merged
            # Every Schedule E field path lives in the canonical spec; only
            # VALUES are added here, per scenario.
            sch_e_spec_values = sch_e_values  # downstream compute inputs stay clean
            # Lines A/B (Form 1099 questions): the answer's export state is
            # written under sch_e_<question>; the mapping's translation
            # derivations turn ON only that answer's box, so each Yes/No pair
            # is mutually exclusive; unstated answers add nothing.
            validate_sche_1099_answers(scenario.config)
            q_stated = {
                "payments_requiring_1099s":
                    scenario.config.payments_requiring_1099s,
                "filed_required_1099s": scenario.config.filed_required_1099s,
            }
            if any(a is not None for a in q_stated.values()):
                if year not in PdfSchE.ANSWER_YEARS:
                    raise ValueError(
                        f"No Schedule E line A/B (1099 question) cells for "
                        f"year {year}")
                q_values = dict(sch_e_spec_values)
                for question, answer in q_stated.items():
                    if answer is None:
                        continue
                    q_values[f"sch_e_{question}"] = (
                        PdfSchE.ANSWER_STATES[question][answer])
                sch_e_spec_values = q_values
            # Line 27 (prior-year unallowed loss question): answered "No"
            # whenever Part II is used. A return that would have to answer
            # "Yes" never reaches here -- the emit-stage refusal ledger
            # (sch_e_line_27_prior_year_unallowed_loss) stops it first. The
            # No box's field path is in the static mapping; only the value
            # is written here.
            if self._should_emit_sch_e_part_ii(scenario):
                _l27_path, l27_on = PdfSchE.get_line_27_cells(year)[False]
                sch_e_spec_values = {
                    **sch_e_spec_values, "sch_e_line_27_no": l27_on}
            # Line 28 column (e) (basis computation required): written only
            # for rows the compute flags (an S corporation box 1 loss); the
            # boxes' field paths are in the static mapping. A year with no
            # cell mapping refuses rather than emit the loss row without its
            # required box.
            basis_rows = [
                letter for letter in ("a", "b", "c", "d")
                if sch_e_spec_values.get(
                    f"sch_e_part_ii_row_{letter}_basis_computation_required")
            ]
            if basis_rows:
                basis_cells = PdfSchE.get_basis_computation_cells(year)
                b_values = dict(sch_e_spec_values)
                for letter in basis_rows:
                    _b_path, b_on = basis_cells[letter]
                    key = f"sch_e_part_ii_row_{letter}_basis_computation_box"
                    b_values[key] = b_on
                sch_e_spec_values = b_values
            specs.append(_FederalFormSpec(
                name="sch_e", template=_fed("f1040se.pdf"),
                output_name=f"f1040se_{year}.pdf",
                form=("federal", "sch_e"), key=year,
                # Flat: the chokepoint takes derivations (lines A/B) only on
                # a flat fill; Schedule E's repeaters are empty.
                fill_spec=fill_spec_for(PdfSchE, year).flattened(),
                values=sch_e_spec_values,
                refusal=names_refusal,
            ))

        if (self._should_emit_sch_a(scenario, {"f1040": results})
                and _prepare("sch_a")):
            sch_a_fill = fill_spec_for(PdfSchA, year)
            sch_a_values = form_sch_a.compute(
                _scenario_with_effective_itemized(scenario),
                upstream=upstream)
            sch_a_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040sa.pdf"),
                sch_a_fill.mapping["scalars"]["taxpayer_name"], "Schedule A")
            specs.append(_FederalFormSpec(
                name="sch_a", template=_fed("f1040sa.pdf"),
                output_name=f"f1040sa_{year}.pdf",
                form=("federal", "sch_a"), key=year,
                fill_spec=sch_a_fill, values=sch_a_values,
                refusal=names_refusal,
            ))

        sch_1_values = form_sch_1.compute(
            scenario, upstream={**upstream, "sch_e": sch_e_values})
        # Its lines are needed even when they cancel out on line 10.
        if ((self._should_emit_sch_1(scenario, {"f1040": results})
             or form_sch_1.has_entries(sch_1_values)) and _prepare("sch_1")):
            sch_1_fill = fill_spec_for(PdfSch1, year)
            sch_1_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040s1.pdf"),
                sch_1_fill.mapping["scalars"]["taxpayer_name"], "Schedule 1")
            specs.append(_FederalFormSpec(
                name="sch_1", template=_fed("f1040s1.pdf"),
                output_name=f"f1040s1_{year}.pdf",
                form=("federal", "sch_1"), key=year,
                fill_spec=sch_1_fill, values=sch_1_values,
                refusal=names_refusal,
            ))

        if self._should_emit_sch_2(scenario, results) and _prepare("sch_2"):
            sch_2_fill = fill_spec_for(PdfSch2, year)
            sch_2_values = form_sch_2.compute(scenario, upstream=upstream)
            sch_2_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f1040s2.pdf"),
                sch_2_fill.mapping["taxpayer_name"], "Schedule 2")
            specs.append(_FederalFormSpec(
                name="sch_2", template=_fed("f1040s2.pdf"),
                output_name=f"f1040s2_{year}.pdf",
                form=("federal", "sch_2"), key=year,
                fill_spec=sch_2_fill, values=sch_2_values,
                refusal=names_refusal,
            ))

        # Schedule C — one PDF per business, ALWAYS indexed (sch_c_1,
        # sch_c_2, ...) so a single-business return needs no special case.
        businesses = sch_c_results.get("sch_c_businesses", [])
        if businesses and not _prepare("sch_c"):
            businesses = []
        for number, line_values in enumerate(businesses, start=1):
            specs.append(_FederalFormSpec(
                name=f"sch_c_{number}", template=_fed("f1040sc.pdf"),
                output_name=f"f1040sc_{number}_{year}.pdf",
                form=("federal", "sch_c"), key=year, copy_id=str(number),
                fill_spec=fill_spec_for(PdfSchC, year),
                values=form_sch_c.emit_values(
                    scenario, number - 1, line_values),
            ))

        # Schedule SE — one form however many businesses (sch_se.compute
        # aggregates them).
        if self._should_emit_sch_se(sch_se_results) and _prepare("sch_se"):
            specs.append(_FederalFormSpec(
                name="sch_se", template=_fed("f1040sse.pdf"),
                output_name=f"f1040sse_{year}.pdf",
                form=("federal", "sch_se"), key=year,
                fill_spec=fill_spec_for(PdfSchSe, year),
                values={**scenario.config.pdf_header(), **sch_se_results},
            ))

        # Form 4562 — one copy per activity that ITSELF places property in
        # service this year, each named by its recon key. The 40% answer is
        # the RETURN's: worked out once, here, from the same scenario the
        # schedules above computed from, and handed to every copy. A copy
        # never works it out and it is never taken from one activity.
        # Every copy is computed before anything is rendered, so a refusal
        # on any of them leaves no Form 4562 behind.
        mid_quarter = mid_quarter_applies(scenario)
        activity_bases = depreciation_resolver.mid_quarter_bases_by_activity(
            scenario)
        form_4562_copies: dict[str, dict] = {}
        copies = [
            (row.recon_key, getattr(scenario, row.section)[row.index])
            for row in activity_bases]
        copies = [
            (recon_key, activity) for recon_key, activity in copies
            if form_4562.is_required_for(activity, year)]
        if copies and not _prepare("4562"):
            copies = []
        if copies:
            f4562_fill = fill_spec_for(Pdf4562, year)
            name, names_refusal = _names_or_refusal(
                scenario.config, _fed("f4562.pdf"),
                f4562_fill.mapping["scalars"]["taxpayer_name"], "Form 4562")
            header = {**scenario.config.pdf_header(), "taxpayer_name": name}
        for recon_key, activity in copies:
            try:
                copy_values = form_4562.compute_for(
                    activity, year, header,
                    mid_quarter=mid_quarter)
            except (NotImplementedError, ValueError) as error:
                raise type(error)(
                    f"Form 4562 copy {recon_key} "
                    f"({form_4562.activity_name(activity)!r}): {error}"
                ) from error
            form_4562_copies[recon_key] = copy_values
            if len(copies) == 1:
                # The lone copy keeps the historic key and file name.
                specs.append(_FederalFormSpec(
                    name="f4562", template=_fed("f4562.pdf"),
                    output_name=f"f4562_{year}.pdf",
                    form=("federal", "4562"), key=year,
                    fill_spec=f4562_fill, values=copy_values,
                    refusal=names_refusal,
                ))
            else:
                specs.append(_FederalFormSpec(
                    name=f"f4562_{recon_key}", template=_fed("f4562.pdf"),
                    output_name=f"f4562_{year}_{recon_key}.pdf",
                    form=("federal", "4562"), key=year, copy_id=recon_key,
                    fill_spec=f4562_fill, values=copy_values,
                    refusal=names_refusal,
                ))

        if (self._should_emit_8959(scenario, {"f1040": results})
                and _prepare("8959")):
            f8959_fill = fill_spec_for(Pdf8959, year).flattened()
            f8959_values = form_8959.compute(scenario, upstream=upstream)
            f8959_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f8959.pdf"),
                f8959_fill.mapping["taxpayer_name"], "Form 8959")
            specs.append(_FederalFormSpec(
                name="8959", template=_fed("f8959.pdf"),
                output_name=f"f8959_{year}.pdf",
                form=("federal", "8959"), key=year,
                fill_spec=f8959_fill, values=f8959_values,
                refusal=names_refusal,
            ))

        if self._should_emit_8962(scenario, results) and _prepare("f8962"):
            # values = the f1040 results dict: the spine splats the full
            # f8962 detail-key family (f8962_line_*, f8962_month_*,
            # f8962_ui_box_checked) into it when a 1095-A is computed, so no
            # re-compute is needed. checkbox_states carries the 2021 UI-box
            # on-token; derivations hardwire the always-on 4c poverty-table box.
            f8962_fill = fill_spec_for(PdfF8962, year).flattened()
            name, names_refusal = _names_or_refusal(
                scenario.config, _fed("f8962.pdf"),
                f8962_fill.mapping["taxpayer_name"], "Form 8962")
            specs.append(_FederalFormSpec(
                name="8962", template=_fed("f8962.pdf"),
                output_name=f"f8962_{year}.pdf",
                form=("federal", "f8962"), key=year,
                fill_spec=f8962_fill,
                values={**results, "taxpayer_name": name},
                refusal=names_refusal,
            ))

        # Form 8995 is required whenever the QBI deduction is claimed,
        # whatever its source (K-1 or Schedule C). ONE compute feeds both the
        # gate and the fill, so they cannot disagree. The compute is skipped
        # when the return has no QBI source at all: the deduction is then
        # zero by construction, and f8995.compute's strict upstream reads are
        # not exercised for returns that never needed the form.
        has_qbi_source = (
            any(k1.qbi_amount for k1 in scenario.schedule_k1s)
            or bool(scenario.schedule_c_businesses)
        )
        f8995_values = (
            form_f8995.compute(scenario, upstream=upstream)
            if has_qbi_source else {}
        )
        if self._should_emit_8995(f8995_values) and _prepare("f8995"):
            f8995_fill = fill_spec_for(PdfF8995, year).flattened()
            name, names_refusal = _names_or_refusal(
                scenario.config, _fed("f8995.pdf"),
                f8995_fill.mapping["taxpayer_name"], "Form 8995")
            specs.append(_FederalFormSpec(
                name="f8995", template=_fed("f8995.pdf"),
                output_name=f"f8995_{year}.pdf",
                form=("federal", "f8995"), key=year,
                fill_spec=f8995_fill,
                values={**PdfF8995.presentation_values(f8995_values),
                        "taxpayer_name": name},
                refusal=names_refusal,
            ))

        if self._should_emit_8582(scenario, upstream) and _prepare("f8582"):
            # Reuse sch_e_values if already computed above; otherwise compute
            # Part I now so 8582 has rental loss context even when Sch E wasn't
            # emitted (e.g. only passive K-1 activity, no rental property).
            if not sch_e_values:
                sch_e_values = form_sch_e.compute(scenario, upstream=upstream)
            f8582_upstream = {**upstream, "sch_e": sch_e_values}
            f8582_values = form_f8582.compute(
                scenario, upstream=f8582_upstream)
            # The same refusal the native compute runs, re-checked against
            # the Form 8582 about to print: `results` may not have come
            # through the native schedule computes (the workbook path).
            enforce_scoped_refusals({"f8582": f8582_values}, "schedules")
            f8582_fill = fill_spec_for(PdfF8582, year).flattened()
            f8582_values = form_f8582.printed_values(scenario, f8582_upstream)
            f8582_values["taxpayer_name"], names_refusal = _names_or_refusal(
                scenario.config, _fed("f8582.pdf"),
                f8582_fill.mapping["taxpayer_name"], "Form 8582")
            specs.append(_FederalFormSpec(
                name="f8582", template=_fed("f8582.pdf"),
                output_name=f"f8582_{year}.pdf",
                form=("federal", "f8582"), key=year,
                fill_spec=f8582_fill, values=f8582_values,
                refusal=names_refusal,
            ))

        owed = (forms_owed_to_lines(scenario, results, needed)
                if year >= FORM_1040_SOURCES_FIRST_YEAR else [])
        needed.update(s.form for s in owed if s.form in waiting)
        refuse_lines_without_their_form(
            year, [s for s in owed if s.form not in waiting])
        refuse_waiting_forms(
            year, {f: why for f, why in waiting.items() if f in needed})

        return _FederalEmitPlan(
            specs=specs, mid_quarter=mid_quarter,
            activity_bases=activity_bases,
            form_4562_copies=form_4562_copies)

    def _form_1040_spec(
        self, scenario: Scenario, results: dict,
    ) -> _FederalFormSpec:
        """The Form 1040 as it prints."""
        from tenforty.params.federal import load as load_params
        year = scenario.config.year
        return _FederalFormSpec(
            name="1040",
            template=_PDFS_ROOT / "federal" / str(year) / "f1040.pdf",
            output_name=f"f1040_{year}.pdf",
            form=("federal", "1040"), key=year,
            fill_spec=fill_spec_for(Pdf1040, year),
            values={**results, **self._form_1040_checkbox_values(
                scenario, results,
                aged_born_before=load_params(year).aged_born_before),
                **self._form_1040_direct_deposit_values(scenario, results)},
            # 1040 line 24 (total tax) is filled by a derivation (in the
            # spec) rather than a result key: no key fills it on the native
            # path, and the single shared implementation of the arithmetic
            # lives in forms/f4868.py. See Pdf1040.get_derivations for why
            # not a spine output key.
            refusal=(_net_ptc_without_schedule_3(scenario, results)
                     or _line_32_unfooted(year, results)),
        )

    @staticmethod
    def _render_federal_spec(
        filler: PdfFiller, spec: _FederalFormSpec, output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> Path:
        """Render one prepared spec to ``output_dir/<output_name>``."""
        if spec.refusal is not None:
            raise NotImplementedError(spec.refusal)
        return chokepoint_fill(
            spec.form, spec.key, spec.fill_spec, spec.template,
            output_dir / spec.output_name, spec.values,
            recorder if recorder is not None else EmitRecorder(),
            copy_id=spec.copy_id, filler=filler)

    @staticmethod
    def _federal_spec_payload(spec: _FederalFormSpec) -> dict[str, str]:
        """The exact ``{pdf_field: value}`` dict this form would render — the
        changed-forms selector compares these across the as-filed and corrected
        runs. Built via the same PdfFiller resolution the render uses, so the
        payload cannot drift from what fills."""
        if spec.kind == "flat":
            return PdfFiller.resolve_fields(
                spec.mapping, spec.values,
                checkbox_states=spec.checkbox_states or None,
                derivations=spec.derivations or None,
                field_formats=spec.field_formats or None,
            )
        return PdfFiller._expand_repeaters(spec.mapping, spec.values)

    def _emit_federal_corporate_pdfs_internal(
        self, scenario: Scenario, results: dict, output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> EmitResult:
        """Emit the federal Form 1120-S + one Schedule K-1 (1120-S) per
        shareholder from a corporate results dict. Returns {} when
        scenario.s_corp_return is None. Split out of _emit_pdfs_internal so the
        S-corp-only years (e.g. 2021, which has no 1040 spine) can emit the
        corporate set WITHOUT running the individual 1040 pipeline."""
        emitted: dict[str, Path] = {}
        recorder = recorder if recorder is not None else EmitRecorder()
        if scenario.s_corp_return is None:
            return EmitResult(emitted, recorder.record())
        output_dir.mkdir(parents=True, exist_ok=True)
        year = scenario.config.year
        validate_tax_year_dates(scenario.s_corp_return, year)
        filler = PdfFiller()
        amended = scenario.s_corp_return.amended_return
        # Schedule B must be fully answered before anything is printed: an
        # unstated question would leave its boxes blank on a return that gets
        # signed. Compute never asks; emit refuses (all gaps listed at once).
        form_f1120s.check_schedule_b_for_emit(scenario)
        form_f1120s.check_other_deductions_statement_for_emit(scenario)

        # Main 1120-S + Sch B + Sch K.
        main_template = _PDFS_ROOT / "federal" / str(year) / "f1120s.pdf"
        main_output = output_dir / f"f1120s_{year}.pdf"
        # §4a: mark box H(4) "Amended return" only when flagged. ADDITIVE —
        # merged onto the mapping/checkbox_states/values passed to fill; when
        # not amended nothing is added, so the box stays /Off.
        main_spec = fill_spec_for(PdfF1120S, year)
        # Page-1 header identity block (name/address, items A/D/E/F/I): injected
        # from the SCorpReturn, additive to the compute results (mirrors the CA
        # 100S entity identity at _emit_ca_scorp_pdfs_internal).
        main_spec = main_spec.extend(
            mapping=PdfF1120S.get_entity_header_fields(year))
        main_values: dict = {
            **results, **_entity_header_values(scenario.s_corp_return)}
        if amended:
            m_path, m_on = PdfF1120S.get_amended_mark(year)
            main_spec = main_spec.extend(
                mapping={"f1120s_amended_return": m_path},
                checkbox_states={"f1120s_amended_return": m_on})
            main_values = {**main_values, "f1120s_amended_return": True}
        # Item G (Yes / No: the chosen box only) and item H check-if boxes
        # (only True marks; False / None leave the box blank). Additive.
        r_ = scenario.s_corp_return
        if r_.electing_s_this_year is not None:
            g_path, g_on = PdfF1120S.get_item_g_cells(year)[
                r_.electing_s_this_year]
            main_spec = main_spec.extend(
                mapping={"f1120s_item_g": g_path},
                checkbox_states={"f1120s_item_g": g_on})
            main_values = {**main_values, "f1120s_item_g": True}
        if r_.discuss_with_preparer is not None:
            d_path, d_on = PdfF1120S.get_discuss_cells(year)[
                r_.discuss_with_preparer]
            main_spec = main_spec.extend(
                mapping={"f1120s_discuss": d_path},
                checkbox_states={"f1120s_discuss": d_on})
            main_values = {**main_values, "f1120s_discuss": True}
        h_mapping: dict[str, str] = {}
        h_checkbox: dict[str, str] = {}
        for item, (h_path, h_on) in PdfF1120S.get_item_h_cells(year).items():
            if getattr(r_, item) is True:
                key = f"f1120s_item_h_{item}"
                h_mapping[key] = h_path
                h_checkbox[key] = h_on
                main_values = {**main_values, key: True}
        main_spec = main_spec.extend(mapping=h_mapping,
                                     checkbox_states=h_checkbox)
        # Pass the full results dict — aggregation and derivation lambdas
        # reference keys that are NOT in _MAPPING_<year>, so filtering to
        # mapping keys alone would silently drop those inputs.
        chokepoint_fill(("federal", "f1120s"), year, main_spec,
                        main_template, main_output, main_values, recorder,
                        filler=filler)
        emitted["1120s"] = main_output

        # Per-shareholder Sch K-1.
        #
        # The compute output's allocation is a typed `K1Allocation`
        # dataclass with nested `entity` / `shareholder` sub-dataclasses
        # and an `Address` for each. The K-1 PDF combines name+address
        # into a single multi-line cell per party (Part I field B for
        # the corporation, Part II field F1 for the shareholder); the
        # mapping uses one flat compute key per party for that combined
        # block. `_flatten_k1_party` is the boundary: typed for
        # programmatic consumers, flat with assembled name+address
        # strings for the form filler.
        k1_template = _PDFS_ROOT / "federal" / str(year) / "f1120s_k1.pdf"
        # §4a: "Amended K-1" checkbox on every K-1 when flagged. ADDITIVE —
        # merged per shareholder onto the fill inputs.
        k1_spec = fill_spec_for(PdfF1120SK1, year)
        k1_amended_values: dict = {}
        if amended:
            k1_path, k1_on = PdfF1120SK1.get_amended_mark(year)
            k1_spec = k1_spec.extend(
                mapping={"k1_amended_return": k1_path},
                checkbox_states={"k1_amended_return": k1_on})
            k1_amended_values = {"k1_amended_return": True}
        stated_shareholders = scenario.s_corp_return.shareholders
        for i, alloc in enumerate(
            results.get("f1120s_sch_k1_allocations", []),
            start=1,
        ):
            # Allocations are built one per shareholder in scenario order
            # (f1120s._compute_schedule_k1_allocations), so index i-1 is this K-1's shareholder.
            sh = stated_shareholders[i - 1]
            this_spec, final_values = k1_spec, {}
            if sh.final_k1:
                f_path, f_on = PdfF1120SK1.get_final_mark(year)
                this_spec = k1_spec.extend(
                    mapping={"k1_final": f_path},
                    checkbox_states={"k1_final": f_on})
                final_values = {"k1_final": True}
            flat_values = {
                **_k1_tax_year_header_values(scenario.s_corp_return),
                "k1_irs_center": scenario.s_corp_return.irs_center,
                "k1_total_shares_beginning":
                    scenario.s_corp_return.total_shares_beginning,
                "k1_total_shares_end": scenario.s_corp_return.total_shares_end,
                "k1_shares_beginning": sh.shares_beginning,
                "k1_shares_end": sh.shares_end,
                "k1_loans_beginning": sh.loans_beginning,
                "k1_loans_end": sh.loans_end,
                **final_values,
                **_flatten_k1_party("entity", alloc.entity),
                **_flatten_k1_party("shareholder", alloc.shareholder),
                "ownership_percentage": alloc.ownership_percentage,
                "box_1_ordinary_business_income":
                    alloc.box_1_ordinary_business_income,
                "box_17_code_v": "V",
                "box_17_code_v_amount": "STMT",
                # Box 16 code D (distributions): only when there is one.
                **({"box_16_code_d": "D",
                    "box_16_code_d_amount": alloc.box_16d_distributions}
                   if alloc.box_16d_distributions else {}),
                **k1_amended_values,
            }
            k1_output = output_dir / f"f1120s_k1_{i}_{year}.pdf"
            chokepoint_fill(("federal", "f1120s_k1"), year, this_spec,
                            k1_template, k1_output, flat_values, recorder,
                            copy_id=str(i), filler=filler)
            emitted[f"1120s_k1_{i}"] = k1_output

            stmt_output = output_dir / f"f1120s_k1_qbi_stmt_{i}_{year}.pdf"
            render_199a_statement_a(alloc, year, stmt_output)
            emitted[f"1120s_k1_qbi_stmt_{i}"] = stmt_output

        # "Other deductions (attach statement)": generated only when itemized
        # (the emit gate above refuses a nonzero line without it). The renderer
        # labels it with that year's line number.
        comps = scenario.s_corp_return.deductions.other_deductions_components
        if comps:
            od_output = output_dir / f"f1120s_other_deductions_stmt_{year}.pdf"
            render_other_deductions_statement(
                scenario.s_corp_return.name, scenario.s_corp_return.ein,
                year, comps, od_output)
            emitted["1120s_other_deductions_stmt"] = od_output

        return EmitResult(emitted, recorder.record())

    def _emit_ca_pdfs_internal(
        self,
        scenario: Scenario,
        ca_results: dict,
        output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> EmitResult:
        """Render the CA-state PDFs (f540, sch_ca and, when required,
        sch_d_540) from a CA compute results dict.

        Mechanical helper: consumes ``ca_results`` as-is and writes PDFs.
        Does NOT mutate, merge, or augment ``ca_results`` — callers
        (``run_full_california_return``) are responsible for ensuring
        required PDF compute keys (e.g. ``f540_taxpayer_name``,
        ``sch_ca_taxpayer_ssn``, ``sch_d_540_taxpayer_name``, etc.) are
        present in the dict before invocation.

        Schedule D (540) is rendered only when California capital gains
        differ from federal (``form_sch_d_540.is_required``); its instructions
        say not to complete it otherwise, so it is omitted — no file is
        written and the key is absent from the result.

        Returns a dict mapping ``"f540"`` and ``"sch_ca"`` (always) and
        ``"sch_d_540"`` (only when required) to the filled PDF paths. A filer
        who itemizes for California only also gets ``"sch_a_for_ca"``.
        """
        year = scenario.config.year
        # Full-year health-care-coverage attestation (Form 540 line 92). An
        # unstated answer cannot be printed as a blank box on a return that
        # gets signed — it would read as "no coverage" with no penalty — so
        # emit refuses; the CA COMPUTE path never asks. (A stated coverage gap
        # is refused earlier, in forms.f540.presentation_keys.)
        if scenario.config.full_year_health_care_coverage is None:
            raise ValueError(
                "Form 540 PDF emission needs the full-year health care "
                f"coverage question answered for tax year {year}: set "
                "`full_year_health_care_coverage` in the scenario config to "
                "true or false (Form 540 line 92: 'If you and your household "
                "had full-year health care coverage, check the box'). It is "
                "left unanswered (null) in this scenario."
            )
        # Joint return with a blank spouse name/SSN: refuse before any form
        # is written.
        refuse_blank_mfj_spouse_identity(scenario.config, "Form 540")
        # Line 112 (interest and penalties). Unstated is fine on a pure refund
        # return, which never reads the line; on any other return it enters
        # the total amount due (line 114) or reduces the refund (line 115), so
        # emit refuses rather than count an unstated amount as zero. The CA
        # COMPUTE path never asks.
        if (ca_results["f540_interest_and_penalties"] is None
                and form_f540.interest_and_penalties_must_be_stated(
                    ca_results)):
            raise ValueError(
                "Form 540 PDF emission needs `interest_and_penalties` stated "
                f"in the CA YAML `ca540:` block for tax year {year}: this "
                "return shows an amount you owe (line 111) or carries a "
                "voluntary contribution (line 110) or an underpayment penalty "
                "(line 113), so line 112 (interest, late return penalties, "
                "and late payment penalties) enters the total amount due on "
                "line 114 or reduces the refund on line 115. Set it to 0 if "
                "the return is filed and paid on time, or to the amount owed. "
                "It is left unstated (null) here."
            )
        validate_third_party_designee(scenario.config)
        recorder = recorder if recorder is not None else EmitRecorder()
        # FTB 3532 gate (spec §6): California denies head-of-household status
        # to a return without a completed FTB 3532. A HoH return without the
        # `head_of_household` block, or a non-HoH return carrying one, refuses
        # here (loaded scenarios refuse at load; directly built configs reach
        # this backstop). Then, for HoH, every field the scenario's branch of
        # the form requires must be in the resolved payload:
        # PdfFiller.resolve_fields silently SKIPS a derivation whose key is
        # absent, which is right for optional cells and wrong for a form
        # whose every answered line is required. Both refuse before any file
        # is written.
        validate_head_of_household(scenario.config)
        ftb3532_required = form_ftb3532.is_required(scenario.config)
        if ftb3532_required:
            refuse_incomplete_ftb3532_payload(ca_results, year)
        output_dir.mkdir(parents=True, exist_ok=True)
        filler = PdfFiller()

        emitted: dict[str, Path] = {}
        for basename, mapping_cls in _CA_FORMS_BY_BASENAME:
            if basename == "sch_d_540" and not form_sch_d_540.is_required(ca_results):
                continue
            if basename == "ftb3532" and not ftb3532_required:
                continue
            template = _PDFS_ROOT / "california" / str(year) / f"{basename}.pdf"
            output_path = output_dir / f"{basename}_{year}.pdf"
            chokepoint_fill(("california", basename), year,
                            fill_spec_for(mapping_cls, year), template,
                            output_path, ca_results, recorder, filler=filler)
            emitted[basename] = output_path

        for line in form_sch_ca.STATEMENT_LINES:
            rows = ca_results.get(f"sch_ca_line_part_ii_{line}_statement_rows")
            if rows:
                emitted[f"sch_ca_line_{line}_stmt"] = render_sch_ca_statement(
                    ca_results["sch_ca_taxpayer_name"],
                    ca_results["sch_ca_taxpayer_ssn"], year, line, rows,
                    output_dir / f"sch_ca_line_{line}_stmt_{year}.pdf")

        schedule_a = ca_results.get(form_sch_ca.ATTACHED_SCHEDULE_A)
        if schedule_a:
            emitted["sch_a_for_ca"] = chokepoint_fill(
                ("federal", "sch_a"), year, fill_spec_for(PdfSchA, year),
                _PDFS_ROOT / "federal" / str(year) / "f1040sa.pdf",
                output_dir / f"f1040sa_for_ca_{year}.pdf", schedule_a,
                recorder, filler=filler)

        # Post-condition (spec §6.4): the 3532 is in the CA packet iff HoH.
        if ("ftb3532" in emitted) != ftb3532_required:
            raise AssertionError(
                "FTB 3532 emit post-condition violated: emitted "
                f"{'with' if 'ftb3532' in emitted else 'without'} FTB 3532 "
                f"for filing status {scenario.config.filing_status!r}.")
        return EmitResult(emitted, recorder.record())

    def _emit_ca_scorp_pdfs_internal(
        self,
        scenario: Scenario,
        ca_corporate_results: dict,
        output_dir: Path,
        recorder: EmitRecorder | None = None,
    ) -> EmitResult:
        """Emit CA Form 100S + one Schedule K-1 (100S) per shareholder.

        Returns {} unless scenario.s_corp_return and its .ca sub-block are both
        set. Mirrors the federal 1120-S emit block. Identity, the line-21 rate,
        and the split ownership-% are INJECTED here from the scenario and the
        attested CA S-corp params (they are not f100s.compute outputs).
        """
        r = scenario.s_corp_return
        recorder = recorder if recorder is not None else EmitRecorder()
        if r is None or r.ca is None:
            return EmitResult({}, recorder.record())
        # Sch F line 20 passes the federal line 19 figure through, so the same
        # attached-statement requirement (and footing rule) applies here.
        form_f1120s.check_other_deductions_statement_for_emit(scenario)
        validate_unclaimed_property(r.ca)
        validate_tax_year_dates(r, scenario.config.year)
        output_dir.mkdir(parents=True, exist_ok=True)
        year = scenario.config.year
        filler = PdfFiller()
        emitted: dict[str, Path] = {}

        rate = _format_rate_percent(ca_scorp.load(year).franchise_tax_rate)
        f100s_values = {
            **ca_corporate_results,
            "f100s_entity_name": r.name,
            "f100s_entity_fein": r.ein,
            "f100s_entity_street": r.address.street,
            "f100s_entity_city": r.address.city,
            "f100s_entity_state": r.address.state,
            "f100s_entity_zip": r.address.zip_code,
            "f100s_tax_rate": rate,
            "f100s_entity_date_incorporated":
                _format_mmddyyyy(r.date_incorporated),
            "f100s_entity_s_election_date":
                _format_mmddyyyy(r.s_election_effective_date),
            "f100s_entity_officer_title": r.officer_title,
            **({"f100s_entity_tax_year_begin":
                    r.tax_year_beginning.strftime("%m/%d/%Y"),
                "f100s_entity_tax_year_end":
                    r.tax_year_ending.strftime("%m/%d/%Y")}
               if r.tax_year_beginning and r.tax_year_ending else {}),
            "f100s_entity_activity_code":
                r.schedule_b_answers.business_activity_code,
            "f100s_entity_business_activity":
                r.schedule_b_answers.business_activity_description,
            "f100s_entity_product_or_service":
                r.schedule_b_answers.product_or_service,
            "f100s_entity_max_shareholders": r.ca.max_shareholders,
            "f100s_entity_date_began_in_ca":
                None if r.ca.date_business_began_in_ca is None
                else _format_mmddyyyy(r.ca.date_business_began_in_ca),
            **_unclaimed_property_values(r.ca),
            "f100s_entity_state_incorporated": r.ca.state_of_incorporation,
            "f100s_entity_country_incorporated": r.ca.country_of_incorporation,
            "f100s_entity_ca_corp_number": r.ca.corporation_number,
        }
        f100s_cells: dict[str, str] = {}
        f100s_checkbox: dict[str, str] = {}
        # Schedule Q stated answers: only the CHOSEN answer's box is merged in
        # (additive, like the amended marks), so a Yes/No/N-A group can never
        # carry two marks. A year with no certified cells refuses a stated
        # answer rather than dropping it.
        stated_q = {
            "under_irs_audit": r.ca.under_irs_audit,
            "information_returns_filed": r.ca.information_returns_filed,
            "water_edge_basis": r.ca.water_edge_basis,
            "includes_qsubs": r.ca.includes_qsubs,
            "included_reportable_transaction":
                r.ca.included_reportable_transaction,
            "filed_federal_schedule_m3": r.ca.filed_federal_schedule_m3,
            "ftb_3544_attached": r.ca.ftb_3544_attached,
            "inactive_business": r.ca.inactive_business,
            "filed_unclaimed_property_report":
                r.ca.filed_unclaimed_property_report,
            "discuss_with_preparer": r.ca.discuss_with_preparer,
        }
        # The preparer-discussion answer (signature block) exists on every
        # year's form incl. 2021, so it is exempt from the Schedule Q floor.
        floored = [k for k, a in stated_q.items()
                   if a is not None and k != "discuss_with_preparer"]
        if floored:
            if year < 2022:
                raise ValueError(
                    f"California Form 100S Schedule Q answers are supported "
                    f"for tax years 2022 and later; tax year {year} cannot "
                    "print them. Remove the stated Schedule Q answers "
                    f"({', '.join(floored)}) from s_corp_return.ca.")
        q_cells = PdfF100S.get_schedule_q_cells(year)
        # Question P is DERIVED: v1 supports only 100% California
        # apportionment (gated at load), so Schedule R is never used -> No.
        chosen_q = {**{k: a for k, a in stated_q.items() if a is not None},
                    "apportioning_with_schedule_r":
                        not r.ca.apportionment_ca_only}
        for question, answer in chosen_q.items():
            if question not in q_cells:
                raise ValueError(
                    f"California Form 100S {year} has no {question!r} "
                    "question; remove it from s_corp_return.ca.")
            q_path, q_on = q_cells[question][answer]
            key = f"f100s_q_{question}"
            f100s_cells[key] = q_path
            f100s_checkbox[key] = q_on
            f100s_values[key] = True
        # Question L accounting method (from the federal Schedule B answer).
        l_path, l_on = PdfF100S.get_accounting_method_cells(year)[
            r.schedule_b_answers.accounting_method.value]
        f100s_cells["f100s_q_accounting_method"] = l_path
        f100s_checkbox["f100s_q_accounting_method"] = l_on
        f100s_values["f100s_q_accounting_method"] = True
        f100s_template = _PDFS_ROOT / "california" / str(year) / "f100s.pdf"
        f100s_output = output_dir / f"f100s_{year}.pdf"
        chokepoint_fill(("california", "f100s"), year,
                        fill_spec_for(PdfF100S, year).extend(
                            mapping=f100s_cells,
                            checkbox_states=f100s_checkbox),
                        f100s_template, f100s_output, f100s_values, recorder,
                        filler=filler)
        emitted["f100s"] = f100s_output

        k1_template = _PDFS_ROOT / "california" / str(year) / "f100s_k1.pdf"
        # §4a: line E "amended Schedule K-1" mark when flagged. PER-YEAR path +
        # ON-token (checkbox /Yes 2021-23; radio 2024-25). ADDITIVE — merged
        # onto the fill inputs; unset otherwise.
        k1_spec = fill_spec_for(PdfF100SK1, year)
        k1_amended_values: dict = {}
        if r.amended_return:
            a_path, a_on = PdfF100SK1.get_amended_mark(year)
            k1_spec = k1_spec.extend(
                mapping={"k1_amended_return": a_path},
                checkbox_states={"k1_amended_return": a_on})
            k1_amended_values = {"k1_amended_return": True}
        for i, alloc in enumerate(
                ca_corporate_results.get("f100s_k1_allocations", []), start=1):
            sh = r.shareholders[alloc["shareholder_index"]]
            this_spec, final_values = k1_spec, {}
            if sh.final_k1:
                if r.amended_return and (
                        PdfF100SK1.final_and_amended_share_one_field(year)):
                    raise ValueError(
                        f"Schedule K-1 (100S) {year} line E holds 'final' and "
                        "'amended' as two states of ONE radio, so a K-1 cannot "
                        f"be both. Shareholder {sh.name!r} is flagged final_k1 "
                        "on an amended return: emit them as separate runs or "
                        "unflag one.")
                f_path, f_on = PdfF100SK1.get_final_mark(year)
                this_spec = k1_spec.extend(
                    mapping={"k1_final": f_path},
                    checkbox_states={"k1_final": f_on})
                final_values = {"k1_final": True}
            # Lines F (entity type) and G (CA resident): only the CHOSEN
            # answer's cell is merged, so each group is mutually exclusive.
            for stated, cells, tag in (
                    (sh.ca_entity_type, PdfF100SK1.get_entity_type_cells(year),
                     "k1_entity_type"),
                    (sh.ca_resident, PdfF100SK1.get_resident_cells(year),
                     "k1_ca_resident")):
                if stated is None:
                    continue
                c_path, c_on = cells[stated]
                this_spec = this_spec.extend(mapping={tag: c_path},
                                             checkbox_states={tag: c_on})
                final_values = {**final_values, tag: True}
            whole, frac = _split_ownership_percent(alloc["ownership_fraction"])
            k1_values = {
                "k1_shareholder_name": sh.name,
                "k1_shareholder_id": sh.ssn_or_ein,
                **({"k1_tax_year_begin":
                        r.tax_year_beginning.strftime("%m/%d/%Y"),
                    "k1_tax_year_end":
                        r.tax_year_ending.strftime("%m/%d/%Y")}
                   if r.tax_year_beginning and r.tax_year_ending else {}),
                "k1_corp_fein": r.ein,
                "k1_corp_name": r.name,
                "k1_shareholder_street": sh.address.street,
                "k1_shareholder_city": sh.address.city,
                "k1_shareholder_state": sh.address.state,
                "k1_shareholder_zip": sh.address.zip_code,
                "k1_corp_street": r.address.street,
                "k1_corp_city": r.address.city,
                "k1_corp_state": r.address.state,
                "k1_corp_zip": r.address.zip_code,
                "k1_shares_beginning": sh.shares_beginning,
                "k1_shares_end": sh.shares_end,
                "k1_loans_beginning": sh.loans_beginning,
                "k1_loans_end": sh.loans_end,
                "k1_corp_total_shares_beginning": r.total_shares_beginning,
                "k1_corp_total_shares_end": r.total_shares_end,
                **final_values,
                "k1_ownership_pct_whole": whole,
                "k1_ownership_pct_frac": frac,
                "k1_federal_ordinary_income": alloc["federal_ordinary_income"],
                "k1_ca_ordinary_income_total": alloc["ca_ordinary_income"],
                "k1_ca_ordinary_income_source": alloc["ca_ordinary_income"],
                "k1_corp_ca_number": r.ca.corporation_number,
                **k1_amended_values,
            }
            k1_output = output_dir / f"f100s_k1_{i}_{year}.pdf"
            chokepoint_fill(("california", "f100s_k1"), year, this_spec,
                            k1_template, k1_output, k1_values, recorder,
                            copy_id=str(i), filler=filler)
            emitted[f"f100s_k1_{i}"] = k1_output

        comps = r.deductions.other_deductions_components
        if comps:
            od_output = output_dir / f"f100s_other_deductions_stmt_{year}.pdf"
            render_ca_100s_other_deductions_statement(
                r.name, r.ein, year, comps, od_output)
            emitted["f100s_other_deductions_stmt"] = od_output
        return EmitResult(emitted, recorder.record())

    def _refuse_missing_source_documents(self, scenario: Scenario) -> None:
        """Emit-time gate: every W-2 needs its Copy B PDF, or an attestation.

        Fires for EVERY W-2 lacking `pdf` — the IRS attachment rule is not
        withholding-conditional (Copy B attaches for every W-2; the
        withholding condition applies to W-2G/1099-R, unmodeled). Lives here
        rather than the load/compute attestation registry so compute-only
        scenarios are never burdened; see the source-documents spec.

        Checks w2s[*].pdf, while assembly consumes scenario.source_documents;
        the two agree only because load_scenario normalizes one from the
        other (see the Scenario.source_documents field note).
        """
        if scenario.config.acknowledges_no_source_documents:
            return
        missing = [w2.employer for w2 in scenario.w2s if not w2.pdf]
        if missing:
            raise ValueError(
                "Filing-packet emit requires a source document (Copy B PDF) "
                f"for every W-2; missing for: {', '.join(missing)}. Add a "
                "`pdf:` field to each w2s entry, or set "
                "`acknowledges_no_source_documents: true` under config to "
                "emit without them.")

    def run_full_return(
        self,
        scenario: Scenario,
        output_dir: Path,
    ) -> tuple[dict[str, object], dict[str, Path]]:
        """Compute the full federal return and emit PDFs to output_dir.

        The two-call pattern (`compute_federal` then `emit_pdfs`) cannot keep
        both ends consistent for S-corp scenarios, because `compute_federal`'s
        effective scenario (with the synthesized K-1) is not exposed to
        `emit_pdfs`; this method holds both ends so the rendered Sch E PDF
        reflects the same K-1 list the numerical results were computed against.

        This is the canonical entry point for S-corp scenarios: it builds
        the effective scenario (with synthesized K-1s) internally and feeds
        it to the PDF emit step, so the Sch E PDF reflects the corp-pipeline
        K-1. The caller's scenario is never mutated.

        Returns a tuple of (results, emitted) where results is the merged
        1040+corp output dict and emitted maps form names to PDF paths.
        """
        refuse_unsupported_filing_status(scenario)
        self._refuse_missing_source_documents(scenario)
        effective_scenario, corp_results = self._build_effective_scenario(scenario)
        results_1040 = self._compute_1040_pipeline(effective_scenario)
        results = {**corp_results, **results_1040}
        emitted = self._emit_pdfs_internal(effective_scenario, results, output_dir)
        return results, emitted

    def _reject_legacy_fods(self, federal_yaml_path: Path) -> None:
        """Detect-and-explain guard for the retired ``.ca.fods`` worksheet.

        The FODS worksheet round-trip was retired (docs/specs/2026-07-19-ca-
        divergence-catalog-redesign.md §3): the CA divergence catalog is now
        the single runtime source of truth and user divergences are authored
        directly in the ``.ca.yaml``. For one release we detect a leftover
        ``<basename>.ca.fods`` and RAISE an explanatory error rather than
        silently ignoring it — a silent ignore would drop the user's amounts.
        """
        candidate = federal_yaml_path.with_suffix(".ca.fods")
        if candidate.exists():
            raise ValueError(
                f"Found a legacy CA divergence worksheet at {candidate}. "
                "The `.ca.fods` worksheet round-trip has been RETIRED "
                "(docs/specs/2026-07-19-ca-divergence-catalog-redesign.md §3). "
                "Author your CA divergences directly in the `.ca.yaml` instead, "
                "using the `divergences:` list (id + amount, validated against "
                "the year's CA divergence catalog) and the `reviewed:` list for "
                "triggered entries you examined and zeroed. Then delete the "
                f"`{candidate.name}` file. See the catalog ids in "
                "tenforty/params/california/divergences/y<year>.yaml."
            )

    def run_full_california_return(
        self,
        scenario: Scenario,
        ca_yaml_path: Path,
        output_dir: Path,
        federal_yaml_path: Path | None = None,
    ) -> tuple[dict, dict[str, Path]]:
        """Canonical CA-state entry point. Re-derives federal results, runs
        Sch CA + Sch D 540 + 540 main compute, emits state PDFs.

        The CA YAML at ``ca_yaml_path`` is the v1 source-of-truth for
        CA-specific data (divergences, voluntary contributions, estimated
        payments, etc.). Convention: place it next to the federal YAML as
        ``<basename>.ca.yaml`` (e.g. ``alice_2025.yaml`` +
        ``alice_2025.ca.yaml``); not enforced by this method.

        The CA YAML's envelope:
            ca540:                  # required — CA540Return fields
              divergences: [...]
              estimated_payments: 0.0
              ...
            federal_context:        # optional — reserved for post-v1 freshness
              filing_status: ...    #   if present, must match the scenario's
              ...

        v1 gaps (tracked as follow-ups, not addressed in this method):
        - Renter's credit eligibility is hard-coded False (no field on
          CA540Return yet).
        - CA itemized deductions are not supported (CA disallows the federal
          SALT cap, etc. — separate from federal Sch A).
        - Freshness verification of the CA YAML's federal_context block
          against live federal compute outputs is a no-op stub.

        Returns ``(ca_results, ca_pdfs)`` where ``ca_results`` is the merged
        compute dict (with header keys) and ``ca_pdfs`` maps form basename
        to PDF path.
        """
        self._refuse_missing_source_documents(scenario)
        # 1. Load CA YAML (envelope: top-level ca540: required, federal_context: optional).
        with open(ca_yaml_path) as f:
            ca_yaml = yaml.safe_load(f) or {}
        # A CA YAML (including a resolved snapshot copied back into place) may
        # carry federal_context.filing_status; it parses through the single
        # filing-status boundary so a retired v0.1 string refuses loudly, and
        # must match the scenario's status (CA conforms to the federal one).
        federal_context = ca_yaml.get("federal_context")
        if (isinstance(federal_context, dict)
                and federal_context.get("filing_status") is not None):
            context_status = parse_filing_status(
                federal_context["filing_status"])
            scenario_status = parse_filing_status(
                scenario.config.filing_status)
            if context_status is not scenario_status:
                raise ValueError(
                    f"CA YAML {ca_yaml_path} federal_context.filing_status is "
                    f"{context_status.value!r} but the scenario's federal "
                    f"filing status is {scenario_status.value!r}; the CA 540 "
                    f"filing status must conform to the federal return's.")

        # 2. Freshness check — v1 no-op stub.
        self._verify_ca_yaml_freshness(scenario, ca_yaml_path, ca_yaml)

        # 3. Build effective CA540Return — ca_yaml is authoritative, but conflict-detect.
        effective_ca540 = self._build_effective_ca540(
            scenario.ca540, ca_yaml, scenario.config.year)
        # Placed here as well as in the compute, so the saved copy agrees.
        effective_ca540 = place_depreciation(scenario, effective_ca540)

        # 3b. Detect-and-explain guard for the retired `.ca.fods` worksheet.
        #     Divergences now live in the `.ca.yaml` (spec §3); a leftover
        #     worksheet raises rather than being silently ignored.
        if federal_yaml_path is not None:
            self._reject_legacy_fods(federal_yaml_path)
        # 4. Re-derive federal results. compute_federal exposes sch_1_line_*
        #    keys directly (per #80), so downstream CA computes consume the
        #    federal results dict without an interim bridge.
        federal_results = self.compute_federal(scenario)

        # 5-7. CA computes (Sch CA → Sch D 540 → Form 540 main) + header merge.
        ca_results = self._compute_ca_results(
            scenario, effective_ca540, federal_results,
        )

        # 8. Emit PDFs.
        ca_pdfs = self._emit_ca_pdfs_internal(scenario, ca_results, output_dir)

        # 9. Emit resolved snapshot (skipped when no federal_yaml_path — older
        #    callers without a federal YAML don't get a snapshot).
        if federal_yaml_path is not None:
            self._emit_ca_resolved_snapshot(
                federal_yaml_path=federal_yaml_path,
                output_dir=output_dir,
                effective_ca540=effective_ca540,
                federal_results=federal_results,
                year=scenario.config.year,
            )

        return ca_results, ca_pdfs

    @staticmethod
    def _california_itemized(
        scenario: Scenario,
        ca540: CA540Return,
        part_ii: list[CASchCAAdjustment],
        federal_results: dict,
    ) -> dict:
        """Schedule CA Part II, or {} when it stays blank.

        It is filled in when the federal return itemizes, and when the filer
        itemizes for California only: their California total beats the standard
        deduction, or their spouse itemizes on a separate return. The second
        case checks the box at the top of Part II and attaches the federal
        Schedule A its instructions ask for. Never changes a federal figure.
        """
        config = scenario.config
        effective = _scenario_with_effective_itemized(scenario)
        block = effective.itemized_deductions
        spouse_itemizes = ca540.spouse_itemizes
        if config.filing_status is not FilingStatus.MARRIED_FILING_SEPARATELY:
            if spouse_itemizes is not None:
                raise ValueError(
                    "ca540 `spouse_itemizes` is only for "
                    "`filing_status: married_filing_separately`. Remove it.")
        elif spouse_itemizes is None and (block is not None or part_ii):
            raise ValueError(
                "ca540 `spouse_itemizes` must be true or false. California "
                "makes married people who file separately either both itemize "
                "or both take the standard deduction (Schedule CA (540) line "
                "29 instructions), and this filer has amounts to itemize. "
                "State what your spouse does on their California return, which "
                "can differ from their federal return.")
        if block is None and not part_ii and not spouse_itemizes:
            return {}

        # A cash gift deducted without itemizing (2021 line 12b) is still a
        # gift for California. The larger amount, never the sum: both fields
        # can describe the same gift.
        block = block or ItemizedDeductions()
        federal_itemizes = form_sch_ca.federal_itemization_applied(
            federal_results)
        if not federal_itemizes:
            block = dataclasses.replace(block, charitable_contributions=max(
                block.charitable_contributions,
                config.charitable_cash_nonitemizer or 0.0))
        schedule_a = form_sch_a.compute(
            dataclasses.replace(effective, itemized_deductions=block),
            {"f1040": federal_results})
        result = form_sch_ca.compute_part_ii_itemized(
            schedule_a, part_ii, params_california.load(config.year),
            config.filing_status,
            full_gifts=irs_round(block.charitable_contributions))
        standard = form_f540.compute_standard_deduction(
            config.year, config.filing_status)
        itemizes = (result["ca_itemized_total"] > standard
                    if spouse_itemizes is None else spouse_itemizes)
        if itemizes:
            charitable.ask_about_gifts_for_california(
                dataclasses.replace(effective, itemized_deductions=block),
                federal_results["agi"],
                form_sch_ca.gifts_only_california_counts(part_ii))
        if federal_itemizes:
            return result
        if not itemizes:
            return {}
        return {**result, form_sch_ca.ITEMIZES_FOR_CA_ONLY: True,
                form_sch_ca.ATTACHED_SCHEDULE_A: schedule_a}

    def _compute_ca_results(
        self,
        scenario: Scenario,
        effective_ca540: CA540Return,
        federal_results: dict,
    ) -> dict:
        """Compute the merged CA-state results dict (Sch CA → Sch D 540 →
        Form 540 main + identity header keys) from an already-resolved
        ``effective_ca540`` and ``federal_results``.

        Extracted from ``run_full_california_return`` (steps 5-7) so the
        amendment packet can reuse the exact CA compute core without
        re-implementing it. ``run_full_california_return`` sources
        ``effective_ca540`` from a CA YAML block; ``run_amendment_packet``
        sources it from ``scenario.ca540``. Both feed the SAME compute here so
        the amended 540 can never drift from a normally-filed 540.

        ``f540.compute`` raises NotImplementedError when the return owes the
        line 62 tax; that propagates unwrapped. So does the refusal from
        ``ca_minimum_tax.check``.
        """
        refuse_caleitc_not_modeled(scenario)
        # Acknowledgment gate (spec §2.5): a gated + triggered Schedule CA
        # divergence must be applied or reviewed, or the return REFUSES. Run
        # BEFORE any form compute so a refusal never yields a partial result.
        # (Both the normal and amendment paths route through here; ca540 None ->
        # no gate.)
        check_unaddressed_divergences(
            scenario, effective_ca540, scenario.config.year)
        check_reclassified_premiums(
            effective_ca540.divergences,
            scenario.config.acknowledges_no_ic_worker_reclassification)
        refuse_problem_answers(scenario, effective_ca540)
        refuse_minimum_tax_answers(scenario, effective_ca540)
        effective_ca540 = place_depreciation(scenario, effective_ca540)
        part_i, part_ii = form_sch_ca.split_parts(effective_ca540.divergences)
        sch_ca_results = form_sch_ca.compute(
            dataclasses.replace(effective_ca540, divergences=part_i),
            federal_results, scenario.config.year)
        sch_d_540_results = form_sch_d_540.compute(federal_results)
        ca_part_ii = self._california_itemized(
            scenario, effective_ca540, part_ii, federal_results)
        # Attribution guard for CA 540 line 71. There are TWO CA-return entry
        # points and this covers the one __post_init__ CANNOT:
        #   1. scenario.ca540 is not None (combined-YAML / programmatic) —
        #      Scenario.__post_init__ already refuses an unattributed
        #      withholding W-2 at construction time.
        #   2. run_full_california_return's separate-CA-YAML path — the
        #      scenario is loaded from a federal-only YAML, so scenario.ca540
        #      is None and __post_init__'s guard never fires; yet
        #      _compute_ca_results still sources line 71 from scenario.w2s
        #      where state=="CA". For THIS path this guard is the SOLE
        #      attribution enforcement — not redundant. Same refusal
        #      semantics as the __post_init__ guard so both paths agree.
        for w in scenario.w2s:
            if w.state is None and w.state_tax_withheld > 0:
                raise ValueError(
                    f"W-2 from {w.employer!r} has state tax withheld "
                    f"(${w.state_tax_withheld:.2f}) but no state "
                    f"attribution; a California Form 540 return must "
                    f"attribute each withholding W-2 to a state so only "
                    f"CA withholding is claimed on line 71 -- add "
                    f'state="CA" (or the actual 2-letter state code) to '
                    f"that W-2."
                )
        ca_withholding = sum(
            w.state_tax_withheld for w in scenario.w2s if w.state == "CA"
        )
        f540_results = form_f540.compute(
            year=scenario.config.year,
            filing_status=scenario.config.filing_status,
            federal_agi=federal_results["agi"],
            ca_agi=sch_ca_results["sch_ca_ca_agi"],
            ca540=effective_ca540,
            num_dependents=len(scenario.config.dependents),
            num_seniors=form_f540.ca_senior_count(
                scenario.config, params_california.load(scenario.config.year)),
            ca_itemized=ca_part_ii.get("ca_itemized_total"),
            spouse_itemizes=effective_ca540.spouse_itemizes,
            ca_withholding=ca_withholding,
        )
        header_keys = {
            "f540_taxpayer_name": scenario.config.full_name,
            "f540_taxpayer_ssn": scenario.config.ssn,
            "sch_ca_taxpayer_name": scenario.config.full_name,
            "sch_ca_taxpayer_ssn": scenario.config.ssn,
            "sch_d_540_taxpayer_name": scenario.config.full_name,
            "sch_d_540_taxpayer_ssn": scenario.config.ssn,
            **form_f540.presentation_keys(
                scenario.config, scenario.w2s, scenario.config.year),
            **form_ftb3532.presentation_keys(scenario.config),
        }
        merged = {
            **sch_ca_results,
            **ca_part_ii,
            **sch_d_540_results,
            **f540_results,
            **header_keys,
        }
        # Every printed Form 540 line that is arithmetic over other lines
        # (ruling A1), and Schedule CA Part II line 30 (the Form 540 line 18
        # deduction): computed here, once, for the original and the
        # amendment paths alike; the mappings only translate.
        return {**merged,
                **form_f540.printed_line_keys(scenario.config.year, merged),
                **form_sch_ca.part_ii_line_30_keys(merged),
                **ca_minimum_tax.check(
                    scenario, effective_ca540, merged, federal_results)}

    def run_amendment_packet(
        self,
        original_scenario: Scenario,
        amended_scenario: Scenario,
        case: AmendmentCase,
        filed_path: Path,
        ca_filed_path: Path,
        output_dir: Path,
    ) -> PacketManifest:
        """Assemble + emit the complete amendment mailing packet, return its
        manifest (spec §3/§4/§6). Public entry mirroring
        ``run_full_california_scorp_return``'s style.

        Emits, into ``output_dir``:
          * ``f1040x_<year>.pdf`` — Form 1040-X (Column A from ``filed_path``,
            Column C from the corrected run; assembler guards propagate).
          * the corrected Form 1040, always, then each SELECTED changed
            federal individual form (machine-derived by comparing the as-filed
            run's per-form emit payloads to the corrected run's) — and ONLY
            those — by Attachment Sequence No. Full-emit federal years only; a federal
            compute-only year (e.g. 2021) emits the 1040-X alone and the
            manifest notes attachments are unavailable.
          * when the amended scenario has a CA side: ``schedule_x_<year>.pdf``
            (all amendable CA years) and the COMPLETE amended 540
            (``f540_amended_<year>.pdf`` + Sch CA + Sch D-540) — the latter only
            for full-emit CA years; a CA compute-only year emits Schedule X
            alone and the manifest notes the 540 must be prepared separately.
          * ``packet_manifest.txt`` — the rendered :class:`PacketManifest`.

        The assemblers raise OutOfScopeAmendmentError / MissingFiledValueError /
        consistency ValueErrors; those PROPAGATE unwrapped.
        """
        from tenforty import years, selector, amendment
        from tenforty.forms import f1040x as form_f1040x
        from tenforty.forms import schedule_x as form_schedule_x

        # An amendment packet does not carry a Form 3115: refused, not
        # silently dropped, and before anything is written.
        enforce_named_refusal("form_3115_in_amendment_packet", {
            "original": original_scenario, "amended": amended_scenario})
        # Nor direct deposit: there is none on a paper-filed amended return.
        enforce_named_refusal("direct_deposit_in_amendment_packet", {
            "original": original_scenario, "amended": amended_scenario})
        # Nor changed voluntary contributions (Form 540, side 4).
        enforce_named_refusal("contributions_changed_in_amendment_packet", {
            "original": original_scenario, "amended": amended_scenario})
        # The California compute asks this too, but only after the 1040-X is
        # written.
        if amended_scenario.ca540 is not None:
            refuse_problem_answers(amended_scenario, amended_scenario.ca540)
            refuse_minimum_tax_answers(
                amended_scenario, amended_scenario.ca540)

        output_dir.mkdir(parents=True, exist_ok=True)
        year = amended_scenario.config.year
        filler = PdfFiller()
        recorder = EmitRecorder()
        mailed: list[MailedFile] = []
        caveats: list[str] = [_ERRONEOUS_INCLUSION_CAVEAT]
        dropped: tuple[str, ...] = ()
        ca_divergences = CADivergenceTrail()
        schedule_x_values: dict = {}

        # --- Federal: corrected run feeds Column C; filed file is Column A. ---
        eff_amended, corp_amended = self._build_effective_scenario(amended_scenario)
        corrected_federal = {
            **corp_amended, **self._compute_1040_pipeline(eff_amended)}
        # Both sides are checked before the 1040-X is written. Its Column C is
        # the corrected run. Its Column A comes from the filed file, where
        # nothing requires the tax the filed return paid on a Form 8960 to be
        # stated.
        refuse_unmodeled_niit(eff_amended, corrected_federal,
                              subject="The corrected return")
        eff_original, corp_original = self._build_effective_scenario(
            original_scenario)
        original_federal = {
            **corp_original, **self._compute_1040_pipeline(eff_original)}
        refuse_unmodeled_niit(eff_original, original_federal,
                              subject="The return as filed")

        filed = amendment.load_filed_values(
            filed_path, form_f1040x.REQUIRED_FILED_KEYS)
        f1040x_values = form_f1040x.assemble(filed, corrected_federal, case)
        revision = years.AMENDMENT_TEMPLATE_REVISIONS["f1040x"]
        self._emit_flat(
            filler, ("federal", "f1040x"), revision,
            fill_spec_for(PdfF1040X, revision).extend(
                mapping=PdfF1040X.get_presentation_mapping(revision)),
            _PDFS_ROOT / "federal" / "amendments" / "f1040x.pdf",
            output_dir / f"f1040x_{year}.pdf",
            {**f1040x_values,
             **form_f1040x.presentation_keys(amended_scenario.config)},
            recorder,
        )
        mailed.append(MailedFile(
            f"f1040x_{year}.pdf", "Form 1040-X (amended federal return)",
            "amendment form"))

        # --- Federal changed-form attachments (full-emit federal years only) ---
        if year in years.FEDERAL_YEARS:
            # A form filed on its own (Form 4868, an extension request) is no
            # part of a return, so it is neither attached nor listed.
            filed_specs = [
                s for s in self._federal_individual_emit_specs(
                    eff_original, original_federal)
                if s.name not in STANDALONE_KEYS]
            corrected_specs = {
                s.name: s for s in self._federal_individual_emit_specs(
                    eff_amended, corrected_federal)
                if s.name not in STANDALONE_KEYS}
            filed_payloads = {
                s.name: self._federal_spec_payload(s) for s in filed_specs}
            corrected_payloads = {
                name: self._federal_spec_payload(s)
                for name, s in corrected_specs.items()}
            changed = selector.changed_forms(filed_payloads, corrected_payloads)
            self._refuse_unattached_8z_statement(
                [corrected_specs[cf.form] for cf in changed])
            dropped = tuple(
                selector.dropped_forms(filed_payloads, corrected_payloads))
            # Instructions for Form 1040-X (Rev. December 2025): the corrected
            # Form 1040 always goes behind the 1040-X (p. 1), then the new or
            # changed forms by Attachment Sequence No. (p. 11).
            reasons = {cf.form: cf.reason for cf in changed}
            reasons["1040"] = _FORM_1040_REQUIRED
            attached = ordered_members(
                {name: name for name in reasons}, FEDERAL_INDIVIDUAL)
            if len(attached) != len(reasons):
                raise ValueError(
                    f"No place in the packet order for "
                    f"{sorted(set(reasons) - set(attached))}.")
            for name in attached:
                spec = corrected_specs[name]
                if spec.refusal is not None:
                    # The 1040-X is already on disk: name the partial
                    # packet (the line 8z guard's precedent).
                    raise NotImplementedError(
                        f"{spec.refusal} On this amendment run, "
                        f"f1040x_{year}.pdf is already written in the "
                        "output directory and no packet_manifest.txt is: "
                        "the missing manifest marks the packet incomplete.")
                self._render_federal_spec(filler, spec, output_dir, recorder)
                mailed.append(MailedFile(
                    spec.output_name,
                    "corrected Form 1040" if name == "1040"
                    else f"changed federal form ({name})", reasons[name]))
            if not changed:
                caveats.append(
                    "Changed-forms selection is empty; only the corrected "
                    "Form 1040 is attached to the Form 1040-X.")
        else:
            caveats.append(_FEDERAL_COMPUTE_ONLY_NOTE)

        # --- California side (only when the amended scenario has a CA side) ---
        if amended_scenario.ca540 is not None:
            corrected_ca = self._compute_ca_results(
                amended_scenario, amended_scenario.ca540, corrected_federal)
            # Trail (spec §2.6): the three-bucket audit of Schedule CA
            # divergences on the corrected CA return.
            ca_divergences = CADivergenceTrail.build(
                amended_scenario.ca540, corrected_federal, year)
            ca_filed = amendment.load_filed_values(
                ca_filed_path, form_schedule_x.REQUIRED_CA_FILED_KEYS)
            schedule_x_values = form_schedule_x.assemble_ca(
                ca_filed, corrected_ca, case)
            self._emit_flat(
                filler, ("california", "schedule_x"), year,
                fill_spec_for(PdfScheduleX, year).extend(
                    mapping=PdfScheduleX.get_presentation_mapping(year)),
                _PDFS_ROOT / "california" / "amendments" / f"schedule_x_{year}.pdf",
                output_dir / f"schedule_x_{year}.pdf",
                {**schedule_x_values,
                 **form_schedule_x.presentation_keys(amended_scenario.config)},
                recorder,
            )
            mailed.append(MailedFile(
                f"schedule_x_{year}.pdf",
                "California Schedule X (explanation of amended changes)",
                "amendment form"))

            if year in years.CALIFORNIA_YEARS:
                # The 540 emitted here IS the amended return: check its
                # "AMENDED return" box (an original 540 never carries the key).
                ca_pdfs = self._emit_ca_pdfs_internal(
                    amended_scenario,
                    {**corrected_ca, AMENDED_RETURN_KEY: AMENDED_RETURN_ON},
                    output_dir, recorder)
                amended_540 = output_dir / f"f540_amended_{year}.pdf"
                ca_pdfs["f540"].replace(amended_540)
                # The record describes the artifact as delivered.
                recorder.relocate(ca_pdfs["f540"], amended_540)
                mailed.append(MailedFile(
                    f"f540_amended_{year}.pdf",
                    "Complete amended California Form 540",
                    "complete amended return"))
                mailed.append(MailedFile(
                    f"sch_ca_{year}.pdf",
                    "California Schedule CA (amended)",
                    "complete amended return"))
                for line in form_sch_ca.STATEMENT_LINES:
                    if statement := ca_pdfs.get(f"sch_ca_line_{line}_stmt"):
                        mailed.append(MailedFile(
                            statement.name,
                            f"California Schedule CA line {line} statement",
                            "complete amended return"))
                if "sch_d_540" in ca_pdfs:
                    mailed.append(MailedFile(
                        f"sch_d_540_{year}.pdf",
                        "California Schedule D-540 (amended)",
                        "complete amended return"))
                if "ftb3532" in ca_pdfs:
                    mailed.append(MailedFile(
                        f"ftb3532_{year}.pdf",
                        "California FTB 3532 Head of Household Filing "
                        "Status Schedule",
                        "complete amended return"))
                if "sch_a_for_ca" in ca_pdfs:
                    mailed.append(MailedFile(
                        ca_pdfs["sch_a_for_ca"].name,
                        "Federal Schedule A, attached to the California "
                        "return only",
                        "complete amended return"))
            else:
                caveats.append(_CA_COMPUTE_ONLY_NOTE)

        # Required attachments tenforty does not produce (e.g. Form 7203 for
        # an S corporation K-1 loss) are named so the preparer adds them.
        caveats.extend(form_sch_e_part_ii.hand_attachment_notes(eff_amended))
        caveats.extend(charitable.notes(corrected_federal))
        if amended_scenario.ca540 is not None:
            caveats.extend(charitable.california_notes(corrected_ca))
            caveats.extend(ca_minimum_tax.notes(corrected_ca))
        manifest = PacketManifest(
            year=year, mailed_files=tuple(mailed),
            dropped=dropped, caveats=tuple(caveats),
            ca_divergences=ca_divergences,
            values={**f1040x_values, **schedule_x_values},
            record=recorder.record())
        (output_dir / "packet_manifest.txt").write_text(manifest.render())
        return manifest

    @staticmethod
    def _emit_flat(
        filler: PdfFiller, form: tuple[str, str], key: int | str,
        spec: FillSpec, template: Path, output_path: Path, values: dict,
        recorder: EmitRecorder,
    ) -> Path:
        """Fill a flat-mapping amendment form (1040-X / Schedule X)."""
        return chokepoint_fill(form, key, spec, template, output_path, values,
                               recorder, filler=filler)

    def run_full_california_scorp_return(
        self, scenario: Scenario, output_dir: Path,
    ) -> tuple[dict, dict[str, Path]]:
        """Compute + emit the CA S-corp packet (Form 100S + K-1 (100S)).

        Returns (ca_corporate_results, emitted_paths). Emits nothing when the
        scenario is not a CA S-corp (no s_corp_return / no .ca)."""
        ca_corporate_results = self.compute_california_corporate(scenario)
        emitted = self._emit_ca_scorp_pdfs_internal(
            scenario, ca_corporate_results, output_dir)
        # §4a: when the CA S-corp run is flagged amended, drop the loud Form
        # 100X note (the amended 100S/K-1 is the corrected return, NOT the
        # amendment vehicle). Only when a CA S-corp was actually emitted.
        if (
            scenario.s_corp_return is not None
            and scenario.s_corp_return.ca is not None
            and scenario.s_corp_return.amended_return
        ):
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "scorp_amendment_note.txt").write_text(
                _CA_SCORP_100X_NOTE)
        return ca_corporate_results, emitted

    def run_full_federal_scorp_return(
        self, scenario: Scenario, output_dir: Path,
    ) -> tuple[dict, dict[str, Path]]:
        """Compute + emit the federal S-corp packet (Form 1120-S + Schedule K-1
        (1120-S)). Public entry for S-corp-only federal years (e.g. 2021) that
        have no 1040 spine — emits the corporate set WITHOUT the individual
        pipeline. Returns (corp_results, emitted_paths); ({}, {}) when not an
        S-corp scenario."""
        if scenario.s_corp_return is None:
            return {}, EmitResult()
        corp_results = self.compute_corporate(scenario)
        emitted = self._emit_federal_corporate_pdfs_internal(
            scenario, corp_results, output_dir)
        return corp_results, emitted

    def _verify_ca_yaml_freshness(
        self,
        scenario: Scenario,
        ca_yaml_path: Path,
        ca_yaml: dict,
    ) -> None:
        """v1 no-op stub; reserved for post-v1 federal_context freshness
        check (verify CA YAML matches live compute_federal outputs).
        """
        return None

    def _emit_ca_resolved_snapshot(
        self,
        federal_yaml_path: Path,
        output_dir: Path,
        effective_ca540: CA540Return,
        federal_results: dict,
        year: int,
    ) -> None:
        """Write a debug ``<basename>.ca-resolved.yaml`` capturing the merged
        in-memory CA view (federal context + ca540 with all divergences
        flattened). User-facing review artifact; never read back by
        tenforty."""
        basename = federal_yaml_path.stem
        snapshot_path = output_dir / f"{basename}.ca-resolved.yaml"
        # Merge the derived catalog-auto divergences into the SNAPSHOT view only
        # (compute derives them independently; this does not feed compute), so
        # the resolved snapshot records every materialized adjustment's origin —
        # USER rows plus CATALOG_AUTO rows — each with its catalog_id.
        auto_divergences = form_sch_ca.derive_auto_divergences(
            federal_results, year, ca540=effective_ca540
        )
        snapshot_ca540 = effective_ca540.with_extra_divergences(auto_divergences)
        payload = {
            "federal_context": {
                "year": federal_results.get("year"),
                "agi": federal_results.get("agi"),
                "filing_status": federal_results.get("filing_status"),
            },
            "ca540": _ca540_to_yaml_dict(snapshot_ca540),
        }
        snapshot_path.write_text(yaml.safe_dump(payload, sort_keys=False))

    def _build_effective_ca540(
        self,
        in_memory_ca540: CA540Return | None,
        ca_yaml: dict,
        year: int,
    ) -> CA540Return:
        """Build the effective CA540Return from the CA YAML.

        v1 source-of-truth is the file at ``ca_yaml_path`` (the CA YAML).
        If ``in_memory_ca540`` is also populated (from T4's combined-YAML
        loading mode), that's a misuse — caller should choose ONE loading
        mode. Hard-error to surface the confusion.

        Raises:
            ValueError: if ``ca_yaml`` lacks a populated ``ca540:`` block.
            ValueError: if ``in_memory_ca540`` is populated AND a populated
                ``ca_yaml.ca540`` block is supplied (mutually exclusive
                loading modes).
        """
        ca540_block = ca_yaml.get("ca540")
        if not ca540_block:
            raise ValueError(
                f"CA YAML has no `ca540:` block (or block is empty). If you "
                f"meant to pass a federal-only YAML, use "
                f"ReturnOrchestrator.run_full_return() instead of "
                f"run_full_california_return()."
            )
        if in_memory_ca540 is not None:
            raise ValueError(
                "Scenario.ca540 is populated AND a separate ca_yaml_path was "
                "supplied; choose one loading mode (combined-YAML via "
                "load_scenario(), or separate CA YAML via "
                "run_full_california_return)."
            )
        # Reuse the existing _load_ca540 from tenforty.scenario. Divergences are
        # id-keyed against the year's catalog, so thread the tax year through.
        from tenforty.scenario import _load_ca540
        return _load_ca540(ca540_block, year)

    def _should_emit_sch_1(self, scenario: Scenario, results: dict) -> bool:
        """Emit Sch 1 when either Part I total (line 10) or Part II total
        (line 26) is nonzero.

        Reads from the f1040 oracle (Sch. 1 AC56/AL93) when available for
        fidelity, and falls back to recomputing Sch 1 natively from a sch_e
        snapshot when results is empty (keeps unit tests that pass ``results={}``
        deterministic).
        """
        f1040 = results.get("f1040") or {}
        line_10 = f1040.get("sch_1_line_10")
        line_26 = f1040.get("sch_1_line_26")
        if line_10 is not None or line_26 is not None:
            return bool(line_10) or bool(line_26)
        sch_e_snapshot = form_sch_e.compute(scenario, upstream={})
        sch_1_snapshot = form_sch_1.compute(
            scenario, upstream={"sch_e": sch_e_snapshot},
        )
        return bool(
            sch_1_snapshot.get("sch_1_line_10_total_additional_income", 0)
            or sch_1_snapshot.get("sch_1_line_26_total_adjustments", 0)
        )

    def _should_emit_sch_a(self, scenario: Scenario, results: dict) -> bool:
        """Emit Sch A when itemizing beats the standard deduction, with any
        non-itemizer gift counted on the standard side.

        Runs sch_a.compute to get the Schedule A total and compares to the
        standard deduction for the filing status. ``results`` must carry
        ``{"f1040": {...}}`` with ``agi`` (and ideally ``magi``) set, so
        the sales-tax gate and phaseout scope-out fire correctly.

        Schedule A's own figures come from the effective scenario, as on the
        compute path. ``resolve_deductions`` gets the scenario as stated: it
        judges what the filer entered, and a block made from Form 1098s would
        look like one that left out a stated gift.
        """
        sch_a_scenario = _scenario_with_effective_itemized(scenario)
        if sch_a_scenario.itemized_deductions is None:
            return False
        f1040 = results.get("f1040") or {}
        if "agi" not in f1040:
            return False
        sch_a = form_sch_a.compute(sch_a_scenario, upstream={"f1040": f1040})
        total = sch_a["schedule_a_total"]
        from tenforty.forms import f1040_spine
        from tenforty.params.federal import load as _load_federal_params
        _params = _load_federal_params(scenario.config.year)
        # Through the chokepoint: an aged filer's comparison is against the
        # aged standard deduction, the same figure the compute side uses.
        std = f1040_spine.standard_deduction_for(scenario.config, _params)
        resolved = f1040_spine.resolve_deductions(
            scenario, _params, f1040["agi"], sch_a)
        return total > std and not resolved.standard_deduction_applied

    def _should_emit_sch_b(self, scenario: Scenario, results: dict) -> bool:
        """Emit Sch B when either total interest or total dividends >= $1,500
        (tenforty's rendering of the IRS Part I / Part II filing threshold;
        on ``>=`` versus the IRS's "over $1,500" wording see unit (p) below).

        In these docstrings a single parenthesised letter names an
        internally-tracked follow-up work item, glossed at its first mention.
        (p) is the ``>=`` $1,500 versus IRS "over $1,500" threshold question.

        "Total" means the 1040 line 2b / 3b TOTAL across every source -- 1099
        plus the K-1 conduit components (IRC 1366(b)) -- not the 1099 slice
        alone. Summing only the 1099s (the historic behavior, which this
        docstring already claimed not to do) meant a return with $1,400 on a
        1099 and $1,400 on a K-1 had a true $2,800 Schedule B total, failed
        the gate, and was emitted with NO Schedule B at all.

        The totals are read BY REFERENCE from the finished 1040 results rather
        than re-derived here. ON THE NATIVE-SPINE PATH that means the gate
        cannot drift from THE LINES IT GATES: whatever convention lines 2b/3b
        use (including how the K-1 additions are rounded), the threshold is
        applied to the very figure the 1040 PUBLISHES on lines 2b/3b.
        Re-summing the scenario here would also have to duplicate
        sch_e_part_ii's per-entity-type classification of which K-1s
        contribute -- a copy that rots the moment that classification changes.

        Schedule B's own totals are the same figures: both forms add the
        cents and round once, and a printed Schedule B that disagrees with
        the 1040 refuses (``_schedule_b_total_mismatch``).

        ⚠️ SCOPE -- the no-drift guarantee above is NATIVE-PATH ONLY. It does
        NOT hold on the XLSX workbook path, which _compute_1040_pipeline uses
        for every out-of-spine-scope scenario (filer classes outside the
        declared native grid). The workbook's Interest_Inc / Dividend_Inc named
        ranges are 1099-only: oracle.flattener emits k1_<letter>_interest_income
        and ..._ordinary_dividends, but F1040.INPUTS carries no such keys, and
        oracle.engine drops unmapped input keys silently. So for that filer
        class this gate reads a value NAMED like a total that is in fact the
        1099 slice, while Schedule B itself DOES carry the K-1 payers
        (form_sch_b.compute receives the fanout regardless of which 1040 path
        ran), so when the gate fires the mismatch check refuses the return. The $1,400-on-a-1099 + $1,400-on-a-K-1 case is
        therefore still unfixed for a filer outside that grid, and their
        K-1 interest/dividends are still outside AGI.

        That gap is PRE-EXISTING -- this method's change did not create it and
        cannot close it, because closing it means teaching the workbook path
        about K-1 conduit income. It is chartered as follow-up unit (r) --
        the XLSX workbook path's missing K-1 interest/dividend support. Every
        test covering this gate is a single-filer native-path scenario; there
        is deliberately no test asserting the workbook-path behavior, because
        asserting it would bless it.

        Fallback: callers that pass no 1040 results (unit-level callers with an
        empty dict) degrade to the 1099-only sums, i.e. the historic behavior.
        That is a strict LOWER bound on the true totals -- the K-1 components
        only ever add -- so the fallback can under-emit but never over-emit,
        and it is never silently zero.
        """
        interest_1099 = sum(i.interest for i in scenario.form1099_int)
        dividends_1099 = sum(d.ordinary_dividends for d in scenario.form1099_div)
        # HAZARD (documented, deliberately NOT guarded): dict.get's default
        # fires only on a MISSING key, not on a key present with value None.
        # A None here would reach `None >= 1500.0` and TypeError at PDF-emit
        # time rather than falling back to the 1099 sums. This cannot happen
        # today -- Interest_Inc and Dividend_Inc are formula cells in all five
        # year workbooks (2021-2025), so they evaluate numeric, never blank --
        # which is why there is no coercion here and no entry for these two
        # keys in f1040.py's _NUMERIC_SCH_1_KEYS. It would become live if
        # either named range were repointed at a raw input cell, or a new
        # year's workbook left one blank. Flagged for follow-up unit (r),
        # which owns the workbook path; a defensive `or` here would be dead
        # code guarding a state the codebase cannot currently reach.
        total_interest = results.get("taxable_interest", interest_1099)
        total_dividends = results.get("ordinary_dividends", dividends_1099)
        return total_interest >= 1500.0 or total_dividends >= 1500.0

    def _should_compute_8949(self, scenario: Scenario) -> bool:
        """Run f8949.compute whenever any 1099-B lot exists.

        Even pure Box A/D no-adjustment scenarios need the compute step,
        because ``sch_d.compute`` reads ``upstream["f8949"]["f8949_agg_*"]``
        for Sch D line 1a / 8a totals. The compute step is the single
        source of truth that partitions aggregate-path vs 8949-path lots.
        """
        return bool(scenario.form1099_b)

    def _should_emit_8949_pdf(self, scenario: Scenario,
                              upstream: dict) -> bool:
        """Emit f8949.pdf only when at least one lot is on the 8949 path.

        The aggregate path (Box A/D no-adjustment) flows to Sch D 1a/8a
        summaries with no PDF row. Because ``f8949.compute`` already
        partitioned the lots, detect 8949-path lots by the presence of
        any non-zero per-box proceeds total in the upstream result.
        """
        f8949_result = upstream.get("f8949", {})
        return any(
            f8949_result.get(f"f8949_box_{box.value}_total_proceeds", 0)
            for box in BoxLetter
        )

    def _form_1040_checkbox_values(
        self, scenario: Scenario, results: dict,
        aged_born_before: datetime.date | None = None,
    ) -> dict[str, bool]:
        """The Form 1040's bool checkbox keys, derived from the scenario.

        Filing status: exactly one box. Line 7 "Schedule D not required":
        checked when line 7 carries an amount but no Schedule D is attached --
        read off the SAME gate (`_should_emit_sch_d`) that decides whether a
        Schedule D is emitted, so the box and the attachment cannot disagree.
        Digital assets: Yes/No from the config; neither box when unanswered
        (reachable only for 2021, see the refusal in
        `_federal_individual_emit_specs`). Age boxes: from
        `form_1040_age_box_values` when the year's cutoff is supplied; with
        no cutoff (pending transcription) no age key is emitted at all.
        """
        status = scenario.config.filing_status
        keys = {
            FilingStatus.SINGLE: "single",
            FilingStatus.MARRIED_FILING_JOINTLY: "mfj",
            FilingStatus.MARRIED_FILING_SEPARATELY: "mfs",
            FilingStatus.HEAD_OF_HOUSEHOLD: "hoh",
            FilingStatus.QUALIFYING_WIDOW: "qss",
        }
        values: dict[str, bool] = {
            f"filing_status_{suffix}": status is fs
            for fs, suffix in keys.items()
        }
        values["sch_d_not_required"] = (
            bool(results.get("capital_gain_loss"))
            and not self._should_emit_sch_d(scenario)
        )
        answer = scenario.config.digital_assets
        if answer is not None:
            values["digital_assets_yes"] = answer
            values["digital_assets_no"] = not answer
        for key in ("us_work_authorized", "spouse_us_work_authorized"):
            answer = getattr(scenario.config, key)
            if answer is not None:
                values[f"{key}_yes"] = answer
                values[f"{key}_no"] = not answer
        # Third party designee: only "No" is ever written (True is refused
        # upstream); unstated leaves the pair blank.
        if scenario.config.third_party_designee is False:
            values["third_party_designee_no"] = True
        # Line 27c. Absent unless the filer declined the credit.
        if declines_eic(scenario.config):
            values["eic_declined"] = True
        if aged_born_before is not None:
            values.update(form_1040_age_box_values(
                scenario.config, aged_born_before))
        return values

    @staticmethod
    def _form_1040_direct_deposit_values(
            scenario: Scenario, results: dict) -> dict[str, object]:
        """Form 1040 lines 35b-35d, from the scenario's direct deposit
        fields -- only when line 35a shows a refund.

        With no refund on this form the boxes stay blank: bank details on a
        balance-due return would be an error, and the same fields may still
        print on the other return (a federal balance due beside a California
        refund is an ordinary shape). No refusal either way.

        The gate reads `refund` (line 35a), the line the bank details belong
        to, not `overpaid` (line 34). Today the two are always equal: the
        spine elects the full refund and nothing produces line 36 (applied
        to next year's estimated tax), so gating on either gives the same
        result. Line 35a is the right one once line 36 is wired -- an
        overpayment applied entirely to estimated tax leaves no refund to
        deposit."""
        deposit = refund_direct_deposit(scenario.config)
        if deposit is None or not (results.get("refund") or 0) > 0:
            return {}
        routing, account, account_type = deposit
        return {
            "refund_routing_number": routing,
            "refund_account_number": account,
            "refund_account_type_checking": account_type == "checking",
            "refund_account_type_savings": account_type == "savings",
        }

    def _should_emit_sch_d(self, scenario: Scenario) -> bool:
        """Emit Sch D for any sale or K-1 capital gain or loss, whatever the
        total. The 1040's "Schedule D not required" box reads this too."""
        return needs_schedule_d(scenario)

    def _should_emit_sch_e(self, scenario: Scenario) -> bool:
        """Emit Sch E whenever any rental property (Part I) OR any K-1 (Part II)."""
        return bool(scenario.rental_properties) or bool(scenario.schedule_k1s)

    def _should_emit_sch_e_part_ii(self, scenario: Scenario) -> bool:
        """Emit Sch E Part II whenever the scenario has any K-1."""
        return bool(scenario.schedule_k1s)

    def _should_emit_8995(self, f8995_values: dict) -> bool:
        """Emit Form 8995 when the computed form claims a QBI deduction
        (the final figure, so a minimum with a zero line 15 attaches it) OR
        reports a loss carryforward (line 16).

        Takes the SAME values dict the fill renders, so the gate and the
        printed form cannot disagree, and it is source-agnostic: a deduction
        from Schedule C alone attaches the form exactly as a K-1's does. The
        carryforward leg keeps a QBI-loss year filing the form (zero
        deduction, nonzero line 16). An empty dict -- no QBI source -- emits
        nothing.
        """
        return bool(
            f8995_values.get("qbi_deduction")
            or f8995_values.get("f8995_line_16_qbi_loss_carryforward")
        )

    def _should_emit_8582(
        self, scenario: Scenario, upstream: UpstreamState,
    ) -> bool:
        """Emit 8582 when any passive activity has a loss or carryforward,
        OR when any Sch E Part I rental or a K-1's rental real estate box
        runs a net loss, even beside a larger profit on the same K-1."""
        fanout = upstream["k1_fanout"]
        if any(
            a.loss or a.prior_carryforward for a in fanout.passive_activities
        ):
            return True
        return form_f8582.is_needed(scenario)

    def _should_emit_8959(self, scenario: Scenario, results: dict) -> bool:
        """Emit 8959 only when the computed 1040 says it's required.

        Falls back to the form's own rule, without self-employment income, if
        the results don't say (e.g. tests that pass ``results={}``).
        """
        required = (results.get("f1040") or {}).get("f8959_required")
        if required is None:
            required = form_8959.compute(
                scenario, upstream={})["f8959_required"]
        return bool(required)

    def _should_emit_sch_2(self, scenario: Scenario, results: dict) -> bool:
        """Emit Schedule 2 when the year is in the Schedule C family's year
        range, the return was computed on the NATIVE path, AND any modeled
        component is nonzero: the excess-APTC repayment (Part I),
        self-employment tax (line 4), or Additional Medicare Tax (line 11).

        This fires for returns with no Schedule C business too. A 2021-2025
        native-path return whose 1040 line 17 or line 23 is nonzero must
        attach Schedule 2; before this gate existed those packets printed the
        totals with no detail schedule.

        TWO DELIBERATE ABSTENTIONS, both keeping the legacy convention of
        totals on the 1040 with no detail schedule:

        - Years outside years.SCHEDULE_C_FAMILY_YEARS (the family's policy
          floor).
        - WORKBOOK-PATH returns (undeclared filer classes). The
          workbook's 1040 line 17 can include the alternative minimum tax and
          its line 24 can include the net investment income tax; forms/sch_2
          models neither. A Schedule 2 built from the modeled components
          would total LESS than the 1040 it is attached to -- an internally
          inconsistent packet, which is worse than no detail schedule. The
          discriminator is the workbook-harvested `tax_liability_line24` key,
          which the native spine never publishes (see forms/f4868.py).
          Lifting this needs the native spine to model those taxes, or the
          workbook's Schedule 2 lines to be harvested.
        """
        from tenforty import years as year_manifest
        if not year_manifest.schedule_c_family_prints_or_waits(
                scenario.config.year):
            return False
        if "tax_liability_line24" in results:
            return False
        return any(
            results.get(key)
            for key in ("f8962_repayment", "sch_se_line_12_se_tax",
                        "f8959_tax_total")
        )

    def _should_emit_sch_se(self, sch_se_results: dict) -> bool:
        """Emit Schedule SE only when self-employment tax is actually due —
        the IRS attachment rule. Net earnings under $400 compute a zero line
        12 and attach no form; no business yields {}."""
        return bool(sch_se_results.get("sch_se_line_12_se_tax"))

    def _should_emit_8962(self, scenario: Scenario, results: dict) -> bool:
        """Emit Form 8962 (PTC) iff the scenario carries a Form 1095-A block
        with at least one month reporting a nonzero premium, SLCSP, or APTC,
        unless forms.f8962.compute found that the form is not filed.

        Mirrors forms.f8962.compute's own per-month emit predicate (a month
        with all three zero produces no grid row) — so a 1095-A whose every
        month is empty yields no filled cells and no form. The spine only
        computes f8962 at all when form_1095a is present, so the detail keys
        the spec reads are guaranteed available whenever this returns True."""
        block = scenario.form_1095a
        if block is None or results.get(form_f8962.NOT_ELIGIBLE_KEY) is False:
            return False
        return any(
            m.premium or m.slcsp or m.aptc for m in block.months
        )
