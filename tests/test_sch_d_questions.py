"""Schedule D's yes/no questions, 2021-2025.

Lines 17, 20 and 22 follow the form's own routing from lines 15, 16, 18 and 19
and from qualified dividends on Form 1040 line 3a. The opportunity fund
question at the top is the filer's to answer. All data is synthetic.
"""
import tempfile
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty.forms import sch_d
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.helpers import REPO_ROOT, scope_out_attestation_defaults

YEARS = range(2021, 2026)
QOF = "disposed_of_qualified_opportunity_fund"
_P1, _P2 = "topmostSubform[0].Page1[0].", "topmostSubform[0].Page2[0]."
BOXES = {
    ("fund", True): _P1 + "c1_1[0]", ("fund", False): _P1 + "c1_1[1]",
    (17, True): _P2 + "c2_1[0]", (17, False): _P2 + "c2_1[1]",
    (20, True): _P2 + "c2_2[0]", (20, False): _P2 + "c2_2[1]",
    (22, True): _P2 + "c2_3[0]", (22, False): _P2 + "c2_3[1]",
}


def lines(net_long, total, *, rate_28=0, unrecaptured=0):
    return {"sch_d_line_15_net_long": net_long, "sch_d_line_16_total": total,
            "sch_d_28_rate_gain": rate_28, "sch_d_unrecap_1250": unrecaptured}


class RoutingTests(unittest.TestCase):

    def _answers(self, values, qualified=0):
        return {line: answer for line, answer in (
            (n, sch_d.routing_answers(values, qualified).get(key))
            for n, key in ((17, "sch_d_line_17_both_gains"),
                           (20, "sch_d_line_20_no_special_rate_gain"),
                           (22, "sch_d_line_22_qualified_dividends")))
            if answer is not None}

    def test_the_form_s_routes(self):
        for name, values, qualified, expected in (
                ("both gains", lines(5, 9), 0, {17: True, 20: True}),
                ("both gains, dividends", lines(5, 9), 40,
                 {17: True, 20: True}),
                ("28% gain", lines(5, 9, rate_28=1), 0,
                 {17: True, 20: False}),
                ("section 1250 gain", lines(5, 9, unrecaptured=1), 0,
                 {17: True, 20: False}),
                ("short-term gain only", lines(0, 9), 0,
                 {17: False, 22: False}),
                ("long-term loss, net gain", lines(-5, 9), 40,
                 {17: False, 22: True}),
                ("zero", lines(5, 0), 40, {22: True}),
                ("loss", lines(5, -9), 0, {22: False}),
                ("loss, dividends", lines(-5, -9), 40, {22: True})):
            with self.subTest(name=name):
                self.assertEqual(self._answers(values, qualified), expected)


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def _load(self, year=2025, *, gain=6_000.0, dividends=0.0, **config):
        data = {
            "config": {
                "year": year, "filing_status": "single",
                "first_name": "Jane", "last_name": "Example",
                "ssn": "000-00-0001", "address": "1 Example St",
                "address_city": "Example City", "address_state": "TX",
                "address_zip": "00000",
                "birthdate": "1985-03-01", "state": "TX",
                "digital_assets": False, "has_foreign_accounts": False,
                "has_foreign_trust": False,
                "acknowledges_no_source_documents": True,
                **scope_out_attestation_defaults(),
                "prior_year_itemized": False, **config},
            "w2s": [{
                "employer": "Example Employer", "wages": 90_000.0,
                "federal_tax_withheld": 9_000.0, "ss_wages": 90_000.0,
                "ss_tax_withheld": 5_580.0, "medicare_wages": 90_000.0,
                "medicare_tax_withheld": 1_305.0}],
            "form1099_b": [{
                "broker": "Example Brokerage",
                "description": "Example Index Fund",
                "date_acquired": f"{year - 3}-02-10",
                "date_sold": f"{year}-07-15",
                "proceeds": 10_000.0 + gain, "cost_basis": 10_000.0,
                "short_term": False}]}
        if dividends:
            data["form1099_div"] = [{
                "payer": "Example Fund", "ordinary_dividends": dividends,
                "qualified_dividends": dividends}]
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump(data))
        return load_scenario(path)

    def _marked(self, scenario):
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        self.orch.emit_pdfs(scenario, self.orch.compute_federal(scenario), out)
        fields = PdfReader(
            out / f"f1040sd_{scenario.config.year}.pdf").get_fields()
        return {box for box, path in BOXES.items()
                if fields[path].get("/V") == ("/1" if box[1] else "/2")}


class PrintedTests(_TestCase):

    def test_each_route_prints_every_year(self):
        for year in YEARS:
            for case, expected in (
                    ({}, {(17, True), (20, True)}),
                    ({"gain": -1_000.0}, {(22, False)}),
                    ({"gain": -1_000.0, "dividends": 500.0}, {(22, True)})):
                with self.subTest(year=year, case=case):
                    self.assertEqual(
                        self._marked(self._load(year, **case)), expected)

    def test_yes_sits_beside_its_own_caption(self):
        for year in YEARS:
            template = PdfReader(
                REPO_ROOT / f"pdfs/federal/{year}/f1040sd.pdf")
            rects = {}
            for page in template.pages:
                for widget in page["/Annots"]:
                    widget = widget.get_object()
                    parts, node = [], widget
                    while node is not None:
                        if "/T" in node:
                            parts.append(node["/T"])
                        node = node.get("/Parent")
                        node = node and node.get_object()
                    rects[".".join(reversed(parts))] = widget["/Rect"]
            with self.subTest(year=year):
                self.assertLess(rects[BOXES["fund", True]][0],
                                rects[BOXES["fund", False]][0])
                for line in (17, 20, 22):
                    self.assertGreater(rects[BOXES[line, True]][1],
                                       rects[BOXES[line, False]][1])


class OpportunityFundTests(_TestCase):

    def test_no_prints_no(self):
        for year in YEARS:
            with self.subTest(year=year):
                self.assertIn(("fund", False),
                              self._marked(self._load(year, **{QOF: False})))

    def test_unanswered_prints_blank_and_warns(self):
        with self.assertLogs("tenforty", "WARNING") as logs:
            marked = self._marked(self._load())
        self.assertFalse({("fund", True), ("fund", False)} & marked)
        self.assertIn(f"config.{QOF}", " ".join(logs.output))

    def test_no_does_not_warn(self):
        with self.assertNoLogs("tenforty", "WARNING"):
            self._marked(self._load(**{QOF: False}))

    def test_yes_refuses_at_load_and_at_compute(self):
        with self.assertRaisesRegex(NotImplementedError, QOF):
            self._load(**{QOF: True})
        scenario = self._load()
        scenario.config.disposed_of_qualified_opportunity_fund = True
        with self.assertRaisesRegex(NotImplementedError, QOF):
            self.orch.compute_federal(scenario)

    def test_a_quoted_answer_refuses(self):
        with self.assertRaisesRegex(ValueError, f"{QOF}.*true, false"):
            self._load(**{QOF: "no"})


if __name__ == "__main__":
    unittest.main()
