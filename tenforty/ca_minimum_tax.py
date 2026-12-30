"""Refuse a California return that would owe the alternative minimum tax.

tenforty works out Schedule P (540) but does not file it, so a return that owes
the tax cannot be prepared here. The federal return never reaches this check.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from tenforty.forms import f540, sch_p_540
from tenforty.models import FilingStatus
from tenforty.params import california
from tenforty.rounding import irs_round, irs_round_total

if TYPE_CHECKING:
    from tenforty.models import CA540Return, Scenario, TaxReturnConfig
    from tenforty.params.status_view import StatusView

RESULT_KEY = "sch_p_540"
ATTACH_KEY = "sch_p_540_attach_by_hand"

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


# The questions that decide whether a filer under 24 has the lower exemption.
_CHILD_QUESTIONS = {
    "both_parents_deceased":
        "Were both of your parents deceased at the end of the year?",
    "full_time_student": "Were you a full-time student?",
    "earned_over_half_of_support":
        "Did your own earnings pay for more than half of your support?",
}


def _age_at_year_end(birthdate: str, year: int) -> int:
    """Someone born on January 1 counts as a year older at the end of the year
    before ("Certain January 1 Birthdays")."""
    born = date.fromisoformat(birthdate)
    return year - born.year + ((born.month, born.day) == (1, 1))


def _child_questions(config: "TaxReturnConfig", ca540: "CA540Return",
                     status: FilingStatus) -> list[str] | None:
    """None when the lower exemption does not apply. Otherwise the questions
    still unanswered that could rule it out."""
    age = _age_at_year_end(config.birthdate, config.year)
    if age >= 24 or status is FilingStatus.MARRIED_FILING_JOINTLY:
        return None
    ruled_out_by = {"both_parents_deceased": True}
    if age >= 18:
        ruled_out_by["earned_over_half_of_support"] = True
    if age > 18:
        ruled_out_by["full_time_student"] = False
    if any(getattr(ca540, name) is answer
           for name, answer in ruled_out_by.items()):
        return None
    return [name for name in ruled_out_by if getattr(ca540, name) is None]


def _child_refusal(lines: Mapping[str, int], questions: list[str]) -> str:
    rule = (
        f"A child's exemption is limited to a set amount plus their earned "
        f"income, here ${lines['22']:,} (Schedule P (540) line 22). It counts "
        f"wages only.")
    if not questions:
        return f"{_refusal(lines)}\n{rule}"
    asked = "\n".join(f"  - `ca540.{name}`: {_CHILD_QUESTIONS[name]}"
                      for name in questions)
    return (
        f"This filer is under 24, and California's alternative minimum tax "
        f"has a lower exemption for some filers that age. With it, this "
        f"return would owe ${lines['26']:,}; without it, nothing. {rule}\n"
        f"Answer true or false:\n{asked}")


def _owed(lines: Mapping[str, int]) -> str:
    return (
        f"This California return would owe ${lines['26']:,} of alternative "
        f"minimum tax. Its tentative minimum tax is ${lines['24']:,} and its "
        f"regular tax is ${lines['25']:,} (Schedule P (540) lines 24 and 25).")


def _refusal(lines: Mapping[str, int]) -> str:
    added = "; ".join(f"{name}, ${lines[line]:,}"
                      for line, name in _ADDED_BACK if lines[line])
    message = (
        f"{_owed(lines)} tenforty does not file Schedule P. Prepare this California return "
        f"outside tenforty. The federal return is not affected.")
    if added:
        message += f"\nAdded back to taxable income: {added}."
    return message


def _loss_note(lines: Mapping[str, int], params: "StatusView",
               exemption_limit: int | None) -> str:
    """For a return that owes the tax only because of an operating loss."""
    if not lines["16"] or sch_p_540.part_ii_lines(
            lines["21"] - lines["16"], lines["25"], params,
            exemption_limit)["26"]:
        return ""
    return ("\nOnly the operating loss makes the tax owed. This assumes there "
            "is no loss carryover for the minimum tax (line 20). If you have "
            "one, the tax may not be owed.")


def _attach_note(lines: Mapping[str, int],
                 child_questions: list[str] | None) -> str | None:
    """Who Must File: line 21 is more than line 22, with an entry on line 4 or
    lines 7 to 13. The other reasons cannot apply here: a return that owes the
    tax is refused, and tenforty takes at most two credits, neither of them in
    Part III Section A1, A2 or C."""
    if lines["21"] <= lines["22"] or not lines["4"]:
        return None
    listed = "\n".join(f"  Line {n}: {amount:,}"
                       for n, amount in lines.items() if amount)
    note = (
        f"Schedule P (540) must be attached to this California return, and "
        f"tenforty does not produce it. No alternative minimum tax is owed. "
        f"The schedule is required because line 21 is more than line 22 and "
        f"there is home equity interest on line 4. Prepare it by hand and "
        f"attach it. Lines not listed are zero; Part III (credits) is not "
        f"worked out here.\n{listed}")
    if child_questions is not None:
        note += ("\n  Line 22 is the lower exemption for some filers under "
                 "24. It counts wages only as earned income.")
        if child_questions:
            answers = " and ".join(f"`ca540.{q}`" for q in child_questions)
            note += f" To check that it applies, answer {answers}."
    return note


def notes(ca_results: Mapping) -> list[str]:
    """What the filer must prepare by hand and attach."""
    return list(ca_results.get(ATTACH_KEY, ()))


def _business_income(scenario: "Scenario", ca_results: Mapping,
                     federal_results: Mapping) -> int:
    """The business income line 17 can be sure of: Schedule C profit, with its
    Schedule CA line 3 adjustments, less the self-employed deductions. A K-1 or
    rental may be a business too, but tenforty can't tell, so it is left out."""
    if not scenario.schedule_c_businesses:
        return 0
    adjustment = "sch_ca_line_part_i_b_3_"
    return max(0, irs_round(
        (federal_results.get("sch_1_line_3_business_income") or 0)
        - (ca_results.get(f"{adjustment}subtractions") or 0)
        + (ca_results.get(f"{adjustment}additions") or 0)
        - (federal_results.get("sch_1_line_15_se_tax") or 0)
        - (federal_results.get("sch_1_line_17_se_health") or 0)))


