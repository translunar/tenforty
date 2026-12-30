"""What tenforty knows about Schedule P (540) lines 7 to 13.

It works out one item itself: the most the depreciation adjustment can be. For
the rest it asks.

The real adjustment is never more than the regular depreciation, because
depreciation for the minimum tax is never below zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING

from tenforty.attestations import CA_MINIMUM_TAX_ITEMS
from tenforty.ca_divergences import DEPRECIATION_ROWS, place_depreciation
from tenforty.forms.depreciation.macrs import method_for
from tenforty.forms.depreciation.resolver import (
    MODE_ASSETS, MODE_ASSETS_OVERRIDDEN, MODE_STATED, mid_quarter_applies, resolve)
from tenforty.models import DivergenceDirection
from tenforty.params import california
from tenforty.rounding import irs_round, irs_round_total

if TYPE_CHECKING:
    from tenforty.models import CA540Return, Scenario

_FIRST_DAY_OF_NEWER_RULE = date(1999, 1, 1)
_BUSINESS_LINE = "3"
INVESTMENT_INTEREST_ROW = "investment-interest-form-4952-ftb-3526-ca-amount-may"


def needs_adjustment(recovery_class: str, placed: date) -> bool:
    """Line 8: property placed in service before 1999 always does, buildings
    included. Later property does only on a method faster than 150% declining
    balance."""
    return (placed < _FIRST_DAY_OF_NEWER_RULE
            or method_for(recovery_class) == "200 DB")


def _depreciation_to_adjust(activity, year: int, mid_quarter: bool,
                            typed_counts: bool) -> int:
    """All the regular depreciation on the property that needs an adjustment.
    ``typed_counts`` is the filer's answer about a typed-in total."""
    resolved = resolve(activity, year, mid_quarter=mid_quarter)
    if resolved.mode == MODE_STATED:
        # The total is not split by asset, so all of it could be.
        return irs_round(resolved.amount) if typed_counts else 0
    if resolved.mode not in (MODE_ASSETS, MODE_ASSETS_OVERRIDDEN):
        return 0
    amounts = [row.amount for row in resolved.per_asset if needs_adjustment(
        row.recovery_class, row.date_placed_in_service)]
    if amounts and resolved.mode == MODE_ASSETS_OVERRIDDEN:
        # The filer's figure is not split by asset, so all of it could be.
        return irs_round(resolved.amount)
    return sum(amounts)


def adjustment_limits(scenario: "Scenario", ca540: "CA540Return",
                      federal_results: Mapping, *, business_excluded: bool,
                      other_adjustment: bool) -> tuple[int, int]:
    """The most lines 8 (businesses) and 11 (rentals, which are passive) can
    be. ``other_adjustment`` is whether anything outside this function raises
    income for the minimum tax."""
    year = scenario.config.year
    mid_quarter = mid_quarter_applies(scenario)

    def total(activities, on_business_line: bool) -> int:
        # Schedule P starts from California's depreciation, so what the filer
        # added to the federal figure counts. Entries the other way don't
        # lower the limit.
        extra = sum(
            d.amount for d in place_depreciation(scenario, ca540).divergences
            if d.catalog_id in DEPRECIATION_ROWS
            and d.direction is DivergenceDirection.SUBTRACTION
            and (d.sch_ca_line.split()[-1] == _BUSINESS_LINE)
            is on_business_line)
        return irs_round(extra) + sum(
            _depreciation_to_adjust(
                a, year, mid_quarter,
                bool(ca540.typed_depreciation_old_or_accelerated))
            for a in activities)

    line_8 = (0 if business_excluded
              else total(scenario.schedule_c_businesses, True))
    line_11 = total(scenario.rental_properties, False)
    if line_8 or other_adjustment:
        # The instructions don't say whether the income test for the rental
        # loss allowance is refigured. If it is, another adjustment can cut
        # the allowed loss A (at most the net loss L). The rentals then add
        # back at most A plus any depreciation D over L: never more than the
        # larger of D and L.
        line_11 = max(line_11, federal_results.get("f8582_net_passive_loss", 0))
    return line_8, line_11


def schedule_c_receipts(scenario: "Scenario") -> int:
    return irs_round_total(
        business.gross_receipts for business in scenario.schedule_c_businesses)


def _asked_about_other_items(scenario: "Scenario",
                             ca540: "CA540Return") -> bool:
    return bool(
        scenario.schedule_k1s or scenario.s_corp_return is not None
        or scenario.schedule_c_businesses or scenario.rental_properties
        or any(d.catalog_id == INVESTMENT_INTEREST_ROW
               for d in ca540.divergences))


def _has_typed_depreciation(scenario: "Scenario",
                            ca540: "CA540Return") -> bool:
    """A depreciation total tenforty can't see behind, unless the filer has
    confirmed that its business is excluded."""
    year = scenario.config.year
    mid_quarter = mid_quarter_applies(scenario)
    activities = [*scenario.rental_properties]
    if not ca540.business_receipts_under_limit:
        activities += scenario.schedule_c_businesses
    return any(
        resolve(a, year, mid_quarter=mid_quarter).mode == MODE_STATED
        for a in activities)


def refuse_minimum_tax_answers(scenario: "Scenario",
                               ca540: "CA540Return") -> None:
    """Raise NotImplementedError when an answer is missing, or says there is
    something only the filer can work out on Schedule P (540). Raise ValueError
    when the receipts answer contradicts Schedule C."""
    limit = california.load(scenario.config.year).amt_business_receipts_limit
    receipts = schedule_c_receipts(scenario)
    if ca540.business_receipts_under_limit and receipts >= limit:
        raise ValueError(
            f"ca540 `business_receipts_under_limit` is true, but the Schedule "
            f"C gross receipts on this return are ${receipts:,}, not less than "
            f"${limit:,}. Correct one of them.")
    if ca540.other_minimum_tax_items:
        raise NotImplementedError(
            "This filer has items for California's alternative minimum tax "
            "that tenforty can't work out. Prepare the California return "
            "outside tenforty, with Schedule P (540). The federal return is "
            "not affected.")
    questions = []
    if (ca540.other_minimum_tax_items is None
            and _asked_about_other_items(scenario, ca540)):
        questions.append(
            f"`ca540.other_minimum_tax_items`: do you have any of the items "
            f"below? \"True\" means this California return can't be prepared "
            f"here.\n{CA_MINIMUM_TAX_ITEMS}")
    if (ca540.typed_depreciation_old_or_accelerated is None
            and _has_typed_depreciation(scenario, ca540)):
        questions.append(
            "`ca540.typed_depreciation_old_or_accelerated`: you typed in "
            "depreciation as a total. Is any of it on property placed in "
            "service before 1999, buildings included, or on a method faster "
            "than 150% declining balance? Straight line is not faster. If "
            "true, tenforty counts the whole total, and stops only if the tax "
            "would then be owed.")
    if questions:
        raise NotImplementedError(
            "Answer true or false, so tenforty can check for California's "
            "alternative minimum tax. The federal return is not affected.\n"
            + "\n".join(questions))
