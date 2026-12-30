"""Tax year 2026 and the Earned Income Credit: decline it, or be refused.

The 2026 credit needs Schedule 3-A, which tenforty does not support. A return
that may qualify refuses unless the filer states `declines_eic: true`, which
checks Form 1040 line 27c. The year is synthetic (tests/synthetic_year_2026):
no amount here is official, and no tax amount is asserted.
"""
import ast
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.models import FilingStatus, ScheduleCBusiness, Scenario
from tenforty.orchestrator import (
    _EIC_NOT_MODELED,
    DEPENDENTS_REFUSAL,
    ReturnOrchestrator,
    eic_possible,
    refuse_caleitc_not_modeled,
)
from tenforty.params.federal import load as load_federal
from tenforty.scenario import load_scenario
from tests.fixtures.eic_battery import favorable_eligibility
from tests.fixtures.spine_battery import _battery_config, _w2
from tests.helpers import (
    REPO_ROOT, SPREADSHEETS_DIR, scope_out_attestation_defaults,
)
from tests.synthetic_year_2026 import EIC_CEILINGS, synthetic_2026
from tests.test_eic_routing import HOH_EIC_REFUSAL

PREFIX = "eic_2026_schedule_3a_not_modeled: "
SINGLE, MFJ, MFS, HOH = (
    FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD)
LOW_WAGES = 10_000.0


class _WorkbookRouted(Exception):
    """Raised by the patched workbook path: the return left the spine."""


def _scenario(year=2026, status=SINGLE, wages=LOW_WAGES, declines=None,
              dependents=(), **fields) -> Scenario:
    config = _battery_config(year, status, dependents=list(dependents))
    config.declines_eic = declines
    return Scenario(
        config=config,
        w2s=[_w2(year, "Synthetic Employer G", wages, 0.0,
                 owner="taxpayer" if status is MFJ else None)]
        if wages else [], **fields)


def _write_yaml(tmp: Path, *, year, wages=LOW_WAGES, **config) -> Path:
    data = {
        "config": {
            "year": year, "filing_status": "single",
            "birthdate": "1985-03-01", "state": "CA",
            "first_name": "Example", "last_name": "Filer",
            "ssn": "000-00-0000",
            **scope_out_attestation_defaults(),
            "prior_year_itemized": False,
            **({"has_foreign_trust": False} if year >= 2026 else {}),
            **config},
        "w2s": [{
            "employer": "Synthetic Employer G", "wages": wages,
            "federal_tax_withheld": 0.0, "ss_wages": wages,
            "ss_tax_withheld": 620.0, "medicare_wages": wages,
            "medicare_tax_withheld": 145.0}],
    }
    path = tmp / "scenario.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")
        patcher = mock.patch.object(
            ReturnOrchestrator, "_compute_1040_via_workbook",
            side_effect=_WorkbookRouted)
        self.workbook = patcher.start()
        self.addCleanup(patcher.stop)

    def _refusal(self, scenario) -> str:
        self.assertTrue(eic_possible(scenario))
        with self.assertRaises(NotImplementedError) as ctx:
            self.orch.compute_federal(scenario)
        self.workbook.assert_not_called()
        return str(ctx.exception)

    def _computes(self, scenario) -> dict:
        result = self.orch.compute_federal(scenario)
        self.workbook.assert_not_called()
        return result


class _Synthetic2026(_TestCase):

    def setUp(self):
        super().setUp()
        year = synthetic_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)


