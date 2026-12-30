"""The 2026 Form 4868, filled and read back.

Field names are read from the probe render (pdfs/federal/2026/f4868.probe.pdf).
"""
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader

from tenforty.filing.names import printed_names
from tenforty.filing.pdf import PdfFiller
from tenforty.forms import f4868
from tenforty.mappings.pdf_4868 import Pdf4868
from tenforty.models import FilingStatus
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import REPO_ROOT, SPREADSHEETS_DIR
from tests.test_f1040_2026 import (
    _LINES, balance_due_return, fill, made_up_2026, refund_return,
)

MFJ = FilingStatus.MARRIED_FILING_JOINTLY
_PAGE = "topmostSubform[0].Page1[0]."
_AMOUNTS = {"4": "f1_11", "5": "f1_12", "6": "f1_13", "7": "f1_14"}


def _number(text) -> int:
    return int(str(text or "0").replace(",", ""))


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        year = made_up_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)


class AmountTests(_Case):
    """Lines 4 to 6 repeat what the same return prints on Form 1040."""

    def _printed(self, scenario):
        results = self.orch.compute_federal(scenario)
        page2 = PdfReader(str(fill(
            self.orch, scenario, self.tmp, results))).get_fields()
        f1040 = {line: _number(page2[
            f"topmostSubform[0].Page2[0].{_LINES[line]}[0]"].get("/V"))
            for line in ("24a", "33", "37")}
        out = self.tmp / "f4868.pdf"
        PdfFiller().fill(
            REPO_ROOT / "pdfs/federal/2026/f4868.pdf", out,
            Pdf4868.get_mapping(2026),
            f4868.compute(scenario, {"f1040": results}))
        page = PdfReader(str(out)).get_fields()
        return f1040, {line: _number(page[f"{_PAGE}{name}[0]"].get("/V"))
                       for line, name in _AMOUNTS.items()}

    def test_a_balance_due(self):
        f1040, printed = self._printed(balance_due_return())
        self.assertGreater(printed["6"], 0)
        self.assertEqual(printed, {"4": f1040["24a"], "5": f1040["33"],
                                   "6": f1040["37"], "7": 0})

    def test_a_refund_owes_nothing(self):
        f1040, printed = self._printed(refund_return())
        self.assertGreater(printed["5"], printed["4"])
        self.assertEqual(printed, {"4": f1040["24a"], "5": f1040["33"],
                                   "6": 0, "7": 0})


class NameTests(_Case):
    """Both spouses, in Form 1040's order, never cut off."""
    _TEMPLATE = REPO_ROOT / "pdfs/federal/2026/f4868.pdf"
    _BOX = Pdf4868.get_mapping(2026)["full_name"]

    def _names(self, first, last, spouse=("", ""), status=MFJ):
        config = balance_due_return().config
        config.filing_status = status
        config.first_name, config.last_name = first, last
        config.spouse_first_name, config.spouse_last_name = spouse
        config.spouse_middle_initial = "Q" if spouse[0] else ""
        return config

    def _printed(self, config, template=_TEMPLATE, box=_BOX):
        return printed_names(config, template, box, "Form 4868")

    def test_different_surnames_print_in_full(self):
        self.assertEqual(
            self._printed(self._names("Avery", "Stone", ("Blake", "Rivers"))),
            "Avery Stone & Blake Q Rivers")

    def test_only_a_joint_return_names_the_spouse(self):
        for status in FilingStatus:
            with self.subTest(status=status.value):
                printed = self._printed(self._names(
                    "Avery", "Stone", ("Blake", "Rivers"), status))
                self.assertEqual("Blake" in printed, status is MFJ)

    def test_long_names_take_a_line_each(self):
        self.assertEqual(self._printed(self._names(
            "Maximiliana", "Featherstonehaugh-Oakes",
            ("Bartholomew", "Wolfeschlegelstein"))),
            "Maximiliana Featherstonehaugh-Oakes\n"
            "Bartholomew Q Wolfeschlegelstein")

    def test_a_name_too_long_for_the_box_refuses(self):
        config = self._names("Avery", "Stone" * 12, ("Blake", "Rivers"))
        with self.assertRaisesRegex(NotImplementedError,
                                    "^names_do_not_fit: Form 4868"):
            self._printed(config)

    def test_a_one_line_box_never_gets_two_lines(self):
        # Form 1040's own first-name box holds one line.
        config = self._names("Maximiliana", "Featherstonehaugh-Oakes",
                             ("Bartholomew", "Wolfeschlegelstein"))
        with self.assertRaisesRegex(NotImplementedError, "names_do_not_fit"):
            self._printed(config, REPO_ROOT / "pdfs/federal/2026/f1040.pdf",
                          "topmostSubform[0].Page1[0].f1_14[0]")


class PrintedReturnTests(_Case):
    def test_a_joint_return_prints_both_names_and_numbers(self):
        scenario = refund_return()
        config = scenario.config
        config.filing_status = MFJ
        config.spouse_us_work_authorized = True
        config.spouse_first_name, config.spouse_last_name = "Blake", "Rivers"
        config.spouse_ssn = "000-00-0001"
        config.spouse_birthdate = "1985-05-01"
        config.acknowledges_no_source_documents = True
        scenario.w2s[0].owner = "taxpayer"
        _, emitted = self.orch.run_full_return(scenario, self.tmp / "out")
        self.assertEqual(set(emitted), {"1040", "4868"})
        page = PdfReader(str(emitted["4868"])).get_fields()
        mapping = Pdf4868.get_mapping(2026)
        self.assertEqual(page[mapping["full_name"]]["/V"],
                         f"{config.full_name} & Blake Rivers")
        self.assertEqual(page[mapping["spouse_ssn"]]["/V"], "000-00-0001")

    def test_names_that_do_not_fit_leave_nothing_behind(self):
        scenario = refund_return()
        scenario.config.acknowledges_no_source_documents = True
        scenario.config.last_name = "Stone" * 12
        with self.assertRaisesRegex(NotImplementedError, "names_do_not_fit"):
            self.orch.run_full_return(scenario, self.tmp / "out")
        self.assertFalse((self.tmp / "out").exists())


if __name__ == "__main__":
    unittest.main()
