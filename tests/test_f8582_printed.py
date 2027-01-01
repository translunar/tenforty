"""Form 8582 for 2021 to 2025, filled and read back.

A return whose passive losses are limited is refused, so only a loss allowed in
full prints. That reaches Parts I to VI; Parts VII to IX divide a loss that is
not allowed. The five blanks number their fields alike; 2024 leaves out the
leading zeros. Read by eye from a render of each blank with every field filled
with its own name.
"""
import unittest

from pypdf import PdfReader

from tenforty.forms import f8582, sch_e, sch_e_part_ii
from tenforty.mappings.pdf_f8582 import PdfF8582
from tenforty.models import FilingStatus
from tests.passive_returns import (
    LIMITED, YEARS, PassiveCase, k1, passive, rental,
)

_LINES = {line: ("f1", n) for n, line in enumerate(
    ("1a", "1b", "1c", "1d", "2a", "2b", "2c", "2d", "3", "4", "5", "6", "7",
     "8", "9", "10", "11"), 3)}
_LISTS = {
    "IV": ("f1", 20, ("name", "income", "loss", "prior", "gain", "over")),
    "V": ("f2", 1, ("name", "income", "loss", "prior", "gain", "over")),
    "VI": ("f2", 36, ("name", "where", "loss", "ratio", "share", "left")),
}
_TOTALS = {
    "IV": {"income": ("f1", 50), "loss": ("f1", 51), "prior": ("f1", 52)},
    "V": {"income": ("f2", 31), "loss": ("f2", 32), "prior": ("f2", 33)},
    "VI": {"loss": ("f2", 66), "share": ("f2", 68), "left": ("f2", 69)},
}


class _Form(PassiveCase):
    def _print(self, scenario):
        year = scenario.config.year
        _, emitted = self.orch.run_full_return(
            scenario, self.tmp / f"out-{year}")
        self.assertIn("f8582", emitted)
        self.fields = {}
        for path, field in PdfReader(
                str(emitted["f8582"])).get_fields().items():
            page, _, number = path.split(".")[-1].split("[")[0].partition("_")
            if number.isdigit():
                self.fields[page, int(number)] = str(field.get("/V") or "")

    def _lines(self):
        return {line: int(self.fields[cell].replace(",", ""))
                for line, cell in _LINES.items() if self.fields[cell]}

    def _list(self, part):
        page, first, columns = _LISTS[part]
        rows = []
        for n in range(5):
            row = {column: value for i, column in enumerate(columns)
                   if (value := self.fields[page, first + 6 * n + i])}
            if row:
                rows.append(row)
        return rows, {column: self.fields[cell] for column, cell
                      in _TOTALS[part].items() if self.fields[cell]}

    def _unused(self, *parts):
        """Nothing is written in the parts named, or in Parts VII to IX."""
        self.assertEqual({cell: v for cell, v in self.fields.items() if v
                          and (cell[0] == "f3" or cell >= ("f2", 70))}, {})
        for part in parts:
            self.assertEqual(self._list(part), ([], {}))


class PrintTests(_Form):
    def test_every_part_that_can_be_filled(self):
        for year in YEARS:
            with self.subTest(year):
                self._print(passive(
                    rental("Rental One", 3_000), rental("Rental Two", -10_000),
                    year=year, k1s=[
                        k1("Trading LP", ordinary_business_income=6_000.0),
                        k1("Loss LP", ordinary_business_income=-1_000.0),
                        k1("Building LP", net_rental_real_estate=-5_000.0)]))
                self.assertEqual(self._lines(), {
                    "1a": 3_000, "1b": 15_000, "1c": 0, "1d": -12_000,
                    "2a": 6_000, "2b": 1_000, "2c": 0, "2d": 5_000,
                    "3": -7_000, "4": 7_000, "5": 150_000, "6": 62_000,
                    "7": 88_000, "8": 25_000, "9": 7_000, "10": 9_000,
                    "11": 16_000})
                self.assertEqual(self.fields["f1", 1], "Ada Sample")
                self.assertEqual(self.fields["f1", 2], "000-00-0000")
                self.assertEqual(self._list("IV"), ([
                    {"name": "Rental One", "income": "3000", "gain": "3000"},
                    {"name": "Rental Two", "loss": "10000", "over": "10000"},
                    {"name": "Building LP", "loss": "5000", "over": "5000"}],
                    {"income": "3000", "loss": "15000", "prior": "0"}))
                self.assertEqual(self._list("V"), ([
                    {"name": "Trading LP", "income": "6000", "gain": "6000"},
                    {"name": "Loss LP", "loss": "1000", "over": "1000"}],
                    {"income": "6000", "loss": "1000", "prior": "0"}))
                self.assertEqual(self._list("VI"), ([
                    {"name": "Rental Two", "where": "Sch. E, line 22",
                     "loss": "10000", "ratio": "0.6667", "share": "4667",
                     "left": "5333"},
                    {"name": "Building LP", "where": "Sch. E, line 28",
                     "loss": "5000", "ratio": "0.3333", "share": "2333",
                     "left": "2667"}],
                    {"loss": "15000", "share": "7000", "left": "8000"}))
                self._unused()

    def test_when_line_3_is_not_a_loss_the_form_stops_there(self):
        self._print(passive(rental("Rental One", 9_000),
                            rental("Rental Two", -4_000)))
        self.assertEqual(self._lines(), {
            "1a": 9_000, "1b": 4_000, "1c": 0, "1d": 5_000, "3": 5_000})
        self._unused("V", "VI")

    def test_a_reduced_allowance_that_still_covers_the_loss(self):
        self._print(passive(rental(net=-2_000), wages=145_000.0))
        lines = self._lines()
        self.assertEqual((lines["6"], lines["7"], lines["8"], lines["9"]),
                         (145_000, 5_000, 2_500, 2_000))

    def test_a_loss_hidden_in_a_k1_with_more_income_prints(self):
        self._print(passive(k1s=[k1(
            "Mixed LP", net_rental_real_estate=-2_000.0,
            ordinary_business_income=9_000.0)]))
        self.assertEqual(self._lines(), {
            "1a": 0, "1b": 2_000, "1c": 0, "1d": -2_000, "2a": 9_000,
            "2b": 0, "2c": 0, "2d": 9_000, "3": 7_000})


