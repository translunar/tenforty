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
from tests.helpers import SPREADSHEETS_DIR
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario

FIELD = "acknowledges_no_form_1062_election"
REFUSAL = "form_1062_election_not_ruled_out"


def _lot(**changes):
    return dataclasses.replace(Form1099B(
        broker="Synthetic Broker", description="Lot", date_acquired="2010-01-05",
        date_sold="2026-03-02", proceeds=50_000.0, cost_basis=20_000.0,
        short_term=False), **changes)


def _k1(**amounts):
    return ScheduleK1(
        entity_name="Synthetic Farm LP", entity_ein="00-0000000",
        entity_type=EntityType.PARTNERSHIP, material_participation=True,
        **amounts)


# Every shape that asks the question.
ASKED = {
    "section 1250 lot": {"form1099_b": [_lot(is_section_1250=True)]},
    "long-term gain, basis not reported":
        {"form1099_b": [_lot(basis_reported_to_irs=False)]},
    "K-1 long-term gain":
        {"schedule_k1s": [_k1(net_long_term_capital_gain=9_000.0)]},
    "K-1 section 1231 gain":
        {"schedule_k1s": [_k1(section_1231_gain=9_000.0)]},
}
NOT_ASKED = {
    "wages only": {},
    "ordinary stock sale": {"form1099_b": [_lot()]},
    "short-term, basis not reported": {"form1099_b": [
        _lot(basis_reported_to_irs=False, short_term=True)]},
    "long-term loss, basis not reported": {"form1099_b": [
        _lot(basis_reported_to_irs=False, cost_basis=70_000.0)]},
    "fund distribution": {"form1099_div": [Form1099DIV(
        payer="Synthetic Fund", ordinary_dividends=0.0,
        capital_gain_distributions=4_000.0)]},
    "K-1 short-term gain":
        {"schedule_k1s": [_k1(net_short_term_capital_gain=9_000.0)]},
    "K-1 long-term loss":
        {"schedule_k1s": [_k1(net_long_term_capital_gain=-900.0)]},
}


class Form1062Tests(unittest.TestCase):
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

    def test_each_possible_farmland_gain_asks(self):
        for name, parts in ASKED.items():
            for answer in (None, False):
                with self.subTest(name, answer=answer):
                    with self.assertRaisesRegex(
                            NotImplementedError, f"{REFUSAL}.*{FIELD}"):
                        self.orch.compute_federal(self._return(parts, answer))

    def test_yes_computes(self):
        for name, parts in ASKED.items():
            with self.subTest(name):
                self.assertIsNotNone(self.orch.compute_federal(
                    self._return(parts, True))["total_tax"])

    def test_no_other_return_is_asked(self):
        for name, parts in NOT_ASKED.items():
            with self.subTest(name):
                self.assertIsNotNone(self.orch.compute_federal(
                    self._return(parts))["total_tax"])

    def test_the_older_refusals_come_first(self):
        for name, field in (
                ("section 1250 lot",
                 "acknowledges_no_unrecaptured_section_1250"),
                ("K-1 section 1231 gain",
                 "acknowledges_no_section_1231_gain")):
            with self.subTest(name), self.assertRaisesRegex(
                    NotImplementedError, field):
                self.orch.compute_federal(
                    self._return(ASKED[name], **{field: False}))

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


if __name__ == "__main__":
    unittest.main()
