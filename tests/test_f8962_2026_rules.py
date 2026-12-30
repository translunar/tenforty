"""Form 8962 rules that change with tax year 2026: no credit above 400% of
the poverty line, repayment of the whole excess advance, and two eligibility
questions.

The rules are switched on over tax year 2025 with invented params. No amount
here is an official figure for any year.
"""
import contextlib
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import years
from tenforty.forms import f8962
from tenforty.models import FilingStatus, Form1095A, Form1095AMonth
from tenforty.orchestrator import ReturnOrchestrator
from tenforty.params.f8962 import load
from tenforty.scenario import load_scenario
from tests.helpers import REPO_ROOT, scope_out_attestation_defaults
from tests.test_f8962_spine_wiring import _scenario

YEAR = 2025
SINGLE, MFJ = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY
_STATUSES = [s.value for s in FilingStatus]
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun",
          "jul", "aug", "sep", "oct", "nov", "dec")
ENROLLMENT = "ptc_no_income_based_enrollment"
POVERTY = "ptc_below_poverty_line_exception_met"
# Lines a denied credit leaves out, by key prefix.
DETAIL = ("f8962_line_7", "f8962_line_8", "f8962_line_11_", "f8962_month_")


def _params(year=YEAR, **overrides):
    values = dict(
        fpl_48_by_family_size={1: 10_000, 2: 14_000},
        applicable_figures={100: 0.02, 400: 0.10},
        applicable_figure_floor_pct=100, applicable_figure_ceiling_pct=400,
        # A band reaching past 400, so a limit binds at the boundary itself.
        repayment_caps={s: ((500, 900),) for s in _STATUSES},
        credit_income_ceiling_applies=True, repayment_limited=False)
    return dataclasses.replace(load(year), **{**values, **overrides})


def _block(covered=12, premium=600.0, slcsp=700.0, aptc=300.0, **answers):
    return Form1095A(
        months=tuple(
            Form1095AMonth(premium, slcsp, aptc) if n < covered
            else Form1095AMonth() for n in range(12)), **answers)


def _figures(magi, block=None, *, status=SINGLE, **overrides):
    return f8962.figures(
        block or _block(), float(magi), YEAR, _params(**overrides),
        filing_status=status, family_size=2 if status is MFJ else 1)


@contextlib.contextmanager
def _rules(*, enrollment=YEAR, poverty=YEAR, **overrides):
    """The 2026 rules over tax year 2025, asking each question from the given
    year on."""
    with (mock.patch(f"tenforty.params.f8962.y{YEAR}.PARAMS",
                     _params(**overrides)),
          mock.patch.object(years, "PTC_ENROLLMENT_QUESTION_FIRST_YEAR",
                            enrollment),
          mock.patch.object(years, "PTC_POVERTY_LINE_QUESTION_FIRST_YEAR",
                            poverty)):
        yield


class CreditAndRepaymentTests(unittest.TestCase):

    def _assert_lines(self, r, credit, advance, net, repaid):
        self.assertEqual(
            (r["f8962_line_24"], r["f8962_line_25"],
             r["f8962_line_26_net_ptc"], r["f8962_repayment_to_schedule_2"]),
            (credit, advance, net, repaid))

    def test_the_ceiling_boundary(self):
        # At 40,000: 8,400 benchmark less a 4,000 contribution.
        self._assert_lines(_figures(40_000), 4_400, 3_600, 800, 0)
        self._assert_lines(_figures(40_001), 0, 3_600, 0, 3_600)

    def test_the_ceiling_boundary_for_a_joint_return(self):
        # At 56,000: 8,400 less 5,600.
        self._assert_lines(_figures(56_000, status=MFJ),
                           2_800, 3_600, 0, 800)
        self._assert_lines(_figures(56_001, status=MFJ), 0, 3_600, 0, 3_600)

    def test_over_the_ceiling_with_no_advance(self):
        self._assert_lines(_figures(40_001, _block(aptc=0.0)), 0, 0, 0, 0)

    def test_with_the_ceiling_off_the_credit_continues(self):
        self._assert_lines(
            _figures(40_001, credit_income_ceiling_applies=False),
            4_400, 3_600, 800, 0)

    def test_the_monthly_calculation(self):
        # Six months at 700 less a 333 contribution.
        block = _block(covered=6)
        self._assert_lines(_figures(40_000, block), 2_202, 1_800, 402, 0)
        self._assert_lines(_figures(40_001, block), 0, 1_800, 0, 1_800)

    def test_repayment_limited_or_not(self):
        block = _block(aptc=500.0)
        limited = _figures(40_000, block, repayment_limited=True)
        self._assert_lines(limited, 4_400, 6_000, 0, 900)
        self.assertEqual(limited["f8962_line_28"], 900)
        self.assertEqual(limited["f8962_line_29_repayment"], 900)
        full = _figures(40_000, block)
        self._assert_lines(full, 4_400, 6_000, 0, 1_600)
        self.assertEqual(full["f8962_line_27_printed"], 1_600)
        for key in ("f8962_line_28", "f8962_line_29_repayment",
                    "f8962_line_28_printed", "f8962_line_29_printed"):
            with self.subTest(key=key):
                self.assertIsNone(full[key])

    def test_unlimited_repayment_never_reads_the_caps(self):
        # 2026 stores no bands; a missing column would raise if read.
        self._assert_lines(
            _figures(40_000, _block(aptc=500.0), repayment_caps={}),
            4_400, 6_000, 0, 1_600)

    def test_a_denied_credit_leaves_out_the_calculation_lines(self):
        for covered in (12, 6):
            with self.subTest(covered=covered):
                block = _block(covered=covered)
                allowed = _figures(40_000, block)
                denied = _figures(40_001, block)
                self.assertTrue([k for k in allowed if k.startswith(DETAIL)])
                self.assertEqual(
                    [k for k in denied if k.startswith(DETAIL)], [])
                self.assertEqual(denied["f8962_line_5"], 401)
                self.assertEqual(
                    set(allowed) - set(denied),
                    {k for k in allowed if k.startswith(DETAIL)})


