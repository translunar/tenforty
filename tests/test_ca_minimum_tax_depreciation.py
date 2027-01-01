"""Depreciation in the California minimum tax check (Schedule P (540) lines 8
and 11). tenforty counts the most the adjustment can be, never the real one.
"""

import dataclasses
import unittest
from datetime import date

from tenforty import ca_minimum_tax, ca_minimum_tax_items as items
from tenforty.models import (
    DepreciableAsset, DepreciationOverride, RentalProperty, ScheduleCBusiness)
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import emit_ca
from tests.test_ca_minimum_tax import (
    BONUS, EMPLOYEE, OPERATING_LOSS, filer)

EVERY_CLASS = ("3-year", "5-year", "7-year", "10-year", "15-year", "20-year",
               "27.5-year", "39-year")
FASTER = ("3-year", "5-year", "7-year", "10-year")
PASSIVE_LOSS = "f8582_net_passive_loss"


def asset(recovery_class, placed=date(2024, 3, 1), basis=50_000.0, prior=None):
    personal = not recovery_class.startswith(("27", "39"))
    earlier = placed.year < 2024
    return DepreciableAsset(
        description="Synthetic", date_placed_in_service=placed, basis=basis,
        recovery_class=recovery_class,
        prior_depreciation=0.0 if earlier else None,
        acknowledges_prior_depreciation_as_stated=earlier,
        convention="half-year" if earlier and personal else None,
        no_bonus_or_section_179_history=True if personal else None)


def rental(*assets, rents=20_000.0, **more):
    return RentalProperty(
        address="1 Example Ave", property_type=1, fair_rental_days=365,
        personal_use_days=0, rents_received=rents,
        depreciable_assets=list(assets), actively_participated=True,
        materially_participated_as_real_estate_professional=False,
        **more)


def business(*assets, receipts=20_000.0, **more):
    return ScheduleCBusiness(
        description="Synthetic Services", business_code="541990",
        gross_receipts=receipts, material_participation=True,
        depreciable_assets=tuple(assets), **more)


def scenario(rentals=(), businesses=()):
    return dataclasses.replace(
        filer(2024, 140_000.0), rental_properties=list(rentals),
        schedule_c_businesses=list(businesses))


def limits(scenario, *entries, loss=0, business_excluded=False,
           other_adjustment=False):
    ca540 = _load_ca540({"divergences": list(entries)}, 2024)
    return items.adjustment_limits(
        scenario, ca540, {PASSIVE_LOSS: loss},
        business_excluded=business_excluded,
        other_adjustment=other_adjustment)


class LimitTests(unittest.TestCase):
    def test_which_property_counts(self):
        # Line 8 instructions: after 1998, only property on a faster method.
        # Before 1999, everything.
        for recovery_class in EVERY_CLASS:
            for placed, counts in (
                    (date(2024, 3, 1), recovery_class in FASTER),
                    (date(1999, 1, 1), recovery_class in FASTER),
                    (date(1998, 12, 31), True)):
                with self.subTest(recovery_class=recovery_class, placed=placed):
                    item = asset(recovery_class, placed)
                    self.assertEqual(
                        items.needs_adjustment(recovery_class, placed), counts)
                    taken = limits(scenario([rental(item)]))[1]
                    if not counts:
                        self.assertEqual(taken, 0)
                    elif placed.year == 2024:
                        self.assertGreater(taken, 0)

    def test_the_full_amount_on_the_right_line(self):
        # 5-year property, first year: 20% of basis.
        faster, slower = asset("5-year"), asset("15-year")
        self.assertEqual((0, 10_000), limits(scenario(
            [rental(faster, slower)])))
        self.assertEqual((10_000, 0), limits(scenario(
            businesses=[business(faster, slower)])))
        self.assertEqual((10_000, 10_000), limits(scenario(
            [rental(faster)], [business(faster)])))

    def test_a_1997_building(self):
        # 27.5-year table, year 28 for June: 3.485% of 400,000.
        self.assertEqual((0, 13_940), limits(scenario(
            [rental(asset("27.5-year", date(1997, 6, 1), 400_000.0))])))

    def test_an_override_counts_in_full(self):
        # The figure is for the whole rental, so no part can be left out.
        # Second year: 32% and 9.5% of 50,000.
        placed = date(2023, 3, 1)
        override = DepreciationOverride(
            amount=9_000.0, restates_engine_amount=20_750.0,
            acknowledgment=True)
        self.assertEqual((0, 9_000), limits(scenario([rental(
            asset("5-year", placed), asset("15-year", placed),
            depreciation_override=override)])))
        self.assertEqual((0, 0), limits(scenario([rental(
            asset("15-year", placed), depreciation_override=dataclasses.replace(
                override, restates_engine_amount=4_750.0))])))

    def test_extra_california_depreciation_is_added(self):
        both = scenario([rental(asset("5-year"))], [business(asset("5-year"))])
        def entry(activity, direction, amount=700):
            return {"id": BONUS, "amount": amount, "direction": direction,
                    "activity": activity}
        self.assertEqual((10_700, 10_000), limits(
            both, entry("business", "sub")))
        self.assertEqual((10_000, 10_700), limits(both, entry("rental", "sub")))
        self.assertEqual((10_000, 10_000), limits(both, entry("rental", "add")))
        # It counts even with no asset that needs an adjustment.
        self.assertEqual((0, 700), limits(
            scenario([rental(asset("15-year"))]), entry(None, "sub")))

    def test_a_rental_loss_beside_a_business_adjustment(self):
        both = scenario([rental(asset("5-year"))], [business(asset("5-year"))])
        for loss, line_11 in ((0, 10_000), (9_999, 10_000), (12_000, 12_000)):
            with self.subTest(loss=loss):
                self.assertEqual((10_000, line_11), limits(both, loss=loss))

    def test_a_rental_loss_alone_does_not_count_in_full(self):
        alone = scenario([rental(asset("5-year"))])
        self.assertEqual((0, 10_000), limits(alone, loss=12_000))
        self.assertEqual(
            (0, 12_000), limits(alone, loss=12_000, other_adjustment=True))

    def test_an_excluded_business_does_not_count(self):
        both = scenario([rental(asset("5-year"))], [business(asset("5-year"))])
        self.assertEqual((0, 10_000), limits(
            both, {"id": BONUS, "amount": 700, "direction": "sub",
                   "activity": "business"},
            loss=12_000, business_excluded=True))


