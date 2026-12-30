"""End-to-end tests for Tax Year 2026 Form 1120-S and Schedule K-1."""

import argparse
import copy
import tempfile
import unittest
from pathlib import Path

import pypdf
import yaml

from tenforty import __main__ as cli_main
from tenforty import pdf_packet
from tenforty.mappings.pdf_f1120s import PdfF1120S
from tenforty.mappings.pdf_f1120s_k1 import PdfF1120SK1
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.helpers import REPO_ROOT


def _load_yaml_dict(data: dict):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "s.yaml"
        p.write_text(yaml.safe_dump(data, sort_keys=False))
        return load_scenario(p)


class TaxYear2026ScorpTests(unittest.TestCase):
    def test_2026_individual_only_scenario_still_refused(self):
        base = yaml.safe_load(
            (REPO_ROOT / "tests/fixtures/simple_w2.yaml").read_text()
        )
        base["config"]["year"] = 2026
        with self.assertRaisesRegex(ValueError, "No federal parameters for year 2026"):
            _load_yaml_dict(base)

    def test_2026_scorp_scenario_refuses_1040_compute(self):
        sc = copy.deepcopy(
            yaml.safe_load(
                (REPO_ROOT / "tests/fixtures/scorp_v1_smoke.yaml").read_text()
            )
        )
        sc["config"]["year"] = 2026
        sc["config"]["has_foreign_trust"] = False
        s = _load_yaml_dict(sc)
        with tempfile.TemporaryDirectory() as td:
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "w",
            )
            with self.assertRaisesRegex(ValueError, "No federal parameters for year 2026"):
                orch.compute_federal(s)

    def test_2026_scorp_with_california_refuses_before_emitting_federal(self):
        sc = copy.deepcopy(
            yaml.safe_load(
                (REPO_ROOT / "tests/fixtures/scorp_v1_smoke.yaml").read_text()
            )
        )
        sc["config"]["year"] = 2026
        sc["config"]["has_foreign_trust"] = False
        sc["s_corp_return"]["ca"] = {
            "first_year": False,
            "estimated_tax_payments": 800.0,
            "prior_year_overpayment_applied": 0.0,
            "state_tax_deducted_federally": 0.0,
            "depreciation_adjustment": 0.0,
            "apportionment_ca_only": True,
            "corporation_number": "1234567",
            "date_business_began_in_ca": "2020-01-01",
            "state_of_incorporation": "CO",
            "country_of_incorporation": "US",
        }
        with tempfile.TemporaryDirectory() as td:
            yaml_path = Path(td) / "s2026_ca.yaml"
            yaml_path.write_text(yaml.safe_dump(sc, sort_keys=False))
            out_dir = Path(td) / "out"
            args = argparse.Namespace(
                scenario=yaml_path,
                output_dir=out_dir,
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
            )
            with self.assertRaisesRegex(ValueError, "California Form 100S.*2026"):
                cli_main._run_scorp(args)
            self.assertFalse(out_dir.exists())

    def test_2026_standalone_scorp_full_emit_and_packet_roundtrip(self):
        sc = copy.deepcopy(
            yaml.safe_load(
                (REPO_ROOT / "tests/fixtures/scorp_v1_smoke.yaml").read_text()
            )
        )
        sc["config"]["year"] = 2026
        sc["config"]["has_foreign_trust"] = False
        sr = sc["s_corp_return"]
        sr["name"] = "Example Advisory S Corp"
        sr["ein"] = "00-0000000"
        sr["address"] = {
            "street": "500 Mountain View Rd",
            "city": "Example City",
            "state": "CO",
            "zip_code": "80001",
        }
        sr["total_assets"] = 180000.0
        sr["distributions_to_shareholders"] = 12000.0
        sr["officer_title"] = "President"
        sr["discuss_with_preparer"] = False
        sr["electing_s_this_year"] = False
        sr["income"] = {
            "gross_receipts": 90000.0,
            "returns_and_allowances": 0.0,
            "cogs_aggregate": 0.0,
            "net_gain_loss_4797": 0.0,
            "other_income": 0.0,
        }
        sr["deductions"] = {
            "compensation_of_officers": 40000.0,
            "salaries_wages": 0.0,
            "repairs_maintenance": 0.0,
            "bad_debts": 0.0,
            "rents": 0.0,
            "taxes_licenses": 3000.0,
            "interest": 0.0,
            "depreciation": 0.0,
            "depletion": 0.0,
            "advertising": 500.0,
            "pension_profit_sharing_plans": 0.0,
            "employee_benefits": 0.0,
            "other_deductions": 1500.0,
            "other_deductions_components": [
                {"description": "Software subscriptions", "amount": 1200.0},
                {"description": "Bank fees", "amount": 300.0},
            ],
        }
        sr["section_199a"] = {
            "qbi_override": None,
            "w2_wages": 40000.0,
            "ubia": 0.0,
        }
        sr["shareholders"] = [
            {
                "name": "Shareholder One",
                "ssn_or_ein": "000-00-0001",
                "address": {
                    "street": "1 Main St",
                    "city": "Example City",
                    "state": "CO",
                    "zip_code": "80001",
                },
                "ownership_percentage": 50.0,
                "shares_beginning": 1000,
                "shares_end": 1000,
            },
            {
                "name": "Shareholder Two",
                "ssn_or_ein": "000-00-0002",
                "address": {
                    "street": "1 Main St",
                    "city": "Example City",
                    "state": "CO",
                    "zip_code": "80001",
                },
                "ownership_percentage": 50.0,
                "shares_beginning": 1000,
                "shares_end": 1000,
            },
        ]

        s = _load_yaml_dict(sc)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(td) / "w",
            )
            results, emitted = orch.run_full_federal_scorp_return(s, out_dir)
            packets = pdf_packet.assemble_all(emitted, out_dir, 2026)

            # OBI = 90,000 - (40,000 + 3,000 + 500 + 1,500) = 45,000
            self.assertEqual(results["f1120s_ordinary_business_income"], 45000)
            self.assertEqual(results["f1120s_sch_k_income_loss_reconciliation"], 45000)

            # Round-trip verify 2026 Form 1120-S fields
            f1120s_fields = pypdf.PdfReader(str(emitted["1120s"])).get_fields()
            m26 = PdfF1120S.get_mapping(2026)
            hdr26 = PdfF1120S.get_entity_header_fields(2026)
            self.assertEqual(
                f1120s_fields[hdr26["f1120s_entity_name"]].get("/V"),
                "Example Advisory S Corp",
            )
            self.assertEqual(f1120s_fields[hdr26["f1120s_entity_state"]].get("/V"), "CO")
            self.assertEqual(
                f1120s_fields[hdr26["f1120s_officer_title"]].get("/V"), "President"
            )
            self.assertEqual(
                f1120s_fields[m26["f1120s_ordinary_business_income"]].get("/V"),
                "45000",
            )
            self.assertEqual(
                f1120s_fields[m26["f1120s_other_deductions"]].get("/V"), "1500"
            )
            self.assertEqual(
                f1120s_fields[m26["f1120s_sch_k_distributions"]].get("/V"), "12000"
            )
            self.assertEqual(
                f1120s_fields[m26["f1120s_sch_k_income_loss_reconciliation"]].get("/V"),
                "45000",
            )

            # Verify 2026 other-deductions statement references Line 20
            od_reader = pypdf.PdfReader(str(emitted["1120s_other_deductions_stmt"]))
            self.assertEqual(len(od_reader.pages), 1)
            od_text = od_reader.pages[0].extract_text()
            self.assertIn("Form 1120-S, Line 20", od_text)
            self.assertIn("Total other deductions (Form 1120-S, line 20)", od_text)
            self.assertIn("1,500", od_text)

            # Round-trip verify 2026 Schedule K-1 Box 1, Box 16 D, Box 17 V
            m_k1 = PdfF1120SK1.get_mapping(2026)
            k1_fields = pypdf.PdfReader(str(emitted["1120s_k1_1"])).get_fields()
            self.assertEqual(
                k1_fields[m_k1["box_1_ordinary_business_income"]].get("/V"), "22500"
            )
            self.assertEqual(k1_fields[m_k1["box_16_code_d_amount"]].get("/V"), "6000")
            self.assertEqual(k1_fields[m_k1["box_17_code_v"]].get("/V"), "V")
            self.assertEqual(k1_fields[m_k1["box_17_code_v_amount"]].get("/V"), "STMT")

            # Combined 2026 federal corporate packet (FEDERAL_CORPORATE order):
            # 5 (1120-S) + 2 (K-1s) + 2 (Statement As) + 1 (other deductions) = 10 pages
            self.assertIn("federal_corporate", packets)
            pkt_reader = pypdf.PdfReader(str(packets["federal_corporate"]))
            self.assertEqual(len(pkt_reader.pages), 10)
            self.assertIn("Schedule K-1", pkt_reader.pages[5].extract_text())
            self.assertIn("Schedule K-1", pkt_reader.pages[6].extract_text())
            self.assertIn("Statement A", pkt_reader.pages[7].extract_text())
            self.assertIn("Statement A", pkt_reader.pages[8].extract_text())
            self.assertIn("Form 1120-S, Line 20", pkt_reader.pages[9].extract_text())


if __name__ == "__main__":
    unittest.main()
