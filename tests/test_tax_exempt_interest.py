"""Tax-exempt interest: Form 1099-INT box 8 plus Form 1099-DIV
exempt-interest dividends, totaled once for Form 1040 line 2a, Schedule CA
line 2a, the EIC investment income test and Form 8962 modified AGI. The
California checks read each 1099 by source.

All payers and amounts are synthetic.
"""

import dataclasses
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty.ca_divergences import (
    UnaddressedDivergencesError,
    resolve_divergence_id,
)
from tenforty.forms import f1040x as form_f1040x
from tenforty.mappings.pdf_1040 import Pdf1040
from tenforty.mappings.pdf_sch_ca import PdfSchCa
from tenforty.models import (
    AmendmentCase,
    FilingStatus,
    Form1095A,
    Form1095AMonth,
    Form1099DIV,
    Form1099INT,
    Scenario,
)
from tenforty.orchestrator import NIIT_NOT_COMPUTED_KEY, ReturnOrchestrator
from tenforty.params.federal import load as load_params
from tenforty.scenario import load_scenario
from tests._ca_emit_helpers import emit_ca, make_ca_scenario
from tests.fixtures.eic_battery import favorable_eligibility
from tests.fixtures.spine_battery import (
    _battery_config,
    _w2,
    build_wages_only,
)
from tests.test_form_1095a_scenario import _BASE, _MINIMAL_CONFIG

REPO_ROOT = Path(__file__).parent.parent
YEARS = (2021, 2022, 2023, 2024, 2025)
MUNI_ROW = "out-of-state-muni-interest-excluded-federally-ca-taxes"
FUND_ROW = "mutual-fund-muni-interest-federal-fully-excludes-ca-only"


def _int(amount, payer="Example Bond Payer"):
    return Form1099INT(payer=payer, interest=0.0, tax_exempt_interest=amount)


def _div(amount, payer="Example Muni Fund"):
    return Form1099DIV(payer=payer, ordinary_dividends=0.0,
                       exempt_interest_dividends=amount)


def _block(aptc=0.0, **kwargs):
    return Form1095A(months=tuple(
        Form1095AMonth(premium=500.0, slcsp=500.0, aptc=aptc)
        for _ in range(12)), **kwargs)


def _return(year=2025, wages=60_000.0, status=FilingStatus.SINGLE, **kwargs):
    return Scenario(
        config=_battery_config(year, status),
        w2s=[_w2(year, "Synthetic Employer", wages, 2_000.0)], **kwargs)


def _printed(path, field):
    value = PdfReader(str(path)).get_fields()[field].get("/V")
    return "" if value is None else str(value).replace(",", "").strip()


class _OrchestratorCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def _load(self, text):
        path = self.tmp / "s.yaml"
        path.write_text(textwrap.dedent(text))
        return load_scenario(path)


class Line2aTests(_OrchestratorCase):
    def _print_1040(self, scenario):
        results = self.orch.compute_federal(scenario)
        emitted = self.orch.emit_pdfs(
            scenario, results, self.tmp / str(scenario.config.year))
        field = Pdf1040.get_mapping(
            scenario.config.year)["tax_exempt_interest"]
        return results, _printed(emitted["1040"], field)

    def test_interest_and_fund_dividends_print_on_line_2a_every_year(self):
        for year in YEARS:
            with self.subTest(year=year):
                plain = self.orch.compute_federal(build_wages_only(year, FilingStatus.SINGLE))
                results, printed = self._print_1040(dataclasses.replace(
                    build_wages_only(year, FilingStatus.SINGLE),
                    form1099_int=[_int(5_000.0)], form1099_div=[_div(700.0)]))
                self.assertEqual(printed, "5700")
                for key in ("agi", "taxable_income", "total_tax",
                            "taxable_interest", "ordinary_dividends"):
                    self.assertEqual(results[key], plain[key], key)

    def test_line_2a_is_blank_without_any(self):
        for year in YEARS:
            with self.subTest(year=year):
                _, printed = self._print_1040(build_wages_only(year, FilingStatus.SINGLE))
                self.assertEqual(printed, "")