class RefusesTests(_Synthetic2026):

    def test_a_loaded_return_refuses(self):
        scenario = load_scenario(_write_yaml(self.tmp, year=2026))
        self.assertTrue(self._refusal(scenario).startswith(PREFIX))

    def test_unanswered_and_false_refuse(self):
        for status in (SINGLE, MFJ):
            for answer in (None, False):
                with self.subTest(status=status.value, answer=answer):
                    self.assertTrue(self._refusal(_scenario(
                        status=status, declines=answer)).startswith(PREFIX))

    def test_only_a_real_true_declines(self):
        # A scenario built in code skips the loader's type check.
        for answer in ("true", 1):
            with self.subTest(answer=answer):
                self.assertTrue(self._refusal(
                    _scenario(declines=answer)).startswith(PREFIX))

    def test_schedule_c_income_alone_refuses(self):
        business = ScheduleCBusiness(description="Example Route",
                                     gross_receipts=10_000.0)
        self.assertTrue(self._refusal(_scenario(
            wages=0.0, schedule_c_businesses=[business])).startswith(PREFIX))

    def test_the_emit_chokepoint_refuses_too(self):
        with self.assertRaises(NotImplementedError) as ctx:
            self.orch.emit_pdfs(_scenario(), {}, self.tmp / "out")
        self.assertTrue(str(ctx.exception).startswith(PREFIX))

    def test_the_message_says_everything_the_filer_needs(self):
        message = self._refusal(_scenario())
        for words in ("Schedule 3-A", "is not final",
                      "deliberately broad", "may not qualify",
                      "wait until tenforty supports Schedule 3-A",
                      "declines_eic: true", "line 27c",
                      "do not want the credit",
                      "know that you do not qualify",
                      "may give up money you are owed"):
            with self.subTest(words=words):
                self.assertIn(words, message)

    def test_the_message_promises_nothing_about_a_later_claim(self):
        message = self._refusal(_scenario()).lower()
        for words in ("amend", "later year", "claim it later"):
            with self.subTest(words=words):
                self.assertNotIn(words, message)


class EarlierRefusalsStillApplyTests(_Synthetic2026):

    def test_head_of_household_names_the_child_candidate(self):
        for answer in (None, False, True):
            with self.subTest(answer=answer):
                self.assertEqual(
                    self._refusal(_scenario(status=HOH, declines=answer)),
                    HOH_EIC_REFUSAL)

    def test_dependents_refuse_when_declined(self):
        self.assertTrue(self._refusal(_scenario(
            declines=True, dependents=["Example Child"])).startswith(
                DEPENDENTS_REFUSAL.split("{", 1)[0]))


class DeclinedTests(_Synthetic2026):

    def test_a_declined_return_computes_natively_with_no_credit(self):
        for status in (SINGLE, MFJ):
            with self.subTest(status=status.value):
                result = self._computes(_scenario(status=status,
                                                  declines=True))
                self.assertNotIn("eic", result)
                self.assertNotIn("eic_determination", result)
                self.assertIsNone(result["total_other_payments"])

    def test_a_loaded_declined_return_computes(self):
        self._computes(load_scenario(
            _write_yaml(self.tmp, year=2026, declines_eic=True)))

    def test_the_box_is_checked_only_when_declined(self):
        for answer, expected in ((True, True), (False, None), (None, None)):
            with self.subTest(answer=answer):
                values = self.orch._form_1040_checkbox_values(
                    _scenario(declines=answer), {})
                self.assertIs(values.get("eic_declined"), expected)

    def test_the_eligibility_block_changes_nothing(self):
        plain = self._computes(_scenario(declines=True))
        with_block = self._computes(_scenario(
            declines=True, eic_eligibility=favorable_eligibility()))
        self.assertEqual(plain, with_block)

    def test_declining_does_not_admit_an_undeclared_status(self):
        # Married filing separately is not on the native grid.
        scenario = _scenario(status=MFS, declines=True)
        self.assertFalse(self.orch._scenario_in_spine_scope(scenario))
        self.assertIn("cannot prepare a married filing separately return yet",
                      self._refusal(scenario))


class UnaffectedFilersTests(_Synthetic2026):

    def test_the_ceiling_is_the_boundary(self):
        ceiling = float(EIC_CEILINGS[0])
        self.assertTrue(self._refusal(
            _scenario(wages=ceiling - 1)).startswith(PREFIX))
        for wages in (ceiling, ceiling + 1):
            with self.subTest(wages=wages):
                scenario = _scenario(wages=wages)
                self.assertFalse(eic_possible(scenario))
                self._computes(scenario)

    def test_no_earned_income_computes(self):
        self._computes(_scenario(wages=0.0))

    def test_head_of_household_over_its_ceiling_computes(self):
        self._computes(_scenario(status=HOH,
                                 wages=float(EIC_CEILINGS[1] + 1)))


