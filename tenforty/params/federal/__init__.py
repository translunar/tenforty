"""Per-year federal tax parameters. The only thing that differs by year.

Year-agnostic spine/tax logic reads everything from FederalParams; there are
no `if year ==` branches in the math. Adding a year = adding one yNNNN module.
"""
import datetime
import importlib
from dataclasses import dataclass

from tenforty import years as year_manifest


@dataclass(frozen=True)
class FederalParams:
    year: int
    standard_deduction: dict[str, int]
    # Per-status rate schedules: {status: ((upper_bound, rate), ...)}.
    ordinary_brackets: dict[str, tuple[tuple[float, float], ...]]
    qdcgt_breakpoints: dict[str, tuple[int, int]]        # (0%-top, 15%-top)
    addl_medicare_threshold: dict[str, int]
    # SSA OASDI (Social Security) wage base for the year. Not used by the
    # spine's tax math (W-2s carry withheld amounts); used by fixtures to
    # generate year-correct synthetic W-2s.
    ss_wage_base: int
    qbi_threshold: dict[str, int]
    # The smallest QBI deduction, and the QBI from businesses the filer
    # materially participates in that earns it (26 U.S.C. 199A(i), Form 8995).
    # The same for every filing status. Both None = the year has no minimum.
    qbi_minimum_deduction: int | None
    qbi_minimum_active_income: int | None
    # SALT cap structure (replaces the removed scalar salt_cap field).
    # Keys are FilingStatus.value strings throughout.
    # salt_phaseout_threshold = None  →  flat cap, no income-based reduction.
    # salt_phaseout_threshold = int   →  MAGI above this triggers phaseout;
    #   forms.sch_a.compute raises NotImplementedError (phaseout math is
    #   scoped out of v1 — no in-scope filer exceeds $500k MAGI).
    salt_cap_starting: dict[str, int]
    salt_phaseout_threshold: int | None
    salt_phaseout_rate: float
    # SALT cap FLOOR — the cap the deduction is limited to at/after any
    # phaseout. In 2024 this simply IS the flat cap ($10,000; $5,000 MFS,
    # IRC §164(b)(6)); in 2025 it is the floor the OBBBA cap phases down to
    # (same $10k/$5k). It is the officially published cap amount, NOT a
    # phaseout-only concept.
    salt_cap_floor: dict[str, int]
    # Medical-expense AGI floor (Sch A line 3 = AGI × this).
    medical_agi_floor_pct: float
    # SALT cap that applied in the year a state refund originated (used by
    # Sch 1 tax-benefit-rule). A 2025 return looks back to 2024 ($10k/$5k);
    # a 2024 return looks back to 2023 (also $10k/$5k).
    prior_year_salt_cap: dict[str, int]
    # The lowest cap that income could have produced in that same prior year.
    # None = that year's cap did not depend on income. forms.sch_1 asks
    # whether the cap was reduced when the tax paid is above this floor.
    prior_year_salt_cap_floor: dict[str, int] | None
    # EIC income ceilings keyed by number of qualifying children (0, 1, 2, 3+).
    # Gate threshold only (orchestrator.eic_possible); the native childless
    # credit is figured from the eic_* fields below, not from this. Each value
    # is the LARGEST AGI at which ANY filing status can still claim the EITC —
    # i.e. the MFJ-column maximum by construction (MFJ has the highest ceiling).
    # A deliberately conservative gate: it is applied to every declared
    # status, and for single and head-of-household filers the higher MFJ
    # ceiling errs safe.
    eic_income_ceiling: dict[int, int]
    # 2021-only CARES/CAA above-the-line cash-charitable deduction cap for
    # NON-ITEMIZERS (Form 1040 line 12b), single-filer cap only (the $600 MFJ
    # figure and all other non-single figures are out of scope). None in
    # every year the provision does not exist (it was not extended past
    # 2021). No default — each year's module must set this explicitly.
    nonitemizer_charitable_cap: int | None
    # The cap on the deduction for cash gifts by filers who do not itemize, from
    # 2026 (26 U.S.C. 170(p) as amended by P.L. 119-21 section 70424). None =
    # the year has no such deduction. 2021's was a different provision, held
    # in nonitemizer_charitable_cap above; no year has both.
    nonitemizer_gift_cap: dict[str, int] | None
    # Itemized gifts count only above this share of AGI (26 U.S.C.
    # 170(b)(1)(I)). Zero = the year has no such floor.
    charitable_agi_floor_pct: float
    # The largest share of AGI deductible as cash gifts to public charities
    # (26 U.S.C. 170(b)(1)(G)(i)). Read only in a year with a floor or a
    # nonitemizer_gift_cap: tenforty does not apply it to 2021-2025 yet (issue
    # 50). A temporary 2021 rule outside section 170(b) let filers elect a
    # higher limit; that issue has to settle it.
    charitable_cash_agi_limit_pct: float
    # Income above which itemized deductions are reduced (26 U.S.C. 68(a)(2)).
    # None = the year has no reduction. Only a refusal reads it.
    itemized_limitation_threshold: dict[str, int] | None
    # Mortgage insurance premiums (26 U.S.C. 163(h)(3)(E)): the AGI above which
    # the deduction shrinks, and the share of it lost for each step of AGI, or
    # part of one, over that. All None = the year allows no deduction.
    mortgage_insurance_phaseout_start: dict[str, int] | None
    mortgage_insurance_phaseout_step: dict[str, int] | None
    mortgage_insurance_phaseout_rate_per_step: float | None
    # IRC §1211(b) net-capital-loss limitation: the maximum net capital loss
    # deductible against ordinary income in a single year (Schedule D line
    # 21). $3,000 for all statuses except $1,500 for married filing
    # separately. These figures are STATUTORY and NOT inflation-indexed —
    # they are identical across every supported year (2021-2025). A future
    # maintainer should not go hunting for a year-by-year inflation table;
    # there isn't one.
    capital_loss_limit: dict[str, int]
    # IRC §461(l) excess-business-loss threshold (Form 461 line 15), keyed by
    # FilingStatus.value. Form 461 prints one amount and a doubled amount for
    # married filing jointly; every other status takes the single amount.
    # NOT used to compute the limitation (Form 461 is unmodeled): it is the
    # trip-wire for the orchestrator's fail-closed refusal when a return's
    # un-netted business losses exceed it.
    excess_business_loss_threshold: dict[str, int]
    # Aged additional standard deduction (Form 1040 "born before" boxes):
    # the amount added per checked box, keyed by FilingStatus.value with all
    # five statuses stored explicitly. None = pending transcription
    # (age-65-params): for_status refuses it by name rather than read None.
    additional_standard_deduction: dict[str, int] | None
    # Exclusive age cutoff for the tax year: a person born strictly before
    # this date meets the condition. None = pending transcription.
    aged_born_before: datetime.date | None
    # Earned income credit, ZERO qualifying children (childless-EITC leg),
    # IRC §32 and the year's Rev. Proc. None = pending transcription for a
    # year whose (year, status) cells are not yet in
    # years.NATIVE_EIC_STATUSES. Percentages are decimal fractions.
    eic_credit_pct: float | None
    eic_phaseout_pct: float | None
    eic_earned_income_amount: int | None
    eic_max_credit: int | None
    # Per status ("single", "married_filing_jointly"): the AGI (or, if
    # greater, earned income) above which the credit phases out, and at or
    # above which none is allowed.
    eic_phaseout_threshold: dict[str, int] | None
    eic_completed_phaseout: dict[str, int] | None
    eic_investment_income_limit: int | None
    # The smallest earned income the year's EIC Table gives a credit for.
    eic_min_earned_income: int | None
    # Age test: attained eic_min_age, and has NOT attained eic_max_age,
    # before the close of the year.
    eic_min_age: int | None
    eic_max_age: int | None

    def for_status(self, status: "FilingStatus | str") -> "StatusView":
        """Projection of these params onto one filing status. Per-status
        fields (PER_STATUS_FEDERAL_FIELDS and PER_STATUS_YEAR_SCOPED_FIELDS)
        read that status's column, raising UnsupportedStatusError when it is
        missing; other fields pass through."""
        from tenforty.params.status_view import StatusView
        return StatusView(
            self, status,
            PER_STATUS_FEDERAL_FIELDS + PER_STATUS_YEAR_SCOPED_FIELDS)