class EicTests(_OrchestratorCase):
    # The issue's example: $8,000 of wages and a Form 1095-A.
    CREDIT = {2022: 560, 2023: 600, 2024: 614, 2025: 614}

    def _eic(self, year, **forms):
        return self.orch.compute_federal(_return(
            year, 8_000.0, form_1095a=_block(),
            eic_eligibility=favorable_eligibility(), **forms))

    def test_limit_is_tested_with_a_1095a_present(self):
        for year, credit in self.CREDIT.items():
            limit = float(load_params(year).eic_investment_income_limit)
            for kind, forms in (
                    ("1099-INT", lambda a: {"form1099_int": [_int(a)]}),
                    ("1099-DIV", lambda a: {"form1099_div": [_div(a)]}),
                    ("both", lambda a: {"form1099_int": [_int(a - 1_000)],
                                        "form1099_div": [_div(1_000.0)]})):
                with self.subTest(year=year, form=kind):
                    at = self._eic(year, **forms(limit))
                    self.assertEqual(at["eic"], credit)
                    over = self._eic(year, **forms(limit + 1))
                    self.assertNotIn("eic", over)  # line 27a blank
                    self.assertEqual(over["eic_determination"]["reason"],
                                     "investment_income_over_limit")


    def test_cents_are_added_before_rounding(self):
        """Form 1040 instructions, "Rounding Off to Whole Dollars": include
        cents when adding and round only the total. Two payers at $5,975.40
        are $11,951, over the 2025 limit; rounded singly they are $11,950."""
        for name, forms in (
                ("two 1099-INTs", {"form1099_int": [
                    _int(5_975.40, "Payer A"), _int(5_975.40, "Payer B")]}),
                ("one of each", {"form1099_int": [_int(5_975.40)],
                                 "form1099_div": [_div(5_975.40)]})):
            with self.subTest(forms=name):
                results = self._eic(2025, **forms)
                self.assertEqual(results["tax_exempt_interest"], 11_951)
                self.assertEqual(results["eic_investment_income"], 11_951)
                self.assertNotIn("eic", results)
                self.assertEqual(results["f8962_line_2a"], 8_000 + 11_951)


class PremiumTaxCreditTests(_OrchestratorCase):
    # Captured on origin/main 370edec with the same $2,000 entered as
    # form_1095a.tax_exempt_interest: the credit must not move with it.
    ON_1095A = {"f8962_line_2a": 32_000, "f8962_net_ptc": 5_206}

    def test_credit_is_unchanged_when_the_interest_moves_to_a_1099(self):
        for kind, forms in (
                ("1099-INT", {"form1099_int": [_int(2_000.0)]}),
                ("1099-DIV", {"form1099_div": [_div(2_000.0)]}),
                ("both", {"form1099_int": [_int(1_500.0)],
                          "form1099_div": [_div(500.0)]})):
            with self.subTest(form=kind):
                results = self.orch.compute_federal(_return(
                    wages=30_000.0, form_1095a=_block(), **forms))
                self.assertEqual(
                    {k: results[k] for k in self.ON_1095A}, self.ON_1095A)

    def test_se_health_probe_counts_the_interest(self):
        """The Schedule 1 line 17 carve-out admits a 1095-A only where the
        credit is 0 at the lowest MAGI. Wages alone leave a credit (refuse);
        the interest lifts MAGI past it (admit)."""
        def compute(**forms):
            scenario = _return(wages=60_000.0, form_1095a=_block(), **forms)
            scenario = dataclasses.replace(scenario, config=dataclasses.replace(
                scenario.config,
                self_employed_health_insurance_deduction=1_000.0))
            return self.orch.compute_federal(scenario)
        with self.assertRaisesRegex(NotImplementedError, "2014-41"):
            compute()
        for forms in ({"form1099_int": [_int(100_000.0)]},
                      {"form1099_div": [_div(100_000.0)]}):
            with self.subTest(forms=forms):
                self.assertEqual(compute(**forms)["f8962_line_24"], 0)


