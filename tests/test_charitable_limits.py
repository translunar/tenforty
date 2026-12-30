"""Limits on gifts to charity as a share of AGI (issue 50)."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

from tenforty import __main__ as cli
from tenforty import charitable
from tenforty.forms import sch_a
from tenforty.forms.f1040x import REQUIRED_FILED_KEYS
from tenforty.models import AmendmentCase, CA540Return
from tenforty.params.federal import load
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.summary import SNAPSHOT_SCHEMA, cover_table
from tests.synthetic_year_2026 import synthetic_2026
from tests.helpers import CA_SCOPE_OUT_FIELDS
from tests.test_mortgage_insurance import computed, data, loaded

ALL_CASH = "charitable_gifts_all_cash_to_public_charities"
ELECTION = "elects_2021_qualified_charitable_contributions"
YEARS = (2021, 2022, 2023, 2024, 2025)
LATER_YEARS = YEARS[1:]
AGI = 100_000


def gifts(amount, year=2024, interest=20_000.0, wages=float(AGI), **answers):
    contents = data(year, wages=wages, **answers, itemized_deductions={
        "mortgage_interest": interest, "charitable_contributions": amount})
    contents["config"]["acknowledges_no_source_documents"] = True
    return contents


class Asks(unittest.TestCase):
    def refuses(self, contents, *phrases):
        with self.assertRaises((ValueError, NotImplementedError)) as caught:
            computed(loaded(contents))
        for phrase in phrases:
            self.assertIn(phrase, str(caught.exception))


class QuestionTests(Asks):
    def test_unanswered(self):
        for year in YEARS:
            with self.subTest(year=year):
                self.refuses(gifts(20_001.0, year), ALL_CASH, "20%",
                             "cash or check", "for the use of")
                computed(loaded(gifts(20_000.0, year)))

    def test_not_all_cash(self):
        for year in YEARS:
            with self.subTest(year=year):
                self.refuses(gifts(20_001.0, year, **{ALL_CASH: False}),
                             "Publication 526")
                computed(loaded(gifts(20_000.0, year, **{ALL_CASH: False})))

    def test_it_is_not_asked_when_the_gifts_cannot_matter(self):
        # 7,000 is over 20% of AGI, but the standard deduction still wins.
        result = computed(loaded(gifts(7_000.0, interest=0.0, wages=30_000.0)))
        self.assertGreater(result["standard_deduction"], 0)

    def test_the_gifts_themselves_can_make_itemizing_win(self):
        standard = load(2024).standard_deduction["single"]
        upstream = {"f1040": {"agi": 50_000}}
        with self.assertRaisesRegex(ValueError, ALL_CASH):
            sch_a.compute(loaded(gifts(float(standard), interest=0.0)),
                          upstream)     # a tie itemizes
        sch_a.compute(loaded(gifts(standard - 1.0, interest=0.0)), upstream)

    def test_the_election_when_it_matters(self):
        answered = {ALL_CASH: True}
        self.refuses(gifts(60_001.0, 2021, **answered), ELECTION,
                     "donor advised fund")
        computed(loaded(gifts(60_000.0, 2021, **answered)))
        # At this income the standard deduction wins with or without it. (Asked
        # of Schedule A directly: a whole return would stop at the EIC.)
        out = sch_a.compute(
            loaded(gifts(9_000.0, 2021, interest=0.0, **answered)),
            {"f1040": {"agi": 10_000}})
        self.assertEqual(out["schedule_a_total"], 6_000)

    def test_the_election_belongs_to_2021(self):
        for year in LATER_YEARS:
            with self.subTest(year=year):
                self.refuses(gifts(1.0, year, **{ELECTION: False}),
                             ELECTION, "2021")

    def test_quoted_answers_refuse(self):
        for key in (ALL_CASH, ELECTION):
            with self.subTest(key=key):
                self.refuses(gifts(1.0, 2021, **{key: "true"}), key)

    def test_2026_asks_too_and_still_refuses_over_the_limit(self):
        with synthetic_2026(charitable_agi_floor_pct=0.01):
            self.refuses(gifts(20_001.0, 2026), ALL_CASH)
            self.refuses(gifts(20_001.0, 2026, **{ALL_CASH: False}),
                         "Publication 526")
            self.refuses(gifts(60_001.0, 2026, **{ALL_CASH: True}),
                         "carryover")


class LimitTests(Asks):
    def _result(self, contents):
        return computed(loaded(contents))

    def test_sixty_percent_and_the_rest_carries_forward(self):
        for year in LATER_YEARS:
            for amount, deducted, carried in (
                    (60_000.0, 60_000, None), (60_001.0, 60_000, 1),
                    (75_000.0, 60_000, 15_000)):
                with self.subTest(year=year, amount=amount):
                    r = self._result(gifts(amount, year, **{ALL_CASH: True}))
                    self.assertEqual(r["schedule_a_total"], 20_000 + deducted)
                    self.assertEqual(
                        r.get("charitable_carryforward"), carried)
                    self.assertNotIn("qualified_contributions_elected", r)

    def test_2021_with_and_without_the_election(self):
        for elects, amount, deducted, carried in (
                (False, 75_000.0, 60_000, 15_000),
                (True, 75_000.0, 75_000, None),
                (True, 100_000.0, 100_000, None),
                (True, 120_000.0, 100_000, 20_000)):
            with self.subTest(elects=elects, amount=amount):
                r = self._result(gifts(
                    amount, 2021, **{ALL_CASH: True, ELECTION: elects}))
                self.assertEqual(r["schedule_a_total"], 20_000 + deducted)
                self.assertEqual(r.get("charitable_carryforward"), carried)
                self.assertEqual(r.get("qualified_contributions_elected"),
                                 deducted if elects else None)

    def test_an_election_that_changes_nothing_is_not_reported(self):
        r = self._result(gifts(
            60_000.0, 2021, **{ALL_CASH: True, ELECTION: True}))
        self.assertNotIn("qualified_contributions_elected", r)

    def test_a_standard_deduction_filer_makes_no_election(self):
        contents = gifts(19_000.0, 2021, interest=0.0, wages=30_000.0,
                         **{ALL_CASH: True, ELECTION: True})
        contents["config"].update(
            filing_status="married_filing_jointly", spouse_first_name="Sam",
            spouse_last_name="Example", spouse_ssn="000-00-0002",
            spouse_birthdate="1985-06-15")
        contents["w2s"][0]["owner"] = "taxpayer"
        r = self._result(contents)
        self.assertGreater(r["standard_deduction"], 0)
        self.assertNotIn("qualified_contributions_elected", r)

    def test_schedule_a_prints_the_deductible_amount(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, emitted = ReturnOrchestrator(
                spreadsheets_dir=Path(tmp), work_dir=Path(tmp)
            ).run_full_return(
                loaded(gifts(75_000.0, **{ALL_CASH: True})), Path(tmp) / "o")
            values = [f.get("/V") for f in charitable_fields(
                emitted["sch_a"])]
        self.assertIn("60000", values)
        self.assertNotIn("75000", values)


def charitable_fields(path):
    from pypdf import PdfReader
    return (PdfReader(str(path)).get_fields() or {}).values()


class CaliforniaTests(Asks):
    def _california(self, contents):
        contents["config"].update(dict.fromkeys(CA_SCOPE_OUT_FIELDS, True))
        s = loaded(contents)
        with tempfile.TemporaryDirectory() as tmp:
            o = ReturnOrchestrator(
                spreadsheets_dir=Path(tmp), work_dir=Path(tmp))
            return o._compute_ca_results(
                s, CA540Return(), o.compute_federal(s))

    def test_over_half_of_agi_is_limited(self):
        # The printed returns are in test_ca_gift_limit.
        for year in YEARS:
            for given in (50_000.0, 50_001.0):
                with self.subTest(year=year, given=given):
                    results = self._california(
                        gifts(given, year, **{ALL_CASH: True}))
                    self.assertEqual(
                        results["sch_ca_part_ii_charity"], 50_000)


class AmendedPacketTests(unittest.TestCase):
    def test_the_manifest_carries_the_election_note(self):
        s = loaded(gifts(10_000.0, 2021))
        amended = loaded(gifts(
            75_000.0, 2021, **{ALL_CASH: True, ELECTION: True}))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            o = ReturnOrchestrator(spreadsheets_dir=root, work_dir=root)
            results = o.compute_federal(s)
            filed = root / "filed.yaml"
            filed.write_text(yaml.safe_dump(
                {k: results[k] for k in REQUIRED_FILED_KEYS}))
            manifest = o.run_amendment_packet(s, amended, AmendmentCase(
                year=2021, explanation="Corrected gifts.",
                original_refund_received=0.0, original_refund_applied=0.0,
                original_tax_paid=0.0), filed, None, root / "out")
            text = (root / "out" / "packet_manifest.txt").read_text()
        self.assertTrue(any("75000" in c for c in manifest.caveats))
        self.assertIn("75000", " ".join(text.split()))


class NoteTests(unittest.TestCase):
    CARRY = {"charitable_carryforward": 15_000}
    ELECTED = {"qualified_contributions_elected": 75_000}

    def test_the_carryforward_note(self):
        note, = charitable.notes(self.CARRY)
        self.assertIn("$15,000", note)
        self.assertIn("later years", note)

    def test_the_election_note_gives_the_amount_and_the_place(self):
        note, = charitable.notes(self.ELECTED)
        for phrase in ("BEFORE YOU MAIL", "75000", "dotted line",
                       "Schedule A, line 11", "by hand"):
            self.assertIn(phrase, note)

    def test_other_returns_have_no_note(self):
        self.assertEqual(charitable.notes({}), [])

    def test_the_federal_command_prints_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.yaml"
            path.write_text(yaml.safe_dump(gifts(
                120_000.0, 2021, **{ALL_CASH: True, ELECTION: True})))
            out = io.StringIO()
            with redirect_stdout(out), mock.patch(
                    "sys.argv", ["tenforty", "federal", str(path)]):
                self.assertEqual(cli.main(), 0)
        self.assertIn("BEFORE YOU MAIL", out.getvalue())
        self.assertIn("$20,000", out.getvalue())

    def test_the_cover_sheet_shows_both(self):
        table = cover_table([{
            "schema": SNAPSHOT_SCHEMA, "year": 2021, "label": "Original", "results": {
                "agi": 1, **self.CARRY, **self.ELECTED}}])
        text = str(table)
        self.assertIn("Write by hand on Schedule A line 11", text)
        self.assertIn("75,000", text)
        self.assertIn("Gifts carried to later years", text)
        self.assertIn("15,000", text)


if __name__ == "__main__":
    unittest.main()
