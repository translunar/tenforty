"""Net investment income tax (Form 8960) on native-spine returns.

The native spine computes no NIIT, so a return that may owe it has a 1040
line 24 that is too low and a refund that is too high. tenforty therefore
refuses to PRINT such a return, and its computed results say how much tax may
be missing.

Compute itself still runs. The California return is derived from it and no
Form 540 line depends on NIIT; and every return whose gains reach the 20%
capital-gain rate is over the NIIT threshold, so refusing at compute would
leave that bracket with no return to test it on.

The refusal is keyed on a CEILING: 3.8% of the smaller of the return's excess
AGI and the most investment income it can have. It may refuse a return whose
exact NIIT is zero. All identities and amounts are synthetic.
"""
import dataclasses
import io
import tempfile
import unittest
from pathlib import Path

import yaml

from tenforty.__main__ import print_results
from tenforty.amendment import AmendmentCase
from tenforty.forms import f1040x as form_f1040x
from tenforty.models import (
    EntityType, FilingStatus, Form1099B, Form1099DIV, Form1099G, Form1099INT,
    RentalProperty, Scenario, ScheduleCBusiness, ScheduleK1,
)
from tenforty.orchestrator import (
    NIIT_NOT_COMPUTED_KEY, ReturnOrchestrator, unmodeled_niit_ceiling,
)
from tests._ca_emit_helpers import emit_ca, make_ca_scenario
from tests.fixtures.spine_battery import _battery_config, _w2, battery_for
from tests.helpers import (
    NO_SPECIAL_RATE_FUND_GAIN, NO_SPECIAL_RATE_K1_GAIN, REPO_ROOT)

_YEAR = 2025
_S = FilingStatus.SINGLE
_MFJ = FilingStatus.MARRIED_FILING_JOINTLY
_HOH = FilingStatus.HEAD_OF_HOUSEHOLD

_GATES = {name: True for name in (
    "acknowledges_no_wash_sale_adjustments",
    "acknowledges_no_other_basis_adjustments",
    "acknowledges_qbi_below_threshold",
    "acknowledges_unlimited_at_risk",
    "basis_tracked_externally",
    "acknowledges_no_partnership_se_earnings",
    "acknowledges_no_section_1231_gain",
    "acknowledges_no_more_than_four_k1s",
    "acknowledges_no_k1_credits",
    "acknowledges_no_section_179",
    "acknowledges_no_estate_trust_k1",
)}


def _scenario(*, wages, status=_S, year=_YEAR, **income):
    owner = "taxpayer" if status is _MFJ else None
    config = _battery_config(
        year, status, digital_assets=False,
        acknowledges_no_source_documents=True, **_GATES)
    return Scenario(
        config=config,
        w2s=[_w2(year, employer="Synthetic Employer", wages=wages,
                 federal_tax_withheld=0.0, owner=owner)],
        **income)


def _interest(amount):
    return [Form1099INT(payer="Synthetic Bank", interest=amount)]


def _k1(**boxes):
    boxes = {"material_participation": True, **NO_SPECIAL_RATE_K1_GAIN, **boxes}
    return ScheduleK1(
        entity_name="Synthetic S-Corp Inc", entity_ein="00-0000000",
        entity_type=EntityType.S_CORP, **boxes)


def _stock_sale(gain, *, short_term=False, **adjustment):
    return Form1099B(
        broker="Synthetic Broker", description="Synthetic Index Fund",
        date_acquired="2020-03-10", date_sold=f"{_YEAR}-09-15",
        proceeds=100_000.0 + gain, cost_basis=100_000.0,
        short_term=short_term, basis_reported_to_irs=True, **adjustment)


def _rental(rents, **expenses):
    return RentalProperty(
        address="100 Synthetic Ave", property_type=1, fair_rental_days=365,
        personal_use_days=0, rents_received=rents,
        actively_participated=True,
        materially_participated_as_real_estate_professional=False, **expenses)


class _NiitCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def ceiling(self, scenario):
        return self.orch.compute_federal(scenario).get(NIIT_NOT_COMPUTED_KEY, 0)


