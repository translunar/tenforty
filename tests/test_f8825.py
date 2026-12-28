"""Tests for Form 8825 (Rental Real Estate Income and Expenses) compute,
YAML loading, fail-closed refusals, 1120-S/K-1/100S integration, PDF
widget geometry, emit, and packet assembly."""

import copy
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import pypdf
import yaml

from tenforty import pdf_packet
from tenforty.forms import f100s, f100s_k1, f1120s, f8825
from tenforty.mappings.pdf_f100s import PdfF100S
from tenforty.mappings.pdf_f100s_k1 import PdfF100SK1
from tenforty.mappings.pdf_f1120s import PdfF1120S
from tenforty.mappings.pdf_f1120s_k1 import PdfF1120SK1
from tenforty.mappings.pdf_f8825 import PdfF8825
from tenforty.models import Form8825Data, Form8825Property
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tenforty.years import REVISION_KEYED_FORM_REVISIONS
from tests.helpers import REPO_ROOT


def _base_scorp_dict(year: int = 2025) -> dict:
    smoke = yaml.safe_load(
        (REPO_ROOT / "tests/fixtures/scorp_v1_smoke.yaml").read_text()
    )
    sc = copy.deepcopy(smoke)
    sc["config"]["year"] = year
    sr = sc["s_corp_return"]
    sr["total_assets"] = 180000.0
    sr["income"] = {
        "gross_receipts": 0.0,
        "returns_and_allowances": 0.0,
        "cogs_aggregate": 0.0,
        "net_gain_loss_4797": 0.0,
        "other_income": 0.0,
    }
    sr["deductions"] = {
        "compensation_of_officers": 0.0,
        "salaries_wages": 0.0,
        "repairs_maintenance": 0.0,
        "bad_debts": 0.0,
        "rents": 0.0,
        "taxes_licenses": 0.0,
        "interest": 0.0,
        "depreciation": 0.0,
        "depletion": 0.0,
        "advertising": 0.0,
        "pension_profit_sharing_plans": 0.0,
        "employee_benefits": 0.0,
        "other_deductions": 0.0,
    }
    sr["section_199a"] = {
        "qbi_override": 0.0,
        "w2_wages": 0.0,
        "ubia": 0.0,
    }
    sr["shareholders"] = [
        {
            "name": "Shareholder Alpha",
            "ssn_or_ein": "000-00-0001",
            "address": {
                "street": "10 Oak Rd",
                "city": "Example City",
                "state": "CA",
                "zip_code": "90001",
            },
            "ownership_percentage": 50.0,
        },
        {
            "name": "Shareholder Beta",
            "ssn_or_ein": "000-00-0002",
            "address": {
                "street": "20 Pine Rd",
                "city": "Example City",
                "state": "CA",
                "zip_code": "90001",
            },
            "ownership_percentage": 50.0,
        },
    ]
    return sc


def _load_dict(sc: dict):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "s.yaml"
        p.write_text(yaml.safe_dump(sc, sort_keys=False))
        return load_scenario(p)


def _widget_rects(pdf_path: Path, page_index: int) -> dict[str, list[float]]:
    reader = pypdf.PdfReader(str(pdf_path))
    page = reader.pages[page_index]
    rects: dict[str, list[float]] = {}

    def _full_name(annot) -> str:
        parts = []
        cur = annot
        while cur is not None:
            t = cur.get("/T")
            if t is not None:
                parts.append(str(t))
            parent = cur.get("/Parent")
            cur = parent.get_object() if parent is not None else None
        return ".".join(reversed(parts))

    for ref in page.get("/Annots", []):
        obj = ref.get_object()
        name = _full_name(obj)
        if name and "/Rect" in obj:
            rects[name] = [float(v) for v in obj["/Rect"]]
    return rects


