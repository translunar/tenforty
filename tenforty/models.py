import difflib
from dataclasses import dataclass, field, replace
from datetime import date
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


@dataclass
class W2:
    employer: str
    wages: float
    federal_tax_withheld: float
    ss_wages: float
    ss_tax_withheld: float
    medicare_wages: float
    medicare_tax_withheld: float
    state_wages: float = 0.0
    state_tax_withheld: float = 0.0
    local_tax_withheld: float = 0.0
    # CA-withholding channel, schema layer: which state this W-2's box-17
    # `state_tax_withheld` was withheld to. None means "not attributed" --
    # fine for a non-CA return, but a California Form 540 return refuses
    # (see Scenario.__post_init__) if a withholding W-2 is left unattributed,
    # since only CA-attributed withholding may be claimed on 540 line 71.
    # Deliberately NOT normalized/coerced (no lowercasing) -- loud refusal on
    # garbage input rather than silent correction.
    state: str | None = None
    # Path to this W-2's evidence document — normally the employer-issued
    # Copy B PDF, or a Form 4852 substitute when the issuer copy is missing.
    # Resolved relative to the scenario YAML's directory at load. Optional at
    # the schema layer BY DESIGN: compute-only scenarios never produce filing
    # packets and must not carry attachment paths. The mandatory-ness lives
    # at the packet-emit gate (acknowledges_no_source_documents) — do not
    # tighten this field.
    pdf: str | None = None
    # Whose W-2 this is on a joint return (ruling R-excess-ss): "taxpayer" or
    # "spouse". Optional here; MFJ-requiredness and the per-owner excess
    # Social Security guard are enforced elsewhere. Not coerced, like `state`.
    owner: str | None = None

    def __post_init__(self) -> None:
        if self.owner is not None and self.owner not in ("taxpayer", "spouse"):
            raise ValueError(
                f"W2.owner must be None, 'taxpayer' or 'spouse', got "
                f"{self.owner!r}.")
        if self.state is not None and (
            len(self.state) != 2
            or not self.state.isascii()
            or not self.state.isalpha()
            or not self.state.isupper()
        ):
            raise ValueError(
                f"W2.state must be None or a 2-letter uppercase state code "
                f"(e.g. 'CA'), got {self.state!r}."
            )


@dataclass(frozen=True)
class SourceDocument:
    """A real issued document (W-2 Copy B today) spliced into filing packets.

    Normalized at load from `W2.pdf`: `path` is resolved+validated,
    `packets` is derived from the W-2's own declared data (see
    scenario._load_source_documents). tenforty never parses the document's
    contents — this record exists purely for packet assembly.
    """

    path: Path
    kind: str  # only "w2" this round; future modeled types add kinds
    packets: tuple[str, ...]  # pdf_packet packet names


@dataclass
class Form1099INT:
    payer: str
    interest: float
    federal_tax_withheld: float = 0.0
    # Box 8. Totaled with Form1099DIV.exempt_interest_dividends by
    # tenforty.tax_exempt_interest.
    tax_exempt_interest: float = 0.0


@dataclass
class Form1099DIV:
    payer: str
    ordinary_dividends: float
    qualified_dividends: float = 0.0
    capital_gain_distributions: float = 0.0
    federal_tax_withheld: float = 0.0
    foreign_tax_paid: float = 0.0
    # Box 12 (box 11 on the 2021 form); not part of box 1a. See
    # tenforty.tax_exempt_interest.
    exempt_interest_dividends: float = 0.0
    # Boxes 2b, 2c and 2d. None means not answered, which is not zero: see
    # forms/sch_d.
    unrecaptured_section_1250_gain: float | None = None
    section_1202_gain: float | None = None
    collectibles_gain: float | None = None


_LOT_ADJUSTMENT_FIELDS: tuple[str, ...] = (
    "wash_sale_loss_disallowed",
    "other_basis_adjustment",
    "is_28_rate_collectible",
    "is_section_1250",
)


@dataclass
class Form1099B:
    broker: str
    description: str
    date_acquired: str
    date_sold: str
    proceeds: float
    cost_basis: float
    short_term: bool = True
    basis_reported_to_irs: bool = True
    # Per-IRS-instruction lot-level adjustment fields. Any nonzero/True is
    # gated by its corresponding _ATTESTATIONS entry — ack=False + nonzero
    # raises NotImplementedError at compute time. Both signed per IRS
    # Form 8949 col (g) convention (positive increases gain, negative
    # decreases); wash-sale disallowed loss (code W) is always entered
    # positive, other_basis_adjustment (code O) is user-signed.
    wash_sale_loss_disallowed: float = 0.0
    other_basis_adjustment: float = 0.0
    is_28_rate_collectible: bool = False
    is_section_1250: bool = False

    @property
    def has_adjustments(self) -> bool:
        return any(getattr(self, f) for f in _LOT_ADJUSTMENT_FIELDS)

    @property
    def gain_loss(self) -> float:
        return (self.proceeds - self.cost_basis
                + self.other_basis_adjustment
                + self.wash_sale_loss_disallowed)


@dataclass
class Form1098:
    lender: str
    mortgage_interest: float
    property_tax: float = 0.0
    mortgage_insurance_premiums: float = 0.0


class EntityType(str, Enum):
    """Pass-through entity type carried on ScheduleK1. YAML fixtures yield
    strings; str-Enum lets them compare equal to their value string and
    round-trip through a YAML boundary without a custom resolver.

    Defined ABOVE ScheduleK1, which names it in a field annotation: on
    Python <= 3.13 class-body annotations evaluate eagerly, so a forward
    reference here breaks import on the floor version this package declares
    (caught by the first-ever fast-suite CI run, Python 3.12)."""
    S_CORP = "s_corp"
    PARTNERSHIP = "partnership"
    ESTATE_TRUST = "estate_trust"


@dataclass
class ScheduleK1:
    """A pass-through K-1 normalized into tenforty's unified shape.

    IMPORTANT — per-entity box-number caller contract:
    The caller is responsible for routing K-1 box values into the
    correct dataclass field for the entity type:

    - 1120-S K-1 box 1 ("Ordinary business income") -> ordinary_business_income
    - 1065 K-1 box 1 ("Ordinary business income")   -> ordinary_business_income
    - 1041 K-1 box 1 ("Interest income")            -> interest_income
      (NOT ordinary_business_income -- 1041 box 1 is interest, which fans
      out to Sch B, not Sch E Part II.)

    Validation in tenforty.scenario enforces this by rejecting any
    estate_trust K-1 with nonzero ordinary_business_income at load time.
    """
    entity_name: str
    entity_ein: str
    entity_type: EntityType
    material_participation: bool
    ordinary_business_income: float = 0.0
    net_rental_real_estate: float = 0.0
    other_net_rental: float = 0.0
    interest_income: float = 0.0
    ordinary_dividends: float = 0.0
    qualified_dividends: float = 0.0
    royalties: float = 0.0
    net_short_term_capital_gain: float = 0.0
    net_long_term_capital_gain: float = 0.0
    other_income: float = 0.0
    qbi_amount: float = 0.0
    prior_year_passive_loss_carryforward: float = 0.0
    # Scope-out fields -- non-zero + False attestation raises NotImplementedError:
    section_1231_gain: float = 0.0
    section_179_deduction: float = 0.0
    partnership_self_employment_earnings: float = 0.0
    # False on the K-1 built from an 1120-S whose shareholder did not say:
    # `material_participation` is then an assumption, and must not support the
    # QBI minimum deduction. A K-1 entered by hand always states it.
    material_participation_stated: bool = True
    # The parts of the K-1's gain taxed at special rates. None means not
    # answered, which is not zero: see forms/sch_d. Collectibles can be a loss.
    collectibles_gain: float | None = None
    unrecaptured_section_1250_gain: float | None = None
    # For a passive K-1 with `net_rental_real_estate`: see RentalProperty.
    actively_participated: bool | None = None

    def __post_init__(self) -> None:
        # YAML loaders yield plain strings; coerce to the typed enum so all
        # downstream comparisons work against EntityType members, not raw strings.
        if isinstance(self.entity_type, str):
            self.entity_type = EntityType(self.entity_type)


# MACRS recovery classes the engine has a table for. Real property is
# straight-line / mid-month by statute; personal property is 200DB (150DB for
# 15- and 20-year) under the half-year convention, or the mid-quarter
# convention when the 40% test trips for the placement year.
REAL_PROPERTY_CLASSES: tuple[str, ...] = ("27.5-year", "39-year")
PERSONAL_PROPERTY_CLASSES: tuple[str, ...] = (
    "3-year", "5-year", "7-year", "10-year", "15-year", "20-year")
SUPPORTED_RECOVERY_CLASSES: tuple[str, ...] = (
    PERSONAL_PROPERTY_CLASSES + REAL_PROPERTY_CLASSES)


@dataclass
class DepreciableAsset:
    """An asset subject to MACRS depreciation, nested under the activity
    that uses it (`RentalProperty.depreciable_assets` /
    `ScheduleCBusiness.depreciable_assets`).

    ``basis`` is the DEPRECIABLE basis: land is already excluded.
    ``recovery_class`` is one of `SUPPORTED_RECOVERY_CLASSES`.

    ``convention`` ("half-year" or "mid-quarter") and ``quarter`` (1-4, only
    with mid-quarter) are STATED on personal property placed in service
    before the return year, and only there: the convention such an asset
    took was settled by the 40% test of the year it was placed in service,
    over that year's placements, which a later return does not hold. On an
    asset placed in the return year the convention is computed and stating
    it refuses; real property is mid-month by statute and never states it.

    ``prior_depreciation`` is required when the asset was placed in service
    before the return year. ``no_bonus_or_section_179_history`` must be True
    on personal property and must be absent on real property.
    ``acknowledges_prior_depreciation_as_stated`` accepts a stated prior
    figure that does not match the table reconstruction. ``disposed``, when
    set, refuses.
    """

    description: str
    date_placed_in_service: date
    basis: float
    recovery_class: str
    disposed: date | None = None
    prior_depreciation: float | None = None
    no_bonus_or_section_179_history: bool | None = None
    acknowledges_prior_depreciation_as_stated: bool = False
    convention: str | None = None
    quarter: int | None = None


@dataclass(frozen=True)
class DepreciationOverride:
    """Value-pinned override of one asset-mode activity's depreciation.

    ``amount`` is the figure the forms use. ``restates_engine_amount``
    restates the figure tenforty's own engine computes for the activity; when
    the engine's figure moves (a books change), the restatement goes stale and
    the override refuses until it is re-acknowledged. ``acknowledgment`` must
    be True."""

    amount: float
    restates_engine_amount: float
    acknowledgment: bool = False


