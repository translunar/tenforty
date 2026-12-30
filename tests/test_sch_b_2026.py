"""The 2026 Schedule B, filled and read back, beside the Form 1040 it feeds.

Field names are read from the probe render (pdfs/federal/2026/f1040sb.probe.pdf).
"""
import unittest
from unittest import mock

from pypdf import PdfReader

from tenforty import years
from tenforty.declarations.sch_b import DECLARATIONS
from tenforty.declarations.validate import validate
from tenforty.forms import sch_b, sch_e_part_ii
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_sch_b import PdfSchB
from tenforty.models import (
    EntityType, FilingStatus, Form1099DIV, Form1099INT, ScheduleK1,
)
from tenforty.verification import checks
from tenforty.verification.coverage import coverage_cells
from tests.helpers import REPO_ROOT
from tests.test_eic_2026_refusal import _scenario
from tests.test_f1040_2026 import _Case

MFJ = FilingStatus.MARRIED_FILING_JOINTLY
_P1 = "topmostSubform[0].Page1[0]."
_NO_7A, _NO_8 = "TagcorrectingSubform[0].c1_1[1]", "c1_3[1]"


def full_return(interest=(1_200.25, 900.25), dividends=(400.50, 350.50),
                k1s=(), **config):
    """Wages, interest over $1,500 and dividends."""
    scenario = _scenario(
        wages=62_000.0,
        form1099_int=[Form1099INT(payer=f"Synthetic Bank {n}", interest=a)
                      for n, a in enumerate(interest, 1)],
        form1099_div=[Form1099DIV(payer=f"Synthetic Fund {n}",
                                  ordinary_dividends=a, qualified_dividends=a)
                      for n, a in enumerate(dividends, 1)],
        schedule_k1s=[ScheduleK1(
            entity_name=f"Synthetic Corp {n}", entity_ein="00-0000000",
            entity_type=EntityType.S_CORP, material_participation=True,
            interest_income=a, ordinary_dividends=b)
            for n, (a, b) in enumerate(k1s, 1)])
    scenario.w2s[0].federal_tax_withheld = 5_000.0
    for name, value in {
            "address": "1 Test Street", "address_city": "Testville",
            "address_state": "CA", "address_zip": "00001",
            "us_work_authorized": True, "acknowledges_unlimited_at_risk": True,
            "basis_tracked_externally": True, **config}.items():
        setattr(scenario.config, name, value)
    return scenario


def _number(text) -> int:
    return int(str(text or "0").replace(",", ""))


class FullPrintTests(_Case):
    """Wages, interest and dividends print all three forms."""

    def setUp(self):
        super().setUp()
        self.scenario = full_return()
        self.results, self.emitted = self.orch.run_full_return(
            self.scenario, self.tmp / "out")
        fields = PdfReader(str(self.emitted["sch_b"])).get_fields()
        mapping = PdfSchB.get_mapping(2026)
        self.printed = {key: fields[path].get("/V")
                        for key, path in mapping.items()}

    def test_both_entries_print_the_three_forms(self):
        self.assertEqual(set(self.emitted), {"1040", "4868", "sch_b"})
        self.assertEqual(
            set(self.orch.emit_pdfs(self.scenario, self.results,
                                    self.tmp / "again")),
            {"1040", "4868", "sch_b"})

    def test_payers_print_in_order_and_the_rest_stay_blank(self):
        for kind, amounts in (("interest", (1_200, 900)),
                              ("dividend", (401, 351))):
            name = {"interest": "Bank", "dividend": "Fund"}[kind]
            for n, amount in enumerate(amounts, 1):
                with self.subTest(kind=kind, row=n):
                    self.assertEqual(self.printed[f"{kind}_payer_{n}"],
                                     f"Synthetic {name} {n}")
                    self.assertEqual(
                        _number(self.printed[f"{kind}_amount_{n}"]), amount)
            self.assertFalse(self.printed[f"{kind}_payer_3"])

    def test_totals_match_form_1040_as_printed(self):
        form = PdfReader(str(self.emitted["1040"])).get_fields()
        table = {"taxable_interest": 2_101, "total_ordinary_dividends": 751}
        m1040 = Pdf1040.get_mapping(2026)
        for key, line in (("taxable_interest", "taxable_interest"),
                          ("total_ordinary_dividends", "ordinary_dividends")):
            with self.subTest(key=key):
                self.assertEqual(_number(self.printed[key]), table[key])
                self.assertEqual(_number(form[m1040[line]].get("/V")),
                                 table[key])
        self.assertEqual(_number(self.printed["total_interest"]), 2_101)

    def test_only_no_is_ticked_on_7a_and_8(self):
        self.assertEqual(self._boxes_on(self.emitted["sch_b"]),
                         {f"Page1[0].{_NO_7A}", f"Page1[0].{_NO_8}"})


