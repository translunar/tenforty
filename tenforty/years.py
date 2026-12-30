# tenforty/years.py
"""Single source of truth for which tax years tenforty supports.

Every other statement of year support — params load() gates, PDF mapping
year keys, error messages, test parameterizations — is checked against
(or derived from) this module. Declaring a year here without completing
its data pack is caught by the completeness gate; completing a pack
without declaring the year here leaves it unreachable. No silent
half-support in either direction.

This module must import nothing from tenforty — every params/mappings
module gates on it, so any import here risks a cycle.
"""
from collections.abc import Iterable

# Full federal pipeline: native spine compute + PDF emit.
FEDERAL_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)

# Federal spine math only — native 1040 compute, validated against the Layer-2
# tax-table oracle and air-gapped attested params, but NO PDF mappings, emit
# path, or workbook requirement. Mirrors CALIFORNIA_COMPUTE_ONLY_YEARS: a year
# leaves this tier by completing its PDF pack and moving to FEDERAL_YEARS.
# Backfilled to enable filed-return reconciliation for a prior year.
FEDERAL_COMPUTE_ONLY_YEARS: tuple[int, ...] = ()

# Native-spine (year × status) support grid: which filing statuses each
# federal year computes on the native 1040 spine. A (year, status) absent here
# behaves as out of spine scope — workbook route where the workbook supports
# it, NotImplementedError where it doesn't. Declaring a status is gated at
# test time: every per-status params column and the required battery kinds
# must exist for it (tests/test_status_grid_gates.py), so a declaration can
# never outrun its data. Values are FilingStatus VALUE strings, not members,
# because this module imports nothing from tenforty (ruling R-grid-strings);
# a test proves each one is a valid FilingStatus value. MFS and QW are never
# declared (out of scope). Written out per year on purpose — each year's row
# changes independently.
NATIVE_SPINE_STATUSES: dict[int, tuple[str, ...]] = {
    2021: ("single", "married_filing_jointly", "head_of_household"),
    2022: ("single", "married_filing_jointly", "head_of_household"),
    2023: ("single", "married_filing_jointly", "head_of_household"),
    2024: ("single", "married_filing_jointly", "head_of_household"),
    2025: ("single", "married_filing_jointly", "head_of_household"),
}


# Form 1040 page 1 prints "Check if your filing status is MFS or HOH and you
# lived apart from your spouse for the last 6 months of <year>, or you are
# legally separated ..." from the 2025 revision on (no such box on the
# 2021-2024 faces). Kept here, not in the year-agnostic spine.
FORM_1040_LIVED_APART_BOX_FIRST_YEAR: int = 2025


# First tax year tenforty asks each Form 8962 eligibility question. Kept here
# because they decide what is asked, not an amount. The first follows P.L.
# 119-21 section 71304. The poverty-line rule is older than 2026; only asking
# about it is new, and issue 51 lowers this year for the earlier returns.
PTC_ENROLLMENT_QUESTION_FIRST_YEAR: int = 2026
PTC_POVERTY_LINE_QUESTION_FIRST_YEAR: int = 2026


def form_1040_prints_lived_apart_box(year: int) -> bool:
    """True iff that year's Form 1040 prints the MFS/HOH lived-apart box."""
    return year >= FORM_1040_LIVED_APART_BOX_FIRST_YEAR


# First tax year whose state refund can come from a year when income reduced the
# SALT cap (2025, P.L. 119-21), and so the first asked whether it did. A gate
# keeps it in step with the params' `prior_year_salt_cap_floor`.
PRIOR_YEAR_SALT_CAP_QUESTION_FIRST_YEAR: int = 2026


def native_spine_supports(year: int, status_value: str) -> bool:
    """True iff ``status_value`` (a FilingStatus value string) is declared
    for ``year`` in NATIVE_SPINE_STATUSES."""
    return status_value in NATIVE_SPINE_STATUSES.get(year, ())


