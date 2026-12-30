"""Sales taxed at special rates: collectibles (28%) and section 1250 property.

Their tax comes from the Schedule D Tax Worksheet, which tenforty does not
calculate. A return the form sends there refuses. Lines 18 and 19 follow the
worksheets in the Schedule D instructions, so a flagged sale that cannot reach
it does not refuse."""
import tempfile
import unittest
from pathlib import Path

from tenforty import years
from tenforty.forms import f8949, sch_d
from tenforty.models import FilingStatus, Form1099B, K1FanoutData
from tenforty.orchestrator import ReturnOrchestrator
from tests.fixtures.spine_battery import build_wages_only
from tests.helpers import REPO_ROOT

COIN = {"is_28_rate_collectible": True}
LAND = {"is_section_1250": True}


def sale(name, gain, short=False, year=2024, **flags):
    return Form1099B(
        broker="Example Broker", description=name,
        date_acquired=f"{year}-01-05" if short else "2015-01-05",
        date_sold=f"{year}-06-20", proceeds=20_000.0 + gain,
        cost_basis=20_000.0, short_term=short, basis_reported_to_irs=True,
        **flags)


def scenario(*lots, year=2024):
    s = build_wages_only(year, FilingStatus.SINGLE)
    s.form1099_b = list(lots)
    s.config.acknowledges_no_28_rate_gain = True
    s.config.acknowledges_no_unrecaptured_section_1250 = True
    return s


def schedule_d(*lots):
    s = scenario(*lots)
    return sch_d.compute(s, upstream={
        "f8949": f8949.compute(s, upstream={}),
        "k1_fanout": K1FanoutData.empty()})


class SpecialRateSaleTests(unittest.TestCase):
    def _refusal(self, call):
        with self.assertRaises(NotImplementedError) as ctx:
            call()
        message = str(ctx.exception)
        self.assertIn("Schedule D Tax Worksheet", message)
        return message

    def test_a_whole_return_refuses_every_year(self):
        # The acknowledgements are true in every one of these.
        for year in years.FEDERAL_YEARS:
            for flags in (COIN, LAND):
                with self.subTest(year=year, flags=flags), \
                        tempfile.TemporaryDirectory() as tmp:
                    orch = ReturnOrchestrator(
                        spreadsheets_dir=REPO_ROOT / "spreadsheets",
                        work_dir=Path(tmp))
                    s = scenario(sale("Lot 7", 5_000.0, year=year, **flags),
                                 year=year)
                    self.assertIn("'Lot 7'", self._refusal(
                        lambda: orch.compute_federal(s)))

    def test_it_names_only_the_sales_that_send_it_there(self):
        message = self._refusal(lambda: schedule_d(
            sale("Coin", 5_000.0, **COIN), sale("Stock", 900.0),
            sale("Quick coin", 50.0, short=True, **COIN)))
        self.assertIn("'Coin'", message)
        self.assertNotIn("'Stock'", message)
        self.assertNotIn("'Quick coin'", message)
        self.assertNotIn("Form 4797", message)

    def test_section_1250_names_form_4797(self):
        message = self._refusal(
            lambda: schedule_d(sale("Cabin", 5_000.0, **LAND)))
        self.assertIn("'Cabin'", message)
        self.assertIn("Form 4797", message)

    def test_one_dollar_on_either_line_refuses(self):
        for lots in (
                # 28% worksheet: 3,000 of gain less a 2,999 short-term loss.
                (sale("Coin", 3_000.0, **COIN), sale("S", -2_999.0, True),
                 sale("Stock", 4_000.0)),
                # Section 1250 worksheet: less the short-term loss, too ...
                (sale("Cabin", 3_000.0, **LAND), sale("S", -2_999.0, True),
                 sale("Stock", 4_000.0)),
                # ... and less a loss on collectibles.
                (sale("Cabin", 3_000.0, **LAND), sale("Coin", -2_999.0, **COIN),
                 sale("Stock", 4_000.0))):
            with self.subTest(lots=[lot.description for lot in lots]):
                self._refusal(lambda: schedule_d(*lots))

    def test_a_loss_on_section_1250_property_hides_no_other_gain(self):
        # The worksheet adds gains, sale by sale; it has no line for losses.
        self._refusal(lambda: schedule_d(
            sale("Cabin", 3_000.0, **LAND), sale("Barn", -3_000.0, **LAND),
            sale("Stock", 4_000.0)))

    def test_a_flagged_sale_that_cannot_reach_the_worksheet_computes(self):
        for name, lots in {
            "a loss overall": (
                sale("Coin", 3_000.0, **COIN), sale("Stock", -5_000.0)),
            "a long-term gain, a loss overall": (
                sale("Coin", 10_000.0, **COIN), sale("Stock", -8_000.0),
                sale("S", -3_000.0, True)),
            "a long-term loss, a gain overall": (
                sale("Cabin", 3_000.0, **LAND), sale("Stock", -5_000.0),
                sale("S", 9_000.0, True)),
            "a short-term collectible": (
                sale("Coin", 3_000.0, True, **COIN), sale("Stock", 4_000.0)),
            "a loss on the collectible": (
                sale("Coin", -3_000.0, **COIN), sale("Stock", 4_000.0)),
            "a short-term loss as large as the collectible gain": (
                sale("Coin", 3_000.0, **COIN), sale("S", -3_000.0, True),
                sale("Stock", 4_000.0)),
            "a short-term loss as large as the section 1250 gain": (
                sale("Cabin", 3_000.0, **LAND), sale("S", -3_000.0, True),
                sale("Stock", 4_000.0)),
        }.items():
            with self.subTest(name):
                out = schedule_d(*lots)
                self.assertEqual(out["sch_d_28_rate_gain"], 0)
                self.assertEqual(out["sch_d_unrecap_1250"], 0)
                answers = sch_d.routing_answers(out, 0)
                self.assertIsNot(
                    answers.get("sch_d_line_20_no_special_rate_gain"), False)


if __name__ == "__main__":
    unittest.main()