class CaliforniaTests(_OrchestratorCase):
    def _unaddressed(self, scenario):
        with self.assertRaises(UnaddressedDivergencesError) as caught:
            emit_ca(scenario)
        return {row for row in (MUNI_ROW, FUND_ROW)
                if f"- {row}:" in str(caught.exception)}

    def test_each_source_trips_only_its_own_row(self):
        interest = {"form1099_int": [_int(1_500.0)]}
        dividends = {"form1099_div": [_div(1_500.0)]}
        for year in YEARS:
            for forms, rows in ((interest, {MUNI_ROW}),
                                (dividends, {FUND_ROW}),
                                ({**interest, **dividends},
                                 {MUNI_ROW, FUND_ROW})):
                for block in (None, _block()):
                    with self.subTest(year=year, rows=rows,
                                      form_1095a=block is not None):
                        self.assertEqual(self._unaddressed(
                            dataclasses.replace(make_ca_scenario(year),
                                                form_1095a=block, **forms)),
                            rows)

    def test_the_fund_row_applies_a_taxable_dividend(self):
        scenario = dataclasses.replace(
            make_ca_scenario(2025), form1099_div=[_div(1_500.0)])
        reviewed, _ = emit_ca(scenario, ca540={"reviewed": [FUND_ROW]})
        applied, _ = emit_ca(scenario, ca540={"divergences": [
            {"id": FUND_ROW, "amount": 1_500.0, "direction": "add"}]})
        self.assertEqual(applied["sch_ca_ca_agi"],
                         reviewed["sch_ca_ca_agi"] + 1_500)

    def test_the_fund_row_states_both_ways_a_dividend_is_taxable(self):
        # Schedule CA (540) instructions, line 2, column C: dividends from
        # other states' obligations, and funds under the 50% rule.
        for year in YEARS:
            with self.subTest(year=year):
                text = resolve_divergence_id(year, FUND_ROW).description
                self.assertIn("under 50%", text)
                self.assertIn("other states", text)

    def test_schedule_ca_line_2a_prints_every_year(self):
        key = "sch_ca_memo_line_2a_tax_exempt_interest"
        for year in YEARS:
            with self.subTest(year=year):
                scenario = dataclasses.replace(
                    make_ca_scenario(year), form1099_int=[_int(1_500.0)],
                    form1099_div=[_div(200.0)])
                results, pdfs = emit_ca(
                    scenario, ca540={"reviewed": [MUNI_ROW, FUND_ROW]})
                self.assertEqual(results[key], 1_700)
                self.assertEqual(_printed(
                    pdfs["sch_ca"], PdfSchCa.get_mapping(year)[key]), "1700")


class NetInvestmentIncomeTaxTests(_OrchestratorCase):
    """Tax-exempt interest is outside AGI and outside net investment income
    (IRC 103(a), 1411(c)), so it neither causes nor hides that refusal."""
    EXEMPT = {"form1099_div": [_div(40_000.0)]}

    def _with_exempt(self, wages, taxable):
        interest = [_int(60_000.0)]
        if taxable:
            interest.append(Form1099INT(payer="Example Bank", interest=taxable))
        return _return(wages=wages, form1099_int=interest, **self.EXEMPT)

    def test_a_return_that_may_owe_it_still_refuses_for_it(self):
        # 3.8% of the smaller of the excess AGI (50,000; 110,000) and the
        # taxable interest (100,000; 10,000): each term binds once.
        for wages, taxable, ceiling in ((150_000.0, 100_000.0, 1_900),
                                        (300_000.0, 10_000.0, 380)):
            with self.subTest(ceiling=ceiling):
                scenario = self._with_exempt(wages, taxable)
                results = self.orch.compute_federal(scenario)
                self.assertEqual(results["tax_exempt_interest"], 100_000)
                self.assertEqual(results[NIIT_NOT_COMPUTED_KEY], ceiling)
                out = self.tmp / f"refused_{ceiling}"
                with self.assertRaisesRegex(
                        NotImplementedError, rf"(?s)\${ceiling:,} .*Form 8960"):
                    self.orch.run_full_return(scenario, out)
                self.assertEqual(list(out.glob("*")), [])

    def test_tax_exempt_interest_alone_does_not_refuse(self):
        results, emitted = self.orch.run_full_return(
            self._with_exempt(300_000.0, 0.0), self.tmp / "emitted")
        self.assertNotIn(NIIT_NOT_COMPUTED_KEY, results)
        self.assertTrue(emitted["1040"].exists())


class WorkbookPathTests(_OrchestratorCase):
    def test_a_workbook_return_refuses_by_name(self):
        """Refused before the workbook is opened (the spreadsheet directory
        does not exist, so reaching it would raise FileNotFoundError)."""
        orch = ReturnOrchestrator(
            spreadsheets_dir=self.tmp / "absent", work_dir=self.tmp / "w")
        for status in (FilingStatus.MARRIED_FILING_SEPARATELY,
                       FilingStatus.QUALIFYING_WIDOW):
            with self.subTest(status=status):
                for forms in ({"form1099_int": [_int(5_000.0)]},
                              {"form1099_div": [_div(5_000.0)]}):
                    with self.assertRaisesRegex(
                            NotImplementedError, "workbook_tax_exempt_interest"):
                        orch._compute_1040_via_workbook(
                            _return(status=status, **forms))
                with self.assertRaises(FileNotFoundError):
                    orch._compute_1040_via_workbook(_return(status=status))