class DeclarationTests(_Case):
    """The harness's checks on real 2026 prints. Its batteries cannot emit a
    year that is off, so these returns stand in until 2026 is switched on."""
    DECLARED = DECLARATIONS[2026]

    def _records(self):
        for name, scenario in {
                "two payers": full_return(),
                "every row": full_return(interest=(200.0,) * 14,
                                         dividends=(150.0,) * 15),
                "dividends only": full_return(interest=(),
                                              dividends=(1_800.0,)),
                "interest only": full_return(dividends=())}.items():
            _, emitted = self.orch.run_full_return(scenario, self.tmp / name)
            for record in emitted.record:
                if record.form == ("federal", "sch_b"):
                    yield name, record

    def test_the_declaration_is_valid(self):
        self.assertEqual(validate(self.DECLARED,
                                  siblings=DECLARATIONS.values()), [])

    def test_every_check_passes_and_every_cell_is_seen(self):
        records = list(self._records())
        self.assertEqual(len(records), 4)
        for name, record in records:
            with self.subTest(name):
                self.assertEqual([
                    *checks.check_value(record, self.DECLARED),
                    *checks.check_placement(
                        REPO_ROOT / "pdfs/federal/2026/f1040sb.pdf",
                        self.DECLARED, record.spec),
                    *checks.check_ink(record, self.DECLARED),
                    *checks.check_option_groups(record, self.DECLARED),
                    *checks.check_repeater_rows(record.spec, self.DECLARED)],
                    [])
        self.assertEqual(
            coverage_cells(records, [self.DECLARED]).uncovered, ())

    def test_switching_the_year_on_requires_battery_rows(self):
        def missing():
            return {key for _, key, _, _ in coverage_cells([]).uncovered}
        self.assertNotIn(2026, missing())
        with mock.patch.object(years, "FEDERAL_YEARS",
                               (*years.FEDERAL_YEARS, 2026)):
            self.assertIn(2026, missing())


class QualifiedDividendTests(_Case):
    def test_line_3a_never_exceeds_3b(self):
        # All qualified: 400.50 and 350.50 are 751 on both lines, not 752.
        for kind, scenario in {
                "two 1099s": full_return(dividends=(400.50, 350.50)),
                "1099 and K-1": self._with_k1(400.50, 350.50),
                "three K-1s": self._with_k1(0.0, 100.20, 100.20, 100.10),
                }.items():
            with self.subTest(kind):
                results = self.orch.compute_federal(scenario)
                self.assertEqual(results["qualified_dividends"],
                                 results["ordinary_dividends"])

    def _with_k1(self, on_1099, *on_k1s):
        scenario = full_return(
            dividends=(on_1099,) if on_1099 else (),
            k1s=[(0.0, amount) for amount in on_k1s])
        for k1 in scenario.schedule_k1s:
            k1.qualified_dividends = k1.ordinary_dividends
        return scenario


