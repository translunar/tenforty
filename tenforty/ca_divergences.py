"""Runtime-loaded Schedule CA (540) federal-vs-CA divergence catalog.

The per-year catalogs live as packaged YAML data files under
``tenforty/params/california/divergences/y<year>.yaml`` and are the single
runtime source of truth for CA Schedule CA divergences. :func:`load_catalog`
reads them via :mod:`importlib.resources` (not a cwd-relative path) and
fail-closes: a missing file, malformed YAML, or ANY schema violation raises
:class:`CatalogError` naming the year, the offending row, and the violation.

This module defines the ``auto`` / ``triggers`` / ``gate`` schema fields so
later parts can populate them, but no packaged row carries any of them yet.
"""

from __future__ import annotations

import dataclasses
import difflib
import importlib.resources
import re
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable, NoReturn

import yaml

from tenforty.forms.depreciation.resolver import (
    mid_quarter_applies,
    resolve as resolve_depreciation,
)
from tenforty.models import (
    CASchCAAdjustment,
    DivergenceDirection,
    DivergenceSource,
)

if TYPE_CHECKING:  # import only for typing; predicates touch attributes, not the class
    from tenforty.models import CA540Return, Scenario

_KEBAB_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_RESOURCE_PACKAGE = "tenforty.params.california.divergences"

# Capital-gains divergences route to Schedule D 540 / Schedule D-1, which the
# CA return does not yet consume — see the guard in materialize_user_divergence.
SCH_D_ROUTED_LINES: frozenset[str] = frozenset({"Sch D 540", "Schedule D-1"})

# Schedule CA Part II lines whose entries `forms.sch_ca` calculates. An entry
# on any other Part II line is refused.
_CALCULATED_PART_II_LINES: frozenset[str] = frozenset(
    {"4", "6", "8a", "9", "11", "12", "13", "15", "16", "19", "20", "21", "27"})

# Part II lines that can hold several unrelated items, so one row may be
# entered more than once if the notes tell the entries apart.
REPEATABLE_LINES: frozenset[str] = frozenset(
    {"Part II 16", "Part II 21", "Part II 27"})

# Health premiums of a worker California treats as an employee: out of the
# Part I self-employed deduction, into Part II medical expenses.
PREMIUMS_PART_I_ID = "se-health-insurance-if-reclassified-as-employee-no"
PREMIUMS_PART_II_ID = "se-health-insurance-above-line-if-reclassified-as"

# Depreciation and amortization rows, all written for the business line. The
# Schedule CA (540) instructions for line 5, all years, take the same
# adjustments for a rental: see `place_depreciation`.
DEPRECIATION_ROWS: tuple[str, ...] = (
    "bonus-depreciation-30-50-100-ca-doesn-t-conform",
    "179-limits-federal-1-16m-2-89m-phaseout-ca-25k-200k-no-ca",
    "168-n-qualified-production-property-100-depreciation",
    "280f-luxury-auto-caps-ca-doesn-t-conform-to-tcja-modified",
    "macrs-nonresidential-39-yr-federal-31-5-yr-ca-for",
    "ads-30-yr-residential-rental-post-2017-ca-doesn-t-conform",
    "federal-acrs-pre-1987-limited-ca-acrs-for-residential",
    "prior-depreciation-method-retained-entering-ca-ca",
    "indian-reservation-property-1994-2021-macrs-ca-doesn-t",
    "197-intangibles-15-yr-from-acquisition-ca-uses-basis-as",
    "income-forecast-depreciation-method-ca-conformed-only",
    "film-tv-current-expensing-pre-1-1-2026-ca-doesn-t-conform",
    "federal-expense-for-tertiary-injectants-in-oil-ca-allows",
)
CLAIM_OF_RIGHT_ID = "claim-of-right-deduction-or-credit-ca-uses-ca-tax-rate-ss"
# Schedule CA (540) instructions, all years: a repayment of "$3,000 or less"
# is a line 21 expense, subject to the 2% floor. Line 16 takes "more than
# $3,000". One line 21 paragraph says "less than $3,000", leaving out exactly
# $3,000; the list of line 21 examples includes it.
CLAIM_OF_RIGHT_LINE_21_MAX = 3_000

