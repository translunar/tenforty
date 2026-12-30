"""A state refund from a year whose SALT cap depended on income.

The taxable part of a refund depends on the cap the prior-year return used.
Income could reduce the 2025 cap, so a 2026 return may need an answer that
tenforty cannot work out. The rule is switched on over tax year 2025 with an
invented floor; no amount here is an official figure for any year.
"""
import contextlib
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.forms import sch_1
from tenforty.models import FilingStatus, Form1099G, Scenario
from tenforty.orchestrator import ReturnOrchestrator, _enforce_refusal_ledger
from tenforty.params.federal import load
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import _battery_config, _w2
from tests.helpers import (
    SPREADSHEETS_DIR, scope_out_attestation_defaults,
)

YEAR = 2025
FLOOR = {s.value: 6_000 for s in FilingStatus} | {
    "married_filing_separately": 3_000}
SINGLE, MFJ, MFS, HOH = (
    FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD)
FIELD = "prior_year_salt_cap_was_reduced"


@contextlib.contextmanager
def _income_could_reduce_the_cap(floor=FLOOR):
    with mock.patch(f"tenforty.params.federal.y{YEAR}.PARAMS",
                    dataclasses.replace(load(YEAR),
                                        prior_year_salt_cap_floor=floor)), \
            mock.patch.object(years, "PRIOR_YEAR_SALT_CAP_QUESTION_FIRST_YEAR",
                              YEAR, create=True):
        yield


def _scenario(paid=6_001.0, answer=None, *, status=SINGLE, refund=500.0,
              itemized=True, year=YEAR):
    config = _battery_config(
        year, status, prior_year_itemized=itemized,
        prior_year_itemized_deduction_amount=30_000.0 if itemized else None,
        prior_year_standard_deduction_amount=14_000.0 if itemized else None,
        prior_year_salt_paid=paid if itemized else None,
        prior_year_salt_cap_was_reduced=answer)
    return Scenario(
        config=config,
        w2s=[_w2(year, "Example Employer", 90_000.0, 9_000.0,
                 owner="taxpayer" if status is MFJ else None)],
        form1099_g=[Form1099G(payer="Example State",
                              state_tax_refund=refund)] if refund else [])


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _load(self, **config):
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump({
            "config": {
                "year": YEAR, "filing_status": "single",
                "birthdate": "1985-03-01", "state": "CA",
                **scope_out_attestation_defaults(),
                "prior_year_itemized": True,
                "prior_year_itemized_deduction_amount": 30_000.0,
                "prior_year_standard_deduction_amount": 14_000.0,
                "prior_year_salt_paid": 6_001.0, **config},
            "w2s": [{
                "employer": "Example Employer", "wages": 90_000.0,
                "federal_tax_withheld": 9_000.0, "ss_wages": 90_000.0,
                "ss_tax_withheld": 5_580.0, "medicare_wages": 90_000.0,
                "medicare_tax_withheld": 1_305.0}],
            "form1099_g": [{"payer": "Example State",
                            "state_tax_refund": 500.0}]}))
        return load_scenario(path)


