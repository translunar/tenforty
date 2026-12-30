"""The deduction for mortgage insurance premiums, 26 U.S.C. 163(h)(3)(E)
(Schedule A line 8d)."""
from tenforty.models import Scenario
from tenforty.params.federal import load as load_federal_params
from tenforty.params.status_view import StatusView
from tenforty.rounding import irs_round, irs_round_product


def deduction_allowed(year: int) -> bool:
    return (load_federal_params(year).mortgage_insurance_phaseout_start
            is not None)


def form_1098_premiums(scenario: Scenario) -> float:
    return sum(f.mortgage_insurance_premiums for f in scenario.form1098s)


def stated_premiums(scenario: Scenario) -> float:
    """What the return would use: the itemized block when present, else the
    Form 1098 entries."""
    if scenario.itemized_deductions is not None:
        return scenario.itemized_deductions.mortgage_insurance_premiums
    return form_1098_premiums(scenario)


def deductible_premium(premium: int, agi: float, view: StatusView) -> int:
    """The 2021 worksheet for line 8d. Part of a step of AGI counts as a whole
    one. Multiplying the whole numbers first keeps the product exact."""
    over = max(0, irs_round(agi) - view.mortgage_insurance_phaseout_start)
    steps = -(-over // view.mortgage_insurance_phaseout_step)
    reduction = irs_round_product(
        premium * steps, view.mortgage_insurance_phaseout_rate_per_step)
    return max(0, premium - reduction)


def not_deductible_note(scenario: Scenario) -> str | None:
    """What to tell a filer whose Form 1098 shows premiums in a year that
    allows no deduction. Every 1098 shows them, so this does not refuse."""
    premiums = form_1098_premiums(scenario)
    year = scenario.config.year
    if not premiums or deduction_allowed(year):
        return None
    return (f"Note: the ${premiums:,.2f} of mortgage insurance premiums on "
            f"your Form 1098 is not deductible for tax year {year}, so it was "
            f"not used.")