# Schedule CA Part II lines whose adjustment `forms.sch_ca.compute_part_ii`
# always makes: state income tax out (5a), no federal SALT cap (5e), and 2021
# mortgage insurance premiums out (8d).
_AUTOMATIC_PART_II_LINES: frozenset[str] = frozenset({"5a", "5e", "8d", "29"})
# The 50% gift limit, on lines the filer can also enter other rows on.
_AUTOMATIC_ROWS: frozenset[str] = frozenset({
    "cash-charitable-deduction-cap-federal-60-agi-ca-50-of",
    "cash-charitable-deduction-cap-federal-60-agi-ca-50-of-2"})


class CatalogDirection(str, Enum):
    """Direction of a Schedule CA adjustment as recorded in the catalog.

    ``ADD``/``SUB`` map to :class:`tenforty.models.DivergenceDirection` later;
    ``BOTH`` resolves to a concrete direction at input time (a later part).

    DIRECTION IS THE FORM COLUMN, EVERYWHERE. ``SUB`` means the Schedule CA
    (540) Column B cell; ``ADD`` means the Column C cell — the literal column
    the FTB Pub 1001 / Schedule CA instructions print the item in, NOT an
    income-effect judgment. This matters because the kernel partitions Part I by
    section (see ``forms.sch_ca.compute``, bug #11): Part I line 27 nets
    Section C (line 27 = line 10 income − line 26 §C adjustments, per column), so
    a §C Column-B (``SUB``) entry has the OPPOSITE income effect of a §A/§B
    Column-B entry — a §C subtraction RAISES CA AGI. Record the printed column
    and let the kernel's line-27 netting resolve the sign.
    """

    ADD = "Add"
    SUB = "Sub"
    BOTH = "Both"


@dataclass(frozen=True)
class AutoRule:
    """An auto-derivation rule for a divergence.

    Exactly one of ``federal_key`` / ``ca540_field`` must be set (validated at
    load). No packaged row carries an auto rule yet; this exists for later parts.
    """

    federal_key: str | None = None
    ca540_field: str | None = None


@dataclass(frozen=True)
class CatalogEntry:
    """One Schedule CA federal-vs-CA divergence row."""

    id: str
    sch_ca_line: str
    section_title: str
    description: str
    direction: CatalogDirection
    common: bool
    # Usually an int page number. Four wildfire-settlement rows in TY2021/TY2022
    # carry a documented non-empty string sentinel instead ("n/a (statute
    # window, not Pub 1001)") because their basis is a statute's retroactive
    # window, not a Pub 1001 page — see those files' provenance headers. The
    # brief's "preserve field values byte-for-byte / do not invent" mandate
    # forbids fabricating a page number, so the type admits that sentinel.
    pub1001_page: int | str | None
    ircrtc: str
    # Some divergences are documented only in the Schedule CA (540) instructions,
    # not in FTB Pub 1001. Such rows carry `source_citation` (a non-empty string)
    # and a null `pub1001_page`; every row must carry at least one of the two.
    source_citation: str | None = None
    auto: AutoRule | None = None
    triggers: tuple[str, ...] = ()
    gate: bool = False
    derivable_via: str | None = None
    # Why an amount for this row is refused. Its id still loads as reviewed, so
    # older files keep working.
    entry_refused: str | None = None


class CatalogError(Exception):
    """Raised for any missing file, malformed YAML, or schema violation."""


# Recognized row keys. Unknown keys are a schema violation (fail-closed).
_KNOWN_ROW_KEYS = frozenset(
    {
        "id",
        "sch_ca_line",
        "section_title",
        "description",
        "direction",
        "common",
        "pub1001_page",
        "source_citation",
        "ircrtc",
        "auto",
        "triggers",
        "gate",
        "derivable_via",
        "entry_refused",
    }
)
_KNOWN_AUTO_KEYS = frozenset({"federal_key", "ca540_field"})


