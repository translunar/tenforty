"""A make-believe tax year 2026, for testing 2026 rules before the real 2026
params exist.

NOTHING HERE IS OFFICIAL. Every amount is invented and round on purpose, or
is another year's amount standing in. Use it to test routing, refusals and
which result keys appear; never assert a tax amount computed from it.
"""
import contextlib
import dataclasses
import sys
import types
from unittest import mock

from tenforty import tax_table, years
from tenforty.params.federal import load

# Invented; keyed by number of qualifying children, as the real field is.
EIC_CEILINGS = {0: 30_000, 1: 60_000, 2: 70_000, 3: 80_000}
_NATIVE = ("single", "married_filing_jointly", "head_of_household")
_STAND_IN_YEAR = 2025
_NO_NATIVE_EIC = {
    name: None for name in (
        "eic_credit_pct", "eic_phaseout_pct", "eic_earned_income_amount",
        "eic_max_credit", "eic_phaseout_threshold", "eic_completed_phaseout",
        "eic_investment_income_limit", "eic_min_earned_income",
        "eic_min_age", "eic_max_age")}


@contextlib.contextmanager
def synthetic_2026(**param_overrides):
    """Declare 2026 as a compute-only federal year with invented params."""
    params = dataclasses.replace(load(_STAND_IN_YEAR), **{
        "year": 2026, "eic_income_ceiling": EIC_CEILINGS,
        **_NO_NATIVE_EIC, **param_overrides})
    module = types.ModuleType("tenforty.params.federal.y2026")
    module.PARAMS = params
    real_table = tax_table.load_table

    def table(jurisdiction, year):
        return real_table(jurisdiction,
                          _STAND_IN_YEAR if year == 2026 else year)

    with (mock.patch.object(years, "FEDERAL_COMPUTE_ONLY_YEARS", (2026,)),
          mock.patch.dict(years.NATIVE_SPINE_STATUSES, {2026: _NATIVE}),
          mock.patch.dict(years.NATIVE_EIC_STATUSES, {2026: ()}),
          mock.patch.dict(sys.modules, {module.__name__: module}),
          mock.patch.object(tax_table, "load_table", table)):
        yield params
