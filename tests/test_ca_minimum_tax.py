"""A California return that would owe the alternative minimum tax is refused.

Every return below was worked by hand from that year's Schedule P (540), its
instructions and the official tax table before the code ran.
"""

import contextlib
import dataclasses
import io
import unittest

from tenforty import __main__, ca_minimum_tax
from tenforty.models import FilingStatus, Form1099INT, ItemizedDeductions
from tenforty.orchestrator import _ca540_to_yaml_dict
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import emit_ca, make_ca_scenario

EMPLOYEE = "2-misc-itemized-deductions-suspended-federally-tcja-ca"
OPERATING_LOSS = "federal-nol-carryover-ca-nol-carryover-differs-in"


def filer(year, wages, status=FilingStatus.SINGLE, **amounts):
    base = make_ca_scenario(year, status, state_tax_withheld=0.0)
    w2 = dataclasses.replace(
        base.w2s[0], wages=wages, state_wages=wages, ss_wages=wages,
        medicare_wages=wages)
    return dataclasses.replace(
        base, w2s=[w2], itemized_deductions=ItemizedDeductions(**amounts)
        if amounts else None)


def near_the_line(employee_expenses):
    """2024 single, wages 170,000, property tax 4,500. Schedule P line 21 is
    170,000 whatever the deductions: 79,952 x 7% = 5,596.64, so 5,597.
    Schedule CA line 24 is 3,400."""
    return (filer(2024, 170_000.0, property_tax=4_500.0),
            {"divergences": [{"id": EMPLOYEE, "amount": employee_expenses}]})


class MinimumTaxOwedTests(unittest.TestCase):
    def test_one_dollar_decides_it(self):
        # Deductions 72,649: taxable income 97,351, regular tax 5,601.
        scenario, ca540 = near_the_line(71_549.0)
        results, _ = emit_ca(scenario, ca540=ca540)
        self.assertEqual(results["f540_taxable_income"], 97_351)
        lines = results["sch_p_540"]
        self.assertEqual(
            [lines[n] for n in ("3", "5", "21", "24", "25", "26")],
            [4_500, 68_149, 170_000, 5_597, 5_601, 0])

        # A dollar more: taxable income 97,350, regular tax 5,591.
        scenario, ca540 = near_the_line(71_550.0)
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(scenario, ca540=ca540)
        message = str(caught.exception)
        for text in ("$6", "$5,597", "$5,591", "Schedule P (540)",
                     "property taxes, $4,500",
                     "miscellaneous deductions, $68,150",
                     "The federal return is not affected"):
            self.assertIn(text, message)
        self.assertNotIn("home equity", message)

    def test_standard_deduction_goes_ahead(self):
        # 2025: 300,000 - 92,749 = 207,251; 14,507.57.
        results, _ = emit_ca(filer(2025, 300_000.0))
        self.assertEqual(results["sch_p_540"]["1"], 5_706)
        self.assertEqual(results["sch_p_540"]["24"], 14_508)
        self.assertEqual(results["sch_p_540"]["26"], 0)

    def test_an_operating_loss_that_alone_makes_it_owed_says_so(self):
        # 2023 single, wages 200,000, loss 100,000. Taxable income 94,637.
        # Line 21 is 200,000: 112,829 x 7% = 7,898.03. Without the loss
        # added back, 12,829 x 7% = 898.
        ca540 = {"divergences": [{"id": OPERATING_LOSS, "amount": 100_000.0}]}
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(filer(2023, 200_000.0), ca540=ca540)
        message = str(caught.exception)
        self.assertIn("operating loss, $100,000", message)
        self.assertIn("line 20", message)
        self.assertIn("$7,898", message)

    def test_an_operating_loss_that_does_not_decide_it_is_not_blamed(self):
        scenario, ca540 = near_the_line(120_000.0)
        ca540["divergences"].append({"id": OPERATING_LOSS, "amount": 1_000.0})
        with self.assertRaises(NotImplementedError) as caught:
            emit_ca(scenario, ca540=ca540)
        self.assertNotIn("line 20", str(caught.exception))