def _read_catalog_text(year: int) -> str:
    """Return the packaged catalog YAML text for ``year``.

    Reads via :mod:`importlib.resources` so resolution does not depend on cwd.
    Raises :class:`FileNotFoundError` if the packaged file is absent.
    """
    resource = importlib.resources.files(_RESOURCE_PACKAGE) / f"y{year}.yaml"
    return resource.read_text(encoding="utf-8")


def _require(condition: bool, year: int, where: str, message: str) -> None:
    if not condition:
        raise CatalogError(f"[{year}] {where}: {message}")


def _build_auto(year: int, where: str, raw: object) -> AutoRule:
    _require(isinstance(raw, dict), year, where, "`auto` must be a mapping")
    assert isinstance(raw, dict)  # narrow for type-checkers
    unknown = set(raw) - _KNOWN_AUTO_KEYS
    _require(not unknown, year, where, f"unknown auto keys: {sorted(unknown)}")
    federal_key = raw.get("federal_key")
    ca540_field = raw.get("ca540_field")
    set_count = sum(1 for v in (federal_key, ca540_field) if v is not None)
    _require(
        set_count == 1,
        year,
        where,
        "`auto` must set exactly one of `federal_key` / `ca540_field`",
    )
    return AutoRule(federal_key=federal_key, ca540_field=ca540_field)


def _build_entry(year: int, index: int, raw: object) -> CatalogEntry:
    where = f"row[{index}]"
    _require(isinstance(raw, dict), year, where, "row must be a mapping")
    assert isinstance(raw, dict)

    unknown = set(raw) - _KNOWN_ROW_KEYS
    _require(not unknown, year, where, f"unknown keys: {sorted(unknown)}")

    # id: present, kebab-case (uniqueness checked by caller across the year).
    entry_id = raw.get("id")
    _require(
        isinstance(entry_id, str) and bool(_KEBAB_RE.match(entry_id)),
        year,
        where,
        f"`id` must be a kebab-case string, got {entry_id!r}",
    )
    assert isinstance(entry_id, str)
    where = f"row[{index}] id={entry_id!r}"

    for key in ("sch_ca_line", "section_title", "description", "ircrtc"):
        value = raw.get(key)
        _require(
            isinstance(value, str) and bool(value.strip()),
            year,
            where,
            f"`{key}` must be a non-empty string",
        )

    # Source discipline. A row's basis is either a Pub 1001 page (int, or a
    # documented non-empty string sentinel) or a Schedule CA (540) instructions
    # citation (`source_citation`, a non-empty string). TYPE-check whichever is
    # present, then fail-closed if the row carries NEITHER usable source.
    pub1001_page = raw.get("pub1001_page")
    page_is_usable = (
        isinstance(pub1001_page, int) and not isinstance(pub1001_page, bool)
    ) or (isinstance(pub1001_page, str) and bool(pub1001_page.strip()))
    if pub1001_page is not None:
        _require(
            page_is_usable,
            year,
            where,
            "`pub1001_page` must be an int (or a documented non-empty string "
            "sentinel) when present",
        )

    source_citation = raw.get("source_citation")
    if source_citation is not None:
        _require(
            isinstance(source_citation, str) and bool(source_citation.strip()),
            year,
            where,
            "`source_citation` must be a non-empty string when present",
        )
    citation_is_usable = isinstance(source_citation, str) and bool(
        source_citation.strip()
    )

    _require(
        page_is_usable or citation_is_usable,
        year,
        where,
        "row has no source: set pub1001_page or source_citation",
    )

    common = raw.get("common")
    _require(isinstance(common, bool), year, where, "`common` must be a bool")

    direction_raw = raw.get("direction")
    try:
        direction = CatalogDirection(direction_raw)
    except ValueError:
        raise CatalogError(
            f"[{year}] {where}: `direction` must be one of "
            f"{[d.value for d in CatalogDirection]}, got {direction_raw!r}"
        )

    auto_raw = raw.get("auto")
    auto = None if auto_raw is None else _build_auto(year, where, auto_raw)

    gate = raw.get("gate", False)
    _require(isinstance(gate, bool), year, where, "`gate` must be a bool")

    # auto/gate mutual exclusion.
    _require(
        not (auto is not None and gate),
        year,
        where,
        "a row may not have both an `auto` rule and `gate: true`",
    )

    # An auto rule needs a concrete direction (not BOTH).
    _require(
        not (auto is not None and direction is CatalogDirection.BOTH),
        year,
        where,
        "an `auto` row may not use direction BOTH",
    )

    triggers_raw = raw.get("triggers", [])
    _require(
        isinstance(triggers_raw, (list, tuple)),
        year,
        where,
        "`triggers` must be a list",
    )
    # Membership gate: every trigger name must be a key of the closed
    # TRIGGER_PREDICATES registry. An unknown name is a fail-closed schema error.
    for name in triggers_raw:
        _require(
            isinstance(name, str) and name in TRIGGER_PREDICATES,
            year,
            where,
            f"unknown trigger {name!r} — not in TRIGGER_PREDICATES",
        )
    triggers = tuple(triggers_raw)

    derivable_via = raw.get("derivable_via")
    _require(
        derivable_via is None or isinstance(derivable_via, str),
        year,
        where,
        "`derivable_via` must be a string when present",
    )

    entry_refused = raw.get("entry_refused")
    _require(
        entry_refused is None
        or (isinstance(entry_refused, str) and bool(entry_refused.strip())),
        year,
        where,
        "`entry_refused` must be a non-empty string when present",
    )

    return CatalogEntry(
        id=entry_id,
        sch_ca_line=raw["sch_ca_line"],
        section_title=raw["section_title"],
        description=raw["description"],
        direction=direction,
        common=common,
        pub1001_page=pub1001_page,
        source_citation=source_citation,
        ircrtc=raw["ircrtc"],
        auto=auto,
        triggers=triggers,
        gate=gate,
        derivable_via=derivable_via,
        entry_refused=entry_refused,
    )


