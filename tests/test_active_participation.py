"""Whether the filer actively participated in rental real estate.

Form 8582's special allowance covers only rental real estate with active
participation (26 U.S.C. 469(i)). Any other passive loss gets no allowance.
"""
import unittest

from tenforty.attestations import enforce_scoped_refusals
from tests.passive_returns import (
    LIMITED, YEARS, PassiveCase, k1, passive, rental,
)


def _building(answer, amount=-2_000.0, name="Building LP", **more):
    return k1(name, net_rental_real_estate=amount,
              actively_participated=answer, **more)


def _house(answer, net=-2_000, name="Rental One"):
    return rental(name, net, actively_participated=answer)


# The same made-up loss as a rental of the filer's own, and through a K-1.
_KINDS = {
    "rental": (lambda answer, **k: passive(_house(answer), **k),
               "rental_properties[0].actively_participated"),
    "K-1": (lambda answer, **k: passive(k1s=[_building(answer)], **k),
            "schedule_k1s[0].actively_participated"),
}


_EVERY = [(year, kind) for year in YEARS for kind in _KINDS]


class ComputeTests(PassiveCase):
    def test_yes_gets_the_allowance(self):
        for year, kind in _EVERY:
            with self.subTest(year=year, kind=kind):
                build, _ = _KINDS[kind]
                self.assertEqual(self.agi(build(True, year=year)), 60_000)

    def test_no_gets_none_so_the_loss_is_limited(self):
        for year, kind in _EVERY:
            with self.subTest(year=year, kind=kind):
                build, _ = _KINDS[kind]
                message = self.refusal(build(False, year=year))
                self.assertIn(LIMITED, message)
                self.assertIn("2,000 of passive loss is not allowed", message)

    def test_unanswered_refuses_by_name_before_any_figure(self):
        for year, kind in _EVERY:
            with self.subTest(year=year, kind=kind):
                build, name = _KINDS[kind]
                message = self.refusal(build(None, year=year))
                for words in (name, "469(i)(6)", "10 percent", "spouse",
                              "limited partner", "management decisions"):
                    self.assertIn(words, message)
                self.assertNotIn(LIMITED, message)

    def test_only_the_unanswered_are_named(self):
        message = self.refusal(passive(
            _house(True), _house(None, name="Rental Two"),
            k1s=[_building(False), _building(None, name="Second LP")]))
        self.assertIn("rental_properties[1].", message)
        self.assertIn("schedule_k1s[1].", message)
        self.assertNotIn("rental_properties[0].", message)
        self.assertNotIn("schedule_k1s[0].", message)

    def test_a_loss_limited_whatever_the_answer_is_not_asked_about(self):
        # Income too high for any allowance; and a prior-year loss.
        for scenario in (
                passive(_house(None), wages=200_000.0),
                passive(k1s=[_building(
                    None, prior_year_passive_loss_carryforward=500.0)])):
            message = self.refusal(scenario)
            self.assertIn(LIMITED, message)
            self.assertNotIn("actively_participated", message)

    def test_an_answer_that_cannot_change_the_tax_still_computes(self):
        for scenario in (
                # All losses are covered by passive income.
                passive(_house(None),
                        k1s=[k1(ordinary_business_income=6_000.0)]),
                # Whichever list the profitable one is on, 7,000 is allowed.
                passive(_house(True, -10_000),
                        _house(None, 3_000, "Rental Two"))):
            self.orch.compute_federal(scenario)

    def test_income_that_reduces_the_loss_can_matter(self):
        # The loss is covered only if it may use the allowance.
        message = self.refusal(passive(
            _house(True, 3_000), _house(None, -10_000, "Rental Two")))
        self.assertIn("rental_properties[1].", message)

    def test_only_active_rentals_use_the_allowance(self):
        # A 6,000 business loss is not covered by the 25,000 allowance, but
        # is by a rental's income.
        trading = k1(ordinary_business_income=-6_000.0)
        self.assertIn("6,000 of passive loss is not allowed", self.refusal(
            passive(_house(True), k1s=[trading])))
        self.assertEqual(self.agi(passive(
            _house(True, 8_000), k1s=[trading])), 64_000)


class LoadTests(unittest.TestCase):
    def test_an_unusable_answer_refuses(self):
        for answer in ("true", 1, 0, "limited partner"):
            for kind, (build, name) in _KINDS.items():
                with self.subTest(kind=kind, answer=answer):
                    with self.assertRaises(ValueError) as caught:
                        enforce_scoped_refusals(build(answer), "load")
                    self.assertIn(name, str(caught.exception))


class PrintTests(PassiveCase):
    def test_an_answer_that_only_picks_the_list_is_asked_at_print(self):
        for year in YEARS:
            with self.subTest(year), self.assertRaisesRegex(
                    NotImplementedError,
                    r"cannot be printed.*rental_properties\[0\]\.actively"):
                self.orch.run_full_return(
                    passive(_house(None), year=year,
                            k1s=[k1(ordinary_business_income=6_000.0)]),
                    self.tmp / "out")
            self.assertFalse((self.tmp / "out").exists())

    def test_a_return_without_form_8582_is_not_asked(self):
        _, emitted = self.orch.run_full_return(
            passive(_house(None, 4_000)), self.tmp / "out")
        self.assertIn("sch_e", emitted)
        self.assertNotIn("f8582", emitted)


if __name__ == "__main__":
    unittest.main()
