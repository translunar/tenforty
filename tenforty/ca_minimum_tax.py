"""Refuse a California return that would owe the alternative minimum tax.

tenforty works out Schedule P (540) but does not file it, so a return that owes
the tax cannot be prepared here. The federal return never reaches this check.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from tenforty.forms import f540, sch_p_540
from tenforty.params import california

if TYPE_CHECKING:
    from tenforty.models import CA540Return, Scenario

RESULT_KEY = "sch_p_540"

_ADDED_BACK = (
    ("1", "the standard deduction"),
    ("2", "medical expenses"),
    ("3", "property taxes"),
    ("4", "home equity interest"),
    ("5", "miscellaneous deductions"),
    ("16", "operating loss"),
)


def _itemized(ca_results: Mapping, ca540: "CA540Return", year: int,
              filing_status) -> bool:
    """Whether Form 540 line 18 is the itemized deduction."""
    if ca540.spouse_itemizes is not None:
        return ca540.spouse_itemizes
    return ((ca_results.get("ca_itemized_total") or 0)
            > f540.compute_standard_deduction(year, filing_status))


def _refusal(lines: Mapping[str, int]) -> str:
    added = "; ".join(f"{name}, ${lines[line]:,}"
                      for line, name in _ADDED_BACK if lines[line])
    message = (
        f"This California return would owe ${lines['26']:,} of alternative "
        f"minimum tax. Its tentative minimum tax is ${lines['24']:,} and its "
        f"regular tax is ${lines['25']:,} (Schedule P (540) lines 24 and 25). "
        f"tenforty does not file Schedule P. Prepare this California return "
        f"outside tenforty. The federal return is not affected.")
    if added:
        message += f"\nAdded back to taxable income: {added}."
    return message


def check(scenario: "Scenario", ca540: "CA540Return",
          ca_results: Mapping) -> dict[str, dict[str, int]]:
    """Schedule P's lines, under ``RESULT_KEY``. Raises NotImplementedError
    when the tax would be owed."""
    config = scenario.config
    params = california.load(config.year).for_status(config.filing_status)
    lines = sch_p_540.compute(
        ca_results, ca540, params, itemized=_itemized(
            ca_results, ca540, config.year, config.filing_status))
    if lines["26"]:
        message = _refusal(lines)
        if lines["16"] and not sch_p_540.part_ii_lines(
                lines["21"] - lines["16"], lines["25"],
                params)["26"]:
            message += (
                "\nOnly the operating loss makes the tax owed. This assumes "
                "there is no loss carryover for the minimum tax (line 20). "
                "If you have one, the tax may not be owed.")
        raise NotImplementedError(message)
    return {RESULT_KEY: lines}
