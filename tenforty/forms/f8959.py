"""Form 8959 — Additional Medicare Tax.

v1 scope: W-2 Medicare wages only. Self-employment income (Part II),
RRTA compensation (Part III), and wages from Form 8919 are not
supported — those lines are emitted as zero. The oracle workbook only
exposes the two summary totals (``F8959_Tax`` = line 18,
``F8959_WH`` = line 24) as named ranges, so every intermediate line is
computed natively here and the two totals are cross-checked against the
oracle with a divergence WARNING on mismatch.

The threshold is the filing status's ``addl_medicare_threshold`` params
column (IRC §3101(b)(2)), read through ``params.for_status(status)``.

Rates: 0.9% additional Medicare tax above the threshold; 1.45% regular
Medicare tax on all Medicare wages (used in the line 21 reconciliation).

``f8959_required`` follows the instructions' "Who Must File". Neither owing the
tax nor having extra withholding is a condition. Line 24 counts as a payment
only on a return that files the form.
"""

import logging

from tenforty.models import Scenario
from tenforty.params.federal import load as load_federal_params
from tenforty.rounding import irs_round

log = logging.getLogger(__name__)

_ADDITIONAL_MEDICARE_RATE = 0.009
_REGULAR_MEDICARE_RATE = 0.0145
# An employer withholds the tax on wages over this, whatever the filing status
# (IRC §3102(f)(1)). It is not adjusted for inflation.
_EMPLOYER_WITHHOLDING_LIMIT = 200_000.0


def compute(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    f1040 = upstream.get("f1040", {})
    threshold = load_federal_params(scenario.config.year).for_status(
        scenario.config.filing_status).addl_medicare_threshold
    medicare_wages = sum(w.medicare_wages for w in scenario.w2s)
    medicare_withheld = sum(w.medicare_tax_withheld for w in scenario.w2s)

    # Part I — wages
    line_1 = medicare_wages
    line_2 = 0.0  # unreported tips (v1: not supported)
    line_3 = 0.0  # 8919 wages (v1: not supported)
    line_4 = line_1 + line_2 + line_3
    line_5 = threshold
    line_6 = max(0.0, line_4 - line_5)
    line_7 = line_6 * _ADDITIONAL_MEDICARE_RATE

    # Part II — self-employment. Line 8 is Schedule SE line 6 net earnings
    # (the additional-Medicare SE base), threaded in via `upstream["sch_se"]`.
    # Absent a Schedule SE (wages-only scenarios, and the workbook path which
    # never receives sch_se) the base defaults to 0 — Part II stays zero,
    # unchanged from the prior wages-only behavior.
    line_8 = upstream.get("sch_se", {}).get(
        "sch_se_line_6_total_net_earnings", 0.0
    )
    line_9 = threshold
    line_10 = line_4
    line_11 = max(0.0, line_9 - line_10)
    line_12 = max(0.0, line_8 - line_11)
    line_13 = line_12 * _ADDITIONAL_MEDICARE_RATE

    # Part III — RRTA (v1: zero)
    line_14 = 0.0
    line_15 = threshold
    line_16 = max(0.0, line_14 - line_15)
    line_17 = line_16 * _ADDITIONAL_MEDICARE_RATE

    # Part IV — total
    line_18 = line_7 + line_13 + line_17

    # Part V — withholding reconciliation
    line_19 = medicare_withheld
    line_20 = line_1
    line_21 = line_20 * _REGULAR_MEDICARE_RATE
    line_22 = max(0.0, line_19 - line_21)
    line_23 = 0.0  # RRTA additional withholding (v1: zero)
    line_24 = line_22 + line_23

    result: dict = {
        **scenario.config.pdf_header(),
        "f8959_required": (
            any(w.medicare_wages > _EMPLOYER_WITHHOLDING_LIMIT
                for w in scenario.w2s)
            or line_4 + max(0.0, line_8) > threshold),
        "f8959_line_1": irs_round(line_1),
        "f8959_line_2": irs_round(line_2),
        "f8959_line_3": irs_round(line_3),
        "f8959_line_4": irs_round(line_4),
        "f8959_line_5": irs_round(line_5),
        "f8959_line_6": irs_round(line_6),
        "f8959_line_7": irs_round(line_7),
        "f8959_line_8": irs_round(line_8),
        "f8959_line_9": irs_round(line_9),
        "f8959_line_10": irs_round(line_10),
        "f8959_line_11": irs_round(line_11),
        "f8959_line_12": irs_round(line_12),
        "f8959_line_13": irs_round(line_13),
        "f8959_line_14": irs_round(line_14),
        "f8959_line_15": irs_round(line_15),
        "f8959_line_16": irs_round(line_16),
        "f8959_line_17": irs_round(line_17),
        "f8959_line_18": irs_round(line_18),
        "f8959_line_19": irs_round(line_19),
        "f8959_line_20": irs_round(line_20),
        "f8959_line_21": irs_round(line_21),
        "f8959_line_22": irs_round(line_22),
        "f8959_line_23": irs_round(line_23),
        "f8959_line_24": irs_round(line_24),
    }

    _cross_check(result, "f8959_line_18", f1040.get("f8959_tax_total"), "F8959_Tax")
    _cross_check(
        result, "f8959_line_24",
        f1040.get("additional_medicare_withheld"), "F8959_WH",
    )
    return result


def warn_of_uncounted_withholding(scenario: Scenario, required: bool) -> None:
    """Say so when Medicare withholding over 1.45% of the wages is left out of
    the payments because Form 8959 is not filed. Up to a dollar for each W-2 is
    taken for rounding."""
    extra = (sum(w.medicare_tax_withheld for w in scenario.w2s)
             - _REGULAR_MEDICARE_RATE
             * sum(w.medicare_wages for w in scenario.w2s))
    if required or extra <= max(1, len(scenario.w2s)):
        return
    log.warning(
        "$%s of Medicare tax withheld is more than 1.45%% of the Medicare "
        "wages, and tenforty has not counted it as a payment, because this "
        "return does not file Form 8959. There are two usual causes. One "
        "employer may have withheld Additional Medicare Tax and split the "
        "wages across several W-2s. Or an employer withheld too much regular "
        "Medicare tax: ask that employer for it first.", f"{extra:,.2f}")


def _cross_check(result: dict, key: str, oracle_value, oracle_name: str) -> None:
    if oracle_value is None:
        return
    oracle_rounded = irs_round(oracle_value)
    if result[key] != oracle_rounded:
        log.warning(
            "Form 8959 %s native compute %s diverges from oracle %s=%s; "
            "keeping native value.",
            key, result[key], oracle_name, oracle_rounded,
        )


