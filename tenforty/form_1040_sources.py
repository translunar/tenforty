"""Which form each Form 1040 amount comes from.

A 1040 line that takes its amount from another form must have that form in the
return. The emit gates decide which forms a return needs; this is the check on
them, read from the printed lines. Used from FIRST_YEAR on, with that year's
line numbers.
"""
import dataclasses
from collections.abc import Callable, Collection

from tenforty.models import Scenario
from tenforty.rounding import irs_round

FIRST_YEAR = 2026

# Schedule B is required when interest or ordinary dividends are over this.
_SCHEDULE_B_OVER = 1_500


def _over_schedule_b_amount(key: str) -> Callable[[Scenario, dict], bool]:
    return lambda scenario, results: (
        (results.get(key) or 0) > _SCHEDULE_B_OVER)


def needs_schedule_d(scenario: Scenario) -> bool:
    """Whether the return has a sale or a K-1 gain or loss, in any year. Those
    need Schedule D even when they net to zero or a capital gain distribution
    hides them. Distributions alone do not."""
    return bool(scenario.form1099_b) or any(
        k1.net_short_term_capital_gain or k1.net_long_term_capital_gain
        or k1.section_1231_gain for k1 in scenario.schedule_k1s)


def _more_than_fund_distributions(scenario: Scenario, results: dict) -> bool:
    """Line 7a goes without a Schedule D only when capital gain distributions
    are its one source."""
    if needs_schedule_d(scenario):
        return True
    distributions = sum(
        d.capital_gain_distributions for d in scenario.form1099_div)
    return irs_round(results.get("capital_gain_loss") or 0) != irs_round(distributions)


def _itemized(scenario: Scenario, results: dict) -> bool:
    """The route the return took, not whether it states an itemized block."""
    return (bool(results.get("applied_deduction"))
            and not results.get("standard_deduction"))


@dataclasses.dataclass(frozen=True)
class LineSource:
    """One amount taken from another form, needed when the line is not zero
    or, if given, when ``when`` says so. ``form`` is None for a form tenforty
    never produces."""
    line: str
    key: str
    form: str | None
    title: str
    when: Callable[[Scenario, dict], bool] | None = None


LINE_SOURCES: tuple[LineSource, ...] = (
    LineSource("2b", "taxable_interest", "sch_b", "Schedule B",
               _over_schedule_b_amount("taxable_interest")),
    LineSource("3b", "ordinary_dividends", "sch_b", "Schedule B",
               _over_schedule_b_amount("ordinary_dividends")),
    LineSource("7a", "capital_gain_loss", "sch_d", "Schedule D",
               _more_than_fund_distributions),
    LineSource("8", "sch_1_line_10", "sch_1", "Schedule 1"),
    LineSource("10", "adjustments", "sch_1", "Schedule 1"),
    LineSource("12e", "applied_deduction", "sch_a", "Schedule A", _itemized),
    LineSource("13a", "additional_deductions", None, "Schedule 1-A"),
    LineSource("13b", "qbi_deduction", "f8995", "Form 8995"),
    LineSource("17", "schedule2_tax", "sch_2", "Schedule 2"),
    LineSource("19", "child_tax_credit", None, "Schedule 8812"),
    LineSource("20", "schedule3_credits", None, "Schedule 3"),
    LineSource("23", "other_taxes", "sch_2", "Schedule 2"),
    LineSource("25c", "federal_withheld_other", "8959", "Form 8959"),
    # The form says to attach Schedule 3-A for an amount on 27a, 28, 29 or 30.
    LineSource("27a", "eic", None, "Schedule 3-A"),
    LineSource("28", "additional_child_tax_credit", None,
               "Schedule 8812 and Schedule 3-A"),
    LineSource("29", "american_opportunity_credit", None,
               "Form 8863 and Schedule 3-A"),
    LineSource("30", "adoption_credit_8839", None,
               "Form 8839 and Schedule 3-A"),
    LineSource("31", "schedule3_payments", None, "Schedule 3"),
)

_SUM = "worked out from other lines of the 1040"
_PAYER = "comes from a payer's statement, not from a form in the return"
_NOT_MONEY = "bank details, not an amount"

# Every other numbered 1040 entry, and why it has no form to look for.
LINES_NOT_CHECKED: dict[str, str] = {
    "wages": _PAYER,
    "combat_pay_election": _PAYER,
    "tax_exempt_interest": _PAYER,
    "qualified_dividends": _PAYER,
    "ira_distributions": _PAYER,
    "ira_taxable": _PAYER,
    "pensions": _PAYER,
    "pensions_taxable": _PAYER,
    "social_security": _PAYER,
    "social_security_taxable": "comes from a worksheet that is not attached",
    "federal_withheld_w2": _PAYER,
    "federal_withheld_1099": _PAYER,
    "estimated_tax_payments": "stated by the filer",
    "applied_to_next_year": "stated by the filer",
    "charitable_nonitemizer": "stated by the filer",
    "estimated_tax_penalty":
        "tenforty never fills it; Form 2210 is attached only in some cases",
    "total_tax":
        "the tax table and worksheets are not attached; tenforty adds nothing "
        "from the forms named on this line (8814, 4972)",
    "total_w2_income": _SUM,
    "total_income": _SUM,
    "agi": _SUM,
    "agi_page2": _SUM,
    "deductions_plus_qbi": _SUM,
    "taxable_income": _SUM,
    "tax_plus_schedule2": _SUM,
    "total_credits": _SUM,
    "tax_after_credits": _SUM,
    "tax_liability_line24": _SUM,
    "total_tax_with_form_1062":
        "line 24b, from Form 1062, is always blank; those returns refuse",
    "federal_withheld": _SUM,
    "total_other_payments": _SUM,
    "other_payments_after_schedule_3a":
        "Schedule 3-A is looked for on lines 27a and 28-30",
    "total_payments": _SUM,
    "overpaid": _SUM,
    "refund": _SUM,
    "amount_owed": _SUM,
    "refund_routing_number": _NOT_MONEY,
    "refund_account_number": _NOT_MONEY,
}


def forms_owed_to_lines(
    scenario: Scenario, results: dict, attached: Collection[str],
) -> list[LineSource]:
    """The 1040 lines that need a form which is not among ``attached``."""
    return [
        source for source in LINE_SOURCES
        if source.form not in attached
        and (source.when(scenario, results) if source.when
             else results.get(source.key))]
