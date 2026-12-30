"""Form 8995's minimum deduction (26 U.S.C. 199A(i)), from 2026.

A filer whose active QBI reaches a required amount deducts at least a
minimum. Active QBI is the QBI of the businesses the filer materially
participates in. No declared year has the amounts yet, so these tests put
SYNTHETIC ones into 2025's params: at least 700, from 3,000 of active QBI.
"""
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.forms import f8995
from tenforty.models import EntityType, K1FanoutData, ScheduleCBusiness, ScheduleK1
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.federal import load
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import battery_for
from tests.helpers import (
    REPO_ROOT, SPREADSHEETS_DIR, make_k1_scenario,
    scope_out_attestation_defaults,
)

MINIMUM, REQUIRED = 700, 3_000
YES, NO, UNANSWERED = True, False, None


def _synthetic_minimum(test):
    patch = mock.patch(
        "tenforty.params.federal.y2025.PARAMS",
        dataclasses.replace(load(2025), qbi_minimum_deduction=MINIMUM,
                            qbi_minimum_active_income=REQUIRED))
    patch.start()
    test.addCleanup(patch.stop)


def _k1(n, qbi, answer):
    return ScheduleK1(
        entity_name=f"Example Entity {n}", entity_ein="00-0000000",
        entity_type=EntityType.S_CORP, qbi_amount=qbi,
        material_participation=answer is not NO,
        material_participation_stated=answer is not UNANSWERED)


def _form(*sources, taxable_income=100_000.0, business=None, half_se=0.0):
    """Form 8995 for K-1s given as (QBI, answer), and optionally one
    Schedule C business given as (net profit, answer)."""
    s = make_k1_scenario()
    s.schedule_k1s = [_k1(n, q, a) for n, (q, a) in enumerate(sources, 1)]
    net, answer = business or (0.0, None)
    s.schedule_c_businesses = [ScheduleCBusiness(
        description="Example Bindery",
        material_participation=answer)] if business else []
    return f8995.compute(s, {
        "f1040": {"taxable_income_before_qbi_deduction": taxable_income,
                  "net_capital_gain": 0.0, "qualified_dividends": 0.0},
        "k1_fanout": dataclasses.replace(
            K1FanoutData.empty(), qbi_aggregate=sum(q for q, _ in sources)),
        "sch_c": {"sch_c_businesses": [{"sch_c_line_31_net_profit": net}],
                  "sch_c_line_31_net_profit_total": net} if business else {},
        "sch_se": {"sch_se_line_13_half_deduction": half_se},
    })


class MinimumTests(unittest.TestCase):

    def setUp(self):
        _synthetic_minimum(self)

    def test_the_deduction(self):
        for sources, expected in (
                (((2_999, YES),), 600),
                (((3_000, YES),), 700),
                # 20% of 3,495 is 699, of 3,505 is 701.
                (((3_495, YES),), 700),
                (((3_505, YES),), 701),
                # Two businesses reach the requirement together.
                (((1_500, YES), (1_500, YES)), 700),
                # An active loss counts against the requirement.
                (((4_000, YES), (-1_000, YES)), 700),
                (((4_000, YES), (-1_001, YES)), 600),
                # A passive business does not count toward it.
                (((1_700, YES), (1_700, NO)), 680),
                (((3_000, NO),), 600),
                # A passive loss does not count against it.
                (((3_000, YES), (-500, NO)), 700)):
            with self.subTest(sources=sources):
                self.assertEqual(_form(*sources)["qbi_deduction"], expected)

    def test_income_limit_does_not_reduce_the_minimum(self):
        out = _form((3_000, YES), taxable_income=0.0)
        self.assertEqual(out["f8995_line_15_qbi_deduction"], 0)
        self.assertEqual(out["qbi_deduction"], MINIMUM)

    def test_line_15_keeps_the_usual_figure(self):
        out = _form((3_000, YES))
        self.assertEqual(out["f8995_line_15_qbi_deduction"], 600)

    def test_no_qbi_source_earns_nothing(self):
        self.assertEqual(_form()["qbi_deduction"], 0)


class UnansweredParticipationTests(unittest.TestCase):
    """An unanswered business matters only when the answer changes the
    deduction."""

    def setUp(self):
        _synthetic_minimum(self)

    def test_it_computes_when_no_answer_changes_the_deduction(self):
        for sources, expected in (
                (((2_999, UNANSWERED),), 600),
                # 20% is already over the minimum.
                (((5_000, UNANSWERED),), 1_000),
                # The stated business is enough without the other.
                (((3_300, YES), (100, UNANSWERED)), 700)):
            with self.subTest(sources=sources):
                self.assertEqual(_form(*sources)["qbi_deduction"], expected)

    def test_it_refuses_when_the_answer_decides(self):
        # In the second, a "yes" would take active QBI down to 2,900.
        for sources, name in (
                (((3_000, UNANSWERED),), "Example Entity 1"),
                (((3_500, YES), (-600, UNANSWERED)), "Example Entity 2")):
            with self.subTest(sources=sources):
                with self.assertRaises(ValueError) as ctx:
                    _form(*sources)
                message = str(ctx.exception)
                self.assertIn(name, message)
                self.assertIn(
                    "s_corp_return.shareholders[].material_participation",
                    message)
                if name != "Example Entity 1":
                    self.assertNotIn("Example Entity 1", message)

    def test_schedule_c_counts_after_the_self_employment_deduction(self):
        # 3,200 of profit less 200 is exactly the requirement.
        self.assertEqual(
            _form(business=(3_200, YES), half_se=200)["qbi_deduction"], 700)
        self.assertEqual(
            _form(business=(3_200, YES), half_se=201)["qbi_deduction"], 600)
        self.assertEqual(
            _form(business=(3_200, UNANSWERED),
                  half_se=201)["qbi_deduction"], 600)
        with self.assertRaisesRegex(
                ValueError, r"Example Bindery.*schedule_c_businesses\[\]"
                            r"\.material_participation"):
            _form(business=(3_200, UNANSWERED), half_se=200)


