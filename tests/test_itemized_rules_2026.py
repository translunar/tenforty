"""The 2026 rules for charitable gifts and for limiting itemized deductions.

Each rule is switched on over tax year 2025 with invented params. No amount
here is an official figure for any year.
"""
import contextlib
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.forms import sch_a, sch_ca
from tenforty.models import FilingStatus, ItemizedDeductions, Scenario
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.federal import load
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import (
    _battery_config, _w2, build_itemizer_with_w2_state_tax,
)
from tests.helpers import SPREADSHEETS_DIR, scope_out_attestation_defaults

YEAR = 2025
STATUSES = tuple(s.value for s in FilingStatus)
FLOOR = {"charitable_agi_floor_pct": 0.01,
         "charitable_cash_agi_limit_pct": 0.50}


@contextlib.contextmanager
def _params(**fields):
    with mock.patch(f"tenforty.params.federal.y{YEAR}.PARAMS",
                    dataclasses.replace(load(YEAR), **fields)):
        yield


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _load(self, wages=50_000.0, status="single", year=YEAR, config=None,
              **body):
        """A wage return, written as YAML and loaded. No tax is withheld for
        a state, so Schedule A holds only what ``body`` states."""
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump({
            "config": {
                "year": year, "filing_status": status,
                "birthdate": "1985-03-01", "state": "CA",
                **scope_out_attestation_defaults(), **(config or {})},
            "w2s": [{
                "employer": "Example Employer", "wages": wages,
                "federal_tax_withheld": 6_000.0, "ss_wages": wages,
                "ss_tax_withheld": round(wages * 0.062, 2),
                "medicare_wages": wages,
                "medicare_tax_withheld": round(wages * 0.0145, 2)}],
            **body}))
        return load_scenario(path)


def _schedule_a(gifts, agi, **itemized):
    scenario = Scenario(
        config=_battery_config(YEAR), w2s=[],
        itemized_deductions=ItemizedDeductions(
            charitable_contributions=gifts, **itemized))
    return sch_a.compute(scenario, {"f1040": {"agi": agi, "magi": agi}})


class GiftFloorTests(_TestCase):

    def test_only_gifts_above_the_floor_count(self):
        for gifts, agi, deductible in (
                (499, 50_000, 0), (500, 50_000, 0), (501, 50_000, 1),
                (25_000, 50_000, 24_500), (0, 0, 0), (0, -5_000, 0)):
            with self.subTest(gifts=gifts, agi=agi):
                other = _schedule_a(0.0, agi, mortgage_interest=7_000.0)
                with _params(**FLOOR):
                    result = _schedule_a(
                        float(gifts), agi, mortgage_interest=7_000.0)
                self.assertGreaterEqual(other["schedule_a_total"], 7_000)
                self.assertEqual(
                    result["schedule_a_total"],
                    other["schedule_a_total"] + deductible)

    def test_gifts_over_the_limit_refuse(self):
        with _params(**FLOOR):
            for gifts, agi in ((25_000.01, 50_000), (25_001.0, 50_000),
                               (1.0, 0), (1.0, -5_000)):
                with self.subTest(gifts=gifts, agi=agi):
                    with self.assertRaisesRegex(
                            NotImplementedError, "carry"):
                        _schedule_a(gifts, agi)

    def test_the_refusal_fires_from_a_loaded_return(self):
        with _params(**FLOOR):
            self.orch.compute_federal(self._load(
                itemized_deductions={"charitable_contributions": 25_000.0}))
            with self.assertRaises(NotImplementedError) as ctx:
                self.orch.compute_federal(self._load(
                    itemized_deductions={
                        "charitable_contributions": 25_001.0}))
        for words in ("25,001", "25,000", "carry", "another way"):
            with self.subTest(words=words):
                self.assertIn(words, str(ctx.exception))

    def test_the_refusal_covers_a_standard_deduction_filer(self):
        # Gifts of 501 over a limit of 500 are far below the standard
        # deduction, but the unused dollar still carries to later years.
        with _params(charitable_agi_floor_pct=0.001,
                     charitable_cash_agi_limit_pct=0.01):
            with self.assertRaisesRegex(NotImplementedError, "carry"):
                self.orch.compute_federal(self._load(
                    itemized_deductions={"charitable_contributions": 501.0}))

    def test_the_whole_return_uses_the_reduced_gifts(self):
        gifts = {"charitable_contributions": 20_000.0}
        with _params(**FLOOR):
            result = self.orch.compute_federal(
                self._load(itemized_deductions=gifts))
        self.assertEqual(result["schedule_a_total"], 19_500)
        self.assertEqual(result["total_deductions"], 19_500)
        self.assertEqual(result["taxable_income"], 30_500)

    def test_schedule_a_prints_on_the_reduced_total(self):
        # The floor takes this filer just below the standard deduction.
        std = load(YEAR).standard_deduction["single"]
        upstream = {"f1040": {"agi": 50_000, "magi": 50_000}}
        for gifts, prints in ((std + 500, False), (std + 501, True)):
            scenario = self._load(itemized_deductions={
                "charitable_contributions": float(gifts)})
            with self.subTest(gifts=gifts), _params(**FLOOR):
                self.assertIs(
                    self.orch._should_emit_sch_a(scenario, upstream), prints)

    def test_a_floor_year_has_no_lines_from_the_earlier_form(self):
        keys = {"sch_a_line_14_charity_total", "sch_a_line_17_total"}
        self.assertLessEqual(keys, set(_schedule_a(600.0, 50_000)))
        with _params(**FLOOR):
            self.assertEqual(
                keys & set(_schedule_a(600.0, 50_000)), set())


class GiftFloorEarlierYearsTests(_TestCase):

    def test_no_earlier_year_has_a_floor_or_applies_the_limit(self):
        # Applying the limit to these years is issue 50.
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.assertEqual(load(year).charitable_agi_floor_pct, 0.0)
                result = self.orch.compute_federal(self._load(
                    year=year, itemized_deductions={
                        "charitable_contributions": 45_000.0}))
                self.assertEqual(result["schedule_a_total"], 45_000)

    def test_the_total_is_line_17(self):
        for year in years.FEDERAL_YEARS:
            scenario = build_itemizer_with_w2_state_tax(year)
            agi = {"f1040": {"agi": 90_000, "magi": 90_000}}
            with self.subTest(year=year):
                result = sch_a.compute(scenario, agi)
                self.assertGreater(result["schedule_a_total"], 0)
                self.assertEqual(result["schedule_a_total"],
                                 result["sch_a_line_17_total"])


class CaliforniaTests(_TestCase):

    def test_part_ii_refuses_a_schedule_a_from_a_floor_year(self):
        # California's 2026 rules are not built. Part II reads the 2021-2025
        # form's lines, so it must stop rather than use a changed form.
        with _params(**FLOOR):
            result = _schedule_a(600.0, 50_000)
        with self.assertRaisesRegex(ValueError, "does not foot at line 14"):
            sch_ca.compute_part_ii_itemized(result)


if __name__ == "__main__":
    unittest.main()