@dataclass(frozen=True)
class ScheduleCBusiness:
    """Sole-proprietor Schedule C businesses; each is one Schedule C.

    Expense fields are Part II categories a P&L export covers. COGS/inventory,
    home office, vehicle, depletion, returns & allowances, and
    statutory-employee are UNMODELED -- nonzero refuses at compute (see
    forms/sch_c.py).

    Depreciation has two mutually exclusive sources per business:
    ``depreciable_assets`` (asset mode) or the stated ``depreciation`` scalar
    with ``acknowledges_depreciation_stated_outside_macrs`` (stated mode).
    """
    description: str = ""
    # Schedule C line B: the 6-digit principal business or professional
    # activity code. Printed verbatim; blank prints nothing.
    business_code: str = ""
    gross_receipts: float = 0.0
    # Part II expense categories (Schedule C lines 8-27a) a P&L export covers.
    advertising: float = 0.0
    insurance: float = 0.0
    legal_professional: float = 0.0
    office_expense: float = 0.0
    rent_lease: float = 0.0
    supplies: float = 0.0
    taxes_licenses: float = 0.0
    travel: float = 0.0
    deductible_meals: float = 0.0
    utilities: float = 0.0
    wages: float = 0.0
    other_expenses: float = 0.0
    # Schedule C Part V itemization: ONE aggregate row (description + amount ==
    # `other_expenses`). Required at EMIT when other_expenses is nonzero (the
    # paper form needs it); compute does not look at it. Multi-row
    # itemization is out of scope for v1.
    other_expenses_description: str = ""
    # UNMODELED features. A nonzero value here is refused at COMPUTE time (Task
    # 2, forms/sch_c.py) -- there is no correct net profit without the unmodeled
    # math, so fail closed rather than silently drop the input. This input model
    # carries them so the refusal has something to see; it does not enforce here.
    cost_of_goods_sold: float = 0.0
    inventory: float = 0.0
    # NOT unmodeled: the stated-mode depreciation scalar (Schedule C line 13).
    # It sits here to keep the field order stable for positional callers.
    depreciation: float = 0.0
    home_office: float = 0.0
    vehicle_expenses: float = 0.0
    depletion: float = 0.0
    returns_and_allowances: float = 0.0
    statutory_employee: bool = False
    # Depreciation sources (see class docstring). A tuple, not a list: the
    # dataclass is frozen.
    depreciable_assets: tuple[DepreciableAsset, ...] = ()
    acknowledges_depreciation_stated_outside_macrs: bool = False
    depreciation_override: DepreciationOverride | None = None
    # Line G, "Did you materially participate". None = unanswered: the
    # form does not print and a loss is refused. False is refused at load.
    # See attestations, `_PARTICIPATION_REFUSALS`.
    material_participation: bool | None = None


@dataclass
class Form1099G:
    payer: str
    unemployment_compensation: float = 0.0
    state_tax_refund: float = 0.0
    state_tax_refund_tax_year: int | None = None
    federal_tax_withheld: float = 0.0
    rtaa_payments: float = 0.0
    taxable_grants: float = 0.0
    agriculture_payments: float = 0.0
    market_gain: float = 0.0


@dataclass
class RentalProperty:
    address: str
    property_type: int
    fair_rental_days: int
    personal_use_days: int
    rents_received: float
    advertising: float = 0.0
    auto_and_travel: float = 0.0
    cleaning_and_maintenance: float = 0.0
    commissions: float = 0.0
    insurance: float = 0.0
    legal_and_professional_fees: float = 0.0
    management_fees: float = 0.0
    mortgage_interest: float = 0.0
    other_interest: float = 0.0
    repairs: float = 0.0
    supplies: float = 0.0
    taxes: float = 0.0
    utilities: float = 0.0
    depreciation: float = 0.0
    other_expenses: float = 0.0
    # Depreciation has two mutually exclusive sources per property:
    # `depreciable_assets` (asset mode) or the stated `depreciation` scalar
    # with `acknowledges_depreciation_stated_outside_macrs` (stated mode: the
    # figure comes from outside tenforty's MACRS model).
    depreciable_assets: list[DepreciableAsset] = field(default_factory=list)
    acknowledges_depreciation_stated_outside_macrs: bool = False
    depreciation_override: DepreciationOverride | None = None
    # Active participation (26 U.S.C. 469(i)(6)). None means not answered.
    actively_participated: bool | None = None
    # True only for a real estate professional (26 U.S.C. 469(c)(7)) who also
    # materially participated in this rental. None means not answered.
    materially_participated_as_real_estate_professional: bool | None = None

    @property
    def property_type_code(self) -> str:
        """Schedule E line 1b form code as a string (1..8)."""
        return str(self.property_type)


class FilingStatus(str, Enum):
    SINGLE = "single"
    MARRIED_FILING_JOINTLY = "married_filing_jointly"
    MARRIED_FILING_SEPARATELY = "married_filing_separately"
    HEAD_OF_HOUSEHOLD = "head_of_household"
    QUALIFYING_WIDOW = "qualifying_widow"


# Status strings retired in v0.2.0 (renamed to the IRS's own "married filing
# ..." wording). Kept ONLY so the parser can refuse them with a pointer to the
# replacement — never accepted as an alias: a scenario on disk that still says
# `married_jointly` must be patched, not silently reinterpreted.
RETIRED_FILING_STATUS_STRINGS: dict[str, FilingStatus] = {
    "married_jointly": FilingStatus.MARRIED_FILING_JOINTLY,
    "married_separately": FilingStatus.MARRIED_FILING_SEPARATELY,
}


def parse_filing_status(value: "str | FilingStatus") -> FilingStatus:
    """The single input boundary for a filing-status value.

    A ``FilingStatus`` member passes through. A valid value string maps to its
    member. A retired string raises ``ValueError`` naming its replacement; any
    other unknown string raises ``ValueError`` with a did-you-mean suggestion
    when one is close (same ``difflib`` pattern as the divergence catalog).
    """
    if isinstance(value, FilingStatus):
        return value
    try:
        return FilingStatus(value)
    except ValueError:
        pass
    replacement = RETIRED_FILING_STATUS_STRINGS.get(value)
    if replacement is not None:
        raise ValueError(
            f"filing_status {value!r} was renamed to {replacement.value!r} "
            f"in v0.2.0; update the scenario to use {replacement.value!r}")
    valid = [s.value for s in FilingStatus]
    matches = difflib.get_close_matches(str(value), valid, n=1)
    suggestion = f"; did you mean {matches[0]!r}?" if matches else ""
    raise ValueError(
        f"unknown filing_status {value!r} (valid: {', '.join(valid)})"
        f"{suggestion}")


class HohMaritalStatus(str, Enum):
    """FTB 3532 Part I (marital status). "Spouse" means a federal spouse; CA
    registered domestic partners are outside tenforty's contract."""
    UNMARRIED = "unmarried"                                         # 1a
    SURVIVING_SPOUSE = "surviving_spouse"                           # 1b
    MARRIAGE_ANNULLED = "marriage_annulled"                         # 1c
    DIVORCED_OR_LEGALLY_SEPARATED = "divorced_or_legally_separated" # 1d
    MARRIED_LIVED_APART_ALL_YEAR = "married_lived_apart_all_year"   # 1e
    MARRIED_LIVED_TOGETHER_PART_OF_YEAR = "married_lived_together_part_of_year"  # 1f


class HohRelationship(str, Enum):
    """FTB 3532 Part II (the qualifying person's relationship to the filer)."""
    CHILD_OR_STEPCHILD = "child_or_stepchild"                                   # 2a
    GRANDCHILD_SIBLING_NIECE_OR_NEPHEW = "grandchild_sibling_niece_or_nephew"   # 2b
    ELIGIBLE_FOSTER_CHILD = "eligible_foster_child"                             # 2c
    PARENT_OR_STEPPARENT = "parent_or_stepparent"                               # 2d
    OTHER_RELATIVE = "other_relative"                                           # 2e


class SeparationDecreeKind(str, Enum):
    """Which final decree a Part I line 1d filer received."""
    DIVORCE_OR_DISSOLUTION = "divorce_or_dissolution"
    LEGAL_SEPARATION = "legal_separation"


@dataclass(frozen=True)
class LivedTogetherPeriod:
    """One FTB 3532 Part I line 1f From/To pair (YAML keys `from` / `to`)."""
    start: str   # ISO YYYY-MM-DD
    end: str     # ISO YYYY-MM-DD


@dataclass(frozen=True)
class HohQualifyingPerson:
    """FTB 3532 Parts II and III: the person who qualifies the filer for
    head of household. Separate from ``TaxReturnConfig.dependents``: never
    counted as a dependent."""
    first_name: str
    last_name: str
    ssn: str                         # normalized: 9 bare digits (SSN or ITIN)
    birthdate: str                   # ISO YYYY-MM-DD
    relationship: HohRelationship
    full_time_student: bool | None   # line 3a; answered iff 19+ in the year
    permanently_disabled: bool | None  # line 3b; same rule
    gross_income: float              # line 4
    days_lived_with_you: int         # line 5
    # "Do you claim this person as your dependent on this return?" Required.
    # Only False proceeds: the Form 1040 head-of-household line prints the
    # qualifying person's name for "a child but not your dependent", so
    # False keeps that line truthful; True refuses until the dependents
    # release (scenario.validate_head_of_household).
    claimed_as_dependent: bool


@dataclass(frozen=True)
class HeadOfHouseholdFacts:
    """``config.head_of_household``: the facts FTB 3532 prints. Required on a
    head-of-household return, refused on every other status (validated in
    ``scenario.validate_head_of_household``)."""
    marital_status: HohMaritalStatus
    qualifying_person: HohQualifyingPerson
    lived_with_spouse_periods: tuple[LivedTogetherPeriod, ...] = ()
    separation_decree_kind: SeparationDecreeKind | None = None


class AccountingMethod(str, Enum):
    """Entity-level accounting method. Declared now for Sub-plan 2's 1120-S
    Schedule B; no Pass 1 consumer."""
    CASH = "cash"
    ACCRUAL = "accrual"
    OTHER = "other"


@dataclass(frozen=True)
class PayerAmount:
    """A payer-and-amount line item — K-1-derived Sch B interest/dividend
    additions, and any place where income is attributed to a named source.

    Replaces the 2-tuple / 2-key-dict {"payer", "amount"} shape that flowed
    through multiple forms before typed dataclasses were adopted."""
    payer: str
    amount: float