def load_catalog(year: int) -> tuple[CatalogEntry, ...]:
    """Load and validate the packaged CA divergence catalog for ``year``.

    Fail-closed. A missing file, malformed YAML, or ANY schema violation raises
    :class:`CatalogError` whose message names the year, the offending row (id or
    index), and the specific violation.
    """
    try:
        text = _read_catalog_text(year)
    except (FileNotFoundError, ModuleNotFoundError, OSError) as exc:
        raise CatalogError(f"[{year}] catalog file could not be read: {exc}") from exc

    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CatalogError(f"[{year}] malformed YAML: {exc}") from exc

    _require(isinstance(raw, list), year, "<file>", "top-level document must be a list of rows")
    assert isinstance(raw, list)

    entries = tuple(_build_entry(year, i, row) for i, row in enumerate(raw))

    seen: dict[str, int] = {}
    for i, entry in enumerate(entries):
        if entry.id in seen:
            raise CatalogError(
                f"[{year}] row[{i}] id={entry.id!r}: duplicate id "
                f"(first seen at row[{seen[entry.id]}])"
            )
        seen[entry.id] = i

    return entries


class UnknownDivergenceIdError(CatalogError):
    """Raised when a scenario references a divergence id absent from the
    year's catalog. The message names the bad id and the year, and — when
    :func:`difflib.get_close_matches` finds one — a did-you-mean suggestion
    (so a typo like 'non-ca-muni-intrest' points at 'non-ca-muni-interest')."""


