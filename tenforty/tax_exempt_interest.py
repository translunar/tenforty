"""The return's tax-exempt interest: Form 1040 line 2a.

One total, read by every consumer: Form 1040 line 2a, the Schedule CA (540)
line 2a memo cell, the EIC investment income test, Form 8962 modified AGI and
the California municipal-interest check. The 1099s are the only place it is
entered.
"""

from tenforty.models import Scenario
from tenforty.rounding import irs_round


def tax_exempt_interest_total(scenario: Scenario) -> int:
    """Form 1099-INT box 8 plus Form 1099-DIV exempt-interest dividends (Form
    1040 instructions, line 2a)."""
    return irs_round(
        sum(f.tax_exempt_interest for f in scenario.form1099_int)
        + sum(f.exempt_interest_dividends for f in scenario.form1099_div))