@dataclass(frozen=True)
class K1FanoutActivity:
    """One passive-activity row for Form 8582 and related passive-loss
    predicates. Populated by sch_e_part_ii.compute for every K-1 whose
    material_participation is False.

    Sign convention: income, loss, and prior_carryforward are all positive
    magnitudes (>= 0). The loss field being nonzero is itself the direction
    signal — consumers do not negate."""
    entity_name: str
    entity_ein: str
    entity_type: "EntityType"
    income: float
    loss: float
    prior_carryforward: float


@dataclass(frozen=True)
class K1FanoutData:
    """Typed sidecar produced by sch_e_part_ii.compute, carrying K-1-derived
    additions consumed by downstream form computes (sch_b, sch_d, f8995,
    f8582). Fields are read by name, not by positional index or string key.

    qualified_dividends_aggregate is aggregated from K-1s using the same
    "aggregate" suffix convention as qbi_aggregate for consistency."""
    sch_b_interest_additions: tuple[PayerAmount, ...]
    sch_b_dividend_additions: tuple[PayerAmount, ...]
    sch_d_short_term_additions: tuple[float, ...]
    sch_d_long_term_additions: tuple[float, ...]
    qbi_aggregate: float
    # K-1-ONLY COMPONENT of 1040 line 3a (qualified dividends) — NOT the
    # line 3a total. Line 3a also has a 1099-DIV box 1b component. This
    # field is summed once, here, from the K-1s' box 5b amounts, and
    # consumed exactly once: by compute_income_preamble
    # (tenforty/forms/f1040_spine.py), which adds it to the 1099-DIV
    # component to build the authoritative `qualified_divs_total`. Form
    # consumers (Form 8995 line 12; the QDCGT preferential-rate base) MUST
    # read that preamble total, never this field directly. A form never
    # sees an IncomePreamble object — the concrete idiom is to read the
    # total off the upstream stub the orchestrator builds, e.g.
    # `upstream["f1040"]["qualified_dividends"]` (see
    # tenforty/forms/f8995.py). Reading THIS field directly is exactly the
    # defect this unit (2026-08-14 f8995-line12-total-qualdivs) fixed: Form
    # 8995 line 12 silently dropped every 1099-DIV qualified dividend, and
    # the QDCGT worksheet taxed a K-1's qualified dividends as ordinary
    # income.
    qualified_dividends_aggregate: float
    passive_activities: tuple[K1FanoutActivity, ...]

    @classmethod
    def empty(cls) -> "K1FanoutData":
        """Returned when no K-1s are present so downstream consumers can
        unconditionally read upstream['k1_fanout'] without guarding every
        access."""
        return cls(
            sch_b_interest_additions=(),
            sch_b_dividend_additions=(),
            sch_d_short_term_additions=(),
            sch_d_long_term_additions=(),
            qbi_aggregate=0.0,
            qualified_dividends_aggregate=0.0,
            passive_activities=(),
        )


@dataclass(frozen=True)
class VoluntaryContribution:
    """A gift to one of the funds on Form 540, side 4.

    ``fund_code`` is the code printed beside the fund on that year's form,
    e.g. "401". The funds change from year to year; see
    ``voluntary_contributions.py``.
    """
    fund_code: str
    amount: float