def _page_words(pdf_path: Path, page_num_1idx: int) -> list[tuple[float, float, str]]:
    reader = pypdf.PdfReader(str(pdf_path))
    height = float(reader.pages[page_num_1idx - 1].mediabox.height)
    out = subprocess.run(
        [
            "pdftotext", "-bbox",
            "-f", str(page_num_1idx), "-l", str(page_num_1idx),
            str(pdf_path), "-",
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    return [
        (float(x0), height - float(y1), w)
        for x0, y1, w in re.findall(
            r'xMin="([\d.]+)" yMin="[\d.]+" xMax="[\d.]+" '
            r'yMax="([\d.]+)">([^<]*)<',
            out,
        )
    ]


class Form8825ComputeAndLoaderTests(unittest.TestCase):
    def test_grouped_two_property_compute_and_1120s_flow(self):
        sc = _base_scorp_dict(2025)
        sc["s_corp_return"]["rental_real_estate"] = {
            "single_rental_activity": True,
            "properties": [
                {
                    "address": "100 Elm St, Unit 4, Example City, CO 80001",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "personal_use_days": 0,
                    "gross_rents": 24000.40,
                    "insurance": 400.0,
                    "repairs": 2500.0,
                    "taxes": 1200.0,
                    "utilities": 100.0,
                    "depreciation": 7200.0,
                    "other_expenses": 9600.0,
                },
                {
                    "address": "200 Birch Ln, Example City, CO 80001",
                    "property_type": 1,
                    "other_info_code": "c",
                    "fair_rental_days": 180,
                    "personal_use_days": 0,
                    "gross_rents": 18000.0,
                    "other_income": 500.0,
                    "cleaning_and_maintenance": 800.0,
                    "insurance": 500.0,
                    "legal_and_professional": 300.0,
                    "taxes": 4400.0,
                    "repairs": 600.0,
                    "utilities": 400.0,
                    "other_expenses": 500.0,
                },
            ],
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": 14000.0,
            "w2_wages": 0.0,
            "ubia": 200000.0,
        }
        s = _load_dict(sc)
        res = f1120s.compute(s, {})

        # Property A: 24,000 - 21,000 = +3,000
        self.assertEqual(res["f8825_prop_a_total_income"], 24000)
        self.assertEqual(res["f8825_prop_a_total_expenses"], 21000)
        self.assertEqual(res["f8825_prop_a_net_income"], 3000)
        # Property B: (18,000 + 500) - 7,500 = +11,000
        self.assertEqual(res["f8825_prop_b_other_info_code"], "C")
        self.assertEqual(res["f8825_prop_b_total_income"], 18500)
        self.assertEqual(res["f8825_prop_b_total_expenses"], 7500)
        self.assertEqual(res["f8825_prop_b_net_income"], 11000)
        # Entity summary: 42,500 - 28,500 = +14,000
        self.assertEqual(res["f8825_total_rental_income"], 42500)
        self.assertEqual(res["f8825_total_rental_expenses"], 28500)
        self.assertEqual(res["f8825_net_rental_real_estate"], 14000)

        # Flows into Schedule K line 2, line 18, and K-1 Box 2 / 17V
        self.assertEqual(res["f1120s_ordinary_business_income"], 0)
        self.assertEqual(res["f1120s_sch_k_net_rental_real_estate"], 14000)
        self.assertEqual(res["f1120s_sch_k_income_loss_reconciliation"], 14000)
        allocs = res["f1120s_sch_k1_allocations"]
        self.assertEqual(len(allocs), 2)
        for alloc in allocs:
            self.assertEqual(alloc.box_1_ordinary_business_income, 0.0)
            self.assertEqual(alloc.box_2_net_rental_real_estate, 7000.0)
            self.assertEqual(alloc.box_17v_qbi, 7000)
            self.assertEqual(alloc.box_17v_ubia, 100000)

    def test_schedule_b_line_11_250k_receipts_boundary(self):
        # $100k gross_receipts + $1k Page 1 other_income + $148,999 gross_rents = $249,999 -> OK
        sc_ok = _base_scorp_dict(2025)
        sc_ok["s_corp_return"]["total_assets"] = 100000.0
        sc_ok["s_corp_return"]["income"]["gross_receipts"] = 100000.0
        sc_ok["s_corp_return"]["income"]["other_income"] = 1000.0
        sc_ok["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {
                    "address": "100 Elm St, Example City, CO 80001",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 148999.0,
                }
            ],
        }
        s_ok = _load_dict(sc_ok)
        f1120s.check_schedule_b_for_emit(s_ok)

        # $1 more -> $250,000 exact boundary -> triggers Schedule B line 11 & Sch L refusal
        sc_hit = copy.deepcopy(sc_ok)
        sc_hit["s_corp_return"]["rental_real_estate"]["properties"][0]["gross_rents"] = 149000.0
        s_hit = _load_dict(sc_hit)
        with self.assertRaisesRegex(ValueError, "receipts_and_assets_under_250k"):
            f1120s.check_schedule_b_for_emit(s_hit)
        sc_hit["config"]["acknowledges_no_1120s_schedule_l_needed"] = False
        s_hit2 = _load_dict(sc_hit)
        with self.assertRaisesRegex(NotImplementedError, "Schedule L"):
            f1120s.compute(s_hit2, {})

    def test_refuses_years_before_2025_rev_2018_11_required(self):
        for year in (2021, 2023, 2024):
            with self.subTest(year=year):
                sc = _base_scorp_dict(year)
                sc["s_corp_return"]["rental_real_estate"] = {
                    "properties": [
                        {
                            "address": "100 Elm St, Example City, CO 80001",
                            "property_type": 2,
                            "fair_rental_days": 365,
                            "gross_rents": 20000.0,
                        }
                    ],
                }
                with self.assertRaisesRegex(NotImplementedError, "Rev. November 2018"):
                    _load_dict(sc)

    def test_refuses_combined_1040_and_scorp_rental_flow_through(self):
        sc = _base_scorp_dict(2025)
        sc["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {
                    "address": "100 Elm St, Example City, CO 80001",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 24000.0,
                    "taxes": 4000.0,
                }
            ],
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": 20000.0,
            "w2_wages": 0.0,
            "ubia": 150000.0,
        }
        s = _load_dict(sc)
        with tempfile.TemporaryDirectory() as td:
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "work",
            )
            with self.assertRaisesRegex(NotImplementedError, "box 2|rental_real_estate"):
                orch.compute_federal(s)

    def test_refuses_multiple_properties_without_single_rental_activity(self):
        sc = _base_scorp_dict(2025)
        sc["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {"address": "1 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 10000.0},
                {"address": "2 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 12000.0},
            ],
        }
        with self.assertRaisesRegex(NotImplementedError, "single_rental_activity"):
            _load_dict(sc)

    def test_refuses_more_than_eight_properties(self):
        sc = _base_scorp_dict(2025)
        sc["s_corp_return"]["rental_real_estate"] = {
            "single_rental_activity": True,
            "properties": [
                {"address": f"{i} Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 1000.0}
                for i in range(9)
            ],
        }
        with self.assertRaises(NotImplementedError):
            _load_dict(sc)

    def test_refuses_undetermined_rental_qbi_and_mixed_obi_rental(self):
        # Missing section_199a or null qbi_override refuses
        for sec199a in (None, {"qbi_override": None, "w2_wages": 0.0, "ubia": 0.0}):
            with self.subTest(sec199a=sec199a):
                sc = _base_scorp_dict(2025)
                sc["s_corp_return"]["section_199a"] = sec199a
                sc["s_corp_return"]["rental_real_estate"] = {
                    "properties": [
                        {"address": "1 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 10000.0}
                    ],
                }
                s = _load_dict(sc)
                with self.assertRaisesRegex(NotImplementedError, "qbi_override"):
                    f1120s.compute(s, {})

        # Nonzero OBI + nonzero rental refuses (single-business Statement A)
        sc_mix = _base_scorp_dict(2025)
        sc_mix["s_corp_return"]["income"]["gross_receipts"] = 50000.0
        sc_mix["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {"address": "1 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 10000.0}
            ],
        }
        s_mix = _load_dict(sc_mix)
        with self.assertRaisesRegex(NotImplementedError, "Statement A"):
            f1120s.compute(s_mix, {})

    def test_refuses_section_1375_tax_combined_with_rental(self):
        sc = _base_scorp_dict(2025)
        sc["s_corp_return"]["scope_outs"] = {"net_passive_income_tax": 1500.0}
        sc["config"]["acknowledges_no_section_1375_tax"] = True
        sc["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {"address": "1 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 20000.0}
            ],
        }
        s = _load_dict(sc)
        with self.assertRaisesRegex(NotImplementedError, "1375"):
            f1120s.compute(s, {})

    def test_refuses_nonzero_4797_and_passthrough_net_rental(self):
        for field_name in ("net_gain_loss_4797", "passthrough_net_rental"):
            with self.subTest(field=field_name):
                sc = _base_scorp_dict(2025)
                sc["s_corp_return"]["rental_real_estate"] = {
                    "properties": [
                        {"address": "1 Main St", "property_type": 1, "fair_rental_days": 365, "gross_rents": 5000.0}
                    ],
                    field_name: 1200.0,
                }
                with self.assertRaises(NotImplementedError):
                    _load_dict(sc)

    def test_input_validation_value_and_not_implemented_cases(self):
        base_prop = {
            "address": "1 Main St",
            "property_type": 1,
            "fair_rental_days": 365,
            "personal_use_days": 0,
            "gross_rents": 10000.0,
        }
        value_errors = [
            ({**base_prop, "property_type": 9}, "property_type"),
            ({**base_prop, "other_info_code": "Z"}, "other_info_code"),
            ({**base_prop, "other_info_code": "E"}, "reserved"),
            ({**base_prop, "repairs": -50}, "repairs"),
            ({**base_prop, "gross_rents": -100}, "gross_rents"),
            ({**base_prop, "fair_rental_days": 0, "gross_rents": 500}, "fair_rental_days is 0"),
            ({**base_prop, "fair_rental_days": 366}, "0-365"),
            ({**base_prop, "fair_rental_days": 300, "personal_use_days": 100}, "exceeds 365"),
            ({**base_prop, "property_type": 5, "depreciation": 500}, "Land"),
            ({**base_prop, "unknown_k": 1}, "Unknown key"),
            ({**base_prop, "gross_rents": float("nan")}, "finite"),
        ]
        for bad_prop, msg in value_errors:
            with self.subTest(msg=msg):
                sc = _base_scorp_dict(2025)
                sc["s_corp_return"]["rental_real_estate"] = {"properties": [bad_prop]}
                with self.assertRaisesRegex(ValueError, msg):
                    _load_dict(sc)

        not_impl = [
            ({**base_prop, "property_type": 8}, "property_type=8"),
            ({**base_prop, "other_info_code": "A"}, "other_info_code='A'"),
            ({**base_prop, "other_info_code": "I"}, "other_info_code='I'"),
            ({**base_prop, "fair_rental_days": 200, "personal_use_days": 25}, "280A"),
        ]
        for bad_prop, msg in not_impl:
            with self.subTest(msg=msg):
                sc = _base_scorp_dict(2025)
                sc["s_corp_return"]["rental_real_estate"] = {"properties": [bad_prop]}
                with self.assertRaisesRegex(NotImplementedError, msg):
                    _load_dict(sc)

    def test_direct_model_validation_enforced_at_compute(self):
        sc = _base_scorp_dict(2025)
        s = _load_dict(sc)
        s.s_corp_return.rental_real_estate = Form8825Data(properties=[])
        with self.assertRaises(ValueError):
            f8825.compute(s.s_corp_return, 2025)

        s.s_corp_return.rental_real_estate = Form8825Data(
            properties=[
                Form8825Property(
                    address="1 Main St", property_type=1,
                    fair_rental_days=365, gross_rents=1000.0, repairs=-250.0,
                )
            ]
        )
        with self.assertRaisesRegex(ValueError, "repairs"):
            f8825.compute(s.s_corp_return, 2025)


