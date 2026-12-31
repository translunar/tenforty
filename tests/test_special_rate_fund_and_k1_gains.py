"""Special-rate gain inside a fund distribution or a Schedule K-1.

Schedule D instructions, 2021-2025: 1099-DIV box 2b goes on line 11 of the
Unrecaptured Section 1250 Gain Worksheet and box 2d on line 4 of the 28% Rate
Gain Worksheet, "if you complete" Schedule D line 19 or 18; a K-1's amounts go
on the same worksheets. Lines 18 and 19 are completed only when line 17 is
"Yes" (lines 15 and 16 both gains). tenforty does not calculate the tax, so it
asks, and refuses a return the form sends to the Schedule D Tax Worksheet.
"""
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.forms import f1040x, f8949, sch_d
from tenforty.models import (
    AmendmentCase, EntityType, FilingStatus, Form1099DIV, K1FanoutData,
    ScheduleK1)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.scenario import load_scenario
from tests.fixtures.spine_battery import build_wages_only
from tests.helpers import (
    NO_SPECIAL_RATE_FUND_GAIN as ZEROS, NO_SPECIAL_RATE_K1_GAIN as K1_ZEROS,
    REPO_ROOT, scope_out_attestation_defaults)
from tests.test_special_rate_sales import COIN, LAND, sale

BOX_2B = "unrecaptured_section_1250_gain"
BOX_2C = "section_1202_gain"
BOX_2D = "collectibles_gain"


def fund(gain=4_000.0, payer="Example Fund", **boxes):
    return Form1099DIV(payer=payer, ordinary_dividends=0.0,
                       capital_gain_distributions=gain, **boxes)


def k1(long=4_000.0, name="Example LLC", **fields):
    return ScheduleK1(
        entity_name=name, entity_ein="00-0000000",
        entity_type=EntityType.PARTNERSHIP, material_participation=True,
        net_long_term_capital_gain=long, **fields)


def scenario(*, funds=(), k1s=(), lots=(), year=2024):
    s = build_wages_only(year, FilingStatus.SINGLE)
    s.form1099_div, s.schedule_k1s = list(funds), list(k1s)
    s.form1099_b = list(lots)
    for name in ("acknowledges_no_28_rate_gain",
                 "acknowledges_no_unrecaptured_section_1250",
                 "acknowledges_qbi_below_threshold",
                 "acknowledges_unlimited_at_risk", "basis_tracked_externally",
                 "acknowledges_no_partnership_se_earnings",
                 "acknowledges_no_section_1231_gain",
                 "acknowledges_no_more_than_four_k1s",
                 "acknowledges_no_k1_credits", "acknowledges_no_section_179",
                 "acknowledges_no_estate_trust_k1"):
        setattr(s.config, name, True)
    s.config.digital_assets = s.config.has_foreign_accounts = False
    s.config.has_foreign_trust = False
    return s


def schedule_d(**parts):
    s = scenario(**parts)
    return sch_d.compute(s, upstream={
        "f8949": f8949.compute(s, upstream={}),
        "k1_fanout": dataclasses.replace(
            K1FanoutData.empty(),
            sch_d_short_term_additions=tuple(
                k.net_short_term_capital_gain for k in s.schedule_k1s),
            sch_d_long_term_additions=tuple(
                k.net_long_term_capital_gain for k in s.schedule_k1s))})


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            REPO_ROOT / "spreadsheets", self.tmp / "work")

    def _asks(self, call):
        with self.assertRaises(ValueError) as ctx:
            call()
        self.assertIn("special_rate_gain_unanswered", str(ctx.exception))
        return str(ctx.exception)

    def _refuses(self, call):
        with self.assertRaises(NotImplementedError) as ctx:
            call()
        return str(ctx.exception)