class ChildExemptionTests(unittest.TestCase):
    """2025 single, wages 40,000, interest 60,000, and employee expenses of
    42,000 (40,000 after 2% of AGI). Line 21 is 100,000. With the usual
    exemption of 92,749, 7,251 x 7% = 507.57. A child's is 40,000 + 9,750 =
    49,750: 50,250 x 7% = 3,517.50, so 3,518. Regular tax on 60,000 is 2,184."""

    PARENTS, STUDENT, SUPPORT = (
        "both_parents_deceased", "full_time_student",
        "earned_over_half_of_support")

    def run_child(self, born, interest=60_000.0,
                  expenses=42_000.0, **answers):
        base = filer(2025, 40_000.0)
        return emit_ca(dataclasses.replace(
            base, config=dataclasses.replace(base.config, birthdate=born),
            form1099_int=[Form1099INT(payer="Bank", interest=interest)]),
            ca540={**answers, "divergences": [
                {"id": EMPLOYEE, "amount": expenses}]})[0]

    def refused(self, born, **answers):
        with self.assertRaises(NotImplementedError) as caught:
            self.run_child(born, **answers)
        return str(caught.exception)

    def test_each_condition(self):
        no, yes = False, True
        for name, born, answers in (
                ("under 18", "2009-06-01", {self.PARENTS: no}),
                ("18", "2007-06-01", {self.PARENTS: no, self.SUPPORT: no}),
                ("18, by the January 1 rule", "2008-01-01",
                 {self.PARENTS: no, self.SUPPORT: no}),
                ("student", "2002-01-02", {
                    self.PARENTS: no, self.SUPPORT: no, self.STUDENT: yes})):
            with self.subTest(limited=name):
                message = self.refused(born, **answers)
                for text in ("$1,334", "$3,518", "$2,184", "$49,750"):
                    self.assertIn(text, message)
        for name, born, answers in (
                ("parents deceased", "2009-06-01", {self.PARENTS: yes}),
                ("18, own support", "2007-06-01", {self.SUPPORT: yes}),
                ("not a student", "2007-01-01", {self.STUDENT: no}),
                ("24, by the January 1 rule", "2002-01-01", {})):
            with self.subTest(not_limited=name):
                lines = self.run_child(born, **answers)["sch_p_540"]
                self.assertEqual((lines["22"], lines["26"]), (92_749, 0))

    def test_only_a_needed_answer_is_asked_for(self):
        for born, missing in (
                ("2009-06-01", {self.PARENTS}),
                ("2007-06-01", {self.PARENTS, self.SUPPORT}),
                ("2005-06-01", {self.PARENTS, self.SUPPORT, self.STUDENT})):
            with self.subTest(born=born):
                message = self.refused(born)
                self.assertEqual(missing, {
                    f for f in (self.PARENTS, self.SUPPORT, self.STUDENT)
                    if f"ca540.{f}" in message})
        # Partly answered: only the rest is asked for.
        message = self.refused(
            "2005-06-01", **{self.PARENTS: False, self.STUDENT: True})
        self.assertIn(self.SUPPORT, message)
        self.assertNotIn(self.STUDENT, message)

    def test_unanswered_is_fine_when_it_does_not_decide_the_tax(self):
        # Line 21 is 49,000, under 49,750.
        lines = self.run_child("2009-06-01", interest=9_000.0)["sch_p_540"]
        self.assertEqual((lines["22"], lines["26"]), (49_750, 0))

    def test_the_loader_and_the_saved_copy_keep_the_answers(self):
        answers = {self.PARENTS: False, self.STUDENT: True, self.SUPPORT: False}
        loaded = _load_ca540(answers, 2025)
        self.assertEqual(answers, {k: _ca540_to_yaml_dict(loaded)[k]
                                   for k in answers})
        for name in answers:
            with self.subTest(field=name), self.assertRaisesRegex(
                    ValueError, f"ca540.{name} must be true or false"):
                _load_ca540({name: "no"}, 2025)

    def test_a_joint_return_keeps_the_full_exemption(self):
        base = filer(2025, 40_000.0, FilingStatus.MARRIED_FILING_JOINTLY)
        config = dataclasses.replace(
            base.config, birthdate="2004-06-01", spouse_birthdate="2004-06-01",
            spouse_first_name="Pat", spouse_last_name="Filer",
            spouse_ssn="000-00-0002")
        lines = emit_ca(dataclasses.replace(
            base, config=config,
            form1099_int=[Form1099INT(payer="Bank", interest=110_000.0)]))[0][
                "sch_p_540"]
        self.assertEqual(lines["22"], 123_667)


