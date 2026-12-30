"""Refuse a California return whose own answers say it would be wrong.

Every California question in the attestation registry has one answer that
signals something tenforty does not work out. Where Schedule CA has a place for
the amount, that answer is fine once the amount is there. Otherwise the
California return is refused. The federal return never reads these answers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from tenforty.ca_divergences import load_catalog

if TYPE_CHECKING:
    from tenforty.models import CA540Return, Scenario


@dataclass(frozen=True)
class ProblemAnswer:
    """What answering `false` means, and what settles it."""

    problem: str
    remedy: str
    # Schedule CA rows that settle it: entered with an amount, or listed under
    # `reviewed` when the filer has worked out that nothing changes.
    rows: tuple[str, ...] = ()
    # A field of CA540Return that settles it when it isn't zero.
    amount_field: str | None = None


_BY_HAND = "Prepare the California return outside tenforty"

PROBLEM_ANSWERS: dict[str, ProblemAnswer] = {
    "acknowledges_no_540nr_filing": ProblemAnswer(
        "the filer was not a California resident for the whole year, so the "
        "return belongs on Form 540NR, which tenforty does not prepare",
        f"{_BY_HAND}, on Form 540NR."),
    "acknowledges_no_ca_amt_preferences": ProblemAnswer(
        "the filer has items that can lead to California's alternative "
        "minimum tax, which tenforty does not work out",
        f"{_BY_HAND}, with Schedule P (540)."),
    "acknowledges_no_ca_nol_carryover": ProblemAnswer(
        "the filer has a California net operating loss carryover, and the "
        "return says nothing about this year's deduction",
        "Work the deduction out on form FTB 3805V and enter it.",
        rows=("federal-disaster-loss-carryover-differs-from-ca-disaster",
              "federal-nol-carryover-ca-nol-carryover-differs-in",
              "ez-lambra-tta-nol-deduction-no-federal-equivalent")),
    "acknowledges_no_ca_depreciation_divergence": ProblemAnswer(
        "California depreciation differs from the federal figure, and the "
        "return makes no adjustment for it",
        "Work the difference out on form FTB 3885A and enter it.",
        rows=("bonus-depreciation-30-50-100-ca-doesn-t-conform",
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
              "179a-first-year-deduction-on-clean-fuel-vehicles-ca-doesn")),
    "acknowledges_no_ca_ira_basis_divergence": ProblemAnswer(
        "the filer's California basis in an IRA differs from the federal "
        "basis, and the return makes no adjustment for it",
        "Work the difference out with FTB Publication 1005 and enter it.",
        rows=("federal-ira-basis-may-differ-from-ca-basis-residency-se",
              "roth-ira-basis-may-differ-ca-and-federal-track-separately")),
    "acknowledges_no_ca_rdp_status": ProblemAnswer(
        "the filer is a registered domestic partner, a California filing "
        "status tenforty does not support",
        f"{_BY_HAND}."),
    "acknowledges_no_excess_business_loss_carryover": ProblemAnswer(
        "the filer has an excess business loss carryover, and the return "
        "makes no adjustment for it",
        "Work the adjustment out on form FTB 3461 and enter it.",
        rows=("excess-business-loss-limit-ca-conforms-generally-doesn-t",)),
    "acknowledges_no_1031_personal_property_divergence": ProblemAnswer(
        "the filer exchanged personal property in a way California treats "
        "differently, which belongs on Schedule D (540), where tenforty takes "
        "no adjustments",
        f"{_BY_HAND}."),
    "acknowledges_no_ic_worker_reclassification": ProblemAnswer(
        "California treats the filer as an employee where the federal return "
        "does not, and the return makes no adjustment for it",
        "Enter what moves between wages and business income.",
        rows=("ic-reclassified-as-employee-income-prop-22-ab5",
              "sch-c-income-reclassified-as-wages-when-ic-reclassified",
              "se-tax-deduction-if-reclassified-as-employee-no-se-tax",
              "se-health-insurance-if-reclassified-as-employee-no")),
    "acknowledges_no_other_state_tax_credit": ProblemAnswer(
        "the filer has a credit for tax paid to another state, which tenforty "
        "does not work out, so the California tax would be too high",
        f"{_BY_HAND}, with Schedule S."),
    "acknowledges_no_railroad_retirement_benefits": ProblemAnswer(
        "the filer has railroad retirement benefits, which California does "
        "not tax, and the return does not say how much",
        "Enter the amount.",
        rows=("railroad-retirement-tier-1-2-ca-excludes-rtc-17087",),
        amount_field="rrb_tier_1_2_amount"),
    "acknowledges_no_paid_family_leave_benefits": ProblemAnswer(
        "the filer has Paid Family Leave benefits, which California does not "
        "tax, and the return does not say how much",
        "Enter the amount.",
        rows=("paid-family-leave-benefits-ca-excludes-ftb-pub-1001",),
        amount_field="pfl_amount"),
}


def _how_to_enter(answer: ProblemAnswer, rows: list[str]) -> str:
    if answer.amount_field is not None:
        return f" It goes in `ca540.{answer.amount_field}`."
    if not rows:
        return ""
    where = ("on this row" if len(rows) == 1
             else "on whichever of these rows fits")
    return (f" It goes under `divergences`, {where}: {', '.join(rows)}. If it changes nothing this year, list the "
            f"row under `reviewed` instead.")


def refuse_problem_answers(scenario: "Scenario", ca540: "CA540Return") -> None:
    """Raise NotImplementedError naming every unsettled problem answer."""
    config = scenario.config
    settled = set(ca540.reviewed_divergence_ids) | {
        d.catalog_id for d in ca540.divergences}
    problems = []
    for field, answer in PROBLEM_ANSWERS.items():
        if getattr(config, field) is not False or settled & set(answer.rows):
            continue
        if answer.amount_field and getattr(ca540, answer.amount_field):
            continue
        in_year = {entry.id for entry in load_catalog(config.year)}
        rows = [row for row in answer.rows if row in in_year]
        problems.append(
            f"  - `{field}` is false: {answer.problem}. {answer.remedy}"
            f"{_how_to_enter(answer, rows)}")
    if problems:
        raise NotImplementedError(
            "This California return cannot be prepared from these answers. "
            "The federal return is not affected. If an answer is a mistake, "
            "set it to true.\n" + "\n".join(problems))