class QuestionTests(Case):
    def test_an_unanswered_fund_gain_refuses_every_year(self):
        # Both 1099-B acknowledgements are true: they answer for sales only.
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                message = self._asks(lambda: self.orch.compute_federal(
                    scenario(funds=[fund()], year=year)))
                self.assertIn("'Example Fund'", message)
                for part in ("box 2b", "box 2c", "box 2d", *ZEROS):
                    self.assertIn(part, message)

    def test_an_unanswered_k1_gain_refuses_every_year(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                message = self._asks(lambda: self.orch.compute_federal(
                    scenario(k1s=[k1()], year=year)))
                self.assertIn("'Example LLC'", message)
                for part in K1_ZEROS:
                    self.assertIn(part, message)
                self.assertNotIn(BOX_2C, message)

    def test_it_names_only_what_is_missing(self):
        message = self._asks(lambda: schedule_d(funds=[
            fund(payer="Done Fund", **ZEROS),
            fund(payer="No Gain Fund", gain=0.0),
            fund(payer="Part Fund", **{BOX_2B: 0.0, BOX_2C: 0.0})]))
        self.assertIn("'Part Fund'", message)
        self.assertIn(BOX_2D, message)
        for absent in ("Done Fund", "No Gain Fund", BOX_2B, BOX_2C):
            self.assertNotIn(absent, message)

    def test_a_k1_with_a_net_loss_is_asked_about_collectibles_only(self):
        # A collectibles gain can sit inside the net loss. Section 1250 gain
        # from a partnership or S corporation counts only up to a Form 4797
        # gain (worksheet lines 5 and 7), and a section 1231 gain asks anyway.
        for larger in ({"lots": [sale("Stock", 9_000.0)]},
                       {"funds": [fund(9_000.0, **ZEROS)]}):
            with self.subTest(larger=list(larger)):
                message = self._asks(lambda: schedule_d(
                    k1s=[k1(-1_000.0)], **larger))
                self.assertIn("'Example LLC'", message)
                self.assertIn(BOX_2D, message)
                self.assertNotIn(BOX_2B, message)
                schedule_d(k1s=[k1(-1_000.0, **{BOX_2D: 0.0})], **larger)
                self._refuses(lambda: schedule_d(
                    k1s=[k1(-1_000.0, **{BOX_2D: 1.0})], **larger))

    def test_a_k1_with_a_net_loss_is_not_asked_when_line_17_is_no(self):
        for name, lots in {
            "a loss overall": [],
            "a long-term loss, a gain overall": [sale("S", 9_000.0, True)],
            "a long-term gain, a loss overall": [
                sale("Stock", 2_000.0), sale("S", -9_000.0, True)],
        }.items():
            with self.subTest(name):
                schedule_d(k1s=[k1(-1_000.0)], lots=lots)

    def test_a_net_loss_with_a_section_1231_gain_asks_about_both(self):
        message = self._asks(lambda: schedule_d(
            k1s=[k1(-1_000.0, section_1231_gain=500.0)],
            lots=[sale("Stock", 9_000.0)]))
        self.assertIn(BOX_2B, message)
        self.assertIn(BOX_2D, message)

    def test_a_section_1231_gain_asks(self):
        self._asks(lambda: schedule_d(
            k1s=[k1(0.0, section_1231_gain=500.0)],
            lots=[sale("Stock", 9_000.0)]))

    def test_a_k1_with_no_long_term_gain_is_not_asked(self):
        schedule_d(k1s=[k1(0.0)], lots=[sale("Stock", 9_000.0)])

    def test_the_k1_of_this_returns_own_s_corporation_has_no_gain(self):
        # Its Schedule K holds ordinary income only, so nothing is asked. If
        # that changes, the unanswered fields ask rather than read as zero.
        from tenforty.models import (
            Address, K1Allocation, K1AllocationEntity, K1AllocationShareholder)
        from tenforty.orchestrator import _make_k1_from_1120s_allocation
        address = Address(
            street="1 Example St", city="Example", state="TX",
            zip_code="75001")
        made = _make_k1_from_1120s_allocation(K1Allocation(
            entity=K1AllocationEntity(
                name="Example Corp", ein="00-0000000", address=address),
            shareholder=K1AllocationShareholder(
                name="Test Example", ssn_or_ein="000-00-0000",
                address=address,
                material_participation=True),
            ownership_percentage=100.0,
            box_1_ordinary_business_income=5_000, box_17v_qbi=5_000))
        self.assertEqual(made.net_long_term_capital_gain, 0.0)
        self.assertIsNone(getattr(made, BOX_2B))
        self.assertIsNone(getattr(made, BOX_2D))
        schedule_d(k1s=[made], lots=[sale("Stock", 9_000.0)])


class AmountTests(Case):
    def test_any_amount_refuses_and_names_where_it_came_from(self):
        for box in (BOX_2B, BOX_2D):
            for parts, name in (
                    ({"funds": [fund(**{**ZEROS, box: 1.0})]},
                     "'Example Fund'"),
                    ({"k1s": [k1(**{**K1_ZEROS, box: 1.0})]},
                     "'Example LLC'")):
                with self.subTest(box=box, source=name):
                    message = self._refuses(
                        lambda: self.orch.compute_federal(scenario(**parts)))
                    self.assertIn(name, message)
                    self.assertIn(box, message)
                    self.assertIn("tax could be too low", message)
                    self.assertNotIn("Form 4797", message)

    def test_section_1202_gain_refuses_even_when_losses_exceed_it(self):
        # The exclusion changes the net gain itself, not only its rate.
        for lots in ((), (sale("Stock", -9_000.0),)):
            with self.subTest(lots=len(lots)):
                message = self._refuses(lambda: schedule_d(
                    funds=[fund(**{**ZEROS, BOX_2C: 1.0})], lots=lots))
                self.assertIn("'Example Fund'", message)
                self.assertIn("section 1202", message)

    def test_one_dollar_left_after_a_short_term_loss_refuses(self):
        for box in (BOX_2B, BOX_2D):
            for lost, refuses in ((-2_999.0, True), (-3_000.0, False)):
                with self.subTest(box=box, lost=lost):
                    parts = dict(funds=[fund(**{**ZEROS, box: 3_000.0})],
                                 lots=[sale("S", lost, True)])
                    if refuses:
                        self._refuses(lambda: schedule_d(**parts))
                        continue
                    out = schedule_d(**parts)
                    self.assertEqual(out["sch_d_28_rate_gain"], 0)
                    self.assertEqual(out["sch_d_unrecap_1250"], 0)

    def test_amounts_add_up_across_sources(self):
        # 1,000 from each of three sources, less a 2,999 short-term loss.
        for box, flag in ((BOX_2D, COIN), (BOX_2B, LAND)):
            with self.subTest(box=box):
                message = self._refuses(lambda: schedule_d(
                    funds=[fund(**{**ZEROS, box: 1_000.0})],
                    k1s=[k1(**{**K1_ZEROS, box: 1_000.0})],
                    lots=[sale("Lot 7", 1_000.0, **flag),
                          sale("S", -2_999.0, True)]))
                for name in ("'Example Fund'", "'Example LLC'", "'Lot 7'"):
                    self.assertIn(name, message)

    def test_a_loss_on_a_k1s_collectibles_does_not_hide_a_gain(self):
        # The worksheet's line 4 asks for the gain; it does not say to
        # subtract a loss, so the loss is not used to let a return through.
        self._refuses(lambda: schedule_d(
            k1s=[k1(**{**K1_ZEROS, BOX_2D: -3_000.0})],
            lots=[sale("Coin", 3_000.0, **COIN)]))
        schedule_d(k1s=[k1(**{**K1_ZEROS, BOX_2D: -3_000.0})])


class NoEffectTests(Case):
    def test_nothing_is_asked_when_line_17_is_no(self):
        for name, lots in {
            "a loss overall": [sale("Stock", -9_000.0)],
            "a long-term loss, a gain overall": [
                sale("Stock", -9_000.0), sale("S", 20_000.0, True)],
            "a long-term gain, a loss overall": [sale("S", -9_000.0, True)],
        }.items():
            for box in (BOX_2B, BOX_2D):
                with self.subTest(name, box=box):
                    schedule_d(funds=[fund(**{**ZEROS, box: 4_000.0})],
                               lots=lots)
                    schedule_d(k1s=[k1(**{**K1_ZEROS, box: 4_000.0})],
                               lots=lots)
                    schedule_d(k1s=[k1()], lots=lots)
                    # Box 2c alone still matters.
                    message = self._asks(
                        lambda: schedule_d(funds=[fund()], lots=lots))
                    self.assertIn(BOX_2C, message)
                    self.assertNotIn(BOX_2B, message)
                    self.assertNotIn(BOX_2D, message)

    def test_zeros_print(self):
        for year in years.FEDERAL_YEARS:
            for parts in ({"funds": [fund(**ZEROS)]},
                          {"k1s": [k1(**K1_ZEROS)]}):
                with self.subTest(year=year, parts=list(parts)):
                    s = scenario(year=year, **parts)
                    results = self.orch.compute_federal(s)
                    self.assertEqual(results["capital_gain_loss"], 4_000)
                    out = self.tmp / f"{year}-{list(parts)[0]}"
                    self.orch.emit_pdfs(s, results, out)
                    self.assertTrue(list(out.glob("f1040_*.pdf")))


class LoadTests(Case):
    def _load(self, **section):
        path = self.tmp / "s.yaml"
        path.write_text(yaml.safe_dump({
            "config": {**scope_out_attestation_defaults(), "year": 2024,
                       "filing_status": "single", "birthdate": "1985-06-15",
                       "state": "TX"}, **section}))
        return load_scenario(path)

    def _fund(self, **boxes):
        return self._load(form1099_div=[{
            "payer": "Example Fund", "ordinary_dividends": 0.0,
            "capital_gain_distributions": 100.0, **boxes}])

    def _k1(self, **boxes):
        return self._load(schedule_k1s=[{
            "entity_name": "Example LLC", "entity_ein": "00-0000000",
            "entity_type": "partnership", "material_participation": True,
            "net_long_term_capital_gain": 100.0, **boxes}])

    def test_answers_load(self):
        self.assertEqual(
            self._fund(**{**ZEROS, BOX_2C: 100}).form1099_div[0]
            .section_1202_gain, 100)
        self.assertIsNone(self._fund().form1099_div[0].collectibles_gain)
        self.assertEqual(
            self._k1(**{**K1_ZEROS, BOX_2D: -5.0}).schedule_k1s[0]
            .collectibles_gain, -5.0)

    def test_an_unusable_amount_refuses_naming_field_and_source(self):
        for bad in (-1.0, True, "none", float("nan")):
            for load, boxes, name in (
                    (self._fund, ZEROS, "Example Fund"),
                    (self._k1, {BOX_2B: 0.0}, "Example LLC")):
                for box in boxes:
                    with self.subTest(box=box, bad=bad, name=name), \
                            self.assertRaisesRegex(
                                ValueError, f"{name}.*{box}"):
                        load(**{box: bad})

    def test_no_part_can_exceed_box_2a(self):
        # Form 1099-DIV, each box: "the portion of the amount in box 2a". A
        # larger one means box 2a was left out or mistyped, and its gain with
        # it.
        for number, box in (("2b", BOX_2B), ("2c", BOX_2C), ("2d", BOX_2D)):
            with self.subTest(box):
                self._fund(**{**ZEROS, box: 100.0})
                with self.assertRaisesRegex(
                        ValueError, f"box {number} is part of box 2a"):
                    self._fund(**{**ZEROS, box: 100.01})


class OtherRouteTests(Case):
    def test_the_workbook_route(self):
        reached = AssertionError("the workbook ran")
        for parts, stops in (
                ({"funds": [fund()]}, self._asks),
                ({"k1s": [k1()]}, self._asks),
                ({"funds": [fund(**{**ZEROS, BOX_2D: 1.0})]}, self._refuses),
                ({"k1s": [k1(**{**K1_ZEROS, BOX_2B: 1.0})]}, self._refuses),
                # A net gain of zero can still hold a collectibles gain.
                ({"k1s": [k1(0.0, **{**K1_ZEROS, BOX_2D: 1.0})],
                  "lots": [sale("Stock", 9_000.0)]}, self._refuses)):
            with self.subTest(parts=str(parts)[:60]), mock.patch.object(
                    self.orch.engine, "compute", side_effect=reached):
                stops(lambda: self.orch._compute_1040_via_workbook(
                    scenario(**parts)))
        with mock.patch.object(self.orch.engine, "compute",
                               side_effect=reached), \
                self.assertRaisesRegex(AssertionError, "the workbook ran"):
            self.orch._compute_1040_via_workbook(
                scenario(funds=[fund(**ZEROS)], k1s=[k1(**K1_ZEROS)]))

    def test_an_amended_packet(self):
        ok = scenario(funds=[fund(**ZEROS)])
        results = self.orch.compute_federal(ok)
        filed = self.tmp / "filed.yaml"
        filed.write_text(yaml.safe_dump(
            {k: results[k] for k in f1040x.REQUIRED_FILED_KEYS}))

        def packet(original, amended):
            self.orch.run_amendment_packet(
                original, amended, AmendmentCase(
                    year=2024, explanation="Corrected.",
                    original_refund_received=0.0,
                    original_refund_applied=0.0, original_tax_paid=0.0),
                filed, self.tmp / "unused.yaml", self.tmp / "out")

        asked = scenario(funds=[fund()])
        amount = scenario(funds=[fund(**{**ZEROS, BOX_2B: 1.0})])
        self._asks(lambda: packet(asked, ok))
        self._asks(lambda: packet(ok, asked))
        self._refuses(lambda: packet(ok, amount))
        packet(ok, ok)


if __name__ == "__main__":
    unittest.main()