# Native childless earned income credit (Form 1040 line 27) support grid:
# which (year, status) cells compute the zero-qualifying-children EIC on the
# native spine. A subset of NATIVE_SPINE_STATUSES, SINGLE and MFJ only (the
# childless-EITC spec). Declaring a cell is gated at test time — the EIC
# params, the EIC battery kinds and the refusal-reachability fixtures must
# all exist for it (tests/test_eic_grid_gates.py) — so a declaration cannot
# outrun its data. Written out per year; each year's row lands with its own
# params, table and parity evidence. 2021's row stays empty for good: that
# year's EIC-possible returns refuse (ruling R-S8-21).
NATIVE_EIC_STATUSES: dict[int, tuple[str, ...]] = {
    2021: (),
    2022: ("single", "married_filing_jointly"),
    2023: ("single", "married_filing_jointly"),
    2024: ("single", "married_filing_jointly"),
    2025: ("single", "married_filing_jointly"),
}


def native_eic_supports(year: int, status_value: str) -> bool:
    """True iff ``status_value`` is declared for ``year`` in
    NATIVE_EIC_STATUSES."""
    return status_value in NATIVE_EIC_STATUSES.get(year, ())


# Tax years in which a filer may state `declines_eic`, which checks the Form
# 1040 box for not claiming the credit (line 27c) and lifts that year's
# refusal of returns that may qualify for it.
EIC_DECLINABLE_YEARS: tuple[int, ...] = (2026,)


# First tax year whose Form 1040 asks whether the filer and spouse are U.S.
# citizens, U.S. nationals, or authorized to work in the U.S.
WORK_AUTHORIZATION_QUESTION_FIRST_YEAR: int = 2026


# First tax year whose returns must say whether there was a foreign trust
# (Schedule B line 8). Earlier forms ask too, but tenforty prints their Part
# III blank.
FOREIGN_TRUST_QUESTION_FIRST_YEAR: int = 2026


# First tax year whose interest and dividend totals (Form 1040 lines 2b, 3a and
# 3b, Schedule B lines 4 and 6) add the cents and round once. Earlier years round
# some amounts first, and the two forms can differ by a dollar or more.
ROUND_ONLY_TOTALS_FIRST_YEAR: int = 2026


# First tax year whose Form 4868 and Schedule B name both spouses of a joint
# return (tenforty/filing/names.py). Earlier years print the filer alone.
BOTH_NAMES_FIRST_YEAR: int = 2026


# First tax year that refuses "no section 1231 gain" beside a K-1 showing one.
# Earlier years still accept it and leave the gain out of the tax.
SECTION_1231_CONFLICT_FIRST_YEAR: int = 2026


# First tax year whose Form 1040 has a line for Form 1062 (line 24b), and so
# the first asked whether a gain could be a farmland sale paid in installments.
FORM_1062_FIRST_YEAR: int = 2026


# Full California pipeline: 540 compute + PDF emit + divergence catalog.
CALIFORNIA_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)

# CA 540 math only — validated against FTB-published worked examples
# (see tests/test_ca540_compute.py oracles), but no PDF mappings, emit
# path, or divergence catalog. A year leaves this tier by completing
# its pack and moving to CALIFORNIA_YEARS.
CALIFORNIA_COMPUTE_ONLY_YEARS: tuple[int, ...] = ()

# Years with a third-party XLS workbook registered at
# spreadsheets/federal/<year>/1040.xlsx. Optional per year: the workbook
# is an acceptance oracle and the out-of-spine-scope fallback, not a
# requirement for support. A COMPUTE-ONLY federal year may still carry a
# workbook as a BONUS oracle. A supported year's vendor workbook may also be a
# bounded partial — e.g. 2021's omits the Form 8582 tab, so that key group is
# declared in F1040.WORKBOOK_KEY_EXCLUSIONS and surfaced as explicit parity
# skips.
WORKBOOK_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)

# Form sets per jurisdiction — the second dimension of the support grid.
# Names match the mappings/pdf_<name>.py module basenames.
FEDERAL_FORMS: tuple[str, ...] = (
    "1040", "sch_1", "sch_a", "sch_b", "sch_d", "sch_e",
    "4562", "4868", "8959", "f8582", "f8949", "f8995", "f8962", "sch_2",
    "sch_se", "sch_c",
)