class WholeReturnTests(unittest.TestCase):

    def setUp(self):
        _synthetic_minimum(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _load(self, data):
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump(data))
        return load_scenario(path)

    def _schedule_c(self, receipts, **business):
        return self._load({
            "config": {
                "year": 2025, "filing_status": "single",
                "birthdate": "1985-03-01", "state": "TX",
                "ssn": "000-00-0000",
                "first_name": "Taxpayer", "last_name": "A",
                **scope_out_attestation_defaults(),
                "prior_year_itemized": False,
                "digital_assets": False,
                "acknowledges_no_source_documents": True},
            # Not eligible for the earned income credit: no U.S. home.
            "eic_eligibility": {
                "taxpayer": {
                    "main_home_in_us_more_than_half_year": False,
                    "can_be_claimed_as_dependent": False,
                    "could_be_qualifying_child_of_another": False,
                    "ssn_valid_for_employment": True,
                    "nonresident_alien_any_part_of_year": False},
                "prior_eic_disallowance_requires_8862": False},
            "schedule_c_businesses": [{
                "description": "Example Route",
                "gross_receipts": receipts, **business}]})

    def _scorp(self, answer):
        """The 1120-S fixture: 33,300 of receipts leaves its owner 3,300."""
        data = yaml.safe_load((
            REPO_ROOT / "tests" / "fixtures" / "scorp_v1_smoke.yaml"
        ).read_text())
        data["config"]["acknowledges_qbi_below_threshold"] = True
        data["s_corp_return"]["income"]["gross_receipts"] = 33_300.0
        data["s_corp_return"]["shareholders"][0][
            "material_participation"] = answer
        return self._load(data)

    def test_the_1040_takes_the_final_figure(self):
        # No other income: the standard deduction leaves no taxable income,
        # so line 15 is zero and the minimum alone is the deduction.
        results, emitted = self.orch.run_full_return(
            self._schedule_c(4_000.0, material_participation=True),
            self.tmp / "out")
        self.assertEqual(results["qbi_deduction"], MINIMUM)
        self.assertEqual(results["f8995_line_15_oracle"], 0)
        self.assertEqual(results["taxable_income"], 0)
        self.assertIn("f8995", emitted)

    def test_the_minimum_reduces_taxable_income(self):
        # A K-1 entered by hand states its answer.
        scenario = make_k1_scenario()
        scenario.schedule_k1s = [dataclasses.replace(
            _k1(1, 3_000.0, YES), ordinary_business_income=3_000.0)]
        results = self.orch.compute_federal(scenario)
        self.assertEqual(results["qbi_deduction"], MINIMUM)
        self.assertEqual(
            results["taxable_income"],
            results["taxable_income_before_qbi_deduction"] - MINIMUM)

    def test_an_unanswered_schedule_c_refuses(self):
        with self.assertRaisesRegex(ValueError, "Example Route"):
            self.orch.compute_federal(self._schedule_c(4_000.0))

    def test_an_1120s_owner(self):
        with self.assertRaisesRegex(ValueError, r"shareholders\[\]\.material_participation"):
            self.orch.compute_federal(self._scorp(None))
        self.assertEqual(
            self.orch.compute_federal(self._scorp(True))["qbi_deduction"],
            MINIMUM)
        # Not active, so no minimum; and with no other income, no taxable
        # income for the usual deduction either.
        self.assertEqual(
            self.orch.compute_federal(self._scorp(False))["qbi_deduction"], 0)


class YearsWithoutAMinimumTests(unittest.TestCase):

    def test_the_deduction_is_line_15_and_nothing_is_asked(self):
        for sources in (((3_000, UNANSWERED),), ((3_000, YES),),
                        ((3_500, YES), (-600, UNANSWERED))):
            with self.subTest(sources=sources):
                out = _form(*sources)
                self.assertGreater(out["qbi_deduction"], 0)
                self.assertEqual(out["qbi_deduction"],
                                 out["f8995_line_15_qbi_deduction"])

    def test_every_battery_return_takes_line_15(self):
        seen = 0
        with tempfile.TemporaryDirectory() as tmp:
            orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                      work_dir=Path(tmp))
            for year in years.FEDERAL_YEARS:
                for name, build in battery_for(year):
                    scenario = build()
                    if not (scenario.schedule_k1s
                            or scenario.schedule_c_businesses):
                        continue
                    with self.subTest(year=year, name=name):
                        results = orch.compute_federal(scenario)
                        self.assertEqual(results["qbi_deduction"],
                                         results["f8995_line_15_oracle"])
                        seen += bool(results["qbi_deduction"])
        self.assertGreater(seen, 0)


if __name__ == "__main__":
    unittest.main()