HOME_EQUITY = "100k-hel-interest-suspended-federally-unless-used-for"


def home_equity(wages):
    """2025 single. Property tax 6,000, home loan interest 5,000 and home
    equity interest 1,200: deductions 12,200, of which Schedule P adds back
    7,200. So line 21 is wages less 5,000. The exemption is 92,749."""
    return (filer(2025, wages, property_tax=6_000.0, mortgage_interest=5_000.0),
            {"divergences": [{"id": HOME_EQUITY, "amount": 1_200.0}]})


class SchedulePRequiredTests(unittest.TestCase):
    """No tax is owed, but the schedule must be attached."""

    def notes(self, scenario, ca540):
        return ca_minimum_tax.notes(emit_ca(scenario, ca540=ca540)[0])

    def test_one_dollar_decides_it(self):
        self.assertEqual(self.notes(*home_equity(97_749.0)), [])
        [note] = self.notes(*home_equity(97_750.0))
        # Taxable income 85,550; line 24 is 1 x 7%, so 0.
        for text in ("Schedule P (540)", "attach", "home equity interest",
                     "Line 3: 6,000", "Line 4: 1,200", "Line 14: 7,200",
                     "Line 15: 85,550", "Line 19: 92,750", "Line 21: 92,750",
                     "Line 22: 92,749", "Line 23: 1", "Line 25: 4,390"):
            self.assertIn(text, note)
        for absent in ("Line 1:", "Line 5:", "Line 26:", "under 24"):
            self.assertNotIn(absent, note)

    def test_no_adjustment_needs_no_schedule(self):
        # Line 21 is 100,000, over the exemption, with nothing on line 4.
        self.assertEqual(self.notes(filer(2025, 100_000.0), {}), [])

    def test_a_filer_under_24_is_told_which_exemption_was_used(self):
        # Wages 40,000 and interest 27,000: line 21 is 62,000. A child's
        # exemption is 49,750, and 12,250 x 7% = 857.50.
        scenario, ca540 = home_equity(40_000.0)
        young = dataclasses.replace(
            scenario, form1099_int=[Form1099INT(payer="Bank", interest=27_000.0)],
            config=dataclasses.replace(
                scenario.config, birthdate="2004-06-01"))
        [note] = self.notes(young, ca540)
        for text in ("Line 22: 49,750", "Line 24: 858", "lower exemption",
                     "ca540.full_time_student"):
            self.assertIn(text, note)
        [note] = self.notes(young, {
            **ca540, "full_time_student": True, "both_parents_deceased": False,
            "earned_over_half_of_support": False})
        self.assertIn("lower exemption", note)
        self.assertNotIn("ca540.", note)
        self.assertEqual(
            self.notes(young, {**ca540, "full_time_student": False}), [])

    def test_the_california_command_prints_it(self):
        for wages, printed in ((97_749.0, False), (97_750.0, True)):
            with self.subTest(wages=wages):
                scenario, ca540 = home_equity(wages)
                results, _ = emit_ca(scenario, ca540=ca540)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    __main__._print_california_notes(results)
                self.assertEqual("Schedule P (540)" in out.getvalue(), printed)


if __name__ == "__main__":
    unittest.main()