class HeaderTests(_Case):
    def _name(self, scenario):
        _, emitted = self.orch.run_full_return(scenario, self.tmp / "out")
        return PdfReader(str(emitted["sch_b"])).get_fields()[
            f"{_P1}f1_01[0]"].get("/V")

    def test_a_joint_return_names_both_spouses(self):
        scenario = full_return(
            filing_status=MFJ, spouse_us_work_authorized=False,
            spouse_first_name="Blake", spouse_last_name="Rivers",
            spouse_ssn="000-00-0001", spouse_birthdate="1985-05-01")
        scenario.w2s[0].owner = "taxpayer"
        self.assertEqual(self._name(scenario),
                         f"{scenario.config.full_name} & Blake Rivers")

    def test_part_iii_prints_for_dividends_alone(self):
        _, emitted = self.orch.run_full_return(
            full_return(interest=(), dividends=(1_800.0,)), self.tmp / "out")
        self.assertEqual(self._boxes_on(emitted["sch_b"]),
                         {f"Page1[0].{_NO_7A}", f"Page1[0].{_NO_8}"})


class PartIIITests(_Case):
    def test_no_is_ticked_only_for_that_answer(self):
        boxes = {"has_foreign_accounts": "foreign_accounts_no",
                 "has_foreign_trust": "foreign_trust_no"}
        for asked, box in boxes.items():
            for answer in (None, True, False):
                with self.subTest(asked=asked, answer=answer):
                    values = sch_b.compute(
                        full_return(**{asked: answer}), {})
                    self.assertEqual(
                        {b: values[b] for b in boxes.values()},
                        {b: b != box or answer is False
                         for b in boxes.values()})

    def test_earlier_years_have_no_part_iii_values(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.assertFalse({"foreign_accounts_no", "foreign_trust_no"}
                                 & set(sch_b.compute(_scenario(year=year), {})))


class RoundingTests(_Case):
    """Add the cents, round only the total, and match Form 1040."""

    def _totals(self, scenario):
        results, emitted = self.orch.run_full_return(
            scenario, self.tmp / "out")
        fields = PdfReader(str(emitted["sch_b"])).get_fields()
        mapping = PdfSchB.get_mapping(2026)
        printed = tuple(_number(fields[mapping[key]].get("/V")) for key in (
            "taxable_interest", "total_ordinary_dividends"))
        self.assertEqual(
            printed, (results["taxable_interest"],
                      results["ordinary_dividends"]))
        return printed

    def test_from_each_source(self):
        pair = (1_000.60, 1_000.60)
        for name, parts, want in (
                ("1099s", {"interest": pair, "dividends": pair},
                 (2_001, 2_001)),
                ("K-1s", {"interest": (), "dividends": (),
                          "k1s": (pair, pair)}, (2_001, 2_001)),
                ("both", {"interest": (1_000.30,), "dividends": (1_000.30,),
                          "k1s": ((1_000.30, 1_000.30),)}, (2_001, 2_001)),
                ("rounding down", {"interest": (1_000.40,) * 3,
                                   "dividends": (1_000.40,) * 3},
                 (3_001, 3_001)),
                # In binary these add up to just under the half dollar.
                ("half dollar", {"interest": (1_620.37, 74.21, 11.92),
                                 "dividends": (1_620.37, 74.21, 11.92)},
                 (1_707, 1_707))):
            with self.subTest(name):
                self.assertEqual(self._computed_or_printed(
                    full_return(**parts)), want)

    def _computed_or_printed(self, scenario):
        # A K-1 also needs Schedule E, which is still waiting, so compare the
        # two computations rather than two printed pages.
        if not scenario.schedule_k1s:
            return self._totals(scenario)
        results = self.orch.compute_federal(scenario)
        _, fanout = sch_e_part_ii.compute(scenario, upstream={})
        values = sch_b.compute(scenario, {"k1_fanout": fanout})
        totals = (values["taxable_interest"],
                  values["total_ordinary_dividends"])
        self.assertEqual(totals, (results["taxable_interest"],
                                  results["ordinary_dividends"]))
        return totals

    def test_a_total_that_differs_from_form_1040_refuses(self):
        for key in ("taxable_interest", "ordinary_dividends"):
            with self.subTest(key):
                scenario = full_return()
                results = self.orch.compute_federal(scenario)
                results[key] += 1
                with self.assertRaisesRegex(
                        NotImplementedError, "^schedule_b_total_mismatch: "):
                    self.orch.emit_pdfs(scenario, results, self.tmp / "out")
                self.assertFalse((self.tmp / "out").exists())


if __name__ == "__main__":
    unittest.main()
