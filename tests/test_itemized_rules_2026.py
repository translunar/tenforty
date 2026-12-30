"""The 2026 rules for charitable gifts and for limiting itemized deductions.

Each rule is switched on over tax year 2025 with invented params. No amount
here is an official figure for any year.
"""
import contextlib
import dataclasses
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.__main__ import print_results
from tenforty.forms import f8995, sch_a, sch_ca
from tenforty.forms.f1040_spine import resolve_deductions
from tenforty.models import (
    FilingStatus, Form1098, ItemizedDeductions, Scenario,
)
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.federal import load
from tenforty.scenario import load_scenario
from tenforty.summary import _deduction
from tests.fixtures.spine_battery import (
    _battery_config, _w2, build_itemizer_with_w2_state_tax,
    build_qbi_k1_deduction,
)
from tests.helpers import SPREADSHEETS_DIR, scope_out_attestation_defaults
from tests.invariants import assert_deduction_choice_consistent

YEAR = 2025
STATUSES = tuple(s.value for s in FilingStatus)
FLOOR = {"charitable_agi_floor_pct": 0.01,
         "charitable_cash_agi_limit_pct": 0.50}
GIFT = {
    "standard_deduction": {s: 10_000 for s in STATUSES},
    "nonitemizer_gift_cap": {s: 400 for s in STATUSES} | {
        "married_filing_jointly": 900},
    "charitable_cash_agi_limit_pct": 0.50,
}
STD, ITEMIZE = "standard", "itemize"
LIMITATION = {
    "itemized_limitation_threshold": {s: 200_000 for s in STATUSES} | {
        "married_filing_jointly": 300_000},
    "salt_phaseout_threshold": None,
}


@contextlib.contextmanager
def _params(**fields):
    with mock.patch(f"tenforty.params.federal.y{YEAR}.PARAMS",
                    dataclasses.replace(load(YEAR), **fields)):
        yield


ALL_CASH = {"charitable_gifts_all_cash_to_public_charities": True}


class _TestCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(spreadsheets_dir=SPREADSHEETS_DIR,
                                       work_dir=self.tmp / "work")

    def _load(self, wages=50_000.0, status="single", year=YEAR, config=None,
              **body):
        """A wage return, written as YAML and loaded. No tax is withheld for
        a state, so Schedule A holds only what ``body`` states."""
        ss_wages = min(wages, load(year).ss_wage_base)
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump({
            "config": {
                "year": year, "filing_status": status,
                "birthdate": "1985-03-01", "state": "CA",
                **scope_out_attestation_defaults(), **(config or {})},
            "w2s": [{
                "employer": "Example Employer", "wages": wages,
                "federal_tax_withheld": 6_000.0, "ss_wages": ss_wages,
                "ss_tax_withheld": round(ss_wages * 0.062, 2),
                "medicare_wages": wages,
                "medicare_tax_withheld": round(wages * 0.0145, 2)}],
            **body}))
        return load_scenario(path)


def _schedule_a(gifts, agi, **itemized):
    scenario = Scenario(
        config=_battery_config(YEAR), w2s=[],
        itemized_deductions=ItemizedDeductions(
            charitable_contributions=gifts, **itemized),
        charitable_gifts_all_cash_to_public_charities=True)
    return sch_a.compute(scenario, {"f1040": {"agi": agi, "magi": agi}})


