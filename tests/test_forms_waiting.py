"""A return prints only when every form it needs is ready.

years.FEDERAL_FORMS_WAITING names the forms of a year that cannot print yet.
A return needing one refuses, names every such form, and writes nothing. From
2026 a Form 1040 line that takes its amount from another form must also have
that form in the return.
"""
import dataclasses
import datetime
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tenforty import form_1040_sources, years
from tenforty.mappings.catalog import CATALOG
from tenforty.models import (
    DepreciableAsset, EntityType, Form1095A, Form1095AMonth, Form1098,
    Form1099B, Form1099DIV, Form1099INT, ItemizedDeductions, RentalProperty,
    ScheduleCBusiness, ScheduleK1,
)
from tenforty.orchestrator import ReturnOrchestrator
from tests._printed_lines import LineRow, load_table
from tests.helpers import (
    NO_SPECIAL_RATE_FUND_GAIN, NO_SPECIAL_RATE_K1_GAIN, REPO_ROOT,
    SPREADSHEETS_DIR)
from tests.synthetic_year_2026 import synthetic_2026
from tests.test_eic_2026_refusal import _scenario

_TITLES = {form: entry.mapping_cls._FORM_NAME
           for (juris, form), entry in CATALOG.items() if juris == "federal"}
_ALWAYS = {form for form in ("1040", "4868")
           if form in years.FEDERAL_FORMS_WAITING[2026]}


def _lot(**changes):
    return dataclasses.replace(Form1099B(
        broker="Synthetic Broker", description="Lot",
        date_acquired="2010-01-05", date_sold="2026-03-02",
        proceeds=50_000.0, cost_basis=20_000.0, short_term=False), **changes)


def _rental(**changes):
    return RentalProperty(**{
        "address": "100 Synthetic Ave", "property_type": 1,
        "fair_rental_days": 365, "personal_use_days": 0,
        "rents_received": 18_000.0, "taxes": 2_500.0,
        "actively_participated": True,
        "materially_participated_as_real_estate_professional": False, **changes})


def _business(profit):
    return ScheduleCBusiness(
        description="Synthetic consulting", material_participation=True,
        gross_receipts=profit)


def _asset(year):
    return DepreciableAsset(
        description="Synthetic roof",
        date_placed_in_service=datetime.date(year, 4, 1),
        basis=20_000.0, recovery_class="27.5-year")


def _k1(**amounts):
    return ScheduleK1(
        entity_name="Synthetic LP", entity_ein="00-0000000",
        entity_type=EntityType.PARTNERSHIP, material_participation=True,
        **NO_SPECIAL_RATE_K1_GAIN, **amounts)


_CANCELLING = _k1(net_short_term_capital_gain=-500.0,
                  net_long_term_capital_gain=500.0)
_FUND = Form1099DIV(payer="Synthetic Fund", ordinary_dividends=4_000.0,
                    capital_gain_distributions=4_000.0,
                    **NO_SPECIAL_RATE_FUND_GAIN)


def _parts(year):
    """What the return contains -> the forms it needs beside the 1040 and
    Form 4868, written out by hand."""
    return {
        "wages only": ({}, set()),
        "interest": ({"form1099_int": [
            Form1099INT(payer="Synthetic Bank", interest=2_000.0)]},
            {"sch_b"}),
        "stock sale": ({"form1099_b": [_lot()]}, {"sch_d"}),
        "stock sale without basis": (
            {"form1099_b": [_lot(basis_reported_to_irs=False)]},
            {"sch_d", "f8949"}),
        "rental": ({"rental_properties": [_rental()]}, {"sch_e", "sch_1"}),
        "rental with a new roof": (
            {"rental_properties": [_rental(depreciable_assets=[_asset(year)])]},
            {"sch_e", "sch_1", "4562"}),
        "itemized block": (
            {"itemized_deductions": ItemizedDeductions(
                mortgage_interest=40_000.0)}, {"sch_a"}),
        "high wages": ({"wages": 300_000.0}, {"sch_2", "8959"}),
        "business": ({"schedule_c_businesses": [_business(20_000.0)]},
                     {"sch_c", "sch_se", "sch_1", "sch_2", "f8995"}),
        # The K-1 gain reaches line 7a with no 1099-B in the return.
        "K-1 capital gain": (
            {"schedule_k1s": [_k1(net_long_term_capital_gain=5_000.0)]},
            {"sch_e", "sch_d"}),
        "K-1 gains that cancel out": (
            {"schedule_k1s": [_CANCELLING]}, {"sch_e", "sch_d"}),
        "K-1 gains behind a fund distribution": (
            {"schedule_k1s": [_CANCELLING], "form1099_div": [_FUND]},
            {"sch_e", "sch_d", "sch_b"}),
        "fund distribution only": ({"form1099_div": [_FUND]}, {"sch_b"}),
        # Itemizes from Form 1098 alone (issue #47).
        "Form 1098 only": (
            {"form1098s": [Form1098(lender="Synthetic Bank",
                                    mortgage_interest=40_000.0)]},
            {"sch_a"}),
    }