@dataclass
class TaxReturnConfig:
    year: int
    filing_status: FilingStatus
    birthdate: str
    state: str
    dependents: list[str] = field(default_factory=list)
    first_name: str = ""
    last_name: str = ""
    # Middle initial: printed after the first name wherever a form shows the
    # name. Blank stays blank on the form (not a gate).
    middle_initial: str = ""
    ssn: str = ""
    spouse_first_name: str = ""
    spouse_last_name: str = ""
    spouse_middle_initial: str = ""
    spouse_ssn: str = ""
    # Spouse date of birth, ISO YYYY-MM-DD. Required for
    # MARRIED_FILING_JOINTLY, accepted for MARRIED_FILING_SEPARATELY, refused
    # for SINGLE / HEAD_OF_HOUSEHOLD (scenario.validate_spouse_birthdate). The
    # workbook oracle needs it: its `Birthday_Needed` flag blanks line 16 on a
    # married return whose spouse birth parts are empty.
    spouse_birthdate: str = ""
    address: str = ""
    address_city: str = ""
    address_state: str = ""
    address_zip: str = ""
    # CA Form 540 Side 1 "address above is the same as your principal/physical
    # residence address at the time of filing" box. False means UNSTATED: the
    # box is simply left unchecked (the separate physical-residence address
    # block is not modeled, so it cannot be filled either way).
    address_is_principal_residence: bool = False
    # CA Form 540 Side 1 "county at time of filing" (principal residence).
    # Free text; blank stays blank on the form (not a gate).
    county: str = ""
    # Form 1040 digital-assets question (2021: virtual currency). None means
    # UNANSWERED. Unlike the scope-out attestations below it is NOT required at
    # load time and NOT required by the native compute path (a compute-only
    # run never prints the question); it is required at PDF EMIT time for tax
    # year 2022 onward, where the orchestrator refuses an unanswered question
    # rather than print a signed return with the box left blank. True/False
    # check the form's Yes/No box.
    digital_assets: bool | None = None
    # Form 1040 (and CA 540) third party designee: "Do you want to allow another
    # person to discuss this return with the IRS / us?". None = unstated (1040
    # box blank). False checks "No". True is REFUSED (NotImplementedError): the
    # designee name / phone / PIN cells are unmodeled. The CA 540 already
    # hardwires "No" in its presentation layer; this field only gates True.
    third_party_designee: bool | None = None
    # Form 1040 line 27c (TY2026), "If you do not want to claim the EIC, check
    # here". True = the filer does not want the credit, or knows they do not
    # qualify. None = unstated. Only the filer sets this: declining can give up
    # money they are owed, so nothing may default or infer it. California's own
    # earned income credit is separate and never reads it.
    declines_eic: bool | None = None
    # Form 1040 (TY2026 on): "At the time you file your return, are you, and
    # your spouse if filing jointly, a U.S. citizen, U.S. national, or an alien
    # lawfully authorized to work in the U.S.?" True/False check Yes/No. None =
    # unanswered: a return still computes but does not print. Only the filer
    # can answer; nothing may default or infer it, or use it in a computation.
    us_work_authorized: bool | None = None
    spouse_us_work_authorized: bool | None = None
    # Form 1062 (IRC 1062, TY2026 on) is out of scope: it lets the seller of
    # farmland pay the tax on the gain in installments. True affirms that no
    # election is made. Asked only of a return with a gain that could be one,
    # so it is not required at load.
    acknowledges_no_form_1062_election: bool | None = None
    # Schedule E page 1 lines A and B (federal TY2022+): "Did you make any
    # payments that would require you to file Form(s) 1099?" and "If 'Yes,' did
    # you or will you file required Form(s) 1099?". None = UNSTATED (boxes left
    # blank). payments False -> line A "No", line B stays blank (filed_required
    # must then be unstated); payments True -> line A "Yes" and filed_required
    # is REQUIRED. See ``validate_sche_1099_answers``. (Distinct from the
    # S-corp Schedule B answers of the same names under s_corp_return.)
    payments_requiring_1099s: bool | None = None
    filed_required_1099s: bool | None = None
    # Schedule D, above Part I: "Did you dispose of any investment(s) in a
    # qualified opportunity fund during the tax year?" None = unstated (boxes
    # left blank, with a warning). True is refused: see attestations.
    disposed_of_qualified_opportunity_fund: bool | None = None
    # CA Form 540 line 92 "you and your household had full-year health care
    # coverage" box (the individual-mandate attestation). None means UNSTATED.
    # Like digital_assets it is NOT required at load time or by the compute
    # path; it is required at CA PDF EMIT time, where the orchestrator refuses
    # an unstated answer rather than print a signed 540 with the box blank and
    # no penalty. True checks the box. False is a coverage gap: the Individual
    # Shared Responsibility penalty (FTB 3853) is not modeled, so the CA
    # forms layer raises NotImplementedError instead of assuming a 0 penalty.
    full_year_health_care_coverage: bool | None = None
    # Direct deposit of a refund (Form 1040 lines 35b-35d, CA Form 540 line
    # 116). All three or none. They are return-level intent -- "where a
    # refund exists, deposit it here" -- shared by both returns: a form that
    # shows a refund prints them, a form that shows none leaves its deposit
    # boxes blank. So on a return with no refund on either form they print
    # nowhere, silently and by design. Routing and account numbers are
    # STRINGS (quote them in YAML: an unquoted number loses leading zeros
    # and is refused); the routing number is 9 digits passing the ABA
    # checksum, the account number 4-17 digits, the type "checking" or
    # "savings". Validated at load (ledger: `direct_deposit_*`). An
    # amendment packet refuses them: no direct deposit on a paper-filed
    # amended return.
    refund_routing_number: str | None = None
    refund_account_number: str | None = None
    refund_account_type: str | None = None
    # Sch B Part III (FBAR) scope-out attestation. None → scenario omitted it
    # and load_scenario raises; True → raises NotImplementedError; False → OK.
    has_foreign_accounts: bool | None = None
    # Schedule B line 8: a distribution from, or being grantor of or transferor
    # to, a foreign trust. True refuses; False prints "No". Unanswered refuses
    # every return from 2026, and in earlier years only a printed Schedule B.
    has_foreign_trust: bool | None = None
    # Sch A line 5a scope-out attestation. None → load_scenario raises. True →
    # scenario accepts the state-income-tax-only 5a path (sch_a.compute logs
    # INFO if state is in the no-income-tax set). False → sch_a.compute raises
    # NotImplementedError when state is in the no-income-tax set AND
    # itemizing would apply, preventing silent under/over-deduction.
    acknowledges_sch_a_sales_tax_unsupported: bool | None = None
    # --- K-1 scope-out attestations (9 unconditional + 1 factual bool) ---
    # All are `bool | None = None`; load_scenario raises ValueError if any is
    # left as None. Compute-time gates fire only when the predicate condition
    # is actually met (e.g., a K-1 is present, a nonzero field exists, etc.).
    # Form 8995-A (QBI full) is out of scope; True + above-threshold raises
    # at compute time.
    acknowledges_qbi_below_threshold: bool | None = None
    # Form 6198 (at-risk limits) is out of scope; any K-1 + False raises.
    acknowledges_unlimited_at_risk: bool | None = None
    # Basis tracking worksheets are out of scope; any K-1 + False raises.
    basis_tracked_externally: bool | None = None
    # Schedule SE is out of scope; partnership K-1 with nonzero
    # partnership_self_employment_earnings + False raises.
    acknowledges_no_partnership_se_earnings: bool | None = None
    # Form 4797 is out of scope; any K-1 with nonzero section_1231_gain +
    # False raises.
    acknowledges_no_section_1231_gain: bool | None = None
    # Sch E Part II continuation is out of scope; >4 K-1s + False raises.
    acknowledges_no_more_than_four_k1s: bool | None = None
    # K-1 box 13 / box 15 credits are out of scope; False + K-1 present at
    # compute time raises.
    acknowledges_no_k1_credits: bool | None = None
    # Section 179 deduction is out of scope; any K-1 with nonzero
    # section_179_deduction + False raises.
    acknowledges_no_section_179: bool | None = None
    # Sch E Part III (estate/trust income) is out of scope; any K-1 with
    # entity_type == "estate_trust" will raise NotImplementedError at compute
    # regardless of this value, but the attestation must still be declared
    # at load time.
    acknowledges_no_estate_trust_k1: bool | None = None
    # --- Form 8949 scope-out attestations ---
    # Any 1099-B lot with nonzero wash_sale_loss_disallowed + False raises.
    acknowledges_no_wash_sale_adjustments: bool | None = None
    # Any 1099-B lot with nonzero other_basis_adjustment + False raises.
    acknowledges_no_other_basis_adjustments: bool | None = None
    # Any 1099-B lot with is_28_rate_collectible=True + False raises.
    acknowledges_no_28_rate_gain: bool | None = None
    # Any 1099-B lot with is_section_1250=True + False raises.
    acknowledges_no_unrecaptured_section_1250: bool | None = None
    # --- Schedule D prior-year capital-loss carryover scope-out ---
    # True affirms the filer has NO prior-year capital-loss carryforward.
    # False means one EXISTS: Sch D line 6 (short-term carryover) and line 14
    # (long-term carryover) are not modeled in tenforty v1, so compute REFUSES
    # unconditionally rather than silently treating the carryover as zero.
    # Unlike the 1099-B gates above this has no data-derived trigger — the
    # attestation itself is the only signal, so its trigger is `_always`.
    acknowledges_no_capital_loss_carryforward: bool | None = None
    # --- Federal alternative minimum tax (Form 6251) scope-out ---
    # True affirms the filer owes NO federal AMT. False means AMT may apply:
    # there is no Form 6251 anywhere in tenforty's native path, so AMT
    # (Schedule 2 line 1, flowing to 1040 line 17 -> line 18 -> line 24) is
    # silently zero and the computed tax is UNDERSTATED. Like the carryforward
    # gate above it has no data-derived trigger; the registry entry in
    # `attestations._ALWAYS_TAIL` records why the shape is `_always`.
    acknowledges_no_federal_amt: bool | None = None
    # Schedule C line 32 (at-risk). A business with a net loss must say
    # whether all of its investment is at risk (box 32a) or not (box 32b,
    # Form 6198 -- unmodeled). True affirms 32a for every loss business;
    # False + any Schedule C net loss refuses in forms/sch_c.py.
    acknowledges_sch_c_all_investment_at_risk: bool | None = None
    # Schedule E line 28 column (e): an S corporation loss requires the
    # shareholder's basis computation (Form 7203) to be attached. tenforty
    # does not produce Form 7203. True affirms it is prepared by hand and
    # attached; False + an S-corp K-1 net-loss row refuses. Distinct from
    # `basis_tracked_externally`, which attests the tracking, not the
    # attachment.
    acknowledges_form_7203_attached_separately: bool | None = None
    # --- 1120-S scope-out attestations (8 unconditional) ---
    # Sch L (balance sheet) is out of scope; total_assets >= $250,000 OR
    # gross_receipts >= $250,000 + False raises.
    acknowledges_no_1120s_schedule_l_needed: bool | None = None
    # Sch M-1 (book/tax reconciliation) and Sch M-2 (AAA) are out of scope;
    # same gate as Sch L (total_assets or gross_receipts >= $250,000) +
    # False raises.
    acknowledges_no_1120s_schedule_m_needed: bool | None = None
    # Mid-year shareholder ownership changes are out of scope; required at
    # load time so the user affirms ownership percentages are constant for
    # the full tax year.
    acknowledges_constant_shareholder_ownership: bool | None = None
    # §1375 Excess Net Passive Income Tax is out of scope; caller supplies
    # the amount on s_corp_return.scope_outs.net_passive_income_tax. Nonzero
    # + False raises.
    acknowledges_no_section_1375_tax: bool | None = None
    # §1374 Built-in Gains Tax is out of scope; caller supplies the amount
    # on s_corp_return.scope_outs.built_in_gains_tax. Nonzero + False raises.
    acknowledges_no_section_1374_tax: bool | None = None
    # Form 1125-A (COGS line-item detail) is out of scope; caller supplies
    # the aggregate on s_corp_return.income.cogs_aggregate. Required at
    # load time.
    acknowledges_cogs_aggregate_only: bool | None = None
    # Form 1125-E (officer compensation line-item detail) is out of scope;
    # caller supplies the aggregate on
    # s_corp_return.deductions.compensation_of_officers. Required at load time.
    acknowledges_officer_comp_aggregate_only: bool | None = None
    # Form 3800 elective payment election (IRC §6417) is out of scope; v1
    # does not compute or claim elective payment elections. Required at
    # load time so the user affirms awareness — the value reaches the PDF
    # via line 24d (2023 and later) only when supplied externally on
    # `s_corp_return.payments.refundable_credits`. False refuses the 1120-S.
    acknowledges_no_elective_payment_election: bool | None = None
    # --- CA-specific scope-out attestations (11 unconditional) ---
    acknowledges_no_540nr_filing: bool | None = None
    acknowledges_no_ca_amt_preferences: bool | None = None
    acknowledges_no_ca_nol_carryover: bool | None = None
    acknowledges_no_ca_depreciation_divergence: bool | None = None
    acknowledges_no_ca_ira_basis_divergence: bool | None = None
    acknowledges_no_ca_rdp_status: bool | None = None
    acknowledges_no_excess_business_loss_carryover: bool | None = None
    acknowledges_no_1031_personal_property_divergence: bool | None = None
    acknowledges_no_ic_worker_reclassification: bool | None = None
    acknowledges_no_other_state_tax_credit: bool | None = None
    acknowledges_no_railroad_retirement_benefits: bool | None = None
    acknowledges_no_paid_family_leave_benefits: bool | None = None
    # Emit-time gate, NOT a load/compute attestation: packet emission refuses
    # when any W-2 lacks `pdf` (IRS Copy B attaches for EVERY W-2, not only
    # withholding-bearing ones) unless this is true. None/False at load and
    # compute is always fine — compute-only scenarios are never gated.
    acknowledges_no_source_documents: bool | None = None
    # Factual input (not an attestation): drives 1099-G state-refund
    # tax-benefit-rule compute. None at load raises.
    prior_year_itemized: bool | None = None
    # --- Conditional fields (validated only when sibling is set) ---
    # Required only when filing_status == MARRIED_FILING_SEPARATELY. Per IRC §469(i)(5),
    # MFS filers who lived with a spouse at any time during the year have a
    # $0 Form 8582 special allowance for rental real estate.
    mfs_lived_with_spouse_any_time: bool | None = None
    # Required only when prior_year_itemized is True. Used by state-refund
    # tax-benefit-rule (Sch 1 line 1) to cap taxable recovery.
    prior_year_itemized_deduction_amount: float | None = None
    # Required only when prior_year_itemized is True. Used to compute the
    # recovery limit (itemized_amount - standard_amount).
    prior_year_standard_deduction_amount: float | None = None
    # Prior-year state & local taxes actually PAID (pre-$10k-cap) — prior-year
    # Schedule A line 5d BEFORE the line-5e cap. Required only when
    # prior_year_itemized is True. Enables the true SALT-cap benefit limitation
    # on the Sch 1 line-1 recovery (vs the old flat-ceiling approximation).
    prior_year_salt_paid: float | None = None
    # Whether income reduced the SALT cap on the prior-year return. None =
    # unanswered. Asked only when the refund's taxable part could depend on
    # it (attestations, `prior_year_salt_cap_reduced`).
    prior_year_salt_cap_was_reduced: bool | None = None
    # Filer's stated total federal estimated tax payments (Form 1040 line
    # 26). Verbatim passthrough: carried through exactly as supplied, never
    # computed, capped, or clamped. A negative value is refused at load
    # time, not silently set to 0.
    estimated_tax_payments: float = 0.0
    # Cash gifts by a filer who does not itemize. None = not stated, which
    # counts as zero before 2026.
    #
    # From 2026 (Form 1040 line 12f): state all cash gifts to public charities
    # that qualify; the year's cap is applied. Also list them in
    # ``itemized_deductions.charitable_contributions`` when itemizing is
    # possible.
    #
    # Filer's stated 2021 Form 1040 line 12b above-the-line cash-charitable
    # contribution for non-itemizers (CARES Act §2204 / CAA 2021 §212).
    # Verbatim passthrough: carried through exactly as supplied, or refused
    # at load time (negative, or nonzero outside the one year the provision
    # existed) — never silently capped or clamped. The field>cap and
    # itemizer-status guards are compute-time concerns handled elsewhere.
    charitable_cash_nonitemizer: float | None = None
    # Filer's stated self-employed health-insurance deduction (Schedule 1
    # line 17). Verbatim passthrough: carried through exactly as supplied,
    # never computed, capped, or clamped. A negative value is refused at load
    # time, not silently set to 0. v1 is an INPUT CHANNEL — the §162(l) limit
    # math (premium caps, S-corp >2%-shareholder rules) is NOT modeled here.
    self_employed_health_insurance_deduction: float = 0.0
    # The head-of-household qualifying person and marital facts (FTB 3532).
    # Required iff filing_status is head_of_household; refused otherwise
    # (scenario.validate_head_of_household). Never counts as a dependent.
    head_of_household: HeadOfHouseholdFacts | None = None

    def __post_init__(self) -> None:
        self.filing_status = parse_filing_status(self.filing_status)

    @property
    def full_name(self) -> str:
        """Single source of 'First M Last' formatting consumed by every form's
        PDF-header emission. Stripped at each part so trailing whitespace in
        one field doesn't leave a stray space when another is empty (a blank
        middle initial gives 'First Last', never a double space)."""
        parts = (self.first_name, self.middle_initial, self.last_name)
        return " ".join(p.strip() for p in parts if p.strip())

    def pdf_header(self) -> Mapping[str, str]:
        return MappingProxyType({
            "taxpayer_name": self.full_name,
            "taxpayer_ssn": self.ssn,
        })


