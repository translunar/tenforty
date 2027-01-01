"""Both spouses on Schedules D and 1 and Form 8582, and a Schedule 1 whose
lines cancel out."""
import unittest

from pypdf import PdfReader

from tenforty.mappings.pdf_f8582 import PdfF8582
from tenforty.mappings.pdf_sch_1 import PdfSch1
from tenforty.mappings.pdf_sch_d import PdfSchD
from tenforty.models import Form1099B, Form1099G
from tenforty.verification.fill import fill_spec_for
from tests.passive_returns import YEARS, PassiveCase, k1, passive, rental

_JOINT = {"filing_status": "married_filing_jointly", "spouse_first_name": "Blake",
          "spouse_last_name": "Rivers", "spouse_ssn": "000-00-0001",
          "spouse_birthdate": "1985-05-01"}
_FORMS = {"sch_d": PdfSchD, "sch_1": PdfSch1, "f8582": PdfF8582}


def _fields(path):
    return {name: str(field.get("/V") or "")
            for name, field in PdfReader(str(path)).get_fields().items()}


def _cells(cls, year):
    mapping = fill_spec_for(cls, year).mapping
    return mapping.get("scalars", mapping)


class _Printed(PassiveCase):
    def _emit(self, scenario):
        return self.orch.run_full_return(
            scenario, self.tmp / f"out-{scenario.config.year}")


class NameTests(_Printed):
    def _return(self, year, **config):
        scenario = passive(rental(net=-2_000), year=year, **config)
        scenario.form1099_b = [Form1099B(
            broker="Example Broker", description="10 sh Example",
            date_acquired=f"{year}-01-10", date_sold=f"{year}-06-10",
            proceeds=1_500.0, cost_basis=1_000.0)]
        return scenario

    def _names(self, scenario):
        year = scenario.config.year
        _, emitted = self._emit(scenario)
        return {form: _fields(emitted[form])[_cells(cls, year)["taxpayer_name"]]
                for form, cls in _FORMS.items()}

    def test_a_joint_return_names_both_spouses(self):
        for year in YEARS:
            with self.subTest(year):
                self.assertEqual(
                    self._names(self._return(year, **_JOINT)),
                    dict.fromkeys(_FORMS, "Ada Sample & Blake Rivers"))

    def test_other_returns_name_the_filer(self):
        self.assertEqual(self._names(self._return(2025)),
                         dict.fromkeys(_FORMS, "Ada Sample"))


class CancellingLinesTests(_Printed):
    def _return(self, year):
        scenario = passive(year=year, k1s=[k1(
            "Own LLC", materially=True, ordinary_business_income=-5_000.0)])
        scenario.form1099_g = [Form1099G(
            payer="Example State", unemployment_compensation=5_000.0)]
        return scenario

    def test_schedule_1_prints_when_its_lines_cancel_out(self):
        for year in YEARS:
            with self.subTest(year):
                results, emitted = self._emit(self._return(year))
                self.assertEqual(results["agi"], 62_000)
                self.assertIn("sch_1", emitted)
                cells, fields = _cells(PdfSch1, year), _fields(
                    emitted["sch_1"])
                self.assertEqual(
                    [fields[cells[key]] for key in (
                        "sch_1_line_7_unemployment",
                        "sch_1_line_5_rental_re_royalty",
                        "sch_1_line_10_total_additional_income")],
                    ["5000", "-5000", "0"])

    def test_a_return_with_nothing_on_it_prints_no_schedule_1(self):
        for scenario in (passive(), passive(k1s=[k1()])):
            self.assertNotIn("sch_1", self._emit(scenario)[1])


if __name__ == "__main__":
    unittest.main()
