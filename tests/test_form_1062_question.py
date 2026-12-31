"""Form 1062: paying the tax on a farmland sale in installments.

From 2026 Form 1040 line 24b takes the Form 1062 amount, which tenforty does
not compute. A return with a gain that could be such a sale refuses unless the
filer says no election is made. The year is synthetic.
"""
import dataclasses
import tempfile
import unittest
from pathlib import Path

from tenforty import attestations, years
from tenforty.models import (
    EntityType, Form1099B, Form1099DIV, ScheduleK1,
)
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import (
    NO_SPECIAL_RATE_FUND_GAIN, NO_SPECIAL_RATE_K1_GAIN, SPREADSHEETS_DIR)
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario

FIELD = "acknowledges_no_form_1062_election"
REFUSAL = "form_1062_election_not_ruled_out"
CONFLICT = "section_1231_answers_conflict"


def _lot(**changes):
    return dataclasses.replace(Form1099B(
        broker="Synthetic Broker", description="Lot",
        date_acquired="2010-01-05", date_sold="2026-03-02", proceeds=50_000.0, cost_basis=20_000.0,
        short_term=False), **changes)


def _k1(**amounts):
    return ScheduleK1(
        entity_name="Synthetic Farm LP", entity_ein="00-0000000",
        entity_type=EntityType.PARTNERSHIP, material_participation=True,
        **NO_SPECIAL_RATE_K1_GAIN, **amounts)


# Every shape that asks the question.
ASKED = {
    "section 1250 lot": {"form1099_b": [_lot(is_section_1250=True)]},
    "long-term gain, basis not reported":
        {"form1099_b": [_lot(basis_reported_to_irs=False)]},
    "K-1 long-term gain":
        {"schedule_k1s": [_k1(net_long_term_capital_gain=9_000.0)]},
}
SECTION_1231 = {"schedule_k1s": [_k1(section_1231_gain=9_000.0)]}
NOT_ASKED = {
    "wages only": {},
    "ordinary stock sale": {"form1099_b": [_lot()]},
    "short-term, basis not reported": {"form1099_b": [
        _lot(basis_reported_to_irs=False, short_term=True)]},
    "long-term loss, basis not reported": {"form1099_b": [
        _lot(basis_reported_to_irs=False, cost_basis=70_000.0)]},
    "fund distribution": {"form1099_div": [Form1099DIV(
        payer="Synthetic Fund", ordinary_dividends=0.0,
        capital_gain_distributions=4_000.0,
        **NO_SPECIAL_RATE_FUND_GAIN)]},
    "K-1 short-term gain":
        {"schedule_k1s": [_k1(net_short_term_capital_gain=9_000.0)]},
    "K-1 long-term loss":
        {"schedule_k1s": [_k1(net_long_term_capital_gain=-900.0)]},
}


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, Path(tmp.name))
        year = synthetic_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)

    def _return(self, parts, answer=None, year=2026, **config):
        scenario = _scenario(year=year, wages=60_000.0, **parts)
        for name, value in {
                FIELD: answer,
                "acknowledges_unlimited_at_risk": True,
                "basis_tracked_externally": True,
                "acknowledges_no_section_1231_gain": True,
                "acknowledges_no_unrecaptured_section_1250": True,
                **config}.items():
            setattr(scenario.config, name, value)
        return scenario


class Form1062Tests(_Case):
    def test_each_possible_farmland_gain_asks(self):
        for name, parts in ASKED.items():
            for answer in (None, False):
                with self.subTest(name, answer=answer):
                    with self.assertRaisesRegex(
                            NotImplementedError, f"{REFUSAL}.*{FIELD}"):
                        self.orch.compute_federal(self._return(parts, answer))

    def test_a_section_1231_gain_asks_too(self):
        # Compute refuses such a K-1 before this question is reached, so the
        # question is asked directly.
        refusal = next(r for r in attestations._SCOPED_REFUSALS
                       if r.name == REFUSAL)
        self.assertEqual(
            refusal.offenders(self._return(SECTION_1231)),
            ["the Schedule K-1 from 'Synthetic Farm LP'"])
        self.assertEqual(
            refusal.offenders(self._return(SECTION_1231, True)), [])

    def test_yes_computes(self):
        for name, parts in ASKED.items():
            if name == "section 1250 lot":
                continue  # gets past this question, to the next test's refusal
            with self.subTest(name):
                self.assertIsNotNone(self.orch.compute_federal(
                    self._return(parts, True))["total_tax"])

    def test_yes_leaves_section_1250_gain_to_its_own_refusal(self):
        with self.assertRaisesRegex(
                NotImplementedError, "Schedule D Tax Worksheet"):
            self.orch.compute_federal(
                self._return(ASKED["section 1250 lot"], True))

    def test_no_other_return_is_asked(self):
        for name, parts in NOT_ASKED.items():
            with self.subTest(name):
                self.assertIsNotNone(self.orch.compute_federal(
                    self._return(parts))["total_tax"])

    def test_the_older_refusals_come_first(self):
        for name, parts, field in (
                ("section 1250 lot", ASKED["section 1250 lot"],
                 "acknowledges_no_unrecaptured_section_1250"),
                ("K-1 section 1231 gain", SECTION_1231,
                 "acknowledges_no_section_1231_gain")):
            with self.subTest(name), self.assertRaisesRegex(
                    NotImplementedError, field):
                self.orch.compute_federal(
                    self._return(parts, **{field: False}))

    def test_earlier_years_are_not_asked(self):
        for year in years.FEDERAL_YEARS:
            for name, parts in ASKED.items():
                with self.subTest(name, year=year):
                    attestations.enforce_scoped_refusals(
                        self._return(parts, year=year), "compute")

    def test_an_answer_that_is_not_true_does_not_pass(self):
        with self.assertRaisesRegex(NotImplementedError, REFUSAL):
            self.orch.compute_federal(self._return(
                ASKED["K-1 long-term gain"], "true"))


class Section1231ConflictTests(_Case):
    """"No section 1231 gain" cannot stand beside a K-1 that shows one: the
    tax would leave the gain out."""

    def test_the_two_answers_conflict(self):
        for amount in (9_000.0, -9_000.0):
            for election in (None, True):
                scenario = self._return(
                    {"schedule_k1s": [_k1(section_1231_gain=amount)]},
                    election)
                with self.subTest(amount=amount, election=election):
                    with self.assertRaisesRegex(
                            NotImplementedError,
                            f"^{CONFLICT}: .*acknowledges_no_section_1231_gain"
                            ".*Synthetic Farm LP"):
                        self.orch.compute_federal(scenario)

    def test_the_existing_refusal_still_comes_first(self):
        with self.assertRaises(NotImplementedError) as ctx:
            self.orch.compute_federal(self._return(
                SECTION_1231, acknowledges_no_section_1231_gain=False))
        self.assertNotIn(CONFLICT, str(ctx.exception))

    def test_a_k1_without_one_does_not_conflict(self):
        self.assertIsNotNone(self.orch.compute_federal(self._return(
            {"schedule_k1s": [_k1(interest_income=50.0)]}))["total_tax"])

    def test_it_refuses_in_every_year(self):
        for year in years.FEDERAL_YEARS:
            for amount in (9_000.0, -9_000.0):
                with self.subTest(year=year, amount=amount):
                    with self.assertRaisesRegex(
                            NotImplementedError, f"^{CONFLICT}: "):
                        self.orch.compute_federal(self._return(
                            {"schedule_k1s": [_k1(section_1231_gain=amount)]},
                            year=year))


if __name__ == "__main__":
    unittest.main()
