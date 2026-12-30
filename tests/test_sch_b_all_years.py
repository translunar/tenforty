"""Schedule B for 2021-2025: Part III, both spouses' names, and totals that
match Form 1040. The 2026 form has its own tests (test_sch_b_2026.py)."""
import tempfile
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty import years
from tenforty.forms import f1040x, sch_b, sch_e_part_ii
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_4868 import Pdf4868
from tenforty.mappings.pdf_sch_b import PdfSchB
from tenforty.models import AmendmentCase, FilingStatus
from tenforty.orchestrator import _PDFS_ROOT, ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.helpers import SPREADSHEETS_DIR
from tests.test_eic_2026_refusal import _write_yaml
from tests.test_sch_b_2026 import _number, full_return

# Where each year's form puts the four boxes of lines 7a and 8, read from the
# templates: 7a's own question, then line 8. (7a's second question is c1_2.)
_PAGE = "topmostSubform[0].Page1[0]."
_NO = {year: {f"{_PAGE}{'TagcorrectingSubform[0].' if year == 2025 else ''}"
              "c1_1[1]", f"{_PAGE}c1_3[1]"} for year in years.FEDERAL_YEARS}
_SPOUSE = {"filing_status": FilingStatus.MARRIED_FILING_JOINTLY,
           "spouse_first_name": "Blake", "spouse_last_name": "Rivers",
           "spouse_ssn": "000-00-0001", "spouse_birthdate": "1985-05-01"}


def _return(year, joint=False, **parts):
    scenario = full_return(year=year, **{
        "has_foreign_trust": False, **(_SPOUSE if joint else {}), **parts})
    scenario.config.us_work_authorized = None
    scenario.config.acknowledges_no_source_documents = True
    scenario.config.prior_year_itemized = False
    if joint:
        scenario.w2s[0].owner = "taxpayer"
    return scenario


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")

    def _print(self, scenario):
        return self.orch.run_full_return(
            scenario, self.tmp / f"out-{scenario.config.year}")