class GiftFloorTests(_TestCase):

    def test_only_gifts_above_the_floor_count(self):
        for gifts, agi, deductible in (
                (499, 50_000, 0), (500, 50_000, 0), (501, 50_000, 1),
                (25_000, 50_000, 24_500), (0, 0, 0), (0, -5_000, 0)):
            with self.subTest(gifts=gifts, agi=agi):
                other = _schedule_a(0.0, agi, mortgage_interest=7_000.0)
                with _params(**FLOOR):
                    result = _schedule_a(
                        float(gifts), agi, mortgage_interest=7_000.0)
                self.assertGreaterEqual(other["schedule_a_total"], 7_000)
                self.assertEqual(
                    result["schedule_a_total"],
                    other["schedule_a_total"] + deductible)

    def test_gifts_over_the_limit_refuse(self):
        with _params(**FLOOR):
            for gifts, agi in ((25_000.01, 50_000), (25_001.0, 50_000),
                               (1.0, 0), (1.0, -5_000)):
                with self.subTest(gifts=gifts, agi=agi):
                    with self.assertRaisesRegex(
                            NotImplementedError, "carry"):
                        _schedule_a(gifts, agi)

    def test_the_refusal_fires_from_a_loaded_return(self):
        with _params(**FLOOR):
            self.orch.compute_federal(self._load(
                **ALL_CASH,
                itemized_deductions={"charitable_contributions": 25_000.0}))
            with self.assertRaises(NotImplementedError) as ctx:
                self.orch.compute_federal(self._load(
                    itemized_deductions={
                        "charitable_contributions": 25_001.0}))
        for words in ("25,001", "25,000", "carry", "another way"):
            with self.subTest(words=words):
                self.assertIn(words, str(ctx.exception))

    def test_the_refusal_covers_a_standard_deduction_filer(self):
        # Gifts of 501 over a limit of 500 are far below the standard
        # deduction, but the unused dollar still carries to later years.
        with _params(charitable_agi_floor_pct=0.001,
                     charitable_cash_agi_limit_pct=0.01):
            with self.assertRaisesRegex(NotImplementedError, "carry"):
                self.orch.compute_federal(self._load(
                    itemized_deductions={"charitable_contributions": 501.0}))

    def test_the_whole_return_uses_the_reduced_gifts(self):
        gifts = {"charitable_contributions": 20_000.0}
        with _params(**FLOOR):
            result = self.orch.compute_federal(
                self._load(**ALL_CASH, itemized_deductions=gifts))
        self.assertEqual(result["schedule_a_total"], 19_500)
        self.assertEqual(result["total_deductions"], 19_500)
        self.assertEqual(result["taxable_income"], 30_500)

    def test_schedule_a_prints_on_the_reduced_total(self):
        # The floor takes this filer just below the standard deduction.
        std = load(YEAR).standard_deduction["single"]
        upstream = {"f1040": {"agi": 50_000, "magi": 50_000}}
        for gifts, prints in ((std + 500, False), (std + 501, True)):
            scenario = self._load(**ALL_CASH, itemized_deductions={
                "charitable_contributions": float(gifts)})
            with self.subTest(gifts=gifts), _params(**FLOOR):
                self.assertIs(
                    self.orch._should_emit_sch_a(scenario, upstream), prints)

    def test_a_floor_year_has_no_lines_from_the_earlier_form(self):
        keys = {"sch_a_line_14_charity_total", "sch_a_line_17_total"}
        self.assertLessEqual(keys, set(_schedule_a(600.0, 50_000)))
        with _params(**FLOOR):
            self.assertEqual(
                keys & set(_schedule_a(600.0, 50_000)), set())