class GateTests(PassiveCase):
    def _needed(self, scenario):
        return "f8582" in self.orch.run_full_return(
            scenario, self.tmp / "out")[1]

    def test_no_loss_no_form(self):
        for scenario in (
                passive(rental(net=2_000)),
                passive(k1s=[k1(net_rental_real_estate=2_000.0,
                                ordinary_business_income=500.0)]),
                passive(k1s=[k1(materially=True,
                                ordinary_business_income=-500.0)])):
            self.assertFalse(self._needed(scenario))


class RefusalTests(PassiveCase):
    def _refused(self, scenario, words):
        out = self.tmp / "out"
        with self.assertRaisesRegex(NotImplementedError, words):
            self.orch.run_full_return(scenario, out)
        self.assertFalse(out.exists())

    def test_a_limited_loss_never_reaches_the_form(self):
        self._refused(passive(rental(net=-30_000)), LIMITED)
        self._refused(passive(k1s=[
            k1(ordinary_business_income=6_000.0,
               prior_year_passive_loss_carryforward=500.0)]), LIMITED)

    def test_more_activities_than_a_list_holds(self):
        for year in YEARS:
            with self.subTest(year):
                self._refused(passive(
                    *(rental(f"Rental {n}", -1_000) for n in range(3)),
                    year=year,
                    k1s=[k1(f"Building {n} LP", net_rental_real_estate=-500.0)
                         for n in range(3)]),
                    "form_8582_list_full: .*Part IV.*5.*6")

    def test_a_hidden_loss_still_needs_the_answer_to_print(self):
        # The tax does not depend on it, but the form has to pick a list.
        scenario = passive(k1s=[k1(
            net_rental_real_estate=-2_000.0, actively_participated=None,
            ordinary_business_income=9_000.0)])
        self.assertEqual(self.agi(scenario), 69_000)
        self._refused(scenario, r"schedule_k1s\[0\].actively_participated")


class ValueTests(unittest.TestCase):
    def _values(self, scenario, magi=62_000.0):
        _, fanout = sch_e_part_ii.compute(scenario, upstream={})
        return f8582.printed_values(scenario, {
            "f1040": {"magi": magi}, "k1_fanout": fanout,
            "sch_e": sch_e.compute(scenario, {})})

    def test_a_married_separate_filer_living_apart_has_half_the_allowance(self):
        values = self._values(passive(
            rental(net=-10_000),
            filing_status=FilingStatus.MARRIED_FILING_SEPARATELY,
            mfs_lived_with_spouse_any_time=False), magi=20_000.0)
        self.assertEqual(values["f8582_allowance_income_ceiling"], 75_000)
        self.assertEqual(values["f8582_modified_agi"], 30_000)
        self.assertEqual(values["f8582_allowance_limit"], 12_500)

    def test_a_loss_that_is_not_covered_is_a_fault_here(self):
        for magi in (130_000.0, 160_000.0):
            with (self.subTest(magi=magi),
                  self.assertRaisesRegex(ValueError, "Form 8582 line 11")):
                self._values(passive(rental(net=-20_000)), magi)

    def test_every_value_has_a_field(self):
        values = self._values(passive(
            rental("Rental One", -10_000), rental("Rental Two", 500),
            k1s=[k1(ordinary_business_income=6_000.0)]))
        for year in YEARS:
            with self.subTest(year):
                self.assertLessEqual(
                    set(values), set(PdfF8582.get_mapping(year)["scalars"]))


if __name__ == "__main__":
    unittest.main()