class ForeignTrustTests(_TestCase):

    def test_both_no_boxes_print_and_nothing_else_in_part_iii(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                _, emitted = self._print(_return(year))
                ticked = {
                    name for name, field in PdfReader(
                        emitted["sch_b"]).get_fields().items()
                    if field.get("/FT") == "/Btn"
                    and field.get("/V") not in (None, "/Off", "")}
                self.assertEqual(ticked, _NO[year])

    def test_the_no_boxes_are_under_the_no_caption(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                fields = PdfReader(
                    _PDFS_ROOT / f"federal/{year}/f1040sb.pdf").get_fields()
                left = {n: float(fields[n].indirect_reference.get_object()[
                    "/Rect"][0]) for n in fields if ".c1_" in n
                    and n.endswith("]") and fields[n].indirect_reference
                    and "/Rect" in fields[n].indirect_reference.get_object()}
                for no in _NO[year]:
                    yes = no[:-2] + "0]"
                    self.assertGreater(left[no], left[yes])

    def test_no_answer_refuses_only_when_schedule_b_would_print(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.orch.compute_federal(_return(year, has_foreign_trust=None))
                with self.assertRaisesRegex(
                        NotImplementedError,
                        "^foreign_questions_not_no: .*`has_foreign_trust`"):
                    self._print(_return(year, has_foreign_trust=None))
                self.assertFalse((self.tmp / f"out-{year}").exists())
                _, emitted = self._print(_return(
                    year, has_foreign_trust=None, interest=(100.0,),
                    dividends=()))
                self.assertNotIn("sch_b", emitted)
                self.assertIn("1040", emitted)

    def test_yes_always_refuses_at_load(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                with self.assertRaisesRegex(
                        NotImplementedError, f"During {year}, .*foreign trust"):
                    load_scenario(_write_yaml(
                        self.tmp, year=year, wages=60_000.0,
                        has_foreign_trust=True))

    def test_other_answers(self):
        for year in years.FEDERAL_YEARS:
            for answer in (None, False):
                with self.subTest(year=year, answer=answer):
                    self.assertIs(load_scenario(_write_yaml(
                        self.tmp, year=year, wages=60_000.0,
                        has_foreign_trust=answer)).config.has_foreign_trust,
                        answer)
            with self.subTest(year=year, answer="no"):
                with self.assertRaisesRegex(ValueError, "true or false"):
                    load_scenario(_write_yaml(
                        self.tmp, year=year, wages=60_000.0,
                        has_foreign_trust="no"))


class NameTests(_TestCase):

    def _names(self, scenario):
        year = scenario.config.year
        _, emitted = self._print(scenario)
        return [PdfReader(emitted[form]).get_fields()[
                    mapping.get_mapping(year)[key]].get("/V")
                for form, mapping, key in (
                    ("sch_b", PdfSchB, "taxpayer_name"),
                    ("4868", Pdf4868, "full_name"))]

    def test_a_joint_return_names_both_spouses(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                scenario = _return(year, joint=True)
                want = f"{scenario.config.full_name} & Blake Rivers"
                self.assertEqual(self._names(scenario), [want, want])

    def test_other_returns_name_the_filer(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                scenario = _return(year)
                self.assertEqual(self._names(scenario),
                                 [scenario.config.full_name] * 2)

    def test_names_that_would_be_cut_off_refuse(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                with self.assertRaisesRegex(
                        NotImplementedError, "^names_do_not_fit: "):
                    self._print(_return(
                        year, joint=True, spouse_last_name="Longname" * 12))
                self.assertFalse((self.tmp / f"out-{year}").exists())


    def test_each_form_refuses_names_too_long_for_it(self):
        scenario = _return(2025, joint=True, spouse_last_name="Longname" * 12)
        specs = self.orch._federal_individual_emit_specs(
            scenario, self.orch.compute_federal(scenario))
        refusals = {s.name: s.refusal or "" for s in specs}
        self.assertRegex(refusals["sch_b"], "^names_do_not_fit: Schedule B ")
        self.assertRegex(refusals["4868"], "^names_do_not_fit: Form 4868 ")
        self.assertEqual(refusals["1040"], "")


class AmendedReturnTests(_TestCase):
    """A form an amended packet leaves out must not stop the packet."""

    def _amend(self, original, amended):
        filed = self.orch.compute_federal(original)
        path = self.tmp / "filed.yaml"
        path.write_text(yaml.safe_dump(
            {k: filed[k] for k in f1040x.REQUIRED_FILED_KEYS}))
        unused = self.tmp / "unused_ca.yaml"
        unused.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        manifest = self.orch.run_amendment_packet(
            original, amended, AmendmentCase(
                year=2025, explanation="Corrected.",
                original_refund_received=max(0.0, float(filed["overpaid"])),
                original_refund_applied=0.0, original_tax_paid=0.0),
            path, unused, self.tmp / "packet")
        return {f.filename for f in manifest.mailed_files}

    def test_no_trust_answer_stops_only_a_changed_schedule_b(self):
        original = _return(2025, has_foreign_trust=None)
        self.assertNotIn("f1040sb_2025.pdf", self._amend(
            original, _return(2025, has_foreign_trust=None,
                              acknowledges_unlimited_at_risk=False)))
        with self.assertRaisesRegex(
                NotImplementedError, "^foreign_questions_not_no: "):
            self._amend(original, _return(2025, has_foreign_trust=None,
                                          interest=(3_000.0,)))

    def test_names_too_long_for_form_4868_do_not_stop_it(self):
        # Schedule B does not print either, and nothing else needs the names
        # in one box.
        parts = dict(joint=True, spouse_last_name="Longname" * 12,
                     interest=(100.0,), dividends=())
        self.assertIn("f1040x_2025.pdf", self._amend(
            _return(2025, **parts), _return(2025, **parts)))


class RoundingTests(_TestCase):

    def test_schedule_b_and_form_1040_print_the_same_totals(self):
        for year in years.FEDERAL_YEARS:
            for amounts, total in (
                    ((1_000.60, 1_000.60), 2_001),
                    ((1_000.40,) * 3, 3_001),
                    ((749.60, 750.25, 0.25), 1_500),
                    ((1_620.37, 74.21, 11.92), 1_707)):
                with self.subTest(year=year, amounts=amounts):
                    results, emitted = self._print(_return(
                        year, interest=amounts, dividends=amounts))
                    schedule = PdfReader(emitted["sch_b"]).get_fields()
                    form = PdfReader(emitted["1040"]).get_fields()
                    b, f = (PdfSchB.get_mapping(year),
                            Pdf1040.get_mapping(year))
                    for key, line in (
                            ("taxable_interest", "taxable_interest"),
                            ("total_ordinary_dividends",
                             "ordinary_dividends")):
                        self.assertEqual(
                            _number(schedule[b[key]].get("/V")), total)
                        self.assertEqual(
                            _number(form[f[line]].get("/V")), total)
                    self.assertEqual(results["qualified_dividends"], total)

    def test_k1_amounts_are_added_with_their_cents(self):
        pair = (500.30, 500.30)
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                scenario = _return(year, interest=(500.30,),
                                   dividends=(500.30,), k1s=(pair, pair))
                for k1 in scenario.schedule_k1s:
                    k1.qualified_dividends = k1.ordinary_dividends
                results = self.orch.compute_federal(scenario)
                _, fanout = sch_e_part_ii.compute(scenario, upstream={})
                values = sch_b.compute(scenario, {"k1_fanout": fanout})
                self.assertEqual(
                    [values["taxable_interest"],
                     values["total_ordinary_dividends"],
                     results["taxable_interest"],
                     results["ordinary_dividends"],
                     results["qualified_dividends"]], [1_501] * 5)

    def test_a_total_that_differs_from_form_1040_refuses(self):
        for year in years.FEDERAL_YEARS:
            for key in ("taxable_interest", "ordinary_dividends"):
                with self.subTest(year=year, key=key):
                    scenario = _return(year)
                    results = self.orch.compute_federal(scenario)
                    results[key] += 1
                    with self.assertRaisesRegex(
                            NotImplementedError,
                            "^schedule_b_total_mismatch: "):
                        self.orch.emit_pdfs(
                            scenario, results, self.tmp / "mismatch")


if __name__ == "__main__":
    unittest.main()