class WorkedReturnTests(unittest.TestCase):
    """2024 single, wages 140,000, property tax 4,500, and a rental or business
    whose income equals its depreciation. Line 21 before depreciation is
    140,000: 49,952 x 7% = 3,496.64. With 10,000 of depreciation, 59,952 x 7%
    = 4,196.64, so 4,197. Schedule CA line 24 is 2,800."""

    OWED, FINE = 56_300.0, 55_300.0  # taxable income 82,000 and 83,000

    def run_it(self, expenses, rentals=(), businesses=(), wages=140_000.0,
               extra=(), **answers):
        base = filer(2024, wages, property_tax=4_500.0)
        return emit_ca(dataclasses.replace(
            base, config=dataclasses.replace(
                base.config, digital_assets=False,
                acknowledges_unlimited_at_risk=True),
            acknowledges_no_listed_property=True,
            rental_properties=list(rentals),
            schedule_c_businesses=list(businesses)), ca540={
                **answers, "divergences": [
                    {"id": EMPLOYEE, "amount": expenses}, *extra]})[0]

    def test_a_rental_goes_ahead_when_nothing_is_owed_at_the_limit(self):
        results = self.run_it(
            self.FINE, [rental(asset("5-year"), rents=10_000.0)])
        lines = results["sch_p_540"]
        self.assertEqual(
            [lines[n] for n in ("8", "11", "21", "24", "25", "26")],
            [0, 10_000, 150_000, 4_197, 4_261, 0])
        [note] = ca_minimum_tax.notes(results)
        for text in ("Line 11: 10,000", "upper limit", "real figure"):
            self.assertIn(text, note)
        self.assertNotIn("line 8", note)

    def test_a_rental_that_would_owe_at_the_limit_is_refused(self):
        with self.assertRaises(NotImplementedError) as caught:
            self.run_it(
                self.OWED, [rental(asset("5-year"), rents=10_000.0)])
        for text in ("$29", "$4,197", "$4,168", "upper limit", "line 11",
                     "$10,000"):
            self.assertIn(text, str(caught.exception))

    def test_property_that_needs_no_adjustment(self):
        # 15-year property, first year: 5% of 200,000.
        results = self.run_it(self.OWED, [rental(
            asset("15-year", basis=200_000.0), rents=10_000.0)])
        self.assertEqual(results["sch_p_540"]["11"], 0)
        self.assertEqual(ca_minimum_tax.notes(results), [])

    def test_a_business_is_settled_by_the_receipts_answer(self):
        income = {"businesses": [business(asset("5-year"), receipts=10_000.0)]}
        with self.assertRaises(NotImplementedError) as caught:
            self.run_it(self.OWED, **income)
        self.assertIn("`ca540.business_receipts_under_limit`",
                      str(caught.exception))
        results = self.run_it(
            self.OWED, **income, business_receipts_under_limit=True)
        self.assertEqual(results["sch_p_540"]["8"], 0)
        self.assertEqual(ca_minimum_tax.notes(results), [])
        with self.assertRaises(NotImplementedError) as caught:
            self.run_it(
                self.OWED, **income, business_receipts_under_limit=False)
        self.assertIn("line 8", str(caught.exception))

    def test_the_whole_rental_loss_reaches_line_11(self):
        # Rents 1,000 less 10,000 of depreciation and 4,000 of repairs is a
        # loss of 13,000. At this income all of it is allowed. The business
        # adjustment is 200.
        results = self.run_it(30_000.0, [rental(
            asset("5-year"), rents=1_000.0, repairs=4_000.0)],
            [business(asset("5-year", basis=1_000.0), receipts=200.0)],
            wages=90_000.0)
        self.assertEqual(
            (results["sch_p_540"]["8"], results["sch_p_540"]["11"]),
            (200, 13_000))

    def test_an_operating_loss_counts_as_another_adjustment(self):
        # The same rental loss, with no business. Its own depreciation is
        # 10,000.
        for loss, line_11 in ((0.0, 10_000), (500.0, 13_000)):
            with self.subTest(operating_loss=loss):
                results = self.run_it(30_000.0, [rental(
                    asset("5-year"), rents=1_000.0, repairs=4_000.0)],
                    wages=90_000.0, extra=[
                        {"id": OPERATING_LOSS, "amount": loss}] if loss else [])
                self.assertEqual(results["sch_p_540"]["11"], line_11)

    def typed(self, kind, total, expenses=None, answer=True, **answers):
        """A rental or business whose income equals a typed-in total."""
        given = {"depreciation": total,
                 "acknowledges_depreciation_stated_outside_macrs": True}
        income = ({"rentals": [rental(rents=total, **given)]}
                  if kind == "rental" else
                  {"businesses": [business(receipts=total, **given)]})
        return self.run_it(
            self.OWED if expenses is None else expenses, **income, **answers,
            typed_depreciation_old_or_accelerated=answer)

    def test_one_dollar_of_a_typed_total_decides_it(self):
        # Regular tax on 82,000 is 4,168. 49,952 + 9,597 = 59,549 x 7% =
        # 4,168.43, so 4,168. With 9,598 it is 4,168.50, so 4,169.
        for kind, line in (("rental", "11"), ("business", "8")):
            with self.subTest(kind=kind):
                results = self.typed(kind, 9_597.0)
                lines = results["sch_p_540"]
                self.assertEqual(
                    [lines[n] for n in (line, "21", "24", "25", "26")],
                    [9_597, 149_597, 4_168, 4_168, 0])
                [note] = ca_minimum_tax.notes(results)
                self.assertIn(f"Line {line}: 9,597", note)
                with self.assertRaises(NotImplementedError) as caught:
                    self.typed(kind, 9_598.0,
                               business_receipts_under_limit=False)
                for text in ("$1 ", "$4,169", "$4,168", f"line {line}",
                             "$9,598", "upper limit"):
                    self.assertIn(text, str(caught.exception))

    def test_a_typed_total_counts_only_after_a_yes(self):
        for kind in ("rental", "business"):
            with self.subTest(kind=kind):
                results = self.typed(kind, 9_598.0, answer=False)
                lines = results["sch_p_540"]
                self.assertEqual((lines["8"], lines["11"]), (0, 0))
                self.assertEqual(ca_minimum_tax.notes(results), [])

    def test_an_excluded_business_counts_no_typed_total(self):
        results = self.typed(
            "business", 9_598.0, business_receipts_under_limit=True)
        self.assertEqual(results["sch_p_540"]["8"], 0)

    def test_the_receipts_question_is_asked_when_a_typed_total_decides_it(self):
        with self.assertRaises(NotImplementedError) as caught:
            self.typed("business", 9_598.0)
        self.assertIn("`ca540.business_receipts_under_limit`",
                      str(caught.exception))

    def test_a_typed_total_beside_a_rental_loss(self):
        # The larger of the total and the net loss, when the business has an
        # adjustment; the total alone when it doesn't.
        typed = {"acknowledges_depreciation_stated_outside_macrs": True}
        owner = [business(receipts=200.0, depreciation=200.0, **typed)]
        for rents, repairs, businesses, line_11 in (
                (1_000.0, 4_000.0, owner, 13_000),
                (5_000.0, 0.0, owner, 10_000),
                (1_000.0, 4_000.0, [], 10_000)):
            with self.subTest(rents=rents, business=bool(businesses)):
                results = self.run_it(
                    30_000.0, [rental(
                        rents=rents, repairs=repairs, depreciation=10_000.0,
                        **typed)],
                    businesses, wages=90_000.0,
                    typed_depreciation_old_or_accelerated=True)
                lines = results["sch_p_540"]
                self.assertEqual((lines["8"], lines["11"]), (
                    200 if businesses else 0, line_11))

    def test_the_note_covers_a_negative_figure(self):
        [note] = ca_minimum_tax.notes(self.typed("rental", 9_597.0))
        for text in ("often negative on older equipment",
                     "A negative figure still needs the schedule attached if "
                     "line 21 is more than line 22"):
            self.assertIn(text, note)


if __name__ == "__main__":
    unittest.main()