class RefusalTests(_TestCase):

    def test_unanswered_refuses_from_a_loaded_return(self):
        with _income_could_reduce_the_cap(), self.assertRaises(
                NotImplementedError) as ctx:
            self.orch.compute_federal(self._load())
        message = str(ctx.exception)
        for words in (FIELD, "not answered", "2024 Schedule A", "line 5e"):
            with self.subTest(words=words):
                self.assertIn(words, message)

    def test_a_reduced_cap_refuses_differently(self):
        with _income_could_reduce_the_cap(), self.assertRaises(
                NotImplementedError) as ctx:
            self.orch.compute_federal(self._load(**{FIELD: True}))
        message = str(ctx.exception)
        self.assertIn(FIELD, message)
        self.assertIn("cannot work out", message)
        self.assertNotIn("not answered", message)

    def test_not_reduced_computes_the_same_refund(self):
        with _income_could_reduce_the_cap():
            answered = self.orch.compute_federal(self._load(**{FIELD: False}))
        plain = self.orch.compute_federal(self._load())
        self.assertEqual(answered["sch_1_line_1_taxable_refunds"], 500)
        self.assertEqual(answered, plain)

    def test_the_floor_is_the_boundary_for_each_status(self):
        with _income_could_reduce_the_cap():
            for status, floor in ((SINGLE, 6_000), (MFJ, 6_000),
                                  (HOH, 6_000), (MFS, 3_000)):
                with self.subTest(status=status.value):
                    sch_1.compute(_scenario(floor, status=status), {})
                    with self.assertRaisesRegex(NotImplementedError, FIELD):
                        sch_1.compute(_scenario(floor + 1, status=status), {})

    def test_the_whole_return_at_and_over_the_floor(self):
        with _income_could_reduce_the_cap():
            for status in (SINGLE, MFJ, HOH):
                with self.subTest(status=status.value):
                    self.orch.compute_federal(
                        _scenario(6_000.0, status=status))
                    with self.assertRaisesRegex(NotImplementedError, FIELD):
                        self.orch.compute_federal(
                            _scenario(6_001.0, status=status))

    def test_the_compute_ledger_refuses_before_any_form(self):
        with _income_could_reduce_the_cap(), mock.patch.object(
                sch_1, "compute", side_effect=AssertionError("too late")):
            with self.assertRaisesRegex(NotImplementedError, FIELD):
                self.orch.compute_federal(_scenario())


class NotAskedTests(_TestCase):

    def test_no_refund_or_no_itemizing(self):
        with _income_could_reduce_the_cap():
            for case in ({"refund": 0.0}, {"itemized": False}):
                with self.subTest(case=case):
                    result = self.orch.compute_federal(_scenario(**case))
                    self.assertEqual(
                        result["sch_1_line_1_taxable_refunds"], 0)

    def test_a_standard_deduction_filer_with_a_stated_amount(self):
        # The amount alone must not raise the question.
        scenario = _scenario(itemized=False)
        scenario.config.prior_year_salt_paid = 50_000.0
        with _income_could_reduce_the_cap():
            self.orch.compute_federal(scenario)

    def test_real_params_never_ask(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.assertIsNone(load(year).prior_year_salt_cap_floor)
                self.orch.compute_federal(_scenario(200_000.0, year=year))

    def test_a_return_without_a_refund_needs_no_params(self):
        # The question must not make an unsupported year fail earlier or
        # differently: a 2026 return with only an 1120-S has no refund.
        scenario = _scenario(refund=0.0)
        scenario.config.year = 1999
        _enforce_refusal_ledger(scenario)


class AnswerBeforeTheQuestionTests(_TestCase):
    """tenforty never drops an answer: one given for a year that does not
    ask the question refuses."""

    def test_any_answer_refuses_at_load(self):
        for year in years.FEDERAL_YEARS:
            for answer in (True, False):
                with self.subTest(year=year, answer=answer):
                    with self.assertRaisesRegex(
                            ValueError, f"{FIELD}.*tax year {year}.*Remove"):
                        self._load(year=year, **{FIELD: answer})

    def test_unanswered_loads(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self._load(year=year, **{FIELD: None})

    def test_the_first_year_accepts_an_answer(self):
        with _income_could_reduce_the_cap():
            self._load(**{FIELD: False})

    def test_the_floor_starts_with_the_question(self):
        for year in years.FEDERAL_YEARS + years.FEDERAL_COMPUTE_ONLY_YEARS:
            with self.subTest(year=year):
                self.assertEqual(
                    load(year).prior_year_salt_cap_floor is None,
                    year < years.PRIOR_YEAR_SALT_CAP_QUESTION_FIRST_YEAR)


class LoaderTests(_TestCase):

    def test_a_quoted_answer_refuses(self):
        with self.assertRaisesRegex(ValueError, f"{FIELD}.*true, false"):
            self._load(**{FIELD: "no"})

    def test_null_and_absent_are_unanswered(self):
        self.assertIsNone(self._load().config.prior_year_salt_cap_was_reduced)
        self.assertIsNone(self._load(
            **{FIELD: None}).config.prior_year_salt_cap_was_reduced)


if __name__ == "__main__":
    unittest.main()