# Every FederalParams field whose value is a dict keyed by FilingStatus value
# strings. The params-completeness gate checks each of these for every
# declared (year, status) in years.NATIVE_SPINE_STATUSES; a registry test
# proves this tuple equals the set of status-keyed dict fields, so a new
# per-status field cannot silently escape the gate.
PER_STATUS_FEDERAL_FIELDS: tuple[str, ...] = (
    "standard_deduction",
    "ordinary_brackets",
    "qdcgt_breakpoints",
    "addl_medicare_threshold",
    "qbi_threshold",
    "salt_cap_starting",
    "salt_cap_floor",
    "prior_year_salt_cap",
    "capital_loss_limit",
    "excess_business_loss_threshold",
    "additional_standard_deduction",
)

# Earned income credit (zero qualifying children) fields, gated over
# years.NATIVE_EIC_STATUSES rather than the spine grid: a year or status not
# declared there carries them as None, pending transcription. Kept OUT of
# PER_STATUS_FEDERAL_FIELDS so the spine gate never demands an EIC column for
# a (year, status) that does not compute the credit (ruling R-P2). Names
# follow the independent attestation's schema.
PER_STATUS_EIC_FIELDS: tuple[str, ...] = (
    "eic_phaseout_threshold",
    "eic_completed_phaseout",
)
EIC_SCALAR_FIELDS: tuple[str, ...] = (
    "eic_credit_pct",
    "eic_phaseout_pct",
    "eic_earned_income_amount",
    "eic_max_credit",
    "eic_investment_income_limit",
    "eic_min_earned_income",
    "eic_min_age",
    "eic_max_age",
)

# Per-status fields for provisions that exist only in some years. None means
# the year has no such provision; otherwise every filing status has a column.
PER_STATUS_YEAR_SCOPED_FIELDS: tuple[str, ...] = (
    "itemized_limitation_threshold",
    "mortgage_insurance_phaseout_start",
    "mortgage_insurance_phaseout_step",
    "nonitemizer_gift_cap",
    "prior_year_salt_cap_floor",
)


def load(year: int) -> FederalParams:
    if (year not in year_manifest.FEDERAL_YEARS
            and year not in year_manifest.FEDERAL_COMPUTE_ONLY_YEARS):
        raise ValueError(
            f"No federal parameters for year {year} "
            f"(supported federal tax years: "
            f"{year_manifest.describe(year_manifest.FEDERAL_YEARS + year_manifest.FEDERAL_COMPUTE_ONLY_YEARS)})"
        )
    module = importlib.import_module(f"tenforty.params.federal.y{year}")
    return module.PARAMS
