"""Schedule P (540) Parts I and II: California's alternative minimum tax.

tenforty works these lines out to find returns that owe the tax. It does not
print the schedule, and Part III (credits) is not worked out.

Line numbers and rules are the same on the 2021-2025 forms. Each line is
rounded to whole dollars, half up.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from tenforty.models import DivergenceDirection, FilingStatus
from tenforty.rounding import irs_round, irs_round_product

if TYPE_CHECKING:
    from tenforty.models import CA540Return
    from tenforty.params.status_view import StatusView

# Interest on a home loan not used to buy, build or improve the home. The
# other line 8a rows are for loans that were, so they are not added back.
HOME_EQUITY_ROW = "100k-hel-interest-suspended-federally-unless-used-for"
# Entered on line 6 column C, which the line 3 formula leaves out. Its list
# names foreign real property taxes, so it is counted.
FOREIGN_PROPERTY_TAX_ROW = "foreign-property-tax-suspended-federally-ca-allows"
_OPERATING_LOSS_LINES = ("9b1", "9b2", "9b3")


def _entered(ca540: "CA540Return", direction: DivergenceDirection,
             wanted) -> int:
    return irs_round(sum(d.amount for d in ca540.divergences
                         if d.direction is direction and wanted(d)))


def exemption(amti: int, params: "StatusView") -> int:
    """Line 22: the Exemption Worksheet, lines 1 to 6."""
    if amti >= params.amt_exemption_gone_at:
        return 0
    over = max(0, amti - params.amt_exemption_reduction_start)
    return max(0, params.amt_exemption - irs_round_product(
        over, params.amt_exemption_reduction_rate))


def part_ii_lines(amti: int, regular_tax: int, params: "StatusView",
                  exemption_limit: int | None = None) -> dict[str, int]:
    """Lines 22, 23, 24 and 26, from lines 21 and 25. ``exemption_limit`` is
    worksheet line 9, for a child under 24."""
    line_22 = exemption(amti, params)
    if exemption_limit is not None:
        line_22 = min(line_22, exemption_limit)
    line_23 = max(0, amti - line_22)
    line_24 = irs_round_product(line_23, params.amt_rate)
    return {"22": line_22, "23": line_23, "24": line_24,
            "26": max(0, line_24 - regular_tax)}


def compute(ca_results: Mapping, ca540: "CA540Return",
            params: "StatusView", *, itemized: bool,
            depreciation: int = 0, passive_activities: int = 0,
            excluded_business_income: int = 0) -> dict[str, int]:
    """Lines 1 to 26, keyed by line number. Line 26 is the tax owed.

    ``ca_results`` holds the finished Schedule CA and Form 540 amounts.
    ``itemized`` is whether Form 540 line 18 is the itemized deduction.
    ``depreciation`` and ``passive_activities`` are lines 8 and 11.
    ``excluded_business_income`` is what line 17 takes out, as a positive
    amount.
    """
    def part_ii(line: str) -> int:
        return ca_results.get(f"sch_ca_line_part_ii_{line}") or 0

    lines = dict.fromkeys((str(n) for n in range(1, 27)), 0)
    deduction = ca_results["f540_deduction"]
    if itemized:
        lines["2"] = min(part_ii("4_col_a"), irs_round_product(
            max(0, ca_results["f540_federal_agi"]),
            params.amt_medical_agi_rate))
        lines["3"] = (
            part_ii("5b_col_a") + part_ii("5c_col_a")
            + part_ii("6_col_a") - part_ii("6_subtractions")
            + _entered(ca540, DivergenceDirection.ADDITION,
                       lambda d: d.catalog_id == FOREIGN_PROPERTY_TAX_ROW))
        lines["4"] = _entered(ca540, DivergenceDirection.ADDITION,
                              lambda d: d.catalog_id == HOME_EQUITY_ROW)
        lines["5"] = part_ii("25")
        lines["18"] = part_ii("29") - part_ii("28")
    else:
        lines["1"] = deduction
    lines["8"], lines["11"] = depreciation, passive_activities
    lines["14"] = sum(lines[str(n)] for n in range(1, 14))
    # Form 540 line 19 stops at zero; Schedule P wants the loss.
    lines["15"] = (ca_results["f540_taxable_income"]
                   or ca_results["f540_ca_agi"] - deduction)
    lines["16"] = _entered(
        ca540, DivergenceDirection.SUBTRACTION,
        lambda d: d.sch_ca_line.split()[-1] in _OPERATING_LOSS_LINES)
    lines["17"] = -excluded_business_income
    lines["19"] = sum(lines[str(n)] for n in range(14, 19))
    amti = lines["19"] - lines["20"]
    if params.status is FilingStatus.MARRIED_FILING_SEPARATELY:
        # The Line 21 worksheet, for a separate filer over this income.
        over = max(0, amti - params.amt_exemption_gone_at)
        amti += min(
            irs_round_product(over, params.amt_exemption_reduction_rate),
            params.amt_exemption)
    lines["21"] = amti
    lines["25"] = ca_results["f540_ca_tax"]
    lines.update(part_ii_lines(amti, lines["25"], params))
    return lines
