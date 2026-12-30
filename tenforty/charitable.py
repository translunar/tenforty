"""Limits on gifts to charity as a share of AGI, 26 U.S.C. 170(b)(1) and IRS
Publication 526, "Limits on Deductions"."""
from dataclasses import dataclass
from typing import Mapping

from tenforty import years
from tenforty.attestations import enforce_named_refusal
from tenforty.models import Scenario
from tenforty.params.federal import FederalParams
from tenforty.rounding import irs_round, irs_round_product

# The lowest limit on any kind of gift (Publication 526: at or below this, the
# limits "don't apply to you"). 26 U.S.C. 170(b)(1)(D)(i).
_LOWEST_LIMIT_PCT = 0.20


@dataclass(frozen=True)
class DeductibleGifts:
    amount: int
    carryforward: int = 0
    # The gifts deducted under the 2021 election, when it raises the limit.
    elected: int = 0

    def result_keys(self) -> dict[str, int]:
        keys = {"charitable_carryforward": self.carryforward,
                "qualified_contributions_elected": self.elected}
        return {key: value for key, value in keys.items() if value}


def deductible_gifts(
    scenario: Scenario, params: FederalParams, agi: float,
    itemizing_could_win_with,
) -> DeductibleGifts:
    """The deductible part of ``charitable_contributions``, before any floor.

    ``itemizing_could_win_with(gifts)`` says whether a Schedule A with that
    much in gifts would be used. Where it would not, nothing is asked: the
    answer cannot change the return."""
    stated = scenario.itemized_deductions.charitable_contributions
    gifts = irs_round(stated)
    base = max(0, irs_round(agi))
    matters = itemizing_could_win_with(min(gifts, base))
    all_cash = scenario.charitable_gifts_all_cash_to_public_charities
    if stated > round(base * _LOWEST_LIMIT_PCT, 2) and all_cash is not True:
        if matters:
            enforce_named_refusal(
                "charitable_gift_kinds_unanswered" if all_cash is None
                else "charitable_gifts_not_all_cash",
                {"sch_a": {"gifts_over_lowest_limit": [stated]}})
        return DeductibleGifts(gifts)

    limit = irs_round_product(base, params.charitable_cash_agi_limit_pct)
    if gifts <= limit:
        return DeductibleGifts(gifts)
    elects = scenario.elects_2021_qualified_charitable_contributions
    if params.year == years.QUALIFIED_CONTRIBUTIONS_YEAR:
        if elects is None and matters:
            enforce_named_refusal(
                "charitable_2021_election_unanswered",
                {"sch_a": {"gifts_election_would_change": [(gifts, limit)]}})
        if elects:
            limit = base
    amount = min(gifts, limit)
    return DeductibleGifts(
        amount, carryforward=gifts - amount, elected=amount if elects else 0)


def ask_about_gifts_for_california(
        scenario: Scenario, federal_agi: float, additions: float) -> None:
    """Ask what kind of gifts these were when a California return deducts
    them and the federal one may not, so nobody has asked. ``additions`` are
    the gifts only California counts. The caller knows itemizing wins."""
    stated = scenario.itemized_deductions.charitable_contributions
    all_cash = scenario.charitable_gifts_all_cash_to_public_charities
    lowest = round(max(0, irs_round(federal_agi)) * _LOWEST_LIMIT_PCT, 2)
    if stated > 0 and stated + additions > lowest and all_cash is not True:
        enforce_named_refusal(
            "california_gift_kinds_unanswered" if all_cash is None
            else "california_gifts_not_all_cash",
            {"sch_ca": {"gifts_over_lowest_limit": [stated + additions]}})


def notes(results: Mapping) -> list[str]:
    """What the filer must know or do that no printed form says."""
    out = []
    if elected := results.get("qualified_contributions_elected"):
        out.append(
            f"*** BEFORE YOU MAIL THIS RETURN: on Schedule A, line 11, write "
            f"{elected} by hand on the dotted line next to the amount box. "
            f"That is how you make the 2021 election to deduct cash gifts "
            f"above 60% of your income. The form has no box for it, so "
            f"tenforty cannot print it. ***")
    if carried := results.get("charitable_carryforward"):
        out.append(
            f"${carried:,} of your charitable gifts is over this year's "
            f"limit. It carries to later years, for up to five years. Keep "
            f"this figure: tenforty does not carry it forward for you.")
    return out


def california_notes(ca_results: Mapping) -> list[str]:
    """The same, for the California return."""
    carried = ca_results.get("ca_charitable_carryover")
    return [] if not carried else [
        f"California: ${carried:,} of your charitable gifts is over this "
        f"year's California limit. It carries to later California returns, for "
        f"up to five years, and can differ from the federal amount. Keep this "
        f"figure: tenforty does not carry it forward for you."]