def resolve_divergence_id(year: int, divergence_id: str) -> CatalogEntry:
    """Return the ``year`` catalog entry whose id is ``divergence_id``.

    Ids are YEAR-SCOPED: an id valid in an adjacent year but absent from
    ``year`` raises :class:`UnknownDivergenceIdError` (with a suggestion),
    never silently resolves against another year.
    """
    catalog = load_catalog(year)
    for entry in catalog:
        if entry.id == divergence_id:
            return entry
    matches = difflib.get_close_matches(
        divergence_id, [entry.id for entry in catalog], n=1
    )
    suggestion = f"; did you mean {matches[0]!r}?" if matches else ""
    raise UnknownDivergenceIdError(
        f"unknown divergence id {divergence_id!r} for {year}{suggestion}"
    )


def is_part_ii_line(sch_ca_line: object) -> bool:
    """True for a Schedule CA Part II (itemized deductions) line."""
    return (isinstance(sch_ca_line, str)
            and sch_ca_line.startswith("Part II "))


def _part_ii_line(sch_ca_line: str) -> str:
    """'8a' from 'Part II 8a' or 'Part II line 8a'."""
    return sch_ca_line.split()[-1]


def is_calculated_part_ii_line(sch_ca_line: str) -> bool:
    return (is_part_ii_line(sch_ca_line)
            and _part_ii_line(sch_ca_line) in _CALCULATED_PART_II_LINES)


def _check_claim_of_right(amount: float, direction: str | None) -> None:
    if direction == "sub":
        raise ValueError(
            f"divergence {CLAIM_OF_RIGHT_ID!r} (Part II 16): a subtraction "
            f"removes a federal deduction, usually because the repayment is "
            f"taken as a California credit (\"IRC 1341\", Form 540 line 78). "
            f"tenforty has no federal amount on that line and cannot "
            f"calculate that credit. Prepare this California return outside "
            f"tenforty.")
    if amount <= CLAIM_OF_RIGHT_LINE_21_MAX:
        raise ValueError(
            f"divergence {CLAIM_OF_RIGHT_ID!r} (Part II 16): a repayment of "
            f"${CLAIM_OF_RIGHT_LINE_21_MAX:,} or less goes on line 21, where "
            f"the 2% floor applies. Enter it as "
            f"'other-expenses-2-floor-suspended-federally-tcja-ca-doesn'.")


def check_reclassified_premiums(
        divergences: "list[CASchCAAdjustment]", says_none: bool | None) -> None:
    """Refuse Part II premiums that Part I does not give up, or that the filer
    says cannot exist (``acknowledges_no_ic_worker_reclassification``)."""
    amount = {row: sum(d.amount for d in divergences if d.catalog_id == row)
              for row in (PREMIUMS_PART_I_ID, PREMIUMS_PART_II_ID)}
    premiums, given_up = amount[PREMIUMS_PART_II_ID], amount[PREMIUMS_PART_I_ID]
    if not premiums:
        return
    if says_none:
        raise ValueError(
            f"divergence {PREMIUMS_PART_II_ID!r} is for a worker California "
            f"treats as an employee, but the scenario sets "
            f"`acknowledges_no_ic_worker_reclassification: true`, which says "
            f"there is none. Correct one of them.")
    if premiums > given_up:
        raise ValueError(
            f"divergence {PREMIUMS_PART_II_ID!r} counts {premiums:,.0f} of "
            f"premiums as medical expenses, but only {given_up:,.0f} is taken "
            f"out of the self-employed deduction by {PREMIUMS_PART_I_ID!r} "
            f"(Schedule CA Part I line 17, column B). The same premiums "
            f"cannot be deducted twice. Premiums the federal return never "
            f"deducted there belong in its medical expenses.")


def refuse_blocked_entry(entry: CatalogEntry) -> None:
    """Refuse an amount for a row the catalog blocks, giving its reason."""
    if entry.entry_refused is not None:
        raise ValueError(
            f"divergence {entry.id!r} ({entry.sch_ca_line}) cannot be "
            f"entered: {entry.entry_refused}.")