def validate_third_party_designee(cfg: "TaxReturnConfig") -> None:
    """``config.third_party_designee`` must be bool-or-None; True is refused
    because tenforty does not model the designee name / phone / PIN cells."""
    v = cfg.third_party_designee
    if v is not None and not isinstance(v, bool):
        raise ValueError(
            f"config.third_party_designee must be true, false, or null; "
            f"got {v!r}")
    if v is True:
        raise NotImplementedError(
            "config.third_party_designee is true, but the third party designee "
            "name, phone and PIN cells are not modeled by tenforty; a return "
            "naming a designee cannot be produced. Set it to false (no "
            "designee) or prepare this return outside tenforty.")


def validate_sche_1099_answers(cfg: "TaxReturnConfig") -> None:
    """Refuse an inconsistent Schedule E 1099-question answer set (lines A/B).

    Both unstated is fine (boxes stay blank). Otherwise: both values must be
    bool-or-None; line B depends on line A, so ``filed_required_1099s`` without
    ``payments_requiring_1099s`` is refused, ``payments_requiring_1099s: True``
    REQUIRES ``filed_required_1099s``, and ``payments_requiring_1099s: False``
    with a stated ``filed_required_1099s`` is contradictory (the form's line B
    only applies to a "Yes" on line A). TY2021 cannot print them (feature floor
    TY2022), so a stated answer there is refused rather than dropped."""
    a, b = cfg.payments_requiring_1099s, cfg.filed_required_1099s
    for name, val in (("payments_requiring_1099s", a),
                      ("filed_required_1099s", b)):
        if val is not None and not isinstance(val, bool):
            raise ValueError(
                f"config.{name} must be true, false, or null (unstated); "
                f"got {val!r}")
    if a is None and b is None:
        return
    if cfg.year < 2022:
        raise ValueError(
            "Schedule E lines A/B (Form 1099 questions) are supported for tax "
            f"year 2022 and later; tax year {cfg.year} cannot print them. "
            "Remove payments_requiring_1099s / filed_required_1099s.")
    if a is None:
        raise ValueError(
            "config.filed_required_1099s answers Schedule E line B, which "
            "applies only after a 'Yes' to line A: state "
            "payments_requiring_1099s: true or remove filed_required_1099s.")
    if a is True and b is None:
        raise ValueError(
            "config.payments_requiring_1099s is true (Schedule E line A "
            "'Yes'), so config.filed_required_1099s (line B) is required.")
    if a is False and b is not None:
        raise ValueError(
            "config.filed_required_1099s is stated but "
            "payments_requiring_1099s is false: Schedule E line B applies "
            "only after a 'Yes' to line A. Remove filed_required_1099s.")


def validate_tax_year_dates(r: "SCorpReturn", year: int) -> None:
    """Refuse an inconsistent short-year header: both or neither stated; ending
    is Dec 31 of ``year``; beginning is in ``year`` and not after the ending."""
    b, e = r.tax_year_beginning, r.tax_year_ending
    if b is None and e is None:
        return
    if b is None or e is None:
        raise ValueError(
            "s_corp_return.tax_year_beginning and tax_year_ending must be "
            "stated together (or neither, for a calendar year).")
    if (e.year, e.month, e.day) != (year, 12, 31):
        raise ValueError(
            f"s_corp_return.tax_year_ending must be Dec 31, {year} (the "
            f"scenario year); got {e.isoformat()}. Fiscal years are "
            "unsupported.")
    if b.year != year:
        raise ValueError(
            f"s_corp_return.tax_year_beginning must fall in {year}; got "
            f"{b.isoformat()}.")
    if b > e:
        raise ValueError(
            "s_corp_return.tax_year_beginning is after tax_year_ending.")


def validate_unclaimed_property(ca: "SCorpCAInputs") -> None:
    """Refuse an inconsistent Schedule Q item U answer set.

    All unstated is fine. A date or amount without a "Yes", or with a "No", is
    contradictory; a "Yes" REQUIRES both a valid mm/dd/yyyy date and a
    non-negative amount (0.00 is legal)."""
    import datetime as _dt
    import re as _re
    a = ca.filed_unclaimed_property_report
    d = ca.unclaimed_property_report_date
    amt = ca.unclaimed_property_amount_remitted
    if a is not None and not isinstance(a, bool):
        raise ValueError(
            "ca.filed_unclaimed_property_report must be true, false, or null; "
            f"got {a!r}")
    if a is not True:
        if d is not None or amt is not None:
            raise ValueError(
                "ca.unclaimed_property_report_date / "
                "unclaimed_property_amount_remitted answer item U(2)/(3), "
                "which apply only after a 'Yes' to U(1): state "
                "filed_unclaimed_property_report: true or remove them.")
        return
    if d is None or amt is None:
        raise ValueError(
            "ca.filed_unclaimed_property_report is true (item U(1) 'Yes'), so "
            "unclaimed_property_report_date and "
            "unclaimed_property_amount_remitted are both required.")
    if not (isinstance(d, str) and _re.fullmatch(r"\d{2}/\d{2}/\d{4}", d)):
        raise ValueError(
            "ca.unclaimed_property_report_date must be a string mm/dd/yyyy; "
            f"got {d!r}")
    try:
        _dt.datetime.strptime(d, "%m/%d/%Y")
    except ValueError:
        raise ValueError(
            f"ca.unclaimed_property_report_date {d!r} is not a real date") \
            from None
    if isinstance(amt, bool) or not isinstance(amt, (int, float)) or amt < 0:
        raise ValueError(
            "ca.unclaimed_property_amount_remitted must be a non-negative "
            f"number; got {amt!r}")


@dataclass
class ItemizedDeductions:
    medical_expenses: float = 0.0
    state_income_tax: float = 0.0
    property_tax: float = 0.0
    mortgage_interest: float = 0.0
    charitable_contributions: float = 0.0
    # Schedule A line 8d, before the income limit. Only some years allow it;
    # see tenforty/mortgage_insurance.py.
    mortgage_insurance_premiums: float = 0.0


_MONTH_KEYS = ("jan", "feb", "mar", "apr", "may", "jun",
               "jul", "aug", "sep", "oct", "nov", "dec")


@dataclass(frozen=True)
class Form1095AMonth:
    premium: float = 0.0
    slcsp: float = 0.0
    aptc: float = 0.0


@dataclass(frozen=True)
class Form1095A:
    months: tuple[Form1095AMonth, ...]          # exactly 12, jan..dec order
    received_unemployment_2021: bool = False
    # Retired: any nonzero amount is refused (attestations,
    # `form_1095a_tax_exempt_interest`). Zero is still accepted because
    # existing scenario files state it.
    tax_exempt_interest: float = 0.0
    # Eligibility answers, stated by the filer. None = unanswered. Each is
    # asked only when it matters (forms/f8962.compute), the first only from
    # its first year (tenforty.years).
    # True: no month's coverage came from an income-based special enrollment.
    ptc_no_income_based_enrollment: bool | None = None
    # True: income is below the poverty line, and the filer meets every
    # condition of the exception in the Form 8962 instructions. False: no
    # credit, and the advance is repaid.
    ptc_below_poverty_line_exception_met: bool | None = None


@dataclass
class Address:
    """Mailing-address record. Reusable across entity and shareholder
    contexts; future migrations of `TaxReturnConfig.address*` should
    consume this same dataclass (tracked as a follow-up cleanup issue
    rather than included in this sub-plan).
    """
    street: str
    city: str
    state: str
    zip_code: str


@dataclass
class SCorpShareholder:
    """Single shareholder identity and ownership stake for Schedule K-1 allocation.

    ``ownership_percentage`` is expressed as a percentage (0–100), not a
    proportion (0–1). A sole shareholder holds 100.0. Pro-rata allocation
    divides by 100 at compute time; keeping the percentage scale matches
    the IRS Schedule K-1 Part II box D literal.
    """
    name: str
    ssn_or_ein: str
    address: Address
    ownership_percentage: float
    # Schedule K-1 (1120-S) Part II face items the caller STATES (None leaves
    # the cell blank; tenforty never infers them): item H shares held at the
    # beginning / end of the tax year, item I loans from the shareholder at the
    # beginning / end of the tax year (dollars), and the "Final K-1" box
    # (this shareholder's last K-1 from the corporation).
    shares_beginning: float | None = None
    shares_end: float | None = None
    loans_beginning: float | None = None
    loans_end: float | None = None
    final_k1: bool = False
    # CA Schedule K-1 (100S) face items the caller STATES (None = blank):
    # line G "is this shareholder a resident of California?" and line F "what
    # type of entity is this shareholder?" — one of "individual",
    # "estate_trust", "qualified_exempt_organization", "single_member_llc".
    ca_resident: bool | None = None
    ca_entity_type: str | None = None
    # Whether this shareholder materially participates in the corporation's
    # business. None = unanswered: the K-1 is treated as nonpassive. False
    # makes it passive.
    material_participation: bool | None = None