class GiftFloorEarlierYearsTests(_TestCase):

    def test_no_earlier_year_has_a_floor(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.assertEqual(load(year).charitable_agi_floor_pct, 0.0)
                result = self.orch.compute_federal(self._load(
                    year=year, **ALL_CASH, itemized_deductions={
                        "charitable_contributions": 30_000.0}))
                self.assertEqual(result["schedule_a_total"], 30_000)

    def test_the_total_is_line_17(self):
        for year in years.FEDERAL_YEARS:
            scenario = build_itemizer_with_w2_state_tax(year)
            agi = {"f1040": {"agi": 90_000, "magi": 90_000}}
            with self.subTest(year=year):
                result = sch_a.compute(scenario, agi)
                self.assertGreater(result["schedule_a_total"], 0)
                self.assertEqual(result["schedule_a_total"],
                                 result["sch_a_line_17_total"])


def _resolve(total, stated, itemized_gifts=None, *, status="single",
             agi=50_000, form1098s=(), state_tax=(), params=None):
    """The deduction for a given Schedule A total. ``itemized_gifts`` None
    means there is no ``itemized_deductions`` block."""
    block = None if itemized_gifts is None else ItemizedDeductions(
        charitable_contributions=float(itemized_gifts))
    scenario = Scenario(
        config=_battery_config(YEAR, FilingStatus(status),
                               charitable_cash_nonitemizer=stated),
        w2s=[_w2(YEAR, "Example Employer", 50_000.0, 6_000.0,
                 owner="taxpayer" if status == "married_filing_jointly"
                 else None, state_tax_withheld=tax) for tax in state_tax],
        itemized_deductions=block, form1098s=list(form1098s))
    with _params(**(params or GIFT)):
        return resolve_deductions(
            scenario, load(YEAR), agi, {"schedule_a_total": total})


class NonItemizerGiftTests(_TestCase):

    def _check(self, got, route, deduction, gift):
        self.assertEqual(
            (got.standard_deduction_applied, got.total_deductions,
             got.charitable_nonitemizer), (route is STD, deduction, gift))
        self.assertEqual(got.taxable_income_before_qbi_unfloored,
                         50_000 - deduction)

    def test_the_gift_competes_with_itemizing(self):
        for total, stated, itemized_gifts, *want in (
                (10_399, 400.0, 400, STD, 10_400, 400),
                (10_400, 400.0, 400, ITEMIZE, 10_400, 0),
                (10_401, 400.0, 400, ITEMIZE, 10_401, 0),
                (10_399, 900.0, 900, STD, 10_400, 400),
                (0, 900.0, None, STD, 10_400, 400),
                (0, 250.0, None, STD, 10_250, 250),
                (0, None, None, STD, 10_000, 0),
                (10_400, None, 900, ITEMIZE, 10_400, 0),
                (10_100, None, 100, ITEMIZE, 10_100, 0),
                (10_099, 0.0, 100, ITEMIZE, 10_099, 0),
                (9_999, 0.0, 100, STD, 10_000, 0)):
            with self.subTest(total=total, stated=stated,
                              gifts=itemized_gifts):
                self._check(_resolve(total, stated, itemized_gifts), *want)

    def test_each_status_has_its_own_cap(self):
        for status in years.NATIVE_SPINE_STATUSES[YEAR]:
            cap = 900 if status == "married_filing_jointly" else 400
            for stated in (cap, cap + 1):
                with self.subTest(status=status, stated=stated):
                    self._check(_resolve(0, float(stated), status=status),
                                STD, 10_000 + cap, cap)

    def test_the_percentage_limit_also_caps_the_gift(self):
        # 26 U.S.C. 170(p) leaves (b)(1)(G)(i) in force.
        for agi, gift in ((800, 400), (600, 300), (0, 0), (-100, 0)):
            with self.subTest(agi=agi):
                got = _resolve(0, 400.0, agi=agi)
                self.assertEqual(got.charitable_nonitemizer, gift)
                self.assertEqual(got.total_deductions, 10_000 + gift)

    def test_the_floor_does_not_apply_to_the_gift(self):
        # 26 U.S.C. 170(p) switches (b)(1)(I) off.
        got = _resolve(0, 400.0, params={**GIFT, **FLOOR})
        self.assertEqual(got.charitable_nonitemizer, 400)


class GiftLargerThanItemizedGiftsTests(_TestCase):

    def test_a_block_with_smaller_gifts_refuses_on_either_route(self):
        for total in (0, 10_399, 12_000):
            with self.subTest(total=total):
                with self.assertRaisesRegex(
                        ValueError, "charitable_contributions"):
                    _resolve(total, 400.01, 400)

    def test_it_fires_from_a_loaded_return(self):
        with _params(**GIFT):
            for gifts in (400.0, 399.0):
                scenario = self._load(
                    config={"charitable_cash_nonitemizer": 400.0},
                    itemized_deductions={"charitable_contributions": gifts})
                if gifts == 400.0:
                    self.orch.compute_federal(scenario)
                    continue
                with self.assertRaisesRegex(
                        ValueError, "charitable_contributions"):
                    self.orch.compute_federal(scenario)

    def test_form_1098s_alone_refuse_only_if_itemizing_could_win(self):
        # The whole gift, uncapped and before the floor, is added to the
        # Schedule A total: 900 stated against a 10,400 standard route.
        homeowner = (Form1098(lender="Example Bank", mortgage_interest=1.0),)
        self.assertEqual(
            _resolve(9_499, 900.0,
                     form1098s=homeowner).charitable_nonitemizer, 400)
        for total in (9_500, 12_000):
            with self.subTest(total=total):
                with self.assertRaises(ValueError) as ctx:
                    _resolve(total, 900.0, form1098s=homeowner)
                for words in ("itemized_deductions", "mortgage interest",
                              "property tax", "charitable_contributions",
                              "form1098s"):
                    self.assertIn(words, str(ctx.exception))

    def test_a_homeowner_without_a_gift_is_not_refused(self):
        homeowner = (Form1098(lender="Example Bank", mortgage_interest=1.0),)
        for stated in (None, 0.0):
            with self.subTest(stated=stated):
                self.assertEqual(_resolve(
                    12_000, stated, form1098s=homeowner).total_deductions,
                    12_000)


class GiftWithNothingItemizedTests(_TestCase):
    """No block and no Form 1098, so Schedule A was never computed. Invented
    standard deduction 10,000 and gift cap 400."""

    WORDS = "itemizing could be better"

    def test_refuses_only_if_itemizing_could_win_or_tie(self):
        # state tax on each W-2, gift, refuses
        for state_tax, gift, refuses in (
                ((), 20_000, True), ((), 10_400, True), ((), 10_399, False),
                ((10_200,), 900, True), ((10_000,), 400, True),
                ((9_999,), 400, False),
                ((9_900,), 900, True), ((9_500,), 900, True),
                ((9_499,), 900, False), ((5_000, 4_500), 900, True),
                ((2_500,), 300, False), ((9_999,), 0, False)):
            with self.subTest(state_tax=state_tax, gift=gift):
                if refuses:
                    with self.assertRaisesRegex(ValueError, self.WORDS):
                        _resolve(0, float(gift), state_tax=state_tax)
                else:
                    counted = min(gift, 400)
                    got = _resolve(0, float(gift), state_tax=state_tax)
                    self.assertEqual(
                        (got.total_deductions, got.charitable_nonitemizer),
                        (10_000 + counted, counted))

    def test_state_tax_counts_only_up_to_the_cap_for_the_status(self):
        for cap, refuses in ((9_500, True), (9_499, False)):
            params = {**GIFT, "salt_cap_starting": {
                s: 50_000 for s in STATUSES} | {"single": cap}}
            with self.subTest(cap=cap):
                if refuses:
                    with self.assertRaisesRegex(ValueError, self.WORDS):
                        _resolve(0, 900.0, state_tax=(25_000,), params=params)
                else:
                    self.assertEqual(_resolve(
                        0, 900.0, state_tax=(25_000,),
                        params=params).total_deductions, 10_400)

    def test_an_unstated_gift_is_not_asked_about(self):
        self.assertEqual(
            _resolve(0, None, state_tax=(9_900,)).total_deductions, 10_000)

    def _load_w2(self, state_tax, gift, **body):
        scenario = self._load(
            config={"charitable_cash_nonitemizer": gift}, **body)
        scenario.w2s[0].state_tax_withheld = state_tax
        return scenario

    def test_it_fires_from_a_loaded_return(self):
        with _params(**GIFT):
            with self.assertRaises(ValueError) as ctx:
                self.orch.compute_federal(self._load(
                    config={"charitable_cash_nonitemizer": 20_000.0}))
            for state_tax in (10_200.0, 9_900.0):
                with self.subTest(state_tax=state_tax):
                    with self.assertRaisesRegex(ValueError, self.WORDS):
                        self.orch.compute_federal(
                            self._load_w2(state_tax, 900.0))
            ordinary = self.orch.compute_federal(self._load_w2(2_500.0, 300.0))
        self.assertEqual(ordinary["total_deductions"], 10_300)
        for words in ("mortgage interest", "property tax", "medical",
                      "charitable_contributions", "state_income_tax",
                      "not on a W-2", "added automatically", "form1098s"):
            with self.subTest(words=words):
                self.assertIn(words, str(ctx.exception))

    def test_a_form_1098_total_already_has_the_state_tax(self):
        # 6,000 of interest + 3,000 of state tax + the gift = 9,900. Counting
        # the state tax again would pass the 10,400 standard route.
        with _params(**GIFT):
            result = self.orch.compute_federal(self._load_w2(
                3_000.0, 900.0, form1098s=[{
                    "lender": "Example Bank", "mortgage_interest": 6_000.0}]))
        self.assertEqual(result["schedule_a_total"], 9_000)
        self.assertEqual(result["total_deductions"], 10_400)

    def test_following_the_message_counts_the_state_tax_once(self):
        with _params(**GIFT):
            result = self.orch.compute_federal(self._load_w2(
                9_900.0, 900.0,
                itemized_deductions={"charitable_contributions": 900.0}))
        self.assertEqual(result["schedule_a_total"], 10_800)
        self.assertEqual(result["total_deductions"], 10_800)
        self.assertEqual(result["charitable_nonitemizer"], 0)


class GiftNotStatedTests(_TestCase):

    def test_asks_when_the_answer_could_change_the_deduction(self):
        for total, gifts in ((10_399, 900), (10_099, 100), (0, 100)):
            with self.subTest(total=total, gifts=gifts):
                with self.assertRaisesRegex(
                        ValueError, "charitable_cash_nonitemizer"):
                    _resolve(total, None, gifts)

    def test_does_not_ask_when_no_gift_could_count(self):
        self.assertEqual(
            _resolve(0, None, 100, agi=0).total_deductions, 10_000)
        self.assertEqual(_resolve(0, None, 0).total_deductions, 10_000)

    def test_it_fires_from_a_loaded_return(self):
        block = {"charitable_contributions": 900.0}
        with _params(**GIFT):
            with self.assertRaises(ValueError) as ctx:
                self.orch.compute_federal(
                    self._load(itemized_deductions=block))
            for answer, gift in ((0.0, 0), (900.0, 400)):
                with self.subTest(answer=answer):
                    result = self.orch.compute_federal(self._load(
                        config={"charitable_cash_nonitemizer": answer},
                        itemized_deductions=block))
                    self.assertEqual(result["charitable_nonitemizer"], gift)
        for words in ("charitable_cash_nonitemizer", "cash", "0"):
            self.assertIn(words, str(ctx.exception))


class GiftOnTheWholeReturnTests(_TestCase):
    """Form 1040 prints the deduction, the gift, and their sum separately."""

    def _return(self, mortgage_interest):
        base = build_qbi_k1_deduction(YEAR)
        scenario = dataclasses.replace(
            base,
            config=dataclasses.replace(
                base.config, charitable_cash_nonitemizer=400.0),
            w2s=[dataclasses.replace(w, state_tax_withheld=0.0)
                 for w in base.w2s],
            itemized_deductions=ItemizedDeductions(
                mortgage_interest=float(mortgage_interest),
                charitable_contributions=400.0))
        # The floor is above the gifts, so Schedule A holds only the interest.
        compute_8995, self.form_8995s = f8995.compute, []

        def record(*args, **kwargs):
            self.form_8995s.append(compute_8995(*args, **kwargs))
            return self.form_8995s[-1]

        with _params(**{**GIFT, **FLOOR}), mock.patch.object(
                f8995, "compute", side_effect=record):
            result = self.orch.compute_federal(scenario)
            prints = self.orch._should_emit_sch_a(
                scenario, {"f1040": result})
        self.assertTrue(self.form_8995s)
        self.assertGreater(result["_qbi_deduction_1040"], 0)
        self.assertGreaterEqual(result["agi"], 40_000)
        self.assertEqual(result["schedule_a_total"], mortgage_interest)
        return result, prints

    def _label(self, result):
        out = io.StringIO()
        print_results(result, out)
        return out.getvalue()

    def test_the_gift_makes_the_standard_route_win(self):
        result, prints = self._return(10_399)
        self.assertEqual(result["applied_deduction"], 10_000)
        self.assertEqual(result["standard_deduction"], 10_000)
        self.assertEqual(result["charitable_nonitemizer"], 400)
        self.assertEqual(result["total_deductions"], 10_400)
        qbi = result["_qbi_deduction_1040"]
        self.assertEqual(result["deductions_plus_qbi"], 10_400 + qbi)
        self.assertEqual(result["taxable_income"],
                         result["agi"] - 10_400 - qbi)
        for form in self.form_8995s:
            self.assertEqual(form["f8995_line_11_taxable_income"],
                             result["agi"] - 10_400)
        self.assertFalse(prints)
        self.assertFalse(sch_ca.federal_itemization_applied(result))
        self.assertIn("(standard applied)", self._label(result))
        self.assertIn("charitable_nonitemizer", self._label(result))
        self.assertTrue(_deduction(result).text.startswith("std "))
        assert_deduction_choice_consistent(self, result)

    def test_itemizing_wins_with_the_gift_stated(self):
        result, prints = self._return(10_401)
        self.assertEqual(result["applied_deduction"], 10_401)
        self.assertEqual(result["charitable_nonitemizer"], 0)
        self.assertEqual(result["total_deductions"], 10_401)
        qbi = result["_qbi_deduction_1040"]
        self.assertEqual(result["deductions_plus_qbi"], 10_401 + qbi)
        self.assertEqual(result["taxable_income"],
                         result["agi"] - 10_401 - qbi)
        for form in self.form_8995s:
            self.assertEqual(form["f8995_line_11_taxable_income"],
                             result["agi"] - 10_401)
        self.assertTrue(prints)
        self.assertTrue(sch_ca.federal_itemization_applied(result))
        self.assertIn("(itemized applied)", self._label(result))
        self.assertNotIn("charitable_nonitemizer", self._label(result))
        self.assertTrue(
            _deduction(result).text.startswith("itemized "))
        assert_deduction_choice_consistent(self, result)

    def test_a_schedule_a_total_equal_to_the_standard_deduction(self):
        # The amounts alone look like an itemized return.
        result, prints = self._return(10_000)
        self.assertEqual(result["applied_deduction"], 10_000)
        self.assertEqual(result["total_deductions"], 10_400)
        self.assertFalse(prints)
        self.assertFalse(sch_ca.federal_itemization_applied(result))
        self.assertIn("(standard applied)", self._label(result))
        self.assertTrue(_deduction(result).text.startswith("std "))


class GiftFieldTests(_TestCase):

    def test_unstated_null_and_zero_agree_before_the_provision(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                absent = self._load(year=year)
                self.assertIsNone(absent.config.charitable_cash_nonitemizer)
                results = [self.orch.compute_federal(s) for s in (
                    absent, *(self._load(year=year, config={
                        "charitable_cash_nonitemizer": v})
                        for v in (None, 0.0)))]
                self.assertEqual(results[0], results[1])
                self.assertEqual(results[0], results[2])

    def test_a_negative_gift_refuses_in_the_years_own_words(self):
        config = {"charitable_cash_nonitemizer": -1.0}
        with self.assertRaisesRegex(ValueError, "2021"):
            self._load(config=config)
        with _params(**GIFT), self.assertRaises(ValueError) as ctx:
            self._load(config=config)
        self.assertIn(">= 0", str(ctx.exception))
        self.assertNotIn("2021", str(ctx.exception))

    def test_a_gift_over_the_cap_loads_and_not_only_for_single(self):
        with _params(**GIFT):
            for status in ("single", "married_filing_separately"):
                with self.subTest(status=status):
                    extra = ({"mfs_lived_with_spouse_any_time": False}
                             if status == "married_filing_separately" else {})
                    loaded = self._load(status=status, config={
                        "charitable_cash_nonitemizer": 5_000.0, **extra})
                    self.assertEqual(
                        loaded.config.charitable_cash_nonitemizer, 5_000.0)


class ItemizedLimitationTests(_TestCase):
    """26 U.S.C. 68. With real params the SALT refusal stops these returns
    first, so most tests lift it to reach this rule."""

    WORDS = "itemized deductions are reduced"

    def _return(self, wages, status="single", interest=50_000.0):
        return Scenario(
            config=_battery_config(YEAR, FilingStatus(status)),
            w2s=[_w2(YEAR, "Example Employer", float(wages), 60_000.0,
                     owner="taxpayer" if status == "married_filing_jointly"
                     else None)],
            itemized_deductions=ItemizedDeductions(
                mortgage_interest=interest))

    def test_it_fires_from_a_loaded_return(self):
        block = {"mortgage_interest": 50_000.0}
        with _params(**LIMITATION):
            self.orch.compute_federal(
                self._load(200_000.0, itemized_deductions=block))
            with self.assertRaises(NotImplementedError) as ctx:
                self.orch.compute_federal(
                    self._load(200_001.0, itemized_deductions=block))
        for words in (self.WORDS, "200,001", "200,000", "another way"):
            with self.subTest(words=words):
                self.assertIn(words, str(ctx.exception))

    def test_each_status_at_and_over_its_threshold(self):
        with _params(**LIMITATION):
            for status in years.NATIVE_SPINE_STATUSES[YEAR]:
                limit = LIMITATION["itemized_limitation_threshold"][status]
                with self.subTest(status=status):
                    result = self.orch.compute_federal(
                        self._return(limit, status))
                    self.assertEqual(result["agi"], limit)
                    self.assertEqual(result["total_deductions"], 50_000)
                    with self.assertRaisesRegex(
                            NotImplementedError, self.WORDS):
                        self.orch.compute_federal(
                            self._return(limit + 1, status))

    def test_the_qbi_deduction_comes_off_first(self):
        base = build_qbi_k1_deduction(YEAR)

        def scenario(qbi):
            return dataclasses.replace(
                base,
                w2s=[_w2(YEAR, "Example Employer", 200_001.0 - qbi,
                         60_000.0)],
                schedule_k1s=[dataclasses.replace(
                    base.schedule_k1s[0], ordinary_business_income=float(qbi),
                    qbi_amount=float(qbi))],
                itemized_deductions=ItemizedDeductions(
                    mortgage_interest=50_000.0))

        with _params(**LIMITATION):
            result = self.orch.compute_federal(scenario(5))
            self.assertEqual(result["agi"], 200_001)
            self.assertEqual(result["_qbi_deduction_1040"], 1)
            with self.assertRaisesRegex(NotImplementedError, self.WORDS):
                self.orch.compute_federal(scenario(0))

    def test_the_standard_deduction_is_never_limited(self):
        with _params(**LIMITATION):
            result = self.orch.compute_federal(
                self._return(250_000, interest=1_000.0))
        self.assertEqual(result["applied_deduction"],
                         load(YEAR).standard_deduction["single"])

    def test_the_salt_refusal_speaks_first(self):
        # Above the threshold a return refuses whichever check speaks. If the
        # SALT phase-down is ever built, this rule must still stop it.
        with _params(**{**LIMITATION, "salt_phaseout_threshold": 100_000}):
            for status in years.NATIVE_SPINE_STATUSES[YEAR]:
                with self.subTest(status=status):
                    with self.assertRaisesRegex(
                            NotImplementedError, "SALT phaseout"):
                        self.orch.compute_federal(
                            self._return(300_001, status))

    def test_real_params_never_limit(self):
        # 2021-2024 have no SALT refusal either, so these reach the rule.
        for year in years.FEDERAL_YEARS:
            if load(year).salt_phaseout_threshold is not None:
                continue
            with self.subTest(year=year):
                self.assertIsNone(load(year).itemized_limitation_threshold)
                self.orch.compute_federal(self._load(
                    900_000.0, year=year,
                    itemized_deductions={"mortgage_interest": 50_000.0}))


class CaliforniaTests(_TestCase):

    def test_part_ii_refuses_a_schedule_a_from_a_floor_year(self):
        # California's 2026 rules are not built. Part II reads the 2021-2025
        # form's lines, so it must stop rather than use a changed form.
        with _params(**FLOOR):
            result = _schedule_a(600.0, 50_000)
        with self.assertRaisesRegex(ValueError, "does not foot at line 14"):
            sch_ca.compute_part_ii_itemized(result)


if __name__ == "__main__":
    unittest.main()