class _Case(unittest.TestCase):
    YEAR = 2026

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(SPREADSHEETS_DIR, self.tmp / "work")
        year = synthetic_2026()
        year.__enter__()
        self.addCleanup(year.__exit__, None, None, None)

    def _return(self, wages=60_000.0, year=None, **parts):
        year = year or self.YEAR
        scenario = _scenario(year=year, wages=wages, **parts)
        for name, value in {
                "digital_assets": False,
                "us_work_authorized": True if year >= 2026 else None,
                "acknowledges_no_source_documents": True,
                "acknowledges_unlimited_at_risk": True,
                "basis_tracked_externally": True,
                "acknowledges_no_listed_property": True,
                "acknowledges_no_form_1062_election": True}.items():
            setattr(scenario.config, name, value)
        return scenario

    def _refusal(self, call):
        out = self.tmp / "out"
        with self.assertRaisesRegex(
                NotImplementedError, "^federal_forms_not_ready: ") as ctx:
            call(out)
        self.assertFalse(out.exists(), "a refused return left a folder")
        return str(ctx.exception)

    def _named(self, message):
        return {form for form, title in _TITLES.items()
                if f"{title} (" in message}


class RefusalTests(_Case):
    def test_each_return_names_exactly_the_forms_it_waits_for(self):
        reached = set()
        for name, (parts, needs) in _parts(self.YEAR).items():
            scenario = self._return(**parts)
            results = self.orch.compute_federal(scenario)
            for entry, call in {
                "emit_pdfs": lambda out: self.orch.emit_pdfs(
                    scenario, results, out),
                "run_full_return": lambda out: self.orch.run_full_return(
                    scenario, out),
            }.items():
                waiting = (needs | _ALWAYS) & set(
                    years.FEDERAL_FORMS_WAITING[self.YEAR])
                with self.subTest(name, entry=entry):
                    if not waiting:
                        printed = call(self.tmp / f"{name} {entry}")
                        if entry == "run_full_return":
                            printed = printed[1]
                        self.assertEqual(set(printed),
                                         needs | {"1040", "4868"})
                        continue
                    named = self._named(self._refusal(call))
                    self.assertEqual(named, waiting)
                    reached |= named
        # f8962 and f8582 have their own tests below.
        self.assertEqual(
            set(years.FEDERAL_FORMS_WAITING[self.YEAR]) - reached,
            {"f8962", "f8582"})

    def test_form_8962(self):
        # No 2026 Form 8962 params exist, so the figures are stated.
        scenario = self._return()
        results = {**self.orch.compute_federal(scenario),
                   "f8962_repayment": 400, "schedule2_tax": 400}
        scenario.form_1095a = Form1095A(
            months=(Form1095AMonth(600.0, 550.0, 550.0),) * 12)
        named = self._named(self._refusal(
            lambda out: self.orch.emit_pdfs(scenario, results, out)))
        self.assertEqual(named, {"f8962", "sch_2"} | _ALWAYS)

    def test_the_schedule_2_gate_itself_covers_2026(self):
        # Asked directly: the check on line 23 would hide a silent gate.
        for key in ("f8962_repayment", "sch_se_line_12_se_tax",
                    "f8959_tax_total"):
            with self.subTest(key):
                self.assertTrue(self.orch._should_emit_sch_2(
                    self._return(), {key: 90}))

    def test_form_8582(self):
        scenario = self._return(
            rental_properties=[_rental(rents_received=1_000.0)])
        results = self.orch.compute_federal(scenario)
        self.assertIn("f8582", self._named(self._refusal(
            lambda out: self.orch.emit_pdfs(scenario, results, out))))

    def test_each_name_comes_with_its_reason(self):
        message = self._refusal(
            lambda out: self.orch.run_full_return(self._return(
                form1099_b=[_lot(basis_reported_to_irs=False)]), out))
        waiting = years.FEDERAL_FORMS_WAITING[self.YEAR]
        self.assertIn(f"Form 8949 ({waiting['f8949']})", message)
        self.assertIn(f"Schedule D ({waiting['sch_d']})", message)
        self.assertIn("nothing was written", message)