@dataclass
class SCorpScheduleBAnswers:
    """Schedule B answers and entity-description fields for Form 1120-S.

    ``business_activity_code`` is a six-digit NAICS code (e.g. "541990").
    It is passed verbatim to the PDF fill layer; no validation is performed here.

    Every Yes/No question on the form has its own field, named for the question
    it answers (the line number is in the comment). ``None`` means UNSTATED:
    the compute path never needs an answer, but PDF EMIT refuses an unstated
    answer rather than print a signed return with the question's boxes blank
    (see ``f1120s.check_schedule_b_for_emit``, which lists every missing field
    at once). ``True`` / ``False`` mark the form's Yes / No box.

    Several answers stand for an attachment tenforty does not model; a ``True``
    for those raises ``NotImplementedError`` at compute (Schedule B-1, the
    line 4a/4b detail tables, the line 5a/5b share counts, Form 8990, Form 8996,
    the line 12 amount). Line 11 ``False`` raises for the same reason (Schedules
    L and M-1). Line 14b exists to be answered only when line 14a is Yes; line 16
    (digital assets) exists on the 2023 and later forms only.
    """
    accounting_method: AccountingMethod
    business_activity_code: str
    business_activity_description: str
    product_or_service: str
    # Line 3: any shareholder a disregarded entity, a trust, an estate, or a
    # nominee or similar person?
    shareholder_disregarded_entity_trust_estate_or_nominee: bool | None = None
    # Line 4a: owns directly 20% or more, or indirectly 50% or more, of the
    # total stock of any foreign or domestic corporation?
    owns_20pct_stock_of_any_corporation: bool | None = None
    # Line 4b: owns directly 20% or more, or indirectly 50% or more, of the
    # profit, loss, or capital of any foreign or domestic partnership, or of the
    # beneficial interest of a trust?
    owns_20pct_interest_in_partnership_or_trust: bool | None = None
    # Line 5a: any outstanding shares of restricted stock?
    restricted_stock_outstanding: bool | None = None
    # Line 5b: any outstanding stock options, warrants, or similar instruments?
    stock_options_or_warrants_outstanding: bool | None = None
    # Line 6: filed, or required to file, Form 8918 (material advisor
    # disclosure)?
    filed_form_8918: bool | None = None
    # Line 7: the single box "issued publicly offered debt instruments with
    # original issue discount" (checked = True; a stated False leaves it clear).
    issued_oid_debt_instruments: bool | None = None
    # Line 8: net unrealized built-in gain (dollars). None leaves the line blank.
    net_unrealized_built_in_gain: float | None = None
    # Line 9: election under section 163(j) for any real property trade or
    # business or farming business in effect during the year?
    section_163j_election: bool | None = None
    # Line 10 (10a-10c share one Yes/No pair): satisfies one or more of the
    # Form 8990 business-interest-expense conditions?
    form_8990_conditions_met: bool | None = None
    # Line 11 (11a and 11b share one pair): total receipts AND total assets both
    # under $250,000?
    receipts_and_assets_under_250k: bool | None = None
    # Line 12: non-shareholder debt canceled, forgiven, or terms modified to
    # reduce principal?
    nonshareholder_debt_canceled: bool | None = None
    # Line 13: a qualified subchapter S subsidiary election terminated or revoked?
    qsub_election_terminated: bool | None = None
    # Line 14a: made payments that would require filing Form(s) 1099?
    payments_requiring_1099s: bool | None = None
    # Line 14b: filed, or will file, the required Form(s) 1099? Answered only
    # when 14a is Yes; must be None when 14a is No.
    filed_required_1099s: bool | None = None
    # Line 15: Qualified Opportunity Fund (2021-2024: attaching Form 8996 to
    # certify; 2025: intends to self-certify).
    qualified_opportunity_fund: bool | None = None
    # Line 16 (2023 and later forms only): received or disposed of a digital
    # asset during the year? Must be None for 2021 and 2022.
    digital_asset_transactions: bool | None = None


@dataclass
class SCorpIncome:
    """Caller-supplied amounts for Form 1120-S Income lines 1a–6.

    ``cogs_aggregate`` is the Form 1125-A line 8 total. Tenforty does not
    compute COGS line-item detail; Form 1125-A is out of scope for v1.
    """
    gross_receipts: float
    returns_and_allowances: float
    cogs_aggregate: float
    net_gain_loss_4797: float
    other_income: float


@dataclass(frozen=True)
class OtherDeductionComponent:
    """One row of the Form 1120-S 'Other deductions' attached statement."""
    description: str
    amount: float


@dataclass
class SCorpDeductions:
    """Caller-supplied aggregates for the Form 1120-S Deductions section.

    ``compensation_of_officers`` is the Form 1125-E line 4 total; Form 1125-E
    line-item detail is out of scope for v1. ``depreciation`` is also a
    caller-supplied aggregate — tenforty does not integrate Form 4562 or any
    activity's ``depreciable_assets`` into 1120-S deductions, so a caller
    using both must avoid double-counting.
    """
    compensation_of_officers: float
    salaries_wages: float
    repairs_maintenance: float
    bad_debts: float
    rents: float
    taxes_licenses: float
    interest: float
    depreciation: float
    depletion: float
    advertising: float
    pension_profit_sharing_plans: float
    employee_benefits: float
    other_deductions: float
    # Form 1120-S line 19 "Energy efficient commercial buildings deduction"
    # (section 179D, Form 7205), 2023+ forms. Must be 0: a nonzero claim cannot
    # be printed without the attached Form 7205, so compute refuses it.
    energy_efficient_buildings_deduction: float = 0.0
    # Itemization of ``other_deductions`` for the attached statement.
    # Empty = no statement can be generated (PDF emit refuses a nonzero
    # other_deductions without it). When present, the per-item-rounded sum
    # must equal the rounded ``other_deductions``.
    other_deductions_components: list[OtherDeductionComponent] = field(
        default_factory=list)


@dataclass
class SCorpScopeOuts:
    """Caller-supplied tax amounts that tenforty does not compute.

    Covers §1375 net passive income tax and §1374 built-in gains tax,
    which the caller supplies and the compute layer sums into Form 1120-S
    line 22c. `interest_on_453_deferred` is a fail-closed scope-out:
    §453(l)(3)/§453A(c) interest is a shareholder-level liability
    (Schedule K-1 box 17 codes M/N), so a nonzero value raises
    NotImplementedError in the 1120-S compute.
    """
    net_passive_income_tax: float = 0.0
    built_in_gains_tax: float = 0.0
    interest_on_453_deferred: float = 0.0


@dataclass
class SCorpPayments:
    estimated_tax_payments: float = 0.0
    prior_year_overpayment_credited: float = 0.0
    tax_deposited_with_7004: float = 0.0
    credit_for_federal_excise_tax: float = 0.0
    refundable_credits: float = 0.0


@dataclass
class SCorp199AInfo:
    """Entity-level §199A (QBI) information reported on Schedule K-1 box 17
    code V and its Statement A.

    ``qbi_override`` replaces the default QBI (Schedule K line 1, ordinary
    business income) when the caller's qualified business income differs from
    book ordinary income; ``None`` uses the line-1 default. ``w2_wages`` and
    ``ubia`` are the entity totals, allocated pro-rata to each shareholder's
    Statement A. Below the §199A taxable-income threshold — tenforty's only
    supported QBI scope (Form 8995 simplified) — W-2 wages and UBIA do not
    limit the deduction; they are reported for completeness and to support
    the shareholder's own above-threshold recomputation off-tenforty."""
    qbi_override: float | None = None
    w2_wages: float = 0.0
    ubia: float = 0.0


@dataclass(frozen=True)
class SCorpCAInputs:
    """CA-side inputs for Form 100S, hung off ``SCorpReturn.ca`` when a CA
    S-corp return is requested.

    Balance-sheet scope-out (spec §1): no NEW CA gate is needed — the federal
    ``SCorpScopeOuts`` attestations already bound this corporation's
    size/complexity, and the 100S compute reads no balance-sheet inputs.
    """
    # True only for the corporation's first taxable year; combined with
    # ca_scorp params.first_year_minimum_tax_exempt to decide the
    # minimum-tax floor.
    first_year: bool
    estimated_tax_payments: float
    prior_year_overpayment_applied: float
    # Franchise/income tax deducted on the FEDERAL 1120-S (cash-basis: the
    # amount actually paid in-year and deducted federally). Added back on the
    # 100S. Explicit input, never inferred.
    state_tax_deducted_federally: float
    # Net CA depreciation adjustment (CA minus federal, signed) from the
    # caller's Form 3885-equivalent computation. Scope-out passthrough.
    depreciation_adjustment: float
    # v1 supports only 100% CA apportionment; False must raise at load.
    apportionment_ca_only: bool
    # Form 100S Schedule Q answers the caller STATES (None leaves the question's
    # boxes blank; never inferred).
    # Question J (Question I on the 2022 form): is the S corporation under audit
    # by the IRS, or audited in a prior year?
    under_irs_audit: bool | None = None
    # Question O: have all required information returns (Forms 1099, 8300, 592,
    # 592-B ...) been filed with the FTB? One of "yes", "no", "not_applicable".
    information_returns_filed: str | None = None
    # Question F "where incorporated": two-letter state abbreviation and country
    # (free text). None leaves the cell blank.
    state_of_incorporation: str | None = None
    country_of_incorporation: str | None = None
    # California corporation number (7 digits) or Secretary of State file
    # number (12 digits, LLCs taxed as corporations); digits only. Printed on
    # Form 100S and every Schedule K-1 (100S). None leaves it blank.
    corporation_number: str | None = None
    # Form 100S Schedule Q answers the caller STATES (None leaves blank).
    # Question G: maximum number of shareholders at any time during the year
    # (positive integer; stated, never derived from the shareholder list).
    max_shareholders: int | None = None
    # Question H: date business began in California or income was first
    # derived from California sources.
    date_business_began_in_ca: date | None = None
    # Question D: filing on a water's-edge basis?
    water_edge_basis: bool | None = None
    # Question E: does this return include Qualified Subchapter S Subsidiaries?
    includes_qsubs: bool | None = None
    # Question Q: a reportable transaction or listed transaction in this return?
    included_reportable_transaction: bool | None = None
    # Question R: did the corporation file the federal Schedule M-3?
    filed_federal_schedule_m3: bool | None = None
    # Question S: is FTB 3544 Side 2 Part B (assigned credits) attached?
    ftb_3544_attached: bool | None = None
    # Question I: was the S corporation an inactive business both within and
    # outside California during the year? (2023-2025 forms only; the 2021-2022
    # forms have no such question.)
    inactive_business: bool | None = None
    # Form 100S Side 3 "May the FTB discuss this return with the preparer shown
    # above?" (Yes/No; None = both boxes blank). Lives on the CA block because it
    # answers a CA-form question. Standing ruling: No.
    discuss_with_preparer: bool | None = None
    # Question U: has the entity previously filed an unclaimed property Holder
    # Remit Report with the State Controller's Office? (1) Yes/No; (2) date the
    # last report was filed, "mm/dd/yyyy"; (3) amount last remitted (>= 0, 0.00
    # legal). Dependent answers: see ``validate_unclaimed_property``.
    filed_unclaimed_property_report: bool | None = None
    unclaimed_property_report_date: str | None = None
    unclaimed_property_amount_remitted: float | None = None