@dataclass(frozen=True)
class _Outcome:
    lines: dict[str, int]
    # None when the lower exemption for children does not apply.
    child_questions: list[str] | None
    # Worksheet line 9, when the lower exemption applies.
    exemption_limit: int | None = None
    # The tax is owed only with the lower exemption.
    child_decides: bool = False

    @property
    def owed(self) -> bool:
        return bool(self.lines["26"])


def _work_out(scenario: "Scenario", ca540: "CA540Return", ca_results: Mapping,
              params: "StatusView", excluded: int) -> _Outcome:
    config = scenario.config
    lines = sch_p_540.compute(
        ca_results, ca540, params, itemized=_itemized(
            ca_results, ca540, config.year, config.filing_status),
        excluded_business_income=excluded)
    questions = _child_questions(config, ca540, params.status)
    if questions is None or lines["26"]:
        return _Outcome(lines, questions)
    limit = params.amt_child_exemption_base + irs_round_total(
        w2.wages for w2 in scenario.w2s)
    lines.update(sch_p_540.part_ii_lines(
        lines["21"], lines["25"], params, limit))
    return _Outcome(lines, questions, limit, bool(lines["26"]))


def check(scenario: "Scenario", ca540: "CA540Return", ca_results: Mapping,
          federal_results: Mapping) -> dict:
    """Schedule P's lines, under ``RESULT_KEY``, and under ``ATTACH_KEY`` a
    note when the schedule must be attached. Raises NotImplementedError
    when the tax would be owed."""
    config = scenario.config
    params = california.load(config.year).for_status(config.filing_status)
    limit = params.amt_business_receipts_limit
    receipts = irs_round_total(
        business.gross_receipts for business in scenario.schedule_c_businesses)
    under_limit = ca540.business_receipts_under_limit
    if receipts >= limit:
        if under_limit:
            raise ValueError(
                f"ca540 `business_receipts_under_limit` is true, but the "
                f"Schedule C gross receipts on this return are "
                f"${receipts:,}, not less than ${limit:,}. Correct one of "
                f"them.")
        under_limit = False

    income = _business_income(scenario, ca_results, federal_results)
    outcome = _work_out(
        scenario, ca540, ca_results, params, income if under_limit else 0)
    lines = outcome.lines
    if not outcome.owed:
        note = _attach_note(lines, outcome.child_questions)
        return {RESULT_KEY: lines, **({ATTACH_KEY: (note,)} if note else {})}

    if under_limit is None and income and not _work_out(
            scenario, ca540, ca_results, params, income).owed:
        raise NotImplementedError(
            f"{_owed(lines)} A small business can be left out of that tax, "
            f"and then this return would owe none. Answer true or false in "
            f"`ca540.business_receipts_under_limit`: were gross receipts "
            f"(sales, less returns) from all your businesses together, with "
            f"your share of any partnership or S corporation, less than "
            f"${limit:,}? The limit is the same on a joint return.")
    message = (_child_refusal(lines, outcome.child_questions)
               if outcome.child_decides else _refusal(lines))
    message += _loss_note(lines, params, outcome.exemption_limit)
    has_business = (scenario.schedule_c_businesses or scenario.schedule_k1s
                    or scenario.rental_properties)
    if has_business and under_limit is not False:
        message += (
            f"\nThe real tax may be lower. Schedule P leaves out business "
            f"income (line 17) when gross receipts from all your businesses "
            f"are less than ${limit:,}. Of that income, tenforty can count "
            f"only Schedule C profit, here ${income:,}.")
    raise NotImplementedError(message)