class Form1095AFieldRefusalTests(_OrchestratorCase):
    def test_a_nonzero_amount_refuses_at_load(self):
        for text in ("250.0", "-250.0", ".nan"):
            with self.subTest(value=text):
                with self.assertRaisesRegex(
                        ValueError, r"(?s)form_1095a\.tax_exempt_interest"
                        r".*1099-INT.*1099-DIV"):
                    self._load(_BASE % (2024, "false")
                               + f"  tax_exempt_interest: {text}\n")

    def test_a_blank_or_non_number_refuses_by_name_at_load(self):
        for text in ("", "abc"):
            with self.subTest(value=text):
                with self.assertRaisesRegex(
                        ValueError, r"form_1095a\.tax_exempt_interest"):
                    self._load(_BASE % (2024, "false")
                               + f"  tax_exempt_interest: {text}\n")

    def test_a_nonzero_amount_refuses_on_a_directly_built_scenario(self):
        with self.assertRaisesRegex(
                ValueError, r"form_1095a\.tax_exempt_interest"):
            self.orch.compute_federal(_return(
                form_1095a=_block(tax_exempt_interest=250.0)))

    def test_zero_and_absent_still_load(self):
        for extra in ("", "  tax_exempt_interest: 0.0\n",
                      "  tax_exempt_interest: 0\n"):
            with self.subTest(extra=extra):
                loaded = self._load(_BASE % (2024, "false") + extra)
                self.assertEqual(loaded.form_1095a.tax_exempt_interest, 0.0)


class AmountRefusalTests(_OrchestratorCase):
    FORMS = (("form1099_int", "interest", "tax_exempt_interest", _int),
             ("form1099_div", "ordinary_dividends",
              "exempt_interest_dividends", _div))

    def test_a_bad_amount_refuses_at_load_naming_field_and_payer(self):
        for section, other, field, _ in self.FORMS:
            for text in ("-5.0", "", '"12"', "true", ".nan", ".inf"):
                with self.subTest(field=field, value=text):
                    with self.assertRaisesRegex(
                            ValueError, rf"(?s){section}\[1\].*Payer Two"
                            rf".*{field}"):
                        self._load(_MINIMAL_CONFIG + (
                            f"{section}:\n"
                            f"  - {{payer: Payer One, {other}: 1.0}}\n"
                            f"  - payer: Payer Two\n"
                            f"    {other}: 1.0\n"
                            f"    {field}: {text}\n"))

    def test_a_negative_amount_refuses_on_a_directly_built_scenario(self):
        for section, _, field, build in self.FORMS:
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, field):
                    self.orch.compute_federal(
                        _return(**{section: [build(-5.0)]}))

    def test_the_dividend_amount_loads_and_defaults_to_zero(self):
        loaded = self._load(_MINIMAL_CONFIG + (
            "form1099_div:\n"
            "  - {payer: A, ordinary_dividends: 1.0}\n"
            "  - {payer: B, ordinary_dividends: 1.0,"
            " exempt_interest_dividends: 40}\n"))
        self.assertEqual([f.exempt_interest_dividends
                          for f in loaded.form1099_div], [0.0, 40])


class AmendmentTests(_OrchestratorCase):
    def _packet(self, original, amended):
        filed = self.orch.compute_federal(original)
        filed_path = self.tmp / "filed.yaml"
        filed_path.write_text(yaml.safe_dump(
            {k: filed[k] for k in form_f1040x.REQUIRED_FILED_KEYS}))
        ca_path = self.tmp / "ca.yaml"
        ca_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended,
            AmendmentCase(year=2024, explanation="Synthetic correction.",
                          original_refund_received=0.0,
                          original_refund_applied=0.0, original_tax_paid=0.0),
            filed_path, ca_path, out)
        return {f.filename: f.reason for f in manifest.mailed_files}

    def test_one_sided_interest(self):
        without = build_wages_only(2024, FilingStatus.SINGLE)
        with_it = dataclasses.replace(without, form1099_int=[_int(5_000.0)],
                                      form1099_div=[_div(700.0)])
        # The corrected 1040 is always attached, so it says nothing here.
        expected = {"f1040x_2024.pdf": "amendment form",
                    "f1040_2024.pdf": "required by the Form 1040-X "
                                      "instructions"}
        self.assertEqual(self._packet(with_it, with_it), expected)
        for name, pair in (("added", (without, with_it)),
                           ("removed", (with_it, without))):
            with self.subTest(interest=name):
                # Line 2a is the only difference, so no other form is
                # attached and the balance is unchanged.
                self.assertEqual(self._packet(*pair), expected)


if __name__ == "__main__":
    unittest.main()