class NiitCeilingTests(_NiitCase):
    """What the results say may be missing."""

    def test_interest_over_the_threshold_reports_the_ceiling(self):
        # AGI 250,000: 50,000 over the single threshold, less than the
        # 100,000 of interest, so 3.8% x 50,000.
        scenario = _scenario(
            wages=150_000.0, form1099_int=_interest(100_000.0))
        self.assertEqual(self.ceiling(scenario), 1_900)

    def test_ceiling_is_capped_by_investment_income(self):
        # AGI 310,000: 110,000 over, but only 10,000 of investment income.
        scenario = _scenario(
            wages=300_000.0, form1099_int=_interest(10_000.0))
        self.assertEqual(self.ceiling(scenario), 380)

    def test_wages_alone_owe_none(self):
        results = self.orch.compute_federal(_scenario(wages=400_000.0))
        self.assertNotIn(NIIT_NOT_COMPUTED_KEY, results)

    def test_agi_at_the_threshold_owes_none(self):
        for status, threshold in (
                (_S, 200_000.0), (_HOH, 200_000.0), (_MFJ, 250_000.0)):
            with self.subTest(status=status.value):
                at = _scenario(
                    wages=threshold - 50_000.0, status=status,
                    form1099_int=_interest(50_000.0))
                results = self.orch.compute_federal(at)
                self.assertEqual(results["agi"], threshold)
                self.assertNotIn(NIIT_NOT_COMPUTED_KEY, results)
                over = dataclasses.replace(
                    at, form1099_int=_interest(51_000.0))
                self.assertEqual(self.ceiling(over), 38)

    def test_thresholds_are_the_same_in_every_year(self):
        # IRC 1411(b) is not indexed.
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                scenario = _scenario(
                    wages=150_000.0, year=year,
                    form1099_int=_interest(100_000.0))
                self.assertEqual(self.ceiling(scenario), 1_900)

    def test_a_ceiling_under_fifty_cents_is_no_tax(self):
        # Form 8960 is filed in whole dollars: 3.8% of 13 is 0.49 and of 14
        # is 0.53.
        for interest, expected in ((13.0, 0), (14.0, 1)):
            with self.subTest(interest=interest):
                scenario = _scenario(
                    wages=300_000.0, form1099_int=_interest(interest))
                self.assertEqual(self.ceiling(scenario), expected)

    def test_every_investment_source_counts(self):
        sources = {
            "ordinary dividends": dict(form1099_div=[Form1099DIV(
                payer="Synthetic Fund", ordinary_dividends=10_000.0)]),
            "capital gain distributions": dict(form1099_div=[Form1099DIV(
                payer="Synthetic Fund", ordinary_dividends=0.0,
                capital_gain_distributions=10_000.0,
                **NO_SPECIAL_RATE_FUND_GAIN)]),
            "long-term gain": dict(form1099_b=[_stock_sale(10_000.0)]),
            "short-term gain": dict(
                form1099_b=[_stock_sale(10_000.0, short_term=True)]),
            "gain from a basis adjustment": dict(form1099_b=[_stock_sale(
                0.0, other_basis_adjustment=10_000.0)]),
            "gain after a disallowed wash-sale loss": dict(form1099_b=[
                _stock_sale(-1_000.0, wash_sale_loss_disallowed=11_000.0)]),
            "rental income": dict(rental_properties=[_rental(10_000.0)]),
            "K-1 interest": dict(schedule_k1s=[_k1(interest_income=10_000.0)]),
            "K-1 dividends": dict(
                schedule_k1s=[_k1(ordinary_dividends=10_000.0)]),
            "K-1 gain": dict(
                schedule_k1s=[_k1(net_long_term_capital_gain=10_000.0)]),
            "K-1 royalties": dict(schedule_k1s=[_k1(royalties=10_000.0)]),
            "K-1 rental real estate": dict(
                schedule_k1s=[_k1(material_participation=False, net_rental_real_estate=10_000.0)]),
            "K-1 other rental": dict(
                schedule_k1s=[_k1(material_participation=False, other_net_rental=10_000.0)]),
            "K-1 other income": dict(
                schedule_k1s=[_k1(other_income=10_000.0)]),
            "passive K-1 business income": dict(schedule_k1s=[_k1(
                material_participation=False,
                ordinary_business_income=10_000.0)]),
        }
        for name, income in sources.items():
            with self.subTest(source=name):
                self.assertEqual(
                    self.ceiling(_scenario(wages=300_000.0, **income)), 380)

    def test_income_that_is_not_investment_income_does_not_count(self):
        sources = {
            "K-1 business income, materially participating": dict(
                schedule_k1s=[_k1(ordinary_business_income=10_000.0)]),
            "unemployment": dict(form1099_g=[Form1099G(
                payer="Synthetic Agency",
                unemployment_compensation=10_000.0)]),
        }
        for name, income in sources.items():
            with self.subTest(source=name):
                scenario = _scenario(wages=300_000.0, **income)
                results = self.orch.compute_federal(scenario)
                # Reachability: the income is on the return.
                self.assertEqual(results["agi"], 310_000)
                self.assertNotIn(NIIT_NOT_COMPUTED_KEY, results)

    def test_a_loss_does_not_offset_another_source(self):
        # Whether each of these losses reduces net investment income depends
        # on facts the scenario does not carry.
        gain = dict(form1099_b=[_stock_sale(10_000.0)])
        interest = dict(form1099_int=_interest(10_000.0))
        rentals = [_rental(10_000.0), _rental(0.0, repairs=10_000.0)]
        cases = {
            "stock loss, interest": dict(
                interest, form1099_b=[_stock_sale(-50_000.0)]),
            "rental loss, other rental": dict(rental_properties=rentals),
            "K-1 rental loss, K-1 royalties": dict(schedule_k1s=[
                _k1(material_participation=False,
                    net_rental_real_estate=-10_000.0, royalties=10_000.0)]),
            # The loss may be on a stake in an active business.
            "stock loss, stock gain": dict(form1099_b=[
                _stock_sale(10_000.0), _stock_sale(-50_000.0)]),
            "K-1 long-term loss, stock gain": dict(gain, schedule_k1s=[
                _k1(net_long_term_capital_gain=-10_000.0)]),
            "K-1 short-term loss, stock gain": dict(gain, schedule_k1s=[
                _k1(net_short_term_capital_gain=-10_000.0)]),
        }
        for name, income in cases.items():
            with self.subTest(name):
                self.assertEqual(
                    self.ceiling(_scenario(wages=300_000.0, **income)), 380)

    def test_a_state_refund_counts_in_full_once_any_is_taxed(self):
        # Investment income when the refunded tax was deducted on an earlier
        # year's Form 8960, which the scenario does not record and which can
        # be more than the part taxed on Schedule 1.
        def scenario(**prior_year):
            base = _scenario(wages=300_000.0, form1099_g=[Form1099G(
                payer="Synthetic State", state_tax_refund=5_000.0)])
            return dataclasses.replace(base, config=dataclasses.replace(
                base.config, **prior_year))
        itemized = dict(prior_year_itemized=True, prior_year_salt_paid=8_000.0,
                        prior_year_standard_deduction_amount=14_600.0)
        for name, prior_year, taxed, expected in (
                ("all taxed", dict(
                    itemized, prior_year_itemized_deduction_amount=30_000.0),
                 5_000, 190),
                ("partly taxed", dict(
                    itemized, prior_year_itemized_deduction_amount=14_610.0),
                 10, 190),
                ("none deducted", dict(prior_year_itemized=False), 0, 0),
                ("over the deduction cap either way", dict(
                    itemized, prior_year_itemized_deduction_amount=30_000.0,
                    prior_year_salt_paid=40_000.0), 0, 0)):
            with self.subTest(name):
                results = self.orch.compute_federal(scenario(**prior_year))
                self.assertEqual(
                    results["sch_1_line_1_taxable_refunds"], taxed)
                self.assertEqual(
                    results.get(NIIT_NOT_COMPUTED_KEY, 0), expected)

    def test_k1_boxes_printed_together_are_not_rounded_down_apart(self):
        # Schedule E prints the two rental boxes as one $14 row, and 3.8% of
        # 14 is 0.53. Rounded one by one they are 6 + 7 = 13, and 0.49.
        scenario = _scenario(wages=300_000.0, schedule_k1s=[
            _k1(material_participation=False, net_rental_real_estate=6.40,
                other_net_rental=7.40)])
        results = self.orch.compute_federal(scenario)
        self.assertEqual(results["sche_line41"], 14)
        self.assertEqual(results[NIIT_NOT_COMPUTED_KEY], 1)

    def test_gross_income_is_never_under_the_printed_agi(self):
        # Each AGI is 200,014, and 3.8% of 14 is 0.53. The entries add up to
        # less before they are rounded one by one, and 3.8% of 13 is 0.49.
        interest = dict(form1099_int=_interest(10_000.0))
        for name, scenario in {
                "unemployment": _scenario(
                    wages=189_812.50, **interest, form1099_g=[Form1099G(
                        payer="Synthetic Agency",
                        unemployment_compensation=200.50)]),
                "Schedule C": _scenario(
                    wages=189_903.0, **interest,
                    schedule_c_businesses=[ScheduleCBusiness(
                        description="Synthetic Consulting",
                        business_code="541990", gross_receipts=130.51,
                        supplies=10.49, advertising=10.49)]),
        }.items():
            with self.subTest(name):
                self.assertEqual(
                    self.orch.compute_federal(scenario)["agi"], 200_014)
                self.assertGreaterEqual(unmodeled_niit_ceiling(scenario, {}), 1)

    def test_workbook_results_are_exempt(self):
        # The workbook has its own Form 8960 sheet, and only its results
        # carry the harvested 1040 line 24. A None there is no harvest.
        scenario = _scenario(
            wages=150_000.0, form1099_int=_interest(100_000.0))
        results = self.orch.compute_federal(scenario)
        for line_24, expected in ((60_000, 0), (None, 1_900)):
            with self.subTest(line_24=line_24):
                self.assertEqual(unmodeled_niit_ceiling(
                    scenario, {**results, "tax_liability_line24": line_24}),
                    expected)

    def test_a_missing_agi_is_bounded_by_gross_income(self):
        # Emit accepts a results dict with keys missing. Each status is over
        # its threshold by 10,000; the last two have no native compute.
        for status, threshold in (
                (_S, 200_000.0), (_HOH, 200_000.0), (_MFJ, 250_000.0),
                (FilingStatus.QUALIFYING_WIDOW, 250_000.0),
                (FilingStatus.MARRIED_FILING_SEPARATELY, 125_000.0)):
            with self.subTest(status=status.value):
                over = _scenario(
                    wages=threshold - 10_000.0, status=status,
                    form1099_int=_interest(20_000.0))
                self.assertEqual(unmodeled_niit_ceiling(over, {}), 380)
                at = dataclasses.replace(
                    over, form1099_int=_interest(10_000.0))
                self.assertEqual(unmodeled_niit_ceiling(at, {}), 0)

    def test_a_missing_agi_counts_every_other_source(self):
        interest = dict(form1099_int=_interest(10_000.0))
        for name, income in {
                "K-1 business income": dict(schedule_k1s=[
                    _k1(ordinary_business_income=190_000.0)]),
                # Counted once, though it is investment income as well.
                "passive K-1 business income": dict(schedule_k1s=[_k1(
                    material_participation=False,
                    ordinary_business_income=190_000.0)]),
                "unemployment": dict(form1099_g=[Form1099G(
                    payer="Synthetic Agency",
                    unemployment_compensation=190_000.0)]),
                "Schedule C": dict(schedule_c_businesses=[ScheduleCBusiness(
                    description="Synthetic Consulting",
                    business_code="541990", gross_receipts=190_000.0)]),
                "stock gain": dict(form1099_b=[_stock_sale(190_000.0)]),
        }.items():
            with self.subTest(name):
                self.assertEqual(unmodeled_niit_ceiling(
                    _scenario(wages=10_000.0, **interest, **income), {}), 380)


