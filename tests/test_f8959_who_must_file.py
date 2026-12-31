"""When Form 8959 is filed, and its withholding counted, 2021 to 2025.

"Who Must File": Medicare wages over $200,000 on any one W-2, or Medicare wages
plus self-employment income over the filing status's threshold. Owing the tax
is not a condition, and neither is having extra withholding.
"""
import dataclasses
import logging
import unittest

from pypdf import PdfReader

from tenforty.forms import f8959
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_8959 import Pdf8959
from tenforty.models import FilingStatus
from tenforty.verification.fill import fill_spec_for
from tests.passive_returns import YEARS, PassiveCase, passive

_JOINT = {"filing_status": FilingStatus.MARRIED_FILING_JOINTLY,
          "spouse_first_name": "Blake", "spouse_last_name": "Sample",
          "spouse_ssn": "000-00-0001", "spouse_birthdate": "1985-05-01"}
_HEAD = {"filing_status": FilingStatus.HEAD_OF_HOUSEHOLD}


def _return(*wages, extra=0.0, year=2025, **config):
    """One W-2 for each amount; the first also has ``extra`` Medicare tax."""
    scenario = passive(year=year, **config)
    first = scenario.w2s[0]
    scenario.w2s = [dataclasses.replace(
        first, employer=f"Example Employer {n}", wages=amount,
        ss_wages=min(amount, 60_000.0),
        ss_tax_withheld=min(amount, 60_000.0) * 0.062, medicare_wages=amount,
        medicare_tax_withheld=amount * 0.0145 + (0 if n else extra))
        for n, amount in enumerate(wages)]
    return scenario


# (wages on each W-2, extra Medicare tax withheld, joint, files, tax)
_CASES = {
    "joint, one W-2 over, extra withheld": ((230_000.0,), 270, True, True, 0),
    "joint, one W-2 over, nothing extra": ((230_000.0,), 0, True, True, 0),
    "joint, no W-2 over, total over": (
        (130_000.0, 130_000.0), 0, True, True, 90),
    "joint, neither over, too much withheld": (
        (120_000.0, 120_000.0), 270, True, False, 0),
    "joint, exactly at the W-2 limit": ((200_000.0,), 270, True, False, 0),
    "joint, a dollar past the W-2 limit": ((200_001.0,), 270, True, True, 0),
    "single, under, too much withheld": ((180_000.0,), 270, False, False, 0),
    "single, over": ((260_000.0,), 540, False, True, 540),
}


class ReturnTests(PassiveCase):
    def _each(self):
        return [(year, name) for year in YEARS for name in _CASES]

    def test_when_the_withholding_counts(self):
        for year, name in self._each():
            wages, extra, joint, files, tax = _CASES[name]
            with self.subTest(name, year=year):
                config = _JOINT if joint else {}
                results = self.orch.compute_federal(
                    _return(*wages, extra=extra, year=year, **config))
                plain = self.orch.compute_federal(
                    _return(*wages, year=year, **config))
                self.assertEqual(results["f8959_required"], files)
                self.assertEqual(results["f8959_tax_total"], tax)
                counted = extra if files else 0
                self.assertEqual(results["federal_withheld_other"], counted)
                self.assertEqual(
                    results["total_payments"] - plain["total_payments"],
                    counted)
                self.assertEqual(results["total_tax"], plain["total_tax"])

    def test_what_prints(self):
        for year in YEARS:
            for name in ("joint, one W-2 over, extra withheld",
                         "joint, one W-2 over, nothing extra",
                         "joint, neither over, too much withheld"):
                wages, extra, _, files, _ = _CASES[name]
                with self.subTest(name, year=year):
                    _, emitted = self.orch.run_full_return(
                        _return(*wages, extra=extra, year=year, **_JOINT),
                        self.tmp / f"{year}-{files}-{extra}")
                    self.assertEqual("8959" in emitted, files)
                    self.assertNotIn("sch_2", emitted)
                    line_25c = self._amount(
                        emitted["1040"], Pdf1040.get_mapping(year)[
                            "federal_withheld_other"])
                    self.assertEqual(line_25c, extra if files else 0)
                    if files:
                        mapping = fill_spec_for(
                            Pdf8959, year).flattened().mapping
                        self.assertEqual(
                            [self._amount(emitted["8959"], mapping[key])
                             for key in ("f8959_line_18", "f8959_line_22",
                                         "f8959_line_24")], [0, extra, extra])

    @staticmethod
    def _amount(pdf, path) -> int:
        text = PdfReader(str(pdf)).get_fields()[path].get("/V") or "0"
        return int(str(text).replace(",", ""))

    def test_head_of_household_has_the_single_threshold(self):
        for wages, files in (((150_000.0, 50_000.0), False),
                             ((150_000.0, 50_001.0), True)):
            with self.subTest(wages):
                self.assertEqual(f8959.compute(
                    _return(*wages, **_HEAD), upstream={})["f8959_required"],
                    files)


class UncountedWithholdingTests(PassiveCase):
    def _warnings(self, scenario):
        with self.assertLogs("tenforty", "WARNING") as logs:
            logging.getLogger("tenforty").warning("(always one)")
            self.orch.compute_federal(scenario)
        return [text for text in logs.output if "Medicare" in text]

    def test_it_warns_when_the_form_is_not_filed(self):
        for year in YEARS:
            for wages in ((120_000.0, 90_000.0), (180_000.0,)):
                with self.subTest(year=year, wages=wages):
                    found = self._warnings(_return(
                        *wages, extra=270.5, year=year, **_JOINT))
                    self.assertEqual(len(found), 1)
                    for words in ("$270.50", "has not counted it",
                                  "across several W-2s",
                                  "too much regular Medicare tax"):
                        self.assertIn(words, found[0])

    def test_it_is_silent_otherwise(self):
        for name, scenario in {
                "filed": _return(230_000.0, extra=270, **_JOINT),
                "nothing extra": _return(120_000.0, 90_000.0, **_JOINT),
                "rounding": _return(120_000.0, 90_000.0, extra=1.9, **_JOINT),
                "too little": _return(120_000.0, extra=-50.0)}.items():
            with self.subTest(name):
                self.assertEqual(self._warnings(scenario), [])

    def test_a_dollar_for_each_w2_is_rounding(self):
        self.assertEqual(self._warnings(_return(120_000.0, extra=0.99)), [])
        self.assertEqual(
            len(self._warnings(_return(120_000.0, extra=1.01))), 1)


class SelfEmploymentTests(unittest.TestCase):
    def test_self_employment_income_counts_toward_the_threshold(self):
        # Ten dollars over is nine cents of tax: filed, though it rounds to 0.
        for net, files in ((60_000, False), (60_010, True), (-5_000, False)):
            with self.subTest(net):
                result = f8959.compute(_return(140_000.0), upstream={
                    "sch_se": {"sch_se_line_6_total_net_earnings": net}})
                self.assertEqual(result["f8959_required"], files)
                self.assertEqual(result["f8959_line_18"], 0)

    def test_a_loss_does_not_reduce_the_wages(self):
        result = f8959.compute(_return(150_000.0, 50_010.0), upstream={
            "sch_se": {"sch_se_line_6_total_net_earnings": -5_000}})
        self.assertTrue(result["f8959_required"])


if __name__ == "__main__":
    unittest.main()