# Compute-only federal form set: the individual-return family, EXCLUDING the
# S-corp forms (f1120s, f1120s_k1). The S-corp packet workstream owns all
# S-corp support via its own SCORP_FEDERAL_YEARS tier, so a compute-only year's
# gate must not demand S-corp coverage (the two workstreams would collide on
# the same grid cell). Derived from FEDERAL_FORMS so it auto-collapses back to
# the full set once the S-corp SCORP_FORMS split lands on that workstream.
FEDERAL_COMPUTE_ONLY_FORMS: tuple[str, ...] = tuple(
    f for f in FEDERAL_FORMS if f not in ("f1120s", "f1120s_k1")
)

# Policy year floors. STANDING DECISION (2026-10-03): new tenforty features
# floor at tax year 2022; earlier years are maintained for bug fixes only. A
# form listed here is supported from its floor year onward and is NOT owed a
# pack for earlier years. That is permanent policy, which is why it lives
# here and not in mappings.catalog.KNOWN_GAPS (that list means "work owed").
# The completeness and fields-on-template gates skip a floored form's
# below-floor years via form_supported_in_year, and PolicyYearFloorTests
# asserts that no template or mapping exists below a floor -- so a floor can
# neither hide a missing pack nor mask a stray one. Every future feature that
# adds a form registers it here.
#
# EXCEPTION -- the Schedule C family (Schedule C, Schedule SE, Schedule 2)
# floors at TY2021, one year below the general floor. Provenance: Juno
# 2026-10-08 dual-posture program (all-years Sch C second copies) -- a 2021
# Schedule C packet needs all three forms, so that later, specific direction
# overrides the general floor for exactly these forms. NEW_FEATURE_FLOOR_YEAR
# is unchanged and still governs every other new form.
NEW_FEATURE_FLOOR_YEAR: int = 2022
SCHEDULE_C_FAMILY_FLOOR_YEAR: int = 2021
POLICY_YEAR_FLOORS: dict[str, int] = {
    "sch_2": SCHEDULE_C_FAMILY_FLOOR_YEAR,
    "sch_se": SCHEDULE_C_FAMILY_FLOOR_YEAR,
    "sch_c": SCHEDULE_C_FAMILY_FLOOR_YEAR,
}


def form_supported_in_year(form: str, year: int) -> bool:
    """False only when `form` has a policy floor above `year`."""
    floor = POLICY_YEAR_FLOORS.get(form)
    return floor is None or year >= floor


# Emit years for the Schedule C family (Schedule C, Schedule SE, Schedule 2).
# The orchestrator's Schedule C emit refusal and its Schedule 2 gate both
# read this tuple; a year outside it refuses / emits no Schedule 2.
SCHEDULE_C_FAMILY_YEARS: tuple[int, ...] = tuple(
    y for y in FEDERAL_YEARS if y >= SCHEDULE_C_FAMILY_FLOOR_YEAR
)

# Forms of a year that cannot print yet, and why. A return needing one refuses
# and names it (`federal_forms_not_ready`). A form leaves this list when its
# template and mapping land; tests/test_forms_waiting.py keeps it true.
IRS_FORM_NOT_FINAL = "the IRS has not published the final form"
NOT_MAPPED = "the form is final, but tenforty cannot fill it yet"
FEDERAL_FORMS_WAITING: dict[int, dict[str, str]] = {
    2026: {
        "sch_1": NOT_MAPPED,
        "sch_2": NOT_MAPPED,
        "sch_a": IRS_FORM_NOT_FINAL,
        "sch_c": NOT_MAPPED,
        "sch_d": NOT_MAPPED,
        "sch_e": NOT_MAPPED,
        "sch_se": NOT_MAPPED,
        "4562": IRS_FORM_NOT_FINAL,
        "8959": NOT_MAPPED,
        "f8582": NOT_MAPPED,
        "f8949": IRS_FORM_NOT_FINAL,
        "f8962": NOT_MAPPED,
        "f8995": IRS_FORM_NOT_FINAL,
    },
}


def schedule_c_family_prints_or_waits(year: int) -> bool:
    """True when that year's Schedule C family either prints or is refused by
    name through FEDERAL_FORMS_WAITING. False means the policy floor."""
    return year in SCHEDULE_C_FAMILY_YEARS or year in FEDERAL_FORMS_WAITING


CALIFORNIA_FORMS: tuple[str, ...] = ("f540", "sch_ca", "sch_d_540", "ftb3532")

