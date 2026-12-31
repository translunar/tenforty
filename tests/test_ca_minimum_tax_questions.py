"""The questions about California's alternative minimum tax that tenforty
can't answer from the return itself (Schedule P (540) lines 7 to 13).
"""

import dataclasses
import re
import unittest
from datetime import date

from tenforty.attestations import _ATTESTATIONS
from tenforty.models import CA540Return
from tenforty.orchestrator import _ca540_to_yaml_dict
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import CA_YEARS, emit_ca, make_ca_scenario
from tests.test_ca_depreciation_line import BUSINESS, K1, RENTAL
from tests.test_ca_minimum_tax_depreciation import asset, business, rental

ITEMS, TYPED, UNDER = (
    "other_minimum_tax_items", "typed_depreciation_old_or_accelerated",
    "business_receipts_under_limit")
INVESTMENT = "investment-interest-form-4952-ftb-3526-ca-amount-may"
K1_ROW = "federal-k-1-items-differ-from-ca-k-1-ca-k-1-required"
TYPED_IN = {"depreciation": 900.0,
            "acknowledges_depreciation_stated_outside_macrs": True}


class QuestionTests(unittest.TestCase):
    def run_it(self, year=2024, divergences=(), reviewed=(), income=None,
               **answers):
        base = make_ca_scenario(year)
        return emit_ca(dataclasses.replace(
            base, **(income or {}), acknowledges_no_listed_property=True,
            config=dataclasses.replace(
                base.config, digital_assets=False,
                acknowledges_unlimited_at_risk=True,
                basis_tracked_externally=True,
                acknowledges_no_k1_credits=True)), ca540={
                    "divergences": list(divergences),
                    "reviewed": list(reviewed), ITEMS: None, TYPED: None,
                    **answers})[0]

    def refused(self, **kwargs):
        with self.assertRaises(NotImplementedError) as caught:
            self.run_it(**kwargs)
        message = str(caught.exception)
        self.assertIn("The federal return is not affected", message)
        return message

    def test_who_is_asked_about_other_items(self):
        for year in CA_YEARS:
            for name, given in (
                    ("K-1", {"income": K1, "reviewed": [K1_ROW]}),
                    ("business", {"income": BUSINESS}),
                    ("rental", {"income": RENTAL}),
                    ("investment interest", {"divergences": [
                        {"id": INVESTMENT, "amount": 100.0,
                         "direction": "add"}]})):
                with self.subTest(year=year, name=name):
                    self.assertIn(f"`ca540.{ITEMS}`",
                                  self.refused(year=year, **given))
                    self.run_it(year=year, **given, **{ITEMS: False})
            with self.subTest(year=year, name="wages only"):
                self.run_it(year=year)

    def test_yes_refuses(self):
        message = self.refused(income=RENTAL, **{ITEMS: True})
        self.assertIn("Schedule P (540)", message)
        self.assertIn("can't be prepared here", self.refused(income=RENTAL))
        # Even on a return that would not have been asked.
        self.refused(**{ITEMS: True})

    def test_an_ordinary_small_business_can_answer(self):
        message = self.refused(income=BUSINESS)
        for text in ("less than $1,000,000", "small business", "stock option",
                     "K-1"):
            self.assertIn(text, message)
        first_rule = message.index("small business")
        self.assertLess(first_rule, message.index("stock option"))

    def test_the_attestation_lists_the_same_items(self):
        attestation, = [a for a in _ATTESTATIONS
                        if a.field == "acknowledges_no_ca_amt_preferences"]
        asked = self.refused(income=RENTAL)
        listed = re.findall(r"^ +- .*$", attestation.load_error, re.M)
        self.assertGreater(len(listed), 6)
        for line in listed:
            self.assertIn(line.strip(), asked)
        self.assertNotIn("bond", attestation.load_error)

    def test_typed_in_depreciation(self):
        typed_rental = {"income": {"rental_properties": [
            rental(**TYPED_IN)]}, ITEMS: False}
        message = self.refused(**typed_rental)
        self.assertIn(f"`ca540.{TYPED}`", message)
        self.assertIn("1999", message)
        self.assertNotIn(f"`ca540.{ITEMS}`", message)
        self.assertNotIn("can't be prepared here", message)
        # The total is 900: either answer goes ahead.
        for answer, line_11 in ((True, 900), (False, 0)):
            lines = self.run_it(**typed_rental, **{TYPED: answer})["sch_p_540"]
            self.assertEqual(lines["11"], line_11)

    def test_no_typed_in_total_is_not_asked(self):
        for item in (rental(), rental(asset("15-year", date(2024, 3, 1)))):
            self.run_it(income={"rental_properties": [item]}, **{ITEMS: False})

    def test_a_confirmed_exclusion_covers_a_business_and_not_a_rental(self):
        owner = {"schedule_c_businesses": [business(**TYPED_IN)]}
        self.assertIn(TYPED, self.refused(income=owner, **{ITEMS: False}))
        self.assertIn(TYPED, self.refused(
            income=owner, **{ITEMS: False, UNDER: False}))
        for answer in ({}, {TYPED: True}):
            self.run_it(income=owner, **{ITEMS: False, UNDER: True}, **answer)
        self.assertIn(TYPED, self.refused(income={
            **owner, "rental_properties": [rental(**TYPED_IN)]},
            **{ITEMS: False, UNDER: True}))

    def test_both_questions_are_asked_at_once(self):
        message = self.refused(
            income={"rental_properties": [rental(**TYPED_IN)]})
        self.assertIn(f"`ca540.{ITEMS}`", message)
        self.assertIn(f"`ca540.{TYPED}`", message)

    def test_the_loader_and_the_saved_copy_keep_the_answers(self):
        answers = {ITEMS: False, TYPED: True}
        saved = _ca540_to_yaml_dict(_load_ca540(answers, 2025))
        self.assertEqual(answers, {name: saved[name] for name in answers})
        self.assertIsNone(CA540Return().other_minimum_tax_items)


if __name__ == "__main__":
    unittest.main()
