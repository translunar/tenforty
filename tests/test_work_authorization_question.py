"""Form 1040's 2026 question on U.S. citizenship and work authorization.

Printing needs an answer; computing never asks. The year is synthetic
(tests/synthetic_year_2026).
"""
import ast
import tempfile
import unittest
from pathlib import Path

from tenforty import years
from tenforty.models import FilingStatus
from tenforty.orchestrator import (
    ReturnOrchestrator, refuse_unanswered_work_authorization,
)
from tenforty.scenario import load_scenario
from tests.helpers import REPO_ROOT, SPREADSHEETS_DIR
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario, _write_yaml

SINGLE, MFJ, MFS, HOH, QW = (
    FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD,
    FilingStatus.QUALIFYING_WIDOW)
SELF, SPOUSE = "us_work_authorized", "spouse_us_work_authorized"


def _return(status=SINGLE, own=None, spouse=None, year=2026):
    scenario = _scenario(year=year, status=status, wages=60_000.0)
    scenario.config.us_work_authorized = own
    scenario.config.spouse_us_work_authorized = spouse
    scenario.config.digital_assets = False
    scenario.config.acknowledges_no_source_documents = True
    return scenario


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        year = synthetic_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)


class PrintingTests(_Case):
    def test_unanswered_refuses_by_name(self):
        for status in (SINGLE, HOH, MFS, QW):
            with self.subTest(status=status.value):
                with self.assertRaisesRegex(ValueError, f"`{SELF}`") as ctx:
                    refuse_unanswered_work_authorization(
                        _return(status).config)
                self.assertNotIn(SPOUSE, str(ctx.exception))
                refuse_unanswered_work_authorization(
                    _return(status, own=True).config)

    def test_a_joint_return_needs_both_answers(self):
        for own, spouse, named in (
                (None, None, (SELF, SPOUSE)), (True, None, (SPOUSE,)),
                (None, False, (SELF,))):
            with self.subTest(own=own, spouse=spouse):
                with self.assertRaises(ValueError) as ctx:
                    refuse_unanswered_work_authorization(
                        _return(MFJ, own, spouse).config)
                for key in (SELF, SPOUSE):
                    self.assertEqual(f"`{key}`" in str(ctx.exception),
                                     key in named)
        refuse_unanswered_work_authorization(_return(MFJ, True, False).config)

    def test_it_quotes_the_printed_question(self):
        with self.assertRaisesRegex(
                ValueError, "a U.S. citizen, U.S. national, or an alien "
                "lawfully authorized to work in the U.S."):
            refuse_unanswered_work_authorization(_return().config)

    def test_both_emit_entries_ask(self):
        scenario = _return()
        results = self.orch.compute_federal(scenario)
        for name, call in {
            "emit_pdfs": lambda: self.orch.emit_pdfs(
                scenario, results, self.tmp / "a"),
            "run_full_return": lambda: self.orch.run_full_return(
                scenario, self.tmp / "b"),
        }.items():
            with self.subTest(entry=name), self.assertRaisesRegex(
                    ValueError, SELF):
                call()

    def test_earlier_years_are_not_asked(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                refuse_unanswered_work_authorization(_return(year=year).config)


class PrintedBoxTests(_Case):
    def _boxes(self, **answers):
        values = self.orch._form_1040_checkbox_values(_return(**answers), {})
        return {k: v for k, v in values.items() if "work_authorized" in k}

    def test_each_answer_sets_its_own_pair(self):
        for own in (True, False):
            for spouse in (True, False):
                with self.subTest(own=own, spouse=spouse):
                    self.assertEqual(
                        self._boxes(status=MFJ, own=own, spouse=spouse),
                        {f"{SELF}_yes": own, f"{SELF}_no": not own,
                         f"{SPOUSE}_yes": spouse, f"{SPOUSE}_no": not spouse})

    def test_no_answer_sets_nothing(self):
        self.assertEqual(self._boxes(), {})


class LoadTests(_Case):
    def _load(self, year=2026, **config):
        return load_scenario(_write_yaml(self.tmp, year=year, **config))

    def test_answers_load(self):
        self.assertIs(self._load(us_work_authorized=False)
                      .config.us_work_authorized, False)
        self.assertIsNone(self._load().config.us_work_authorized)

    def test_an_answer_before_2026_refuses(self):
        for year in years.FEDERAL_YEARS:
            for key in (SELF, SPOUSE):
                with self.subTest(year=year, key=key), self.assertRaisesRegex(
                        ValueError, rf"{key}.*{year}"):
                    self._load(year=year, **{key: True})

    def test_a_spouse_answer_without_a_joint_return_refuses(self):
        for answer in (True, False):
            with self.subTest(answer=answer), self.assertRaisesRegex(
                    ValueError, rf"{SPOUSE}.*not a joint return"):
                self._load(**{SPOUSE: answer})

    def test_an_answer_must_be_true_or_false(self):
        for key in (SELF, SPOUSE):
            for answer in ("yes", 1):
                with self.subTest(key=key, answer=answer):
                    with self.assertRaisesRegex(
                            ValueError, rf"{key} must be true, false"):
                        self._load(**{key: answer})


class ComputeNeverReadsItTests(_Case):
    def test_the_answer_changes_no_figure(self):
        plain = self.orch.compute_federal(_return(MFJ))
        for own, spouse in ((True, True), (False, False)):
            with self.subTest(own=own):
                self.assertEqual(
                    self.orch.compute_federal(_return(MFJ, own, spouse)),
                    plain)

    def test_only_loading_and_printing_code_reads_it(self):
        def names_it(source: str) -> bool:
            return any(
                isinstance(node, ast.Attribute) and node.attr in (SELF, SPOUSE)
                or isinstance(node, ast.Constant)
                and node.value in (SELF, SPOUSE)
                for node in ast.walk(ast.parse(source)))

        self.assertTrue(names_it("c.us_work_authorized"))
        self.assertTrue(names_it("getattr(c, 'spouse_us_work_authorized')"))
        package = REPO_ROOT / "tenforty"
        self.assertEqual(
            {str(p.relative_to(package)) for p in package.rglob("*.py")
             if names_it(p.read_text())},
            {"attestations.py", "orchestrator.py"})


if __name__ == "__main__":
    unittest.main()
