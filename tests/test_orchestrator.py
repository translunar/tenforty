import inspect
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tenforty.forms import sch_e_part_ii as form_sch_e_part_ii
from tenforty.models import EntityType, Scenario, ScheduleK1, TaxReturnConfig, W2
from tenforty.orchestrator import ReturnOrchestrator
from tests.helpers import SPREADSHEETS_DIR, make_simple_scenario, needs_libreoffice, needs_pdf


@needs_libreoffice
class TestReturnOrchestrator(unittest.TestCase):
    def test_federal_return(self):
        tmp_path = Path(tempfile.mkdtemp())
        scenario = Scenario(
            config=TaxReturnConfig(
                year=2025,
                filing_status="single",
                birthdate="1990-06-15",
                state="CA",
                acknowledges_no_540nr_filing=False,
                acknowledges_no_ca_amt_preferences=False,
                acknowledges_no_ca_nol_carryover=False,
                acknowledges_no_ca_depreciation_divergence=False,
                acknowledges_no_ca_ira_basis_divergence=False,
                acknowledges_no_ca_rdp_status=False,
                acknowledges_no_excess_business_loss_carryover=False,
                acknowledges_no_1031_personal_property_divergence=False,
                acknowledges_no_ic_worker_reclassification=False,
                acknowledges_no_other_state_tax_credit=False,
                acknowledges_no_railroad_retirement_benefits=False,
                acknowledges_no_paid_family_leave_benefits=False,
            ),
            w2s=[
                W2(
                    employer="Test Corp",
                    wages=80000,
                    federal_tax_withheld=12000,
                    ss_wages=80000,
                    ss_tax_withheld=4960,
                    medicare_wages=80000,
                    medicare_tax_withheld=1160,
                ),
            ],
        )

        orchestrator = ReturnOrchestrator(
            spreadsheets_dir=SPREADSHEETS_DIR,
            work_dir=tmp_path,
        )
        results = orchestrator.compute_federal(scenario)

        self.assertEqual(results["wages"], 80000)
        self.assertEqual(results["agi"], 80000)
        # 80000 - 15750 = 64250
        self.assertEqual(results["taxable_income"], 64250)
        self.assertEqual(results["federal_withheld"], 12000)


class TestShouldEmit8582AcceptsUpstream(unittest.TestCase):
    """_should_emit_8582 gains an `upstream: UpstreamState` parameter in
    Task 8 — signature-only, so its body is unchanged and still iterates
    `scenario.schedule_k1s`. Task 9 rewrites the body to read upstream."""

    def test_signature_accepts_upstream(self) -> None:
        sig = inspect.signature(ReturnOrchestrator._should_emit_8582)
        self.assertIn("upstream", sig.parameters)


class TestComputeOnceDiscipline(unittest.TestCase):
    """emit_pdfs must invoke form_sch_e_part_ii.compute at most once per call."""

    @needs_libreoffice
    @needs_pdf
    def test_part_ii_called_at_most_once_across_emit_pdfs(self) -> None:
        scenario = make_simple_scenario()
        scenario.schedule_k1s = [
            ScheduleK1(
                entity_name="Fake S-Corp Inc", entity_ein="00-0000000",
                entity_type=EntityType.S_CORP,
                material_participation=True,
                ordinary_business_income=50000.0, qbi_amount=50000.0,
                interest_income=100.0,  # triggers Sch B
                net_long_term_capital_gain=500.0,  # triggers Sch D
                unrecaptured_section_1250_gain=0.0, collectibles_gain=0.0,
            ),
        ]
        scenario.config.acknowledges_unlimited_at_risk = True
        scenario.config.basis_tracked_externally = True
        scenario.config.acknowledges_no_k1_credits = True

        orchestrator = ReturnOrchestrator(
            spreadsheets_dir=Path("spreadsheets"),
            work_dir=Path("/tmp/tenforty-test-compute-once"),
        )
        results = orchestrator.compute_federal(scenario)

        real_compute = form_sch_e_part_ii.compute
        with patch(
            "tenforty.orchestrator.form_sch_e_part_ii.compute",
            side_effect=real_compute,
        ) as spy:
            orchestrator.emit_pdfs(
                scenario, results,
                output_dir=Path("/tmp/tenforty-test-compute-once-pdfs"),
            )

        self.assertLessEqual(
            spy.call_count, 1,
            f"sch_e_part_ii.compute was called {spy.call_count} times in "
            "one emit_pdfs; SP1-M1 requires at most once per compute stage.",
        )


class TestShouldEmit8582ReadsFanout(unittest.TestCase):
    """_should_emit_8582 must read K1FanoutData.passive_activities from
    upstream, not re-loop scenario.schedule_k1s (SP1-M4)."""

    def test_no_k1_no_rental_returns_false(self) -> None:
        from tenforty.models import K1FanoutData
        scenario = make_simple_scenario()
        orchestrator = ReturnOrchestrator(
            spreadsheets_dir=Path("spreadsheets"),
            work_dir=Path("/tmp/tenforty-predicate"),
        )
        upstream = {"f1040": {}, "k1_fanout": K1FanoutData.empty()}
        self.assertFalse(orchestrator._should_emit_8582(scenario, upstream))

    def test_passive_activity_with_loss_returns_true(self) -> None:
        from tenforty.models import (
            EntityType, K1FanoutActivity, K1FanoutData,
        )
        scenario = make_simple_scenario()
        orchestrator = ReturnOrchestrator(
            spreadsheets_dir=Path("spreadsheets"),
            work_dir=Path("/tmp/tenforty-predicate"),
        )
        fanout = K1FanoutData(
            sch_b_interest_additions=(),
            sch_b_dividend_additions=(),
            sch_d_short_term_additions=(),
            sch_d_long_term_additions=(),
            qbi_aggregate=0.0,
            qualified_dividends_aggregate=0.0,
            passive_activities=(
                K1FanoutActivity(
                    entity_name="X", entity_ein="00-0000000",
                    entity_type=EntityType.PARTNERSHIP,
                    income=0.0, loss=500.0, prior_carryforward=0.0,
                ),
            ),
        )
        upstream = {"f1040": {}, "k1_fanout": fanout}
        self.assertTrue(orchestrator._should_emit_8582(scenario, upstream))

    def test_passive_activity_with_only_income_returns_false(self) -> None:
        """No loss, no prior carryforward -> no 8582."""
        from tenforty.models import (
            EntityType, K1FanoutActivity, K1FanoutData,
        )
        scenario = make_simple_scenario()
        orchestrator = ReturnOrchestrator(
            spreadsheets_dir=Path("spreadsheets"),
            work_dir=Path("/tmp/tenforty-predicate"),
        )
        fanout = K1FanoutData(
            sch_b_interest_additions=(),
            sch_b_dividend_additions=(),
            sch_d_short_term_additions=(),
            sch_d_long_term_additions=(),
            qbi_aggregate=0.0,
            qualified_dividends_aggregate=0.0,
            passive_activities=(
                K1FanoutActivity(
                    entity_name="X", entity_ein="00-0000000",
                    entity_type=EntityType.PARTNERSHIP,
                    income=500.0, loss=0.0, prior_carryforward=0.0,
                ),
            ),
        )
        upstream = {"f1040": {}, "k1_fanout": fanout}
        self.assertFalse(orchestrator._should_emit_8582(scenario, upstream))