def refuse_part_ii_divergence(
        sch_ca_line: str, catalog_id: str | None = None) -> NoReturn:
    """Refuse a user's Part II row. Part II feeds the itemized deduction
    (Form 540 line 18), never California AGI; only the lines in
    ``_CALCULATED_PART_II_LINES`` are calculated."""
    name = f" {catalog_id!r}" if catalog_id else ""
    if (_part_ii_line(sch_ca_line) in _AUTOMATIC_PART_II_LINES
            or catalog_id in _AUTOMATIC_ROWS):
        raise ValueError(
            f"divergence{name} ({sch_ca_line}): tenforty already makes this "
            f"adjustment. Remove the entry from `divergences:`.")
    raise ValueError(
        f"divergence{name} ({sch_ca_line}) adjusts California itemized "
        f"deductions, which tenforty cannot apply yet. If it applies to this "
        f"filer, prepare this California return outside tenforty. Move its id "
        f"to the `reviewed:` list only if it does not apply: a reviewed item "
        f"is left out of the return.")


def materialize_user_divergence(
    entry: CatalogEntry, amount: float, direction: str | None
) -> CASchCAAdjustment:
    """Materialize a user-supplied ``{id, amount, direction?}`` into a typed
    :class:`~tenforty.models.CASchCAAdjustment`, enforcing the RULED direction
    rules (2026-07-19) so a user row can never disagree with the catalog:

    - ``amount`` must be ``> 0`` (zero or negative is a load error).
    - An ADD or SUB catalog row FIXES the column: the user must NOT supply a
      ``direction`` key (the catalog decides). Present → load error.
    - A BOTH catalog row REQUIRES ``direction`` of ``"add"`` or ``"sub"``.
      Absent (or any other value) → load error naming the two legal values.

    ``source`` is stamped ``USER``; ``catalog_id`` / ``sch_ca_line`` /
    ``description`` come from the catalog entry; only ``amount`` (and, for BOTH
    rows, the resolved column) come from the user.
    """
    refuse_blocked_entry(entry)
    if entry.sch_ca_line in SCH_D_ROUTED_LINES:
        raise ValueError(
            f"divergence {entry.id!r} routes to {entry.sch_ca_line} (capital "
            f"gains), which tenforty cannot apply yet. If it applies to this "
            f"filer, prepare this California return outside tenforty. Move its "
            f"id to the `reviewed:` list only if it does not apply: a reviewed "
            f"item is left out of the return."
        )
    if (is_part_ii_line(entry.sch_ca_line)
            and (entry.id in _AUTOMATIC_ROWS
                 or not is_calculated_part_ii_line(entry.sch_ca_line))):
        refuse_part_ii_divergence(entry.sch_ca_line, entry.id)

    if amount <= 0:
        raise ValueError(
            f"divergence {entry.id!r}: amount must be > 0, got {amount!r} "
            f"(a zero or negative divergence amount is a load error)."
        )

    if entry.id == CLAIM_OF_RIGHT_ID:
        _check_claim_of_right(amount, direction)

    if entry.direction in (CatalogDirection.ADD, CatalogDirection.SUB):
        if direction is not None:
            raise ValueError(
                f"divergence {entry.id!r}: the catalog fixes this row's column "
                f"to {entry.direction.value!r}; do not supply a `direction` key."
            )
        resolved = (
            DivergenceDirection.ADDITION
            if entry.direction is CatalogDirection.ADD
            else DivergenceDirection.SUBTRACTION
        )
    else:  # CatalogDirection.BOTH
        if direction not in ("add", "sub"):
            raise ValueError(
                f"divergence {entry.id!r}: this is a BOTH row; supply "
                f'`direction: "add"` or `direction: "sub"` '
                f"(got {direction!r})."
            )
        resolved = (
            DivergenceDirection.ADDITION
            if direction == "add"
            else DivergenceDirection.SUBTRACTION
        )

    return CASchCAAdjustment(
        source=DivergenceSource.USER,
        sch_ca_line=entry.sch_ca_line,
        direction=resolved,
        amount=amount,
        description=entry.description,
        catalog_id=entry.id,
    )