class ListTests(_Case):
    def test_it_holds_exactly_the_forms_that_are_not_ready(self):
        from tenforty.years import IRS_FORM_NOT_FINAL, NOT_MAPPED
        for year, waiting in years.FEDERAL_FORMS_WAITING.items():
            self.assertLessEqual(set(waiting), set(years.FEDERAL_FORMS))
            for form in years.FEDERAL_FORMS:
                entry = CATALOG[("federal", form)]
                final = (REPO_ROOT / "pdfs" / "federal" / str(year)
                         / f"{entry.template_stem}.pdf").exists()
                mapped = year in entry.mapping_cls._MAPPINGS
                with self.subTest(year=year, form=form):
                    reason = waiting.get(form)
                    self.assertTrue(reason is None or reason.strip())
                    if reason is None:
                        self.assertTrue(final and mapped)
                    elif reason == IRS_FORM_NOT_FINAL:
                        self.assertFalse(final)
                    elif reason == NOT_MAPPED:
                        self.assertTrue(final and not mapped)

    def test_a_form_taken_off_the_list_lets_its_return_print(self):
        scenario = self._return(year=2025, form1099_int=[
            Form1099INT(payer="Synthetic Bank", interest=2_000.0)])
        with mock.patch.dict(years.FEDERAL_FORMS_WAITING,
                             {2025: {"sch_b": "a made-up reason"}}):
            message = self._refusal(
                lambda out: self.orch.run_full_return(scenario, out))
            self.assertEqual(self._named(message), {"sch_b"})
        with mock.patch.dict(years.FEDERAL_FORMS_WAITING, {2025: {}}):
            _, emitted = self.orch.run_full_return(scenario, self.tmp / "out")
        self.assertEqual(set(emitted), {"1040", "4868", "sch_b"})


