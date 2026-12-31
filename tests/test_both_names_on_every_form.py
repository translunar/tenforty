"""A joint return names both spouses on every form that asks for the names
shown on the return, 2021 to 2025. Schedules C and SE ask for one person, and
a joint return with a business is refused."""
import datetime
import unittest

from pypdf import PdfReader

from tenforty.mappings.pdf_4562 import Pdf4562
from tenforty.mappings.pdf_8959 import Pdf8959
from tenforty.mappings.pdf_f8949 import PdfF8949
from tenforty.mappings.pdf_f8962 import PdfF8962
from tenforty.mappings.pdf_f8995 import PdfF8995
from tenforty.mappings.pdf_sch_2 import PdfSch2
from tenforty.mappings.pdf_sch_a import PdfSchA
from tenforty.mappings.pdf_sch_e import PdfSchE
from tenforty.models import (
    DepreciableAsset, Form1095A, Form1095AMonth, Form1099B,
    ItemizedDeductions,
)
from tenforty.verification.fill import fill_spec_for
from tests.passive_returns import YEARS, PassiveCase, k1, passive, rental

_JOINT = {"filing_status": "married_filing_jointly", "spouse_first_name": "Blake",
          "spouse_last_name": "Rivers", "spouse_ssn": "000-00-0001",
          "spouse_birthdate": "1985-05-01"}
_BOTH, _FILER = "Ada Sample & Blake Rivers", "Ada Sample"


def _investments(year, **config):
    """Prints Schedules A and E and Forms 4562, 8949 and 8995."""
    scenario = passive(rental(net=2_000, depreciable_assets=(DepreciableAsset(
        description="Example refrigerator",
        date_placed_in_service=datetime.date(year, 3, 1), basis=1_000.0,
        recovery_class="5-year",
        no_bonus_or_section_179_history=True),)), year=year, k1s=[k1(
        "Own LLC", materially=True, ordinary_business_income=5_000.0,
        qbi_amount=5_000.0)],
        acknowledges_sch_a_sales_tax_unsupported=True, **config)
    scenario.acknowledges_no_listed_property = True
    scenario.itemized_deductions = ItemizedDeductions(
        mortgage_interest=40_000.0)
    scenario.form1099_b = [Form1099B(
        broker="Example Broker", description="10 sh Example",
        date_acquired=f"{year}-01-10", date_sold=f"{year}-06-10",
        proceeds=1_500.0, cost_basis=1_000.0, basis_reported_to_irs=False)]
    return scenario


def _high_wages(year, **config):
    return passive(year=year, wages=260_000.0, **config)


def _insurance(year, **config):
    scenario = passive(year=year, **config)
    scenario.form_1095a = Form1095A(
        months=(Form1095AMonth(500.0, 500.0, 400.0),) * 12)
    return scenario


# return -> {form: (mapping, name keys)}
_FORMS = {
    _investments: {
        "sch_a": (PdfSchA, ("taxpayer_name",)),
        "sch_e": (PdfSchE, ("taxpayer_name", "taxpayer_name_page2")),
        "f4562": (Pdf4562, ("taxpayer_name",)),
        "f8949": (PdfF8949, ("taxpayer_name",)),
        "f8995": (PdfF8995, ("taxpayer_name",))},
    _high_wages: {
        "sch_2": (PdfSch2, ("taxpayer_name",)),
        "8959": (Pdf8959, ("taxpayer_name",))},
    _insurance: {"8962": (PdfF8962, ("taxpayer_name",))},
}


class NameTests(PassiveCase):
    def _check(self, year, joint):
        for number, (build, forms) in enumerate(_FORMS.items()):
            _, emitted = self.orch.run_full_return(
                build(year, **(_JOINT if joint else {})),
                self.tmp / f"{year}-{number}")
            for form, (cls, keys) in forms.items():
                mapping = fill_spec_for(cls, year).mapping
                mapping = mapping.get("scalars", mapping)
                fields = PdfReader(str(emitted[form])).get_fields()
                for key in keys:
                    with self.subTest(form=form, year=year, key=key):
                        self.assertEqual(
                            fields[mapping[key]].get("/V"),
                            _BOTH if joint else _FILER)

    def test_a_joint_return(self):
        for year in YEARS:
            self._check(year, joint=True)

    def test_any_other_return_names_the_filer(self):
        self._check(2025, joint=False)

    def test_names_too_long_for_a_form_are_refused(self):
        # Form 4562's space is about half the others' width.
        long = {"last_name": "Montgomery-Fitzgerald",
                "spouse_last_name": "Montgomery-Fitzgerald"}
        for year in YEARS:
            with self.subTest(year=year):
                out = self.tmp / f"long-{year}"
                with self.assertRaisesRegex(
                        NotImplementedError, "names_do_not_fit: Form 4562"):
                    self.orch.run_full_return(
                        _investments(year, **{**_JOINT, **long}), out)
                self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