_ACTIVITY_LINES = {"business": "Part I §B 3", "rental": "Part I §B 5"}


def check_activity(row: str, activity: object) -> None:
    """Refuse an ``activity`` that is not one of the two words, or on a row
    that belongs to one line only."""
    if row not in DEPRECIATION_ROWS:
        raise ValueError(
            f"divergence {row!r}: `activity` is only for depreciation rows. "
            f"Remove it.")
    if activity not in _ACTIVITY_LINES:
        raise ValueError(
            f"divergence {row!r}: `activity` must be business or rental "
            f"(got {activity!r}).")


def place_depreciation(
        scenario: "Scenario", ca540: "CA540Return") -> "CA540Return":
    """Put each depreciation entry on the Schedule CA line its income is on:
    line 3 for a business, line 5 for a rental. A K-1's income is on line 5
    too, but its own differences have their own row, so it decides only when
    there is no business. Placing an entry twice changes nothing."""
    has_rental = bool(scenario.rental_properties)
    has_k1 = bool(scenario.schedule_k1s) or scenario.s_corp_return is not None
    has_business = bool(scenario.schedule_c_businesses)

    def place(d: CASchCAAdjustment) -> CASchCAAdjustment:
        if d.catalog_id not in DEPRECIATION_ROWS:
            return d
        activity = d.activity
        if activity is None:
            if has_business and has_rental:
                raise ValueError(
                    f"divergence {d.catalog_id!r}: this return has both a "
                    f"business and a rental, which use different lines of "
                    f"Schedule CA. Say which this is for with `activity: "
                    f"business` or `activity: rental`. If it is for both, "
                    f"enter the row once for each.")
            activity = ("rental" if not has_business and (has_rental or has_k1)
                        else "business")
        elif not (has_business if activity == "business"
                  else has_rental or has_k1):
            raise ValueError(
                f"divergence {d.catalog_id!r} says `activity: {activity}`, "
                f"but this return has no {activity} income. Correct one of "
                f"them.")
        return dataclasses.replace(d, sch_ca_line=_ACTIVITY_LINES[activity])

    return dataclasses.replace(
        ca540, divergences=[place(d) for d in ca540.divergences])


# --- Trigger-predicate registry (spec §2.4) -----------------------------------
#
# The CLOSED vocabulary of trigger predicates. Each is a pure, side-effect-free
# ``Scenario -> bool`` that inspects only the scenario's declared inputs (no
# compute, no derived state). A catalog row's ``triggers`` value must (in a LATER
# step) be a key of this dict; an unknown trigger name will become a catalog-load
# error once assignments land, but that gate is NOT wired here.


def has_tax_exempt_interest(scenario: "Scenario") -> bool:
    """True iff any Form 1099-INT carries positive tax-exempt interest. Fund
    dividends have their own row and predicate: this asks where the income
    came from, so it does not read the line 2a total."""
    return any(f.tax_exempt_interest > 0 for f in scenario.form1099_int)


def has_exempt_interest_dividends(scenario: "Scenario") -> bool:
    """True iff any Form 1099-DIV carries positive exempt-interest dividends."""
    return any(f.exempt_interest_dividends > 0 for f in scenario.form1099_div)


def has_k1(scenario: "Scenario") -> bool:
    """True iff the scenario carries at least one Schedule K-1."""
    return bool(scenario.schedule_k1s)


def has_rental_depreciation(scenario: "Scenario") -> bool:
    """True iff any rental property carries positive depreciation, from
    either source (stated scalar or assets) -- read through the resolver."""
    year = scenario.config.year
    mid_quarter = mid_quarter_applies(scenario)
    return any(
        resolve_depreciation(p, year, mid_quarter=mid_quarter).amount > 0
        for p in scenario.rental_properties)


def has_capital_gain_distributions(scenario: "Scenario") -> bool:
    """True iff any Form 1099-DIV carries positive capital gain distributions."""
    return any(f.capital_gain_distributions > 0 for f in scenario.form1099_div)