class Form8825EmitAndPacketTests(unittest.TestCase):
    def test_emits_f8825_1120s_k1_and_packet_roundtrip_all_eight_slots(self):
        sc = _base_scorp_dict(2025)
        props = []
        for i in range(8):
            prop_type = (i % 7) + 1
            props.append({
                "address": f"{100 + i} Rental Way, Example City, CO 8000{i}",
                "property_type": prop_type,
                "fair_rental_days": 300 + i,
                "personal_use_days": 0,
                "gross_rents": 10000.0 + i * 1000.0,
                # Property type 5 is Land (not depreciable).
                "depreciation": 0.0 if prop_type == 5 else 2000.0 + i * 100.0,
                "taxes": 500.0,
                "other_expenses": 1000.0,
            })
        sc["s_corp_return"]["rental_real_estate"] = {
            "single_rental_activity": True,
            "properties": props,
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": 78000.0,
            "w2_wages": 0.0,
            "ubia": 200000.0,
        }
        s = _load_dict(sc)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "work",
            )
            results, emitted = orch.run_full_federal_scorp_return(s, out_dir)
            self.assertIn("f8825", emitted)
            self.assertTrue(emitted["f8825"].exists())

            # Verify Form 8825 round-trip PDF values including Page 1 Line 14 col A
            # (IRS f1_99 quirk), Page 2 property H, and blank-when-zero expense lines.
            f8825_fields = pypdf.PdfReader(str(emitted["f8825"])).get_fields()
            m8825 = PdfF8825.get_mapping(REVISION_KEYED_FORM_REVISIONS["f8825"])
            self.assertEqual(f8825_fields[m8825["f8825_prop_a_depreciation"]].get("/V"), "2000")
            self.assertEqual(f8825_fields[m8825["f8825_prop_a_net_income"]].get("/V"), "6500")
            self.assertIn(f8825_fields[m8825["f8825_prop_a_advertising"]].get("/V"), (None, ""))
            self.assertIn(f8825_fields[m8825["f8825_net_gain_loss_4797"]].get("/V"), (None, ""))
            self.assertEqual(f8825_fields[m8825["f8825_prop_e_label"]].get("/V"), "E")
            self.assertEqual(f8825_fields[m8825["f8825_prop_h_col_header"]].get("/V"), "H")
            self.assertEqual(f8825_fields[m8825["f8825_prop_h_net_income"]].get("/V"), "12800")
            expected_net = results["f8825_net_rental_real_estate"]
            self.assertEqual(
                f8825_fields[m8825["f8825_net_rental_real_estate"]].get("/V"),
                str(expected_net),
            )

            # Verify 1120-S Schedule K line 2 & line 18 match Form 8825 line 23
            f1120s_fields = pypdf.PdfReader(str(emitted["1120s"])).get_fields()
            m1120s = PdfF1120S.get_mapping(2025)
            self.assertEqual(
                f1120s_fields[m1120s["f1120s_sch_k_net_rental_real_estate"]].get("/V"),
                str(expected_net),
            )
            self.assertEqual(
                f1120s_fields[m1120s["f1120s_sch_k_income_loss_reconciliation"]].get("/V"),
                str(expected_net),
            )

            # Verify K-1 Box 2 printed on both shareholders' K-1s
            m_k1 = PdfF1120SK1.get_mapping(2025)
            for key in ("1120s_k1_1", "1120s_k1_2"):
                k1_fields = pypdf.PdfReader(str(emitted[key])).get_fields()
                self.assertEqual(
                    k1_fields[m_k1["box_2_net_rental_real_estate"]].get("/V"),
                    str(expected_net // 2),
                )

            # Federal-only return assembles ONLY federal_corporate (no stray CA packet)
            packets = pdf_packet.assemble_all(emitted, out_dir, 2025)
            self.assertEqual(set(packets), {"federal_corporate"})
            self.assertEqual(pdf_packet.classify_key("f8825"), "federal_corporate")
            self.assertEqual(pdf_packet.classify_key("f100s_f8825"), "california_corporate")
            ordered = [
                p.name for p in pdf_packet.ordered_members(
                    emitted, pdf_packet.FEDERAL_CORPORATE)
            ]
            self.assertEqual(ordered[:3], [
                "f1120s_2025.pdf", "f8825_2025.pdf", "f1120s_k1_1_2025.pdf",
            ])

    def test_2026_scorp_with_form_8825_and_section_199a_emits_cleanly(self):
        sc = _base_scorp_dict(2026)
        sc["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {
                    "address": "100 Alpine Way, Unit 2, Example City, CO 80001",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "personal_use_days": 0,
                    "gross_rents": 26000.0,
                    "insurance": 500.0,
                    "repairs": 1500.0,
                    "taxes": 1200.0,
                    "depreciation": 8000.0,
                    "other_expenses": 6800.0,
                }
            ],
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": 8000.0,
            "w2_wages": 0.0,
            "ubia": 210000.0,
        }
        s = _load_dict(sc)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "work",
            )
            results, emitted = orch.run_full_federal_scorp_return(s, out_dir)
            packets = pdf_packet.assemble_all(emitted, out_dir, 2026)
            self.assertEqual(results["f8825_net_rental_real_estate"], 8000)
            self.assertEqual(results["f1120s_sch_k_net_rental_real_estate"], 8000)
            # 5 (1120-S) + 2 (Form 8825) + 2 (K-1s) + 2 (Statement As) = 11 pages
            pkt = pypdf.PdfReader(str(packets["federal_corporate"]))
            self.assertEqual(len(pkt.pages), 11)


