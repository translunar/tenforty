"""Schedule B line 8 (from 2026): was there a foreign trust?

Every 2026 individual return must answer before it is computed, because the
form requires Part III for a foreign trust at any amount. An S corporation file
is not asked. "Yes" refuses at load. The year is synthetic.
"""
import tempfile
import unittest
from pathlib import Path

import yaml

from tenforty import years
from tenforty.orchestrator import (
    ReturnOrchestrator, refuse_unless_foreign_answers_are_no,
)
from tenforty.scenario import load_scenario
from tests.helpers import REPO_ROOT, SPREADSHEETS_DIR
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario, _write_yaml

_QUESTION = ("During 2026, did you receive a distribution from, or were you "
             "the grantor of, or transferor to, a foreign trust?")
_ABSENT = object()


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        year = synthetic_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)


class LoadTests(_Case):
    def _load(self, answer=_ABSENT, year=2026):
        stated = {} if answer is _ABSENT else {"has_foreign_trust": answer}
        path = _write_yaml(self.tmp, year=year, wages=60_000.0, **stated)
        if answer is _ABSENT:
            path.write_text("".join(
                line for line in path.read_text().splitlines(keepends=True)
                if "has_foreign_trust" not in line))
        return load_scenario(path)

    def test_no_answer_loads(self):
        for answer in (_ABSENT, None):
            with self.subTest(answer=answer):
                self.assertIsNone(self._load(answer).config.has_foreign_trust)

    def test_no_answer_refuses_to_compute_and_quotes_the_form(self):
        orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        for answer in (_ABSENT, None):
            with self.subTest(answer=answer):
                with self.assertRaisesRegex(
                        ValueError, "^foreign_trust_not_answered: ") as ctx:
                    orch.compute_federal(self._load(answer))
                self.assertIn("has_foreign_trust", str(ctx.exception))
                self.assertIn(_QUESTION, str(ctx.exception))

    def test_yes_refuses(self):
        with self.assertRaises(NotImplementedError) as ctx:
            self._load(True)
        self.assertIn(_QUESTION, str(ctx.exception))

    def test_no_loads(self):
        self.assertIs(self._load(False).config.has_foreign_trust, False)

    def test_only_true_or_false_is_an_answer(self):
        for answer in ("no", "false", 0, 1):
            with self.subTest(answer=answer):
                with self.assertRaisesRegex(ValueError, "true or false"):
                    self._load(answer)

    def test_an_answer_before_2026_refuses(self):
        self.assertEqual(years.FOREIGN_TRUST_QUESTION_FIRST_YEAR, 2026)
        for year in years.FEDERAL_YEARS:
            for answer in (True, False):
                with self.subTest(year=year, answer=answer):
                    with self.assertRaisesRegex(ValueError, "remove it"):
                        self._load(answer, year)
            self.assertIsNone(self._load(year=year).config.has_foreign_trust)


class SCorporationTests(_Case):
    def test_an_s_corporation_file_is_not_asked(self):
        # With 2026 on, the file loads and its corporate return computes.
        data = yaml.safe_load(
            (REPO_ROOT / "tests/fixtures/scorp_v1_smoke.yaml").read_text())
        data["config"]["year"] = 2026
        self.assertNotIn("has_foreign_trust", data["config"])
        path = self.tmp / "scorp.yaml"
        path.write_text(yaml.safe_dump(data))
        orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        self.assertTrue(orch.compute_corporate(load_scenario(path)))


class PrintTests(_Case):
    """A return built in code never passes through the loader."""

    def test_nothing_prints_without_a_no_to_both_questions(self):
        orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        for key in ("has_foreign_accounts", "has_foreign_trust"):
            for answer in (None, True):
                with self.subTest(key=key, answer=answer):
                    scenario = _scenario(wages=60_000.0)
                    scenario.config.us_work_authorized = True
                    setattr(scenario.config, key, answer)
                    with self.assertRaisesRegex(
                            NotImplementedError,
                            f"^foreign_questions_not_no: .*`{key}`"):
                        refuse_unless_foreign_answers_are_no(scenario.config)
                    with self.assertRaisesRegex(
                            (ValueError, NotImplementedError), key):
                        orch.run_full_return(scenario, self.tmp / "out")
                    self.assertFalse((self.tmp / "out").exists())

    def test_earlier_years_are_not_asked(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                refuse_unless_foreign_answers_are_no(
                    _scenario(year=year).config)


if __name__ == "__main__":
    unittest.main()