def has_state_tax_refund(scenario: "Scenario") -> bool:
    """True iff any Form 1099-G carries a positive state tax refund."""
    return any(f.state_tax_refund > 0 for f in scenario.form1099_g)


TRIGGER_PREDICATES: dict[str, Callable[["Scenario"], bool]] = {
    "has_tax_exempt_interest": has_tax_exempt_interest,
    "has_exempt_interest_dividends": has_exempt_interest_dividends,
    "has_k1": has_k1,
    "has_rental_depreciation": has_rental_depreciation,
    "has_capital_gain_distributions": has_capital_gain_distributions,
    "has_state_tax_refund": has_state_tax_refund,
}


# --- Acknowledgment gate (spec §2.5) ------------------------------------------


def entry_citation(entry: CatalogEntry) -> str:
    """Human-readable source citation for a catalog row.

    Prefers the FTB Pub 1001 page (int -> ``"Pub 1001 p.N"``, or a documented
    non-empty string sentinel verbatim); otherwise the Schedule CA (540)
    instructions ``source_citation``. Single source of truth shared by the
    acknowledgment-gate message and the packet-manifest CA-divergences trail so
    the two can never disagree on how a row cites its authority.
    """
    page = entry.pub1001_page
    if isinstance(page, int) and not isinstance(page, bool):
        return f"Pub 1001 p.{page}"
    if isinstance(page, str) and page.strip():
        return page
    return entry.source_citation or "(no citation)"


class UnaddressedDivergencesError(Exception):
    """A gated Schedule CA divergence fired for this scenario yet was neither
    applied (an amount in ``ca540.divergences``) nor explicitly reviewed
    (``ca540.reviewed_divergence_ids``).

    NOT a catalog-load error — the catalog is well-formed; the RETURN is
    incomplete until every listed divergence is addressed. The message lists
    EVERY unaddressed entry with its id, description, citation (Pub 1001 page or
    ``source_citation``), ircrtc, and the trigger name(s) that fired, so the
    filer sees the full acknowledgment work outstanding, not just the first.
    """


def check_unaddressed_divergences(scenario, ca540, year) -> None:
    """Refuse the CA return if any gated + triggered divergence is unaddressed.

    For each ``load_catalog(year)`` entry with ``gate is True``, evaluate its
    triggers against the scenario (``TRIGGER_PREDICATES``). A gated entry whose
    trigger fires is ADDRESSED iff its id is in ``{d.catalog_id for d in
    ca540.divergences}`` OR in ``ca540.reviewed_divergence_ids``. Every
    fired-and-unaddressed entry is collected and raised together as an
    :class:`UnaddressedDivergencesError`. Returns ``None`` when nothing is
    unaddressed (the gate is then a pure no-op). ``ca540 is None`` -> no gate.
    """
    if ca540 is None:
        return None
    addressed = {
        d.catalog_id for d in ca540.divergences if d.catalog_id is not None
    }
    addressed |= set(ca540.reviewed_divergence_ids)

    unaddressed: list[tuple[CatalogEntry, tuple[str, ...]]] = []
    for entry in load_catalog(year):
        if not entry.gate:
            continue
        fired = tuple(
            name for name in entry.triggers if TRIGGER_PREDICATES[name](scenario)
        )
        if not fired or entry.id in addressed:
            continue
        unaddressed.append((entry, fired))

    if not unaddressed:
        return None

    lines = [
        "California return refuses to compute: gated Schedule CA divergence(s) "
        "fired for this scenario but were neither applied nor reviewed. For "
        "each, apply an amount (add to `divergences`) or mark it reviewed "
        "(`reviewed_divergence_ids`):"
    ]
    for entry, fired in unaddressed:
        lines.append(
            f"  - {entry.id}: {entry.description} "
            f"[{entry_citation(entry)}; R&TC/IRC {entry.ircrtc}; "
            f"trigger: {', '.join(fired)}]"
        )
    raise UnaddressedDivergencesError("\n".join(lines))