class _EndToEnd(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work")

    def _compute(self, wages=40_000, block=None, **scenario):
        return self.orch.compute_federal(_scenario(
            float(wages), 8_000.0, block, year=YEAR, **scenario))

    def _load(self, *, wages=40_000.0, year=YEAR, **answers):
        path = self.tmp / "scenario.yaml"
        path.write_text(yaml.safe_dump({
            "config": {
                "year": year, "filing_status": "single",
                "birthdate": "1990-06-15", "state": "TX",
                **scope_out_attestation_defaults(),
                "prior_year_itemized": False},
            "w2s": [{
                "employer": "Example Employer", "wages": wages,
                "federal_tax_withheld": 8_000.0, "ss_wages": wages,
                "ss_tax_withheld": 0.0, "medicare_wages": wages,
                "medicare_tax_withheld": 0.0}],
            "form_1095a": {
                "months": {m: {"premium": 600.0, "slcsp": 700.0,
                               "aptc": 300.0} for m in MONTHS},
                **answers}}))
        return load_scenario(path)


class WholeReturnTests(_EndToEnd):

    def test_every_advance_dollar_is_repaid(self):
        with _rules():
            for wages, block, change in (
                    (40_000, _block(ptc_no_income_based_enrollment=True), 800),
                    (40_001, _block(), -3_600),
                    (40_000, _block(aptc=500.0,
                                    ptc_no_income_based_enrollment=True),
                     -1_600)):
                with self.subTest(wages=wages, change=change):
                    without = self._compute(wages)
                    with_block = self._compute(wages, block)
                    self.assertGreater(without["overpaid"], 0)
                    self.assertEqual(
                        with_block["overpaid"] - with_block["amount_owed"],
                        without["overpaid"] + change)
                    self.assertEqual(with_block["f8962_repayment"],
                                     max(0, -change))
                    self.assertEqual(with_block["schedule2_tax"],
                                     max(0, -change))

    def test_repayment_can_turn_a_refund_into_a_balance_due(self):
        with _rules():
            without = self._compute(40_001)
            with_block = self._compute(40_001, _block(aptc=600.0))
        self.assertGreater(7_200, without["overpaid"])
        self.assertEqual(with_block["overpaid"], 0)
        self.assertEqual(with_block["amount_owed"],
                         7_200 - without["overpaid"])


class EnrollmentQuestionTests(_EndToEnd):

    def test_unanswered_refuses_from_a_loaded_return(self):
        with _rules(), self.assertRaisesRegex(
                NotImplementedError, f"{ENROLLMENT}.*not answered"):
            self.orch.compute_federal(self._load())

    def test_no_refuses_differently(self):
        with _rules(), self.assertRaises(NotImplementedError) as ctx:
            self.orch.compute_federal(self._load(**{ENROLLMENT: False}))
        message = str(ctx.exception)
        self.assertIn("affected months", message)
        self.assertNotIn("not answered", message)

    def test_yes_computes(self):
        with _rules():
            result = self.orch.compute_federal(
                self._load(**{ENROLLMENT: True}))
        self.assertEqual(result["f8962_net_ptc"], 800)

    def test_not_asked_when_no_credit_is_allowed(self):
        with _rules():
            for answer in (None, False):
                with self.subTest(answer=answer):
                    result = self.orch.compute_federal(self._load(
                        wages=40_001.0, **{ENROLLMENT: answer}))
                    self.assertEqual(result["f8962_repayment"], 3_600)

    def test_asked_when_the_credit_only_offsets_the_advance(self):
        # No net credit, but a credit is still allowed against the advance.
        with _rules(), self.assertRaisesRegex(NotImplementedError,
                                              ENROLLMENT):
            self._compute(40_000, _block(aptc=500.0))


class PovertyLineQuestionTests(_EndToEnd):
    # A 50,000 poverty line puts 40,000 of wages at 80%, clear of the EIC.
    BELOW = {"fpl_48_by_family_size": {1: 50_000}}

    def test_unanswered_refuses_from_a_loaded_return(self):
        with _rules(**self.BELOW), self.assertRaisesRegex(
                NotImplementedError,
                f"{POVERTY}.*not answered.*Form 8962 instructions"):
            self.orch.compute_federal(self._load(**{ENROLLMENT: True}))

    def test_no_refuses_differently(self):
        with _rules(**self.BELOW), self.assertRaises(
                NotImplementedError) as ctx:
            self.orch.compute_federal(self._load(
                **{ENROLLMENT: True, POVERTY: False}))
        self.assertIn(POVERTY, str(ctx.exception))
        self.assertNotIn("not answered", str(ctx.exception))

    def test_yes_computes(self):
        with _rules(**self.BELOW):
            result = self.orch.compute_federal(self._load(
                **{ENROLLMENT: True, POVERTY: True}))
        self.assertEqual(result["f8962_line_5"], 80)
        self.assertGreater(result["f8962_line_24"], 0)

    def _ask(self, magi, **answers):
        with _rules():
            return f8962.compute(
                _block(ptc_no_income_based_enrollment=True, **answers),
                float(magi), YEAR, _params(), filing_status=SINGLE,
                family_size=1)

    def test_the_poverty_line_is_the_boundary(self):
        with self.assertRaisesRegex(NotImplementedError, POVERTY):
            self._ask(9_999)
        self.assertEqual(self._ask(10_000)["f8962_line_5"], 100)

    def test_the_2021_unemployment_rule_is_not_asked(self):
        # Its line 5 is 133 whatever the income, so lowering the first year
        # to 2021 reaches the other 2021 filers only.
        params = _params(2021)
        with mock.patch.object(
                years, "PTC_POVERTY_LINE_QUESTION_FIRST_YEAR", 2021):
            def ask(**fields):
                return f8962.compute(
                    _block(**fields), 5_000.0, 2021, params,
                    filing_status=SINGLE, family_size=1)
            self.assertEqual(
                ask(received_unemployment_2021=True)["f8962_line_5"], 133)
            with self.assertRaisesRegex(NotImplementedError, POVERTY):
                ask()


class EarlierYearsAreNotAskedTests(_EndToEnd):

    def test_a_2025_return_below_the_poverty_line_still_computes(self):
        # The existing gap stays open for earlier years (issue 51).
        self.assertEqual(years.PTC_ENROLLMENT_QUESTION_FIRST_YEAR, 2026)
        self.assertEqual(years.PTC_POVERTY_LINE_QUESTION_FIRST_YEAR, 2026)
        result = f8962.compute(_block(), 9_000.0, 2025, load(2025),
                               filing_status=SINGLE, family_size=1)
        self.assertLess(result["f8962_line_5"], 100)
        self.assertGreater(result["f8962_line_24"], 0)

    def test_an_answer_refuses_at_load_before_its_first_year(self):
        for key in (ENROLLMENT, POVERTY):
            for answer in (True, False):
                with self.subTest(key=key, answer=answer):
                    with self.assertRaisesRegex(ValueError, f"{key}.*2026"):
                        self._load(**{key: answer})

    def test_a_null_answer_loads(self):
        block = self._load(**{ENROLLMENT: None, POVERTY: None}).form_1095a
        self.assertIsNone(block.ptc_no_income_based_enrollment)
        self.assertIsNone(block.ptc_below_poverty_line_exception_met)

    def test_a_quoted_answer_refuses(self):
        for key in (ENROLLMENT, POVERTY):
            with self.subTest(key=key), _rules():
                with self.assertRaisesRegex(ValueError, f"{key}.*true"):
                    self._load(**{key: "true"})


class SelfEmployedHealthProbeTests(_EndToEnd):
    """The Schedule 1 line 17 check tries Form 8962 at an income the filer
    does not have. It must not ask questions about that income."""

    def _with_health_deduction(self, block):
        scenario = _scenario(40_000.0, 8_000.0, block, year=YEAR)
        scenario.config.self_employed_health_insurance_deduction = 1_000.0
        return self.orch.compute_federal(scenario)

    def test_the_poverty_question_is_not_asked(self):
        # Premiums of 36,000 put the trial income near 4,000, under the
        # 10,000 line. With no benchmark plan there is no credit at any income.
        with _rules():
            result = self._with_health_deduction(
                _block(premium=3_000.0, slcsp=0.0, aptc=0.0))
        self.assertEqual(result["sch_1_line_17_se_health"], 1_000)

    def test_the_enrollment_question_is_not_asked(self):
        # Over the ceiling as filed, under it at the trial income: the filer
        # gets the circularity refusal, not a question.
        with _rules(), self.assertRaisesRegex(NotImplementedError,
                                              "circularly dependent"):
            scenario = _scenario(42_000.0, 8_000.0, _block(), year=YEAR)
            scenario.config.self_employed_health_insurance_deduction = 1_000.0
            self.orch.compute_federal(scenario)


if __name__ == "__main__":
    unittest.main()