class Form8825WidgetGeometryTests(unittest.TestCase):
    """Non-circular geometry verification against the official IRS/FTB PDFs."""

    def test_f8825_key_widgets_sit_on_printed_rows(self):
        pdf = REPO_ROOT / "pdfs/federal/revision_keyed/f8825.pdf"
        m = PdfF8825.get_mapping(REVISION_KEYED_FORM_REVISIONS["f8825"])
        rects_p1 = _widget_rects(pdf, 0)
        words_p1 = _page_words(pdf, 1)

        # Page 1 Line 14 col A (f1_99[0]) sits on the "14" Depreciation row, left of col B
        r14a = rects_p1[m["f8825_prop_a_depreciation"]]
        r14b = rects_p1[m["f8825_prop_b_depreciation"]]
        self.assertAlmostEqual(r14a[1], r14b[1], delta=1.5)
        self.assertLess(r14a[0], r14b[0])
        self.assertTrue(
            any(w == "Depreciation" and abs(y - (r14a[1] + 2)) <= 5
                for _x, y, w in words_p1),
            f"Line 14 col A {r14a} did not align with 'Depreciation' row",
        )

        # Summary lines 20a, 20b, 21, 22a, 23 descend monotonically in Y
        summary_keys = (
            "f8825_total_rental_income",
            "f8825_total_rental_expenses",
            "f8825_net_gain_loss_4797",
            "f8825_passthrough_net_rental",
            "f8825_net_rental_real_estate",
        )
        ys = [rects_p1[m[k]][1] for k in summary_keys]
        self.assertEqual(ys, sorted(ys, reverse=True))
        self.assertEqual(len(set(round(y) for y in ys)), 5)

    def test_k1_box_2_and_f100s_rental_widgets_align_with_printed_labels(self):
        for year in (2025, 2026):
            k1_pdf = REPO_ROOT / f"pdfs/federal/{year}/f1120s_k1.pdf"
            rects = _widget_rects(k1_pdf, 0)
            words = _page_words(k1_pdf, 1)
            r_b2 = rects[PdfF1120SK1.get_mapping(year)["box_2_net_rental_real_estate"]]
            self.assertTrue(
                any(w == "rental" and abs(y - r_b2[1]) <= 15 for _x, y, w in words),
                f"{year} K-1 Box 2 rect {r_b2} not aligned with rental label",
            )

        ca_pdf = REPO_ROOT / "pdfs/california/2025/f100s.pdf"
        m100 = PdfF100S.get_mapping(2025)
        r_l7 = _widget_rects(ca_pdf, 0)[m100["f100s_other_additions"]]
        r_l12 = _widget_rects(ca_pdf, 1)[m100["f100s_other_deductions"]]
        r_k2_fed = _widget_rects(ca_pdf, 5)[m100["f100s_sch_k_line2_federal"]]
        r_k2_tot = _widget_rects(ca_pdf, 5)[m100["f100s_sch_k_line2_ca_total"]]
        self.assertAlmostEqual(r_k2_fed[1], r_k2_tot[1], delta=2.0)
        self.assertLess(r_k2_fed[0], r_k2_tot[0])
        self.assertGreater(r_l7[1], 0)
        self.assertGreater(r_l12[1], 0)


