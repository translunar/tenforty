"""An answer that contradicts the return, or signals something tenforty does
not do, has to stop the return rather than be ignored."""

import copy
import dataclasses
import tempfile
import unittest
from pathlib import Path

from tenforty.models import EntityType, ScheduleK1
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import SPREADSHEETS_DIR, make_k1_scenario

YEARS = (2021, 2022, 2023, 2024, 2025)
SELF_EMPLOYMENT = "acknowledges_no_partnership_se_earnings"


def k1(entity_type=EntityType.PARTNERSHIP, name="Synthetic Partners LP",
       **amounts):
    return ScheduleK1(
        entity_name=name, entity_ein="00-0000000", entity_type=entity_type,
        material_participation=True, material_participation_stated=True,
        **{"ordinary_business_income": 10_000.0, **amounts})


class _Returns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp)

    def with_k1s(self, *k1s, year=2025, **answers):
        base = make_k1_scenario()
        return dataclasses.replace(
            base, schedule_k1s=list(k1s),
            config=dataclasses.replace(base.config, year=year, **{
                "acknowledges_no_capital_loss_carryforward": True,
                "acknowledges_no_federal_amt": True, **answers}))

    def refuses(self, scenario, *phrases):
        with self.assertRaises(NotImplementedError) as caught:
            self.orch.compute_federal(scenario)
        for phrase in phrases:
            self.assertIn(phrase, str(caught.exception))
        return str(caught.exception)


class SelfEmploymentTests(_Returns):
    def test_yes_with_an_amount_names_the_conflict(self):
        for year in YEARS:
            for amount in (5_000.0, -5_000.0):
                with self.subTest(year=year, amount=amount):
                    self.refuses(
                        self.with_k1s(
                            k1(partnership_self_employment_earnings=amount),
                            year=year),
                        "self_employment_answers_conflict", SELF_EMPLOYMENT,
                        "Synthetic Partners LP", f"{amount:,.2f}")

    def test_an_s_corporation_amount_is_refused_whatever_the_answer(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                self.refuses(
                    self.with_k1s(
                        k1(EntityType.S_CORP, "Synthetic Inc",
                           partnership_self_employment_earnings=5_000.0),
                        **{SELF_EMPLOYMENT: answer}),
                    "self_employment_answers_conflict", "Synthetic Inc")

    def test_no_with_an_amount_still_refuses(self):
        message = self.refuses(self.with_k1s(
            k1(partnership_self_employment_earnings=5_000.0),
            **{SELF_EMPLOYMENT: False}))
        self.assertNotIn(f"{SELF_EMPLOYMENT}: true", message)

    def test_yes_without_an_amount_computes(self):
        for entity_type in (EntityType.PARTNERSHIP, EntityType.S_CORP):
            with self.subTest(entity_type):
                self.orch.compute_federal(self.with_k1s(k1(entity_type)))


if __name__ == "__main__":
    unittest.main()
