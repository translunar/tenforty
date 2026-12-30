"""Schedule B — Interest and Ordinary Dividends.

Native-Python compute: sums 1099-INT and 1099-DIV entries from the
scenario and returns PDF-ready result keys.

v1 scope: Parts I and II, and from 2026 the two "No" answers in Part III.
A "yes" to ``has_foreign_accounts``, or from 2026 to ``has_foreign_trust``,
fails at scenario load. Part III / FinCEN 114 (FBAR) support is tracked as a
follow-up.

Overflow of the paper's row caps (14 interest rows; 16 dividend rows in
2021, 15 from 2022) raises immediately
(the PDF cannot physically represent more rows on one page, and
multi-page Sch B emission is deferred). The row caps are sourced from
the mapping module so they stay in sync with the PDF geometry.
"""

from tenforty import years
from tenforty.mappings.pdf_sch_b import dividend_max_rows, interest_max_rows
from tenforty.models import K1FanoutData, Scenario
from tenforty.rounding import irs_round, irs_round_total


def _rows(payers: list[tuple[str, float]]) -> list[dict]:
    return [{"payer": payer, "amount": irs_round(amount)}
            for payer, amount in payers]


def _total(payers: list[tuple[str, float]], year: int) -> int:
    """Before 2026, the sum of the rounded rows. From 2026, the cents are added
    and only the total is rounded, as on Form 1040, so the printed rows can
    differ from their total by a dollar or more."""
    if year >= years.ROUND_ONLY_TOTALS_FIRST_YEAR:
        return irs_round_total(amount for _, amount in payers)
    return sum(irs_round(amount) for _, amount in payers)


def _part_iii(scenario: Scenario) -> dict[str, bool]:
    """The "No" boxes on lines 7a and 8, from 2026. A box is ticked only for
    an answer the filer gave."""
    config = scenario.config
    if config.year < years.FOREIGN_TRUST_QUESTION_FIRST_YEAR:
        return {}
    return {"foreign_accounts_no": config.has_foreign_accounts is False,
            "foreign_trust_no": config.has_foreign_trust is False}


def compute(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    interest_payers = [
        (e.payer, e.interest)
        for e in scenario.form1099_int
    ]
    dividend_payers = [
        (e.payer, e.ordinary_dividends)
        for e in scenario.form1099_div
    ]

    fanout = upstream.get("k1_fanout") or K1FanoutData.empty()
    for pa in fanout.sch_b_interest_additions:
        interest_payers.append((pa.payer, pa.amount))
    for pa in fanout.sch_b_dividend_additions:
        dividend_payers.append((pa.payer, pa.amount))

    year = scenario.config.year
    interest_rows = interest_max_rows(year)
    dividend_rows = dividend_max_rows(year)
    if len(interest_payers) > interest_rows:
        raise NotImplementedError(
            f"Schedule B has {len(interest_payers)} 1099-INT payers; the "
            f"{year} PDF holds {interest_rows} rows per page and multi-page "
            "Sch B emission is not supported in tenforty v1."
        )
    if len(dividend_payers) > dividend_rows:
        raise NotImplementedError(
            f"Schedule B has {len(dividend_payers)} 1099-DIV payers; the "
            f"{year} PDF holds {dividend_rows} rows per page and multi-page "
            "Sch B emission is not supported in tenforty v1."
        )

    total_interest = _total(interest_payers, year)
    total_dividends = _total(dividend_payers, year)

    return {
        **scenario.config.pdf_header(),
        "interest_payers": _rows(interest_payers),
        "total_interest": total_interest,
        "excludable_savings_bond": 0,
        "taxable_interest": total_interest,
        "dividend_payers": _rows(dividend_payers),
        "total_ordinary_dividends": total_dividends,
        **_part_iii(scenario),
    }


