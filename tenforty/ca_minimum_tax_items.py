"""What tenforty knows about Schedule P (540) lines 7 to 13.

It works out one item itself: the most the depreciation adjustment can be. The
real adjustment is never more than the regular depreciation, because
depreciation for the minimum tax is never below zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING

from tenforty.ca_divergences import DEPRECIATION_ROWS, place_depreciation
from tenforty.forms.depreciation.macrs import method_for
from tenforty.forms.depreciation.resolver import (
    MODE_ASSETS, MODE_ASSETS_OVERRIDDEN, mid_quarter_applies, resolve)
from tenforty.models import DivergenceDirection
from tenforty.rounding import irs_round

if TYPE_CHECKING:
    from tenforty.models import CA540Return, Scenario

_FIRST_DAY_OF_NEWER_RULE = date(1999, 1, 1)
_BUSINESS_LINE = "3"


def needs_adjustment(recovery_class: str, placed: date) -> bool:
    """Line 8: property placed in service before 1999 always does, buildings
    included. Later property does only on a method faster than 150% declining
    balance."""
    return (placed < _FIRST_DAY_OF_NEWER_RULE
            or method_for(recovery_class) == "200 DB")


def _depreciation_to_adjust(activity, year: int, mid_quarter: bool) -> int:
    """All the regular depreciation on the property that needs an adjustment."""
    resolved = resolve(activity, year, mid_quarter=mid_quarter)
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
            _depreciation_to_adjust(a, year, mid_quarter) for a in activities)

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