class NiitEmitRefusalTests(_NiitCase):
    def test_full_return_refuses_and_writes_nothing(self):
        scenario = _scenario(
            wages=150_000.0, form1099_int=_interest(100_000.0))
        out = self.tmp / "out"
        with self.assertRaisesRegex(
                NotImplementedError, r"(?s)1,900.*Form 8960"):
            self.orch.run_full_return(scenario, out)
        self.assertEqual(list(out.glob("*")), [])

    def test_emit_recomputes_rather_than_trusting_the_results_key(self):
        scenario = _scenario(
            wages=150_000.0, form1099_int=_interest(100_000.0))
        results = self.orch.compute_federal(scenario)
        del results[NIIT_NOT_COMPUTED_KEY]
        with self.assertRaisesRegex(NotImplementedError, "Form 8960"):
            self.orch.emit_pdfs(scenario, results, self.tmp / "out")

    def test_return_that_owes_none_emits(self):
        for name, scenario in {
                "wages only": _scenario(wages=300_000.0),
                "at the threshold": _scenario(
                    wages=150_000.0, form1099_int=_interest(50_000.0)),
        }.items():
            with self.subTest(name):
                _results, emitted = self.orch.run_full_return(
                    scenario, self.tmp / name.replace(" ", "_"))
                self.assertTrue(emitted["1040"].exists())

    def test_partial_results_over_the_threshold_refuse(self):
        scenario = _scenario(
            wages=150_000.0, form1099_int=_interest(100_000.0))
        with self.assertRaisesRegex(NotImplementedError, "Form 8960"):
            self.orch.emit_pdfs(
                scenario, {"total_tax": 1, "total_payments": 1},
                self.tmp / "out")

    def test_battery_row_crossing_into_the_20_percent_rate_computes(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                build = dict(battery_for(year))["qdcgt_15_to_20_boundary"]
                self.assertGreater(self.ceiling(build()), 0)


class NiitAmendmentTests(_NiitCase):
    def _assert_refuses(self, original, amended, message):
        filed = self.orch.compute_federal(original)
        filed_path = self.tmp / "filed.yaml"
        filed_path.write_text(yaml.safe_dump(
            {key: filed[key] for key in form_f1040x.REQUIRED_FILED_KEYS}))
        out = self.tmp / "packet"
        with self.assertRaisesRegex(NotImplementedError, message):
            self.orch.run_amendment_packet(
                original, amended,
                AmendmentCase(
                    year=_YEAR, explanation="Corrected interest income.",
                    original_refund_received=0.0,
                    original_refund_applied=0.0, original_tax_paid=0.0),
                filed_path, self.tmp / "no_ca_side.yaml", out)
        self.assertEqual(list(out.glob("*")), [])

    def test_either_side_over_the_threshold_refuses_before_the_1040x(self):
        under = _scenario(wages=150_000.0, form1099_int=_interest(2_000.0))
        over = dataclasses.replace(under, form1099_int=_interest(100_000.0))
        # Reachability: each case has exactly one side over the threshold.
        self.assertEqual(self.ceiling(under), 0)
        self.assertEqual(self.ceiling(over), 1_900)
        with self.subTest("column C: the correction adds the tax"):
            self._assert_refuses(
                under, over, r"The corrected return .*Form 8960")
        with self.subTest("column A: the filed return paid the tax"):
            self._assert_refuses(
                over, under, r"The return as filed .*Form 8960")


class NiitCaliforniaTests(unittest.TestCase):
    def test_california_return_still_emits(self):
        scenario = dataclasses.replace(
            make_ca_scenario(_YEAR), form1099_int=_interest(150_000.0))
        with tempfile.TemporaryDirectory() as tmp:
            # Reachability: the federal return behind it is over the line.
            orch = ReturnOrchestrator(
                spreadsheets_dir=REPO_ROOT / "spreadsheets",
                work_dir=Path(tmp) / "work")
            self.assertIn(
                NIIT_NOT_COMPUTED_KEY, orch.compute_federal(scenario))
            out = Path(tmp) / "out"
            out.mkdir()
            _results, emitted = emit_ca(scenario, out)
            self.assertTrue(emitted["f540"].exists())


class NiitCliNoticeTests(unittest.TestCase):
    def _print(self, results):
        stream = io.StringIO()
        print_results(results, stream)
        return stream.getvalue()

    def test_notice_names_the_form_and_the_amount(self):
        out = self._print({"overpaid": 5_000, NIIT_NOT_COMPUTED_KEY: 1_900})
        self.assertRegex(out, r"(?s)Not Included.*Form 8960.*\$1,900")

    def test_no_notice_when_nothing_is_missing(self):
        self.assertNotIn("Not Included", self._print({"overpaid": 5_000}))


if __name__ == "__main__":
    unittest.main()
