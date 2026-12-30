"""The 2026 Form 1040, filled and read back from the page.

Field names below are read from the probe render
(pdfs/federal/2026/f1040.probe.pdf). The year's figures are invented.
"""
import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader

from tenforty import orchestrator as orch_module
from tenforty.filing.pdf import PdfFiller
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.models import (
    EntityType, FilingStatus, Form1099INT, ScheduleK1,
)
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import SPREADSHEETS_DIR
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario

SINGLE, MFJ, MFS, HOH, QW = (
    FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY,
    FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.HEAD_OF_HOUSEHOLD,
    FilingStatus.QUALIFYING_WIDOW)
_ROOT = "topmostSubform[0]."
_NO_DIGITAL_ASSETS = "Page1[0].c1_10[1]"
_YOU_YES, _YOU_NO = "Page1[0].c1_11[0]", "Page1[0].c1_11[1]"
_SPOUSE_YES, _SPOUSE_NO = "Page1[0].c1_12[0]", "Page1[0].c1_12[1]"
_NO_EIC = "Page2[0].c2_13[0]"

# line -> field, page 2
_LINES = {
    "11b": "f2_01", "12e": "f2_02", "12f": "f2_03", "13a": "f2_04",
    "13b": "f2_05", "14": "f2_06", "15": "f2_07", "16 write-in": "f2_08",
    "16": "f2_09", "17": "f2_10", "18": "f2_11", "21": "f2_14",
    "22": "f2_15", "23": "f2_16", "24a": "f2_17", "24b": "f2_18",
    "24c": "f2_19", "25d": "f2_23", "26": "f2_24",
    "32a": "Line31-32_ReadOrder[0].f2_31", "32b": "f2_32", "32c": "f2_33",
    "33": "f2_34", "34": "f2_35", "35a": "f2_36", "37": "f2_40",
}


def made_up_2026():
    return synthetic_2026(nonitemizer_gift_cap={s.value: 400
                                                for s in FilingStatus})


def refund_return():
    """Single, a gift without itemizing, refund by direct deposit."""
    scenario = _scenario(wages=62_000.0, declines=True)
    scenario.w2s[0].federal_tax_withheld = 9_000.0
    config = scenario.config
    config.digital_assets = False
    config.us_work_authorized = True
    config.charitable_cash_nonitemizer = 400.0
    config.address, config.address_city = "1 Test Street", "Testville"
    config.address_state, config.address_zip = "CA", "00001"
    config.refund_routing_number = "000000000"
    config.refund_account_number = "000111222"
    config.refund_account_type = "checking"
    config.third_party_designee = False
    return scenario


def balance_due_return():
    """Joint, a K-1 with business income, estimated tax paid, EIC declined,
    spouse's work answer No."""
    scenario = _scenario(
        status=MFJ, wages=290_000.0, declines=True,
        form1099_int=[Form1099INT(payer="Synthetic Bank", interest=900.0)],
        schedule_k1s=[ScheduleK1(
            entity_name="Synthetic Corp", entity_ein="00-0000000",
            entity_type=EntityType.S_CORP, material_participation=True,
            ordinary_business_income=30_000.0, qbi_amount=30_000.0)])
    config = scenario.config
    config.digital_assets = False
    config.us_work_authorized = True
    config.spouse_us_work_authorized = False
    config.estimated_tax_payments = 5_000.0
    config.acknowledges_unlimited_at_risk = True
    config.basis_tracked_externally = True
    config.address, config.address_city = "1 Test Street", "Testville"
    config.address_state, config.address_zip = "CA", "00001"
    return scenario


def fill(orchestrator, scenario, out, results=None):
    """The filled 1040, through the spec and fill the emit uses. The full
    emit still refuses: Form 4868 is waiting."""
    results = results or orchestrator.compute_federal(scenario)
    spec = orchestrator._form_1040_spec(scenario, results)
    return ReturnOrchestrator._render_federal_spec(PdfFiller(), spec, out)


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        year = made_up_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)

    def _boxes_on(self, pdf) -> set[str]:
        on = set()
        for page in PdfReader(str(pdf)).pages:
            for ref in page["/Annots"]:
                widget = node = ref.get_object()
                if widget.get("/AS", "/Off") == "/Off":
                    continue
                parts = []
                while node is not None:
                    if "/T" in node:
                        parts.append(node["/T"])
                    parent = node.get("/Parent")
                    node = parent.get_object() if parent else None
                on.add(".".join(reversed(parts)).removeprefix(_ROOT))
        return on

    def _amounts(self, pdf) -> dict[str, int | None]:
        fields = PdfReader(str(pdf)).get_fields()
        out = {}
        for line, name in _LINES.items():
            text = str(fields[f"{_ROOT}Page2[0].{name}[0]"].get("/V") or "")
            out[line] = int(text.replace(",", "")) if text else None
        return out


