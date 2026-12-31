"""Whether a rental is nonpassive because the filer is a real estate
professional who materially participated in it.

tenforty does not model that rule: "true" refuses. Without an answer, a return
refuses before any figure when "true" could change the tax, and otherwise only
when it would print Form 8582.
"""
import unittest

from tenforty.attestations import enforce_scoped_refusals
from tests.passive_returns import (
    LIMITED as _LIMITED, YEARS, PassiveCase, k1, passive as _passive, rental,
)

_FIELD = "materially_participated_as_real_estate_professional"


def _house(net, answer=None, name="Rental One", **more):
    return rental(name, net, **{
        "actively_participated": True, _FIELD: answer, **more})


def _trading(net):
    return k1("Trading LP", ordinary_business_income=net)


def _asks(n):
    return f"rental_properties[{n}].{_FIELD}"


class ComputeTests(PassiveCase):
    def test_unanswered_refuses_when_the_income_covers_a_loss(self):
        for year in YEARS:
            with self.subTest(year):
                message = self.refusal(_passive(
                    _house(10_000), k1s=[_trading(-6_000.0)], year=year))
                for words in (_asks(0), "469(c)(7)", "750 hours",
                              "one spouse must meet both",
                              "more than 5 percent of the employer"):
                    self.assertIn(words, message)
                self.assertNotRegex(message, _LIMITED)

    def test_no_computes(self):
        for year in YEARS:
            with self.subTest(year):
                self.assertEqual(self.agi(_passive(
                    _house(10_000, False), k1s=[_trading(-6_000.0)],
                    year=year)), 66_000)

    def test_yes_refuses_even_without_a_loss(self):
        message = self.refusal(_passive(
            _house(4_000, False), _house(4_000, True, "Rental Two")))
        self.assertIn(_asks(1), message)
        self.assertNotIn(_asks(0), message)
        self.assertIn("does not model", message)
        self.assertIn("Do not change", message)

    def test_only_a_rental_whose_answer_matters_is_named(self):
        # 24,000 of net loss is within the allowance; 34,000 is not.
        message = self.refusal(_passive(
            _house(-34_000), _house(10_000, name="Rental Two")))
        self.assertIn(_asks(1), message)
        self.assertNotIn(_asks(0), message)

    def test_a_loss_beside_the_rental_that_matters_is_not_named(self):
        message = self.refusal(_passive(
            _house(10_000), _house(-1_000, name="Rental Two"),
            k1s=[_trading(-6_000.0)]))
        self.assertIn(_asks(0), message)
        self.assertNotIn(_asks(1), message)

    def test_two_rentals_that_matter_only_together(self):
        # Without either one's income the loss is 21,000; without both, 29,000.
        message = self.refusal(_passive(
            _house(-29_000), _house(8_000, name="Rental Two"),
            _house(8_000, name="Rental Three")))
        self.assertIn(_asks(1), message)
        self.assertIn(_asks(2), message)
        self.assertNotIn(_asks(0), message)

    def test_modified_agi_moves_with_the_answer(self):
        # Taking the income out raises Form 8582's modified AGI, which cuts
        # the allowance below the 21,000 loss only at the higher wages.
        def scenario(wages):
            return _passive(_house(20_000),
                            _house(-21_000, name="Rental Two"), wages=wages)
        self.orch.compute_federal(scenario(62_000.0))
        self.assertIn(_asks(0), self.refusal(scenario(95_000.0)))

    def test_an_answer_that_cannot_change_the_tax_still_computes(self):
        for scenario, agi in (
                (_passive(_house(4_000)), 66_000),
                (_passive(_house(-10_000)), 52_000),
                (_passive(_house(3_000),
                          _house(-10_000, name="Rental Two")), 55_000),
                # Other passive income covers the loss without the rental.
                (_passive(_house(10_000), k1s=[
                    _trading(-6_000.0), _trading(6_000.0)]), 72_000)):
            with self.subTest(agi=agi):
                self.assertEqual(
                    self.orch.compute_federal(scenario)["agi"], agi)

    def test_a_loss_limited_either_way_is_not_asked_about(self):
        for scenario in (
                _passive(_house(3_000), k1s=[_trading(-10_000.0)]),
                # Within the limits only if the large loss alone were "yes".
                _passive(_house(-30_000), _house(3_000, name="Rental Two"),
                         k1s=[_trading(-2_000.0)]),
                _passive(_house(10_000), k1s=[k1(
                    "Trading LP", ordinary_business_income=-6_000.0,
                    prior_year_passive_loss_carryforward=500.0)])):
            message = self.refusal(scenario)
            self.assertRegex(message, _LIMITED)
            self.assertNotIn(_FIELD, message)


class FormTests(PassiveCase):
    def test_it_is_asked_before_form_8582_prints(self):
        with self.assertRaises(NotImplementedError) as caught:
            self.orch.run_full_return(
                _passive(_house(-10_000)), self.tmp / "out")
        self.assertIn("cannot be printed", str(caught.exception))
        self.assertIn(_asks(0), str(caught.exception))
        self.assertFalse((self.tmp / "out").exists())

    def test_answered_no_it_prints(self):
        _, emitted = self.orch.run_full_return(
            _passive(_house(-10_000, False)), self.tmp / "out")
        self.assertIn("f8582", emitted)

    def test_one_profitable_rental_is_not_asked(self):
        _, emitted = self.orch.run_full_return(
            _passive(_house(4_000, actively_participated=None)),
            self.tmp / "out")
        self.assertIn("sch_e", emitted)
        self.assertNotIn("f8582", emitted)


class LoadTests(PassiveCase):
    def test_an_unusable_answer_refuses(self):
        for answer in ("true", 1, 0):
            with self.subTest(answer), self.assertRaises(ValueError) as caught:
                enforce_scoped_refusals(
                    _passive(_house(4_000, answer)), "load")
            self.assertIn(_asks(0), str(caught.exception))


if __name__ == "__main__":
    unittest.main()