class OtherYearsTests(_TestCase):

    def test_the_answer_refuses_at_load_in_another_year(self):
        for year in years.FEDERAL_YEARS:
            for answer in (True, False):
                with self.subTest(year=year, answer=answer):
                    with self.assertRaisesRegex(
                            ValueError, rf"declines_eic.*{year}"):
                        load_scenario(_write_yaml(self.tmp, year=year,
                                                  declines_eic=answer))

    def test_the_answer_refuses_at_compute_in_another_year(self):
        with self.assertRaisesRegex(ValueError, "declines_eic"):
            self.orch.compute_federal(_scenario(year=2025, declines=True))

    def test_routing_ignores_the_answer_in_another_year(self):
        self.assertFalse(self.orch._scenario_in_spine_scope(
            _scenario(year=2021, declines=True)))

    def test_an_unanswered_return_loads(self):
        scenario = load_scenario(_write_yaml(self.tmp, year=2025))
        self.assertIsNone(scenario.config.declines_eic)

    def test_a_quoted_answer_refuses(self):
        with synthetic_2026(), self.assertRaisesRegex(
                ValueError, "declines_eic.*true, false"):
            load_scenario(_write_yaml(self.tmp, year=2026,
                                      declines_eic="true"))

    def test_declining_the_federal_credit_leaves_the_california_gate(self):
        # Called directly: a 2025 return with the answer refuses at load.
        with self.assertRaisesRegex(NotImplementedError,
                                    "^caleitc_not_modeled: "):
            refuse_caleitc_not_modeled(_scenario(year=2025, declines=True))


class StructureTests(unittest.TestCase):

    def test_2026_has_no_native_credit(self):
        for status in FilingStatus:
            with self.subTest(status=status.value):
                self.assertFalse(years.native_eic_supports(2026,
                                                           status.value))

    def test_every_refusing_year_has_income_ceilings(self):
        # With none, eic_possible is False and the refusal can never fire.
        declared = years.FEDERAL_YEARS + years.FEDERAL_COMPUTE_ONLY_YEARS
        checked = [y for y in _EIC_NOT_MODELED if y in declared]
        self.assertIn(2021, checked)
        for year in checked:
            with self.subTest(year=year):
                self.assertTrue(load_federal(year).eic_income_ceiling)

    def test_every_declinable_year_refuses_without_the_answer(self):
        self.assertEqual(years.EIC_DECLINABLE_YEARS, (2026,))
        self.assertLessEqual(set(years.EIC_DECLINABLE_YEARS),
                             set(_EIC_NOT_MODELED))

    @staticmethod
    def _setters(source: str) -> list[int]:
        """Lines that set `declines_eic`: an attribute or name assignment, a
        keyword argument, a dict key, or setattr."""
        found = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.keyword) and node.arg == "declines_eic":
                found.append(node.value.lineno)
            elif (isinstance(node, ast.Attribute)
                  and node.attr == "declines_eic"
                  and isinstance(node.ctx, ast.Store)):
                found.append(node.lineno)
            elif isinstance(node, ast.Dict):
                found += [k.lineno for k in node.keys
                          if isinstance(k, ast.Constant)
                          and k.value == "declines_eic"]
            elif (isinstance(node, ast.Call)
                  and getattr(node.func, "id", "") == "setattr"
                  and len(node.args) > 1
                  and getattr(node.args[1], "value", "") == "declines_eic"):
                found.append(node.lineno)
        return found

    def test_no_code_sets_the_answer(self):
        # The loader passes the YAML mapping through whole, so nothing in the
        # package should name the field as something to set.
        for path in sorted((REPO_ROOT / "tenforty").rglob("*.py")):
            with self.subTest(path=path.name):
                self.assertEqual(self._setters(path.read_text()), [])

    def test_the_setter_scan_is_live(self):
        for source in ("c.declines_eic = True", "f(declines_eic=True)",
                       "x = {'declines_eic': True}",
                       "setattr(c, 'declines_eic', True)"):
            with self.subTest(source=source):
                self.assertEqual(self._setters(source), [1])

    def test_no_summary_suggests_declining(self):
        for name in ("summary.py", "__main__.py"):
            with self.subTest(name=name):
                self.assertNotIn(
                    "declines_eic",
                    (REPO_ROOT / "tenforty" / name).read_text())


if __name__ == "__main__":
    unittest.main()