# S-corporation form family. Decoupled from FEDERAL_YEARS: the S-corp
# return has its own year support (backfill reaches 2021 without touching
# the individual-return tiers). See docs/specs/2026-07-12-s-corp-packet-design.md §4-5.
SCORP_FEDERAL_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025, 2026)
SCORP_FORMS: tuple[str, ...] = ("f1120s", "f1120s_k1")

# The page 1 line Form 1120-S prints "Other deductions (attach statement)" on.
# The 2023 revision put the energy efficient buildings deduction on line 19 and
# moved this one down. Checked against the form inventories in
# tests/test_statement_other_deductions.py.
_F1120S_OTHER_DEDUCTIONS_LINE: dict[int, int] = {
    2021: 19, 2022: 19, 2023: 20, 2024: 20, 2025: 20, 2026: 20,
}


def f1120s_other_deductions_line(year: int) -> int:
    """The line number of "Other deductions" on that year's Form 1120-S."""
    return _F1120S_OTHER_DEDUCTIONS_LINE[year]


# California S-corp family: Form 100S compute and emit (emit has landed —
# PdfF100S/PdfF100SK1 + _emit_ca_scorp_pdfs_internal, exposed via public
# run_full_california_scorp_return; the completeness gate tracks pack contents).
CA_SCORP_YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
CA_SCORP_FORMS: tuple[str, ...] = ("f100s", "f100s_k1")


# Amendment tier — a MIXED tier: the two amendment forms are keyed differently
# because the two tax authorities publish them differently.
#
#   f1040x is REVISION-keyed. The IRS files an amended federal return on the
#   CURRENT revision of Form 1040-X regardless of which tax year is being
#   corrected: one printed template revision (Rev. December 2025) serves EVERY
#   amendable federal year. So the gate demands the f1040x pack (template +
#   probe + mapping) ONCE, against that single revision — not once per year.
#   AMENDMENT_TEMPLATE_REVISIONS records the revision tag it is pinned to.
#
#   schedule_x is YEAR-keyed. The FTB publishes a per-year Schedule X (one
#   printed form per tax year), so CA amendment support owes one pack — template
#   + probe + mapping — for EACH year in amendable_california_years(), exactly
#   like a normal California year-keyed form. schedule_x therefore does NOT
#   appear in AMENDMENT_TEMPLATE_REVISIONS; its packs live at
#   pdfs/california/amendments/schedule_x_<year>.pdf and its mapping resolves
#   get_mapping(year).
AMENDMENT_FORMS: tuple[str, ...] = ("f1040x", "schedule_x")

# Revision tags for the REVISION-keyed amendment forms ONLY (currently just
# f1040x; schedule_x is year-keyed and is intentionally absent here). The tag
# matches r"^rev-".
AMENDMENT_TEMPLATE_REVISIONS: dict[str, str] = {
    "f1040x": "rev-2025-12",  # Form 1040-X (Rev. December 2025)
}


# Revision-keyed forms OUTSIDE the amendment tier. Like f1040x, each is filed
# on its current printed revision whatever the tax year, so it owes one pack
# (template + probe + mapping) against that revision, not one per year. Packs
# live at pdfs/federal/revision_keyed/<form>.pdf; the mapping resolves
# get_mapping(revision). The tag matches r"^rev-".
REVISION_KEYED_FORM_REVISIONS: dict[str, str] = {
    "f3115": "rev-2022-12",  # Form 3115 (Rev. December 2022)
}


def amendable_federal_years() -> tuple[int, ...]:
    """Federal years an amended return can be prepared for: the full-pack
    years plus the compute-only years (both carry the compute surface a
    reconciliation needs). Derived from the manifest so it can never drift."""
    return tuple(sorted(FEDERAL_YEARS + FEDERAL_COMPUTE_ONLY_YEARS))


def amendable_california_years() -> tuple[int, ...]:
    """California analogue of amendable_federal_years()."""
    return tuple(sorted(CALIFORNIA_YEARS + CALIFORNIA_COMPUTE_ONLY_YEARS))


def describe(years: Iterable[int]) -> str:
    """Render a year set for error messages: '2021, 2024, 2025'."""
    return ", ".join(str(y) for y in sorted(years))