@dataclass
class SCorpReturn:
    name: str
    ein: str
    address: Address
    date_incorporated: date
    s_election_effective_date: date

    income: SCorpIncome
    deductions: SCorpDeductions
    schedule_b_answers: SCorpScheduleBAnswers

    # `total_assets` defaults to 0.0 so test scenarios that don't care
    # about Sch L gating can omit it. Real returns must supply the
    # actual figure; the Sch L attestation gate fires at >= $250,000.
    total_assets: float = 0.0
    shareholders: list[SCorpShareholder] = field(default_factory=list)

    scope_outs: SCorpScopeOuts = field(default_factory=SCorpScopeOuts)
    payments: SCorpPayments = field(default_factory=SCorpPayments)
    section_199a: SCorp199AInfo | None = None
    ca: SCorpCAInputs | None = None
    # §4a amended-return marks. When True, the emit path checks the
    # "Amended return" box on Form 1120-S (H(4)), each Schedule K-1
    # (1120-S) ("Amended K-1"), and each Schedule K-1 (100S) (line E
    # "amended"). CA S-corp amendments themselves file on Form 100X (not
    # emitted by tenforty); this flag marks the corrected 100S/K-1 set that
    # accompanies a preparer-completed 100X. Default False (an ordinary,
    # non-amended return).
    amended_return: bool = False
    # Schedule K-1 (1120-S) Part I item C: the IRS Center where the corporation
    # filed its return (free text, e.g. "Ogden, UT"). None leaves it blank.
    irs_center: str | None = None
    # Cash distributions to shareholders for the year (Schedule K line 16d;
    # K-1 box 16 code D, allocated by ownership). Printed only: shareholder
    # basis is tracked externally (standing attestation), so no basis or
    # excess-distribution computation. Must be >= 0.
    distributions_to_shareholders: float = 0.0
    # Title of the signing officer (e.g. "President"), printed in the Title cell
    # of the Form 1120-S page 1 and Form 100S signature blocks. None leaves it
    # blank. NOTE: tenforty must NEVER fill the signature or the signature-date
    # cells of any return; only the title is stated.
    officer_title: str | None = None
    # Form 1120-S page 1 "May the IRS discuss this return with the preparer shown
    # below?" (Yes/No; None = both boxes blank). Standing ruling: No.
    discuss_with_preparer: bool | None = None
    # Short tax year (e.g. a first year starting mid-year): the header date
    # boxes of the 1120-S, K-1 (1120-S), 100S and K-1 (100S) print these. Both or
    # neither; ending must be Dec 31 of the scenario year (fiscal years are
    # unsupported) and beginning must fall in the scenario year. None =
    # calendar year = boxes blank. See ``validate_tax_year_dates``.
    tax_year_beginning: date | None = None
    tax_year_ending: date | None = None
    # Form 1120-S page 1 item G: "Is the corporation electing to be an S
    # corporation beginning with this tax year?" (stated; None leaves both boxes
    # blank, True / False marks the chosen box).
    electing_s_this_year: bool | None = None
    # Item H "Check if:" boxes (1) Final return, (2) Name change, (3) Address
    # change, (5) S election termination or revocation. Check-if-applicable:
    # only True marks a box; False and None both leave it blank. (H(4) Amended
    # is ``amended_return``.)
    final_return: bool | None = None
    name_change: bool | None = None
    address_change: bool | None = None
    s_election_terminated: bool | None = None
    # Schedule K-1 (1120-S) Part I item D: the corporation's total number of
    # shares at the beginning / end of the tax year. Stated, never summed from
    # the shareholders' figures. None leaves the cell blank.
    total_shares_beginning: float | None = None
    total_shares_end: float | None = None


class DivergenceSource(str, Enum):
    # Two live provenance values remain after the FODS retirement (Part RETIRE,
    # spec §3). The historical AUTO_DERIVED and WORKSHEET members were removed:
    # no code stamped AUTO_DERIVED anymore, and WORKSHEET was stamped only by
    # the deleted .fods importer. The deserialization path that could have
    # revived them from an old snapshot is DEAD — ``<basename>.ca-resolved.yaml``
    # is write-only, and the free-form ``divergences:`` deserializer that once
    # read ``DivergenceSource(data["source"])`` was removed in Part INPUT.

    # Stamped by derive_auto_divergences on divergences sourced from the
    # packaged CA divergence catalog's `auto:` rows (Part AUTO).
    CATALOG_AUTO = "catalog_auto"
    # Stamped by materialize_user_divergence on divergences the user supplied
    # id-keyed in the scenario (Part INPUT). The user gives {id, amount, note?}
    # (+ direction for BOTH rows); line/direction/description are materialized
    # from the catalog entry so a user row can never disagree with the catalog.
    USER = "user"


class DivergenceDirection(str, Enum):
    SUBTRACTION = "subtraction"
    ADDITION = "addition"


@dataclass
class CASchCAAdjustment:
    """A single Schedule CA (540) federal-vs-CA adjustment.

    Each entry routes a dollar amount to a specific Sch CA line as either
    Col B (subtraction) or Col C (addition), preserving provenance via
    ``source`` for audit. Derived by the kernel from the catalog's ``auto:``
    rows against federal data when ``source=CATALOG_AUTO`` (UI exclusion, SS
    exemption, etc.); materialized from an id-keyed scenario divergence when
    ``source=USER``."""

    source: DivergenceSource
    sch_ca_line: str  # e.g., "Part I §B 7", "Part II line 5a"
    direction: DivergenceDirection
    amount: float
    description: str  # human-readable; FTB Pub 1001 phrasing preferred
    federal_source: str | None = None  # legacy; no longer populated — provenance now lives on catalog_id
    pub1001_ref: str | None = None  # legacy; no longer populated — provenance now lives on catalog_id
    catalog_id: str | None = None  # CA divergence catalog row id — CATALOG_AUTO / USER
    # "business" or "rental": which activity a depreciation entry is for.
    # Needed only when the return has both.
    activity: str | None = None
    # User-facing provenance note carried from an id-keyed scenario divergence
    # ({id, amount, note?}). Optional; never consumed by compute.
    note: str | None = None


@dataclass
class CASchD540Adjustment:
    """A single Schedule D (540) federal-vs-CA capital-gains adjustment.

    Mirrors ``CASchCAAdjustment``'s shape (§1202 QSBS, §1045 rollover,
    §1400Z, pre-1987 inherited basis, Peace Corps PR, etc.).

    Retained schema for the future CA Schedule D (540) user-divergence
    compute follow-up. The FODS worksheet import that once populated it was
    retired (spec §3); no caller populates it today. ``sch_d_540.compute``
    keeps a dormant ``worksheet_adjustments`` hook for that follow-up."""

    source: DivergenceSource
    direction: DivergenceDirection
    amount: float
    description: str
    pub1001_ref: str | None = None


@dataclass
class CA540Return:
    """California 540 (resident, full-year) return data.

    Held on ``Scenario.ca540`` when present. Combines federal-derived
    auto divergences and user-supplied worksheet divergences in
    ``divergences``; structured fields cover the few non-divergence
    inputs (voluntary contributions, payments, PTET credit, use tax,
    estimated tax penalty)."""

    voluntary_contributions: list[VoluntaryContribution] = field(default_factory=list)
    estimated_payments: float = 0.0  # 540 line 71 (Form 540-ES quarterly)
    use_tax: float = 0.0  # 540 line 91 (use tax owed on out-of-state purchases)
    estimated_tax_penalty: float = 0.0  # 540 line 113 (FTB 5805 result)
    # 540 line 112 (interest, late-return and late-payment penalties). None
    # means UNSTATED; an explicit 0 states the return is filed and paid on
    # time; a positive amount prints on line 112 and enters line 114 / 115.
    # Not required by the compute path. At CA PDF EMIT time the orchestrator
    # refuses an unstated value on any return that is not a pure refund (an
    # amount on line 111, or anything on line 110 or 113), where a silent 0
    # would understate the total amount due.
    interest_and_penalties: float | None = None
    ptet_credit: float = 0.0  # 540 line 50 (Sub-plan 4 wires this; default $0)
    # Federal compute lumps RRB Tier 1/2 into 1040 line 5b (pensions_taxable)
    # without separating it; the taxpayer supplies the RRB-only amount here
    # so the Sch CA kernel can route it as an §A 5b Col B subtraction
    # (R&TC 17087, FTB Pub 1001 p.10).
    rrb_tier_1_2_amount: float | None = None
    # PFL benefits paid by the EDD are reported on Form 1099-G alongside
    # unemployment but tenforty v1's Form1099G dataclass does not separate
    # them; the taxpayer supplies the PFL-only amount here so the kernel
    # can route it as an §B 7 Col B subtraction (FTB Pub 1001 p.17).
    pfl_amount: float | None = None
    # Married filing separately only: does the spouse itemize on their OWN
    # CALIFORNIA return? Both must itemize or both take the standard deduction.
    # The California choice is made separately from the federal one, so the
    # answer can differ from what the spouse did on the federal return.
    # None means unstated; asked for when the filer has something to itemize.
    # Once tenforty can prepare a separate filer's federal return, one with
    # nothing to itemize needs asking too: if the spouse itemizes, California
    # does not allow them the standard deduction.
    spouse_itemizes: bool | None = None
    # Filers under 24 only: these decide whether the lower exemption for
    # children applies in the alternative minimum tax check. Asked for only
    # when the answer decides whether the tax is owed.
    both_parents_deceased: bool | None = None
    full_time_student: bool | None = None
    earned_over_half_of_support: bool | None = None
    # Whether gross receipts from every business the filer owns or has a share
    # in are under the limit in Schedule P (540) General Information G. Asked
    # for only when the answer decides whether the minimum tax is owed.
    business_receipts_under_limit: bool | None = None
    # Whether the filer has any of `attestations.CA_MINIMUM_TAX_ITEMS`. Needed
    # with a business, rental, K-1 or California investment interest entry.
    other_minimum_tax_items: bool | None = None
    # Whether any depreciation typed in as a total is on property placed in
    # service before 1999, or on a method faster than 150% declining balance.
    # If so, the whole total counts as the most the adjustment can be.
    typed_depreciation_old_or_accelerated: bool | None = None
    divergences: list[CASchCAAdjustment] = field(default_factory=list)
    # Catalog ids the user has explicitly reviewed (spec §2.2 `reviewed:` list).
    # Every id is validated against the year's catalog at load; carried for
    # audit/UX (a reviewed id need not appear in `divergences`).
    reviewed_divergence_ids: tuple[str, ...] = ()

    def with_extra_divergences(self, extra: list["CASchCAAdjustment"]) -> "CA540Return":
        return replace(self, divergences=[*self.divergences, *extra])


@dataclass
class K1AllocationEntity:
    """Entity-side identity carried on a K-1 allocation. Distinguished
    from `SCorpReturn` (which holds the full corporate return inputs);
    `K1AllocationEntity` is a snapshot of just the fields a K-1 needs."""
    name: str
    ein: str
    address: Address


@dataclass
class K1AllocationShareholder:
    """Shareholder-side identity carried on a K-1 allocation."""
    name: str
    ssn_or_ein: str
    address: Address
    # As the shareholder answered it (SCorpShareholder); not a printed item.
    material_participation: bool | None = None