class BoxTests(_Case):
    def test_each_filing_status_checks_only_its_own_box(self):
        results = self.orch.compute_federal(_scenario(wages=60_000.0))
        for status, box in (
                (SINGLE, "Page1[0].c1_8[0]"), (MFJ, "Page1[0].c1_8[1]"),
                (MFS, "Page1[0].c1_8[2]"),
                (HOH, "Page1[0].HOH-QSS_ReadOrder[0].c1_8[0]"),
                (QW, "Page1[0].HOH-QSS_ReadOrder[0].c1_8[1]")):
            with self.subTest(status=status.value):
                scenario = _scenario(status=status, wages=60_000.0)
                scenario.config.digital_assets = False
                self.assertEqual(
                    self._boxes_on(fill(self.orch, scenario, self.tmp,
                                        results)),
                    {box, _NO_DIGITAL_ASSETS})

    def test_each_person_s_work_answer_prints_in_their_own_boxes(self):
        # The gate cannot tell the filer's row from the spouse's boxes.
        results = self.orch.compute_federal(balance_due_return())
        for own, own_box in ((True, _YOU_YES), (False, _YOU_NO)):
            for spouse, spouse_box in ((True, _SPOUSE_YES),
                                       (False, _SPOUSE_NO)):
                with self.subTest(own=own, spouse=spouse):
                    scenario = balance_due_return()
                    scenario.config.us_work_authorized = own
                    scenario.config.spouse_us_work_authorized = spouse
                    self.assertEqual(
                        self._boxes_on(fill(self.orch, scenario, self.tmp,
                                            results)),
                        {"Page1[0].c1_8[1]", _NO_DIGITAL_ASSETS, _NO_EIC,
                         own_box, spouse_box})

    def test_the_refund_return_s_boxes(self):
        self.assertEqual(
            self._boxes_on(fill(self.orch, refund_return(), self.tmp)),
            {"Page1[0].c1_8[0]", _NO_DIGITAL_ASSETS, _YOU_YES, _NO_EIC,
             "Page2[0].c2_15[0]", "Page2[0].c2_16[1]"})


class FootingTests(_Case):
    """The printed lines add up the way the form says."""

    def _assert_foots(self, printed):
        n = {line: amount or 0 for line, amount in printed.items()}
        for line, want in {
            "14": n["12e"] + n["12f"] + n["13a"] + n["13b"],
            "15": max(0, n["11b"] - n["14"]),
            "18": n["16"] + n["17"],
            "22": max(0, n["18"] - n["21"]),
            "24a": n["22"] + n["23"],
            "24c": n["24a"] + n["24b"],
            "32c": n["32a"] - n["32b"],
            "33": n["25d"] + n["26"] + n["32c"],
            "34": max(0, n["33"] - n["24c"]),
            "37": max(0, n["24c"] - n["33"]),
        }.items():
            with self.subTest(line=line):
                self.assertEqual(n[line], want)
        for line in ("16 write-in", "24b", "32b"):
            with self.subTest(line=line):
                self.assertIsNone(printed[line])

    def test_a_refund(self):
        printed = self._amounts(fill(self.orch, refund_return(), self.tmp))
        self._assert_foots(printed)
        self.assertEqual(printed["12f"], 400)
        self.assertGreater(printed["35a"], 0)
        self.assertEqual(printed["35a"], printed["34"])
        self.assertIsNone(printed["32c"])       # blank, like 32a

    def test_a_balance_due(self):
        printed = self._amounts(fill(self.orch, balance_due_return(),
                                     self.tmp))
        self._assert_foots(printed)
        for line in ("13b", "23", "24c", "26", "37"):
            with self.subTest(line=line):
                self.assertGreater(printed[line], 0)

    def test_line_32c_repeats_32a(self):
        scenario = refund_return()
        results = self.orch.compute_federal(scenario)
        results.update(eic=300, total_other_payments=300,
                       total_payments=results["total_payments"] + 300,
                       overpaid=results["overpaid"] + 300)
        printed = self._amounts(
            fill(self.orch, scenario, self.tmp, results))
        self.assertEqual((printed["32a"], printed["32c"]), (300, 300))
        self._assert_foots(printed)

    def test_line_33_that_does_not_foot_refuses_naming_32c(self):
        results = self.orch.compute_federal(refund_return())
        results["total_payments"] += 500
        self.assertRegex(
            orch_module._line_32_unfooted(2026, results),
            r"lines 25d \+ 26 \+ 32c as printed")
        results["total_payments"] -= 500
        self.assertIsNone(orch_module._line_32_unfooted(2026, results))

    def test_earlier_years_derive_only_line_24(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                self.assertEqual(
                    list(Pdf1040.get_derivations(year)),
                    [Pdf1040.get_mapping(year)["tax_liability_line24"]])


if __name__ == "__main__":
    unittest.main()