class LineWithoutItsFormTests(_Case):
    """The check on the plan itself, for a form nobody's gate asked for."""

    def _check(self, results, attached=(), scenario=None):
        return form_1040_sources.forms_owed_to_lines(
            scenario or self._return(), results, set(attached))

    def test_every_form_1040_amount_is_classified(self):
        table = load_table(
            REPO_ROOT / "tests/fixtures/printed_lines/f1040_2026.yaml")
        amounts = {key for key, row in table.items()
                   if isinstance(row, LineRow)}
        checked = {source.key for source in form_1040_sources.LINE_SOURCES}
        unchecked = set(form_1040_sources.LINES_NOT_CHECKED)
        self.assertEqual(amounts - checked - unchecked, set())
        self.assertEqual(checked & unchecked, set())
        self.assertTrue(all(
            why.strip() for why in form_1040_sources.LINES_NOT_CHECKED.values()))

    def test_each_source_is_owed_when_its_line_is_not_zero(self):
        for source in form_1040_sources.LINE_SOURCES:
            with self.subTest(line=source.line, key=source.key):
                results = {source.key: 5_000, "standard_deduction": 0}
                scenario = self._return()
                owed = self._check(results, scenario=scenario)
                self.assertEqual([s.key for s in owed], [source.key])
                self.assertEqual(
                    self._check({**results, source.key: 0},
                                scenario=scenario), [])
                if source.form:
                    self.assertEqual(self._check(
                        results, {source.form}, scenario), [])

    def test_lines_that_need_no_form(self):
        for name, results in {
            "interest of 1,500": {"taxable_interest": 1_500},
            "standard deduction": {"applied_deduction": 15_000,
                                   "standard_deduction": 15_000},
        }.items():
            with self.subTest(name):
                self.assertEqual(self._check(results), [])

    def test_schedule_d_is_owed_for_the_source_not_the_amount(self):
        for name, amount, k1s, owed in (
                ("distributions only", 4_000, [], False),
                ("an amount from elsewhere", 4_001, [], True),
                ("K-1 gains hidden by a distribution", 4_000,
                 [_CANCELLING], True),
                ("K-1 gains that leave line 7a blank", None,
                 [_CANCELLING], True)):
            with self.subTest(name):
                scenario = self._return(
                    form1099_div=[_FUND] if amount else [], schedule_k1s=k1s)
                self.assertEqual(
                    [s.form for s in self._check(
                        {"capital_gain_loss": amount}, scenario=scenario)],
                    ["sch_d"] if owed else [])

    def test_distributions_alone_tick_schedule_d_not_required(self):
        scenario = self._return(form1099_div=[_FUND])
        results = self.orch.compute_federal(scenario)
        self.assertEqual(results["capital_gain_loss"], 4_000)
        self.assertTrue(self.orch._form_1040_checkbox_values(
            scenario, results)["sch_d_not_required"])

    def test_a_dropped_form_that_is_ready_refuses(self):
        # Schedule 2 ready, and its gate wrongly silent.
        scenario = self._return(wages=300_000.0)
        results = self.orch.compute_federal(scenario)
        waiting = {k: v for k, v in years.FEDERAL_FORMS_WAITING[2026].items()
                   if k != "sch_2"}
        with (mock.patch.dict(years.FEDERAL_FORMS_WAITING, {2026: waiting}),
              mock.patch.object(ReturnOrchestrator, "_should_emit_sch_2",
                                return_value=False)):
            with self.assertRaisesRegex(
                    NotImplementedError,
                    "form_1040_line_without_its_form: .*line 23.*Schedule 2"):
                self.orch.emit_pdfs(scenario, results, self.tmp / "out")
        self.assertFalse((self.tmp / "out").exists())

    def test_a_form_tenforty_never_produces_refuses(self):
        scenario = self._return()
        for key, title in (("additional_deductions", "Schedule 1-A"),
                           ("adoption_credit_8839", "Schedule 3-A")):
            results = {**self.orch.compute_federal(scenario), key: 100}
            with self.subTest(key), self.assertRaisesRegex(
                    NotImplementedError,
                    f"form_1040_line_without_its_form: .*{title}"):
                self.orch.emit_pdfs(scenario, results, self.tmp / "out")

    def test_earlier_years_are_not_checked(self):
        scenario = self._return(year=2025, form1098s=[Form1098(
            lender="Synthetic Bank", mortgage_interest=40_000.0)])
        with mock.patch.object(ReturnOrchestrator, "_should_emit_sch_a",
                               return_value=False):
            _, emitted = self.orch.run_full_return(scenario, self.tmp / "out")
        self.assertNotIn("sch_a", emitted)


class NothingLeftBehindTests(_Case):
    """A refused print leaves the disk as it was, in every year."""

    def _refusals(self, year):
        unanswered = self._return(year=year)
        unanswered.config.digital_assets = None
        footing = self._return(year=year)
        results = self.orch.compute_federal(footing)
        # Line 33 carries 500 that no printed line holds.
        broken = {**results, "total_payments": results["total_payments"] + 500}
        joint = self._return(year=year)
        joint.config.filing_status = "married_filing_jointly"
        cases = {
            "line 33 does not foot": lambda out: self.orch.emit_pdfs(
                footing, broken, out),
            "joint return without a spouse": lambda out: self.orch.emit_pdfs(
                joint, results, out)}
        if year >= 2022:
            cases["digital assets unanswered"] = (
                lambda out: self.orch.run_full_return(unanswered, out))
        return cases

    def test_a_refusal_creates_no_folder(self):
        for year in years.FEDERAL_YEARS:
            for name, call in self._refusals(year).items():
                out = self.tmp / f"{year}-{name}"
                with self.subTest(name, year=year):
                    with self.assertRaises((ValueError, NotImplementedError)):
                        call(out)
                    self.assertFalse(out.exists())

    def test_a_refusal_leaves_an_existing_folder_alone(self):
        for year in years.FEDERAL_YEARS:
            for name, call in self._refusals(year).items():
                out = self.tmp / f"{year}-{name}"
                out.mkdir()
                kept = {f"f1040_{year}.pdf": b"an earlier print",
                        "notes.txt": b"mine"}
                for file, content in kept.items():
                    (out / file).write_bytes(content)
                with self.subTest(name, year=year):
                    with self.assertRaises((ValueError, NotImplementedError)):
                        call(out)
                    self.assertEqual(
                        {p.name: p.read_bytes() for p in out.iterdir()}, kept)


if __name__ == "__main__":
    unittest.main()