@dataclass
class K1Allocation:
    """A single shareholder's pro-rata share of an S-corp's pass-through
    items: Sch K line 1 / box 1 (Ordinary Business Income) plus the box 17
    code V §199A items (QBI, W-2 wages, and UBIA of qualified property).

    This is the contract between `f1120s.compute` (producer) and the
    orchestrator (consumer for PDF emit + 1040 waterfall). Consumers
    access fields by attribute (e.g., `alloc.entity.name`); replacing
    or renaming fields is a typed change that surfaces at every call
    site, not silently in a string-key lookup."""
    entity: K1AllocationEntity
    shareholder: K1AllocationShareholder
    ownership_percentage: float
    box_1_ordinary_business_income: float
    box_17v_qbi: float = 0.0
    box_17v_w2_wages: float = 0.0
    box_17v_ubia: float = 0.0
    # Box 16 code D (distributions), the shareholder's pro-rata share of Sch K
    # line 16d. Printed only; basis is tracked externally.
    box_16d_distributions: int = 0


@dataclass(frozen=True)
class AmendmentCase:
    """The narrative + prior-refund context for an amended return, supplied
    alongside a corrected scenario and the filed-values file. Carries no tax
    math — only the 1040-X explanation and the original refund figures needed
    to reconcile Columns A/B/C. `prior_amendment_note` is the sole optional
    NARRATIVE field (a filer amending a return that was itself already amended).

    CA analogues (`ca_original_refund_*`) carry the California Schedule X
    original-overpayment context — the CA original overpayment the filer
    received or applied forward (Schedule X line 2 = received + applied,
    mirroring federal line 18). They default to ``None`` rather than 0.0 so a
    FEDERAL-ONLY amendment case still loads without stating them, but
    ``schedule_x.assemble_ca`` FAILS CLOSED at the point of use if a CA
    amendment is assembled while either is None: the filer must ASSERT the CA
    original-payment context (even if it is 0), it is never inferred.

    `original_tax_paid` is the federal 1040-X line 16 amount — the total paid
    with a request for extension of time to file, paid with the ORIGINAL
    return, and any additional tax paid after it was filed. Like line 18 it is
    genuine post-filing money movement, not a recomputable figure, so it rides
    the case. It defaults to ``None`` ("not stated") rather than 0.0 so an
    amendment of a REFUND-year original loads and assembles without it (line
    16 = 0), but ``f1040x.assemble`` FAILS CLOSED at the point of use if the
    filed values show the original return had a balance due while it is None:
    the filer must ASSERT what was actually paid (0 if never paid), it is
    never inferred from the balance due."""

    year: int
    explanation: str
    original_refund_received: float
    original_refund_applied: float
    prior_amendment_note: str | None = None
    ca_original_refund_received: float | None = None
    ca_original_refund_applied: float | None = None
    original_tax_paid: float | None = None


@dataclass(frozen=True)
class Form3115Asset:
    """One item of property on the Form 3115 Schedule E statement (lines 4a
    and 7). Every column is STATED by the applicant and printed as stated;
    tenforty derives none of them. No field has a default: a missing column
    is refused at load, never printed blank.

    ``asset_account`` is one of `FORM_3115_ASSET_ACCOUNTS` (line 7h).
    ``depreciation_claimed_present_method`` is the depreciation taken under
    the present method through the close of the year before the change.
    """

    description: str
    property_type: str
    date_placed_in_service: date
    use_in_activity: str
    tax_credits_or_grants: str
    unadjusted_basis: float
    depreciation_claimed_present_method: float
    present_method: str
    present_recovery_period: str
    present_convention: str
    proposed_method: str
    proposed_recovery_period: str
    proposed_convention: str
    code_section: str
    asset_class: str
    special_depreciation_allowance_claimed: bool
    asset_account: str


# Form 3115 Schedule E line 7h: "a single asset account, a multiple asset
# account, or a general asset account". Key -> the printed wording.
FORM_3115_ASSET_ACCOUNTS: dict[str, str] = {
    "single": "Single asset account",
    "multiple": "Multiple asset account",
    "general": "General asset account",
}


@dataclass(frozen=True)
class Form3115:
    """Form 3115 (Application for Change in Accounting Method), the top-level
    `form_3115:` scenario block. v1 prints ONE answer pattern: an individual's
    automatic change number 7 (depreciation, impermissible to permissible),
    not under examination and not before Appeals or a court.

    ``section_481a_adjustment`` is STATED, signed (positive = an increase in
    income). tenforty does not compute it -- the applicant's workpapers do --
    and does not carry it onto the return's income.

    Every answer is an explicit attestation with no default. The answers v1
    cannot print are refused by name (`attestations._FORM_3115_REFUSALS`).
    ``lived_in_residential_rental_before_renting`` (Schedule E line 4b) and
    ``principal_business_activity_code`` may be stated None: the line is asked
    only of residential rental property, the code only of a business.
    """

    year_of_change: int
    designated_change_number: int
    section_481a_adjustment: float
    elect_one_year_spread: bool
    tax_year_begins: date
    tax_year_ends: date
    principal_business_activity_code: str | None
    contact_person: str
    contact_phone: str
    applicant_type: str
    type_of_change: str
    wants_correspondence_by_fax_or_email: bool
    eligibility_rules_restrict_automatic_change: bool
    all_required_information_provided: bool
    ceases_trade_or_terminates_in_year_of_change: bool
    changing_to_section_381_principal_method: bool
    under_examination: bool
    audit_protection_applies: bool
    before_appeals_or_federal_court: bool
    prior_method_change_within_five_years: bool
    pending_ruling_or_method_change_request: bool
    changing_overall_method: bool
    proposed_method_used_for_books: bool
    requests_conference_if_adverse: bool
    cut_off_basis: bool
    prior_section_481a_adjustment_remaining: bool
    adjustment_from_related_party_transactions: bool
    depreciation_under_cladr: bool
    depreciation_capitalized_under_another_section: bool
    depreciation_election_made: bool
    lived_in_residential_rental_before_renting: bool | None
    public_utility_property: bool
    assets: tuple[Form3115Asset, ...]


@dataclass(frozen=True)
class EicPersonFacts:
    """One person's earned-income-credit facts, stated as facts about the
    person — never as answers to the federal EIC questions — so a state
    credit can read them too."""
    main_home_in_us_more_than_half_year: bool
    can_be_claimed_as_dependent: bool
    could_be_qualifying_child_of_another: bool
    ssn_valid_for_employment: bool
    nonresident_alien_any_part_of_year: bool
    # 2021 only (the ARPA specified-student rule); None in every other year.
    specified_student_2021: bool | None = None


@dataclass(frozen=True)
class EicEligibility:
    """The top-level `eic_eligibility:` block. `spouse` is present exactly
    on a married-filing-jointly return."""
    taxpayer: EicPersonFacts
    prior_eic_disallowance_requires_8862: bool
    spouse: EicPersonFacts | None = None
    # 2021 only (the ARPA 2019-earned-income election); None otherwise.
    lookback_2019_earned_income: float | None = None


@dataclass
class Scenario:
    config: TaxReturnConfig
    w2s: list[W2] = field(default_factory=list)
    form1099_int: list[Form1099INT] = field(default_factory=list)
    form1099_div: list[Form1099DIV] = field(default_factory=list)
    form1099_b: list[Form1099B] = field(default_factory=list)
    form1099_g: list[Form1099G] = field(default_factory=list)
    form1098s: list[Form1098] = field(default_factory=list)
    schedule_k1s: list[ScheduleK1] = field(default_factory=list)
    rental_properties: list[RentalProperty] = field(default_factory=list)
    schedule_c_businesses: list[ScheduleCBusiness] = field(default_factory=list)
    itemized_deductions: ItemizedDeductions | None = None
    form_1095a: Form1095A | None = None
    form_3115: Form3115 | None = None
    s_corp_return: SCorpReturn | None = None
    ca540: CA540Return | None = None
    # Kept in sync with w2s[*].pdf ONLY by load_scenario's normalization.
    # Programmatic callers that set W2.pdf directly must also populate this
    # list (via scenario._load_source_documents) or the emit gate will pass
    # while packet assembly splices nothing.
    source_documents: list[SourceDocument] = field(default_factory=list)
    # Required ONLY when an asset-mode activity places personal property in
    # service this year while a stated-mode activity exists (the mid-quarter
    # 40% test then cannot see every placement). Scenario-level, not a config
    # field: no other scenario has to carry it.
    acknowledges_no_personal_property_behind_stated_depreciation: (
        bool | None) = None
    # Required ONLY when the return lists any personal-property asset:
    # listed property (a vehicle, say) needs Form 4562 every year, and the
    # asset model cannot tell a listed asset from any other. Scenario-level,
    # not a config field.
    acknowledges_no_listed_property: bool | None = None
    # Whether the stated mortgage insurance premiums meet every condition on
    # Schedule A line 8d. None = unstated; asked only when it matters.
    mortgage_insurance_premiums_qualify: bool | None = None
    # Whether every gift in itemized_deductions.charitable_contributions is
    # this year's cash to a public charity, and the 2021-only election to
    # deduct those above 60% of AGI. None = unstated; asked only when it
    # matters (tenforty/charitable.py).
    charitable_gifts_all_cash_to_public_charities: bool | None = None
    elects_2021_qualified_charitable_contributions: bool | None = None
    # Accepted but inert: a nonzero net premium tax credit is refused by the
    # 1040 payments-footing guard whether or not this is stated (rulings
    # R-P1, R-S4-2); kept so existing scenarios still load (its removal is a
    # schema decision). Scenario-level, not a config field.
    acknowledges_schedule_3_not_produced: bool | None = None
    # Facts about the people on the return that the earned income credit
    # turns on (EicEligibility). Required only when the credit would be
    # positive with every fact favorable; see forms/eic.py.
    eic_eligibility: "EicEligibility | None" = None
    # Contested-law elections, {position slug: chosen side}
    # (tenforty.positions). Each is validated at construction: a known
    # position, one of its choices, and a position this return reaches.
    positions: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        from tenforty import positions as _positions
        _positions.validate_elections(self)
        # CA-withholding channel, schema layer (state-attribution ruling):
        # a California Form 540 return is load-decidable via `ca540 is not
        # None`. Such a return must attribute every withholding W-2 to a
        # state (W2.state) so a future f540 compute can claim ONLY CA
        # withholding on line 71 -- an unattributed withholding W-2 is
        # ambiguous (is it CA withholding or another state's?) and is
        # refused here rather than silently assumed to be CA. This runs in
        # __post_init__ (not a load_scenario-only validator) so it catches
        # both YAML-loaded scenarios AND programmatic Scenario(...)
        # construction (e.g. in tests) alike.
        if self.ca540 is not None:
            for w in self.w2s:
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