class Form100SRentalIntegrationTests(unittest.TestCase):
    def _with_ca(self, sc: dict, *, depreciation_adjustment: float = 0.0) -> dict:
        sc["s_corp_return"]["ca"] = {
            "first_year": False,
            "estimated_tax_payments": 0.0,
            "prior_year_overpayment_applied": 0.0,
            "state_tax_deducted_federally": 0.0,
            "depreciation_adjustment": depreciation_adjustment,
            "apportionment_ca_only": True,
        }
        return sc

    def test_ca_100s_positive_rental_drives_franchise_tax_and_attaches_f8825(self):
        sc = self._with_ca(_base_scorp_dict(2025))
        sc["s_corp_return"]["rental_real_estate"] = {
            "all_properties_in_california": True,
            "properties": [
                {
                    "address": "500 Bay Ave, Example City, CA 94000",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 120000.0,
                    "taxes": 20000.0,
                }
            ],
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": 100000.0,
            "w2_wages": 0.0,
            "ubia": 300000.0,
        }
        s = _load_dict(sc)
        fed = f1120s.compute(s, {})
        ca = f100s.compute(s, {"f1120s": fed})
        ca_k1 = f100s_k1.compute(s, {"f1120s": fed, "f100s": ca})

        # $100,000 rental profit -> 1.5% franchise tax = $1,500 (> $800 min)
        self.assertEqual(ca["f100s_other_additions"], 100000)
        self.assertEqual(ca["f100s_net_income_for_tax"], 100000)
        self.assertEqual(ca["f100s_franchise_tax"], 1500)
        self.assertEqual(ca["f100s_sch_k_line2_federal"], 100000)
        self.assertEqual(ca["f100s_sch_k_line2_ca_total"], 100000)
        self.assertEqual(ca["f100s_sch_k_line19_ca_total"], 100000)
        self.assertEqual(
            ca_k1["f100s_k1_allocations"][0]["ca_net_rental_real_estate"], 50000.0
        )

        # Standalone CA corporate emit attaches Form 8825 to the CA packet
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "work",
            )
            _, emitted = orch.run_full_california_scorp_return(s, out_dir)
            self.assertIn("f100s_f8825", emitted)
            f100s_fields = pypdf.PdfReader(str(emitted["f100s"])).get_fields()
            m100 = PdfF100S.get_mapping(2025)
            self.assertEqual(f100s_fields[m100["f100s_other_additions"]].get("/V"), "100000")
            self.assertEqual(f100s_fields[m100["f100s_sch_k_line2_ca_total"]].get("/V"), "100000")
            k1_fields = pypdf.PdfReader(str(emitted["f100s_k1_1"])).get_fields()
            m100k1 = PdfF100SK1.get_mapping(2025)
            self.assertEqual(k1_fields[m100k1["k1_ca_net_rental_total"]].get("/V"), "50000")

            packets = pdf_packet.assemble_all(emitted, out_dir, 2025)
            self.assertEqual(set(packets), {"california_corporate"})
            ordered = [
                p.name for p in pdf_packet.ordered_members(
                    emitted, pdf_packet.CALIFORNIA_CORPORATE)
            ]
            self.assertEqual(ordered[:3], [
                "f100s_2025.pdf", "f100s_f8825_2025.pdf", "f100s_k1_1_2025.pdf",
            ])

    def test_ca_100s_refuses_rental_loss_ftb_3801(self):
        sc = self._with_ca(_base_scorp_dict(2025))
        sc["s_corp_return"]["rental_real_estate"] = {
            "all_properties_in_california": True,
            "properties": [
                {
                    "address": "500 Bay Ave, Example City, CA 94000",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 10000.0,
                    "taxes": 15000.0,
                }
            ],
        }
        sc["s_corp_return"]["section_199a"] = {
            "qbi_override": -5000.0,
            "w2_wages": 0.0,
            "ubia": 200000.0,
        }
        s = _load_dict(sc)
        fed = f1120s.compute(s, {})
        with self.assertRaisesRegex(NotImplementedError, "FTB 3801"):
            f100s.compute(s, {"f1120s": fed})

    def test_ca_100s_refuses_rental_with_depreciation_adjustment_or_non_ca_sourcing(self):
        # Non-CA sourcing (all_properties_in_california defaults to False)
        sc = self._with_ca(_base_scorp_dict(2025))
        sc["s_corp_return"]["rental_real_estate"] = {
            "properties": [
                {
                    "address": "100 Alpine Way, Example City, CO 80001",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 20000.0,
                    "taxes": 2000.0,
                }
            ],
        }
        s = _load_dict(sc)
        fed = f1120s.compute(s, {})
        with self.assertRaisesRegex(NotImplementedError, "all_properties_in_california"):
            f100s.compute(s, {"f1120s": fed})

        # Nonzero CA depreciation adjustment with rental
        sc2 = self._with_ca(_base_scorp_dict(2025), depreciation_adjustment=1500.0)
        sc2["s_corp_return"]["rental_real_estate"] = {
            "all_properties_in_california": True,
            "properties": [
                {
                    "address": "500 Bay Ave, Example City, CA 94000",
                    "property_type": 2,
                    "fair_rental_days": 365,
                    "gross_rents": 20000.0,
                    "taxes": 2000.0,
                }
            ],
        }
        s2 = _load_dict(sc2)
        fed2 = f1120s.compute(s2, {})
        with self.assertRaisesRegex(NotImplementedError, "depreciation_adjustment"):
            f100s.compute(s2, {"f1120s": fed2})


if __name__ == "__main__":
    unittest.main()
