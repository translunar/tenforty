"""Profit from land, or from property rented to the filer's own business.

It may not count as passive income (Form 8582 instructions, "Recharacterization
of Passive Income"), and then it cannot absorb a passive loss. tenforty does not
work that out, so such a return refuses.
"""
import unittest

from tests.passive_returns import (
    LIMITED, YEARS, PassiveCase, k1, passive, rental,
)

_LAND, _SELF_RENTAL = 5, 7


def _odd(net, kind=_SELF_RENTAL, name="Workshop"):
    return rental(name, net, property_type=kind)


class RefusalTests(PassiveCase):
    def _refuses(self, scenario, *named):
        message = self.refusal(scenario)
        for words in (*named, "may not count as passive",
                      "Recharacterization of Passive Income"):
            self.assertIn(words, message)
        self.assertNotIn(LIMITED, message)
        return message

    def test_a_profit_beside_another_rentals_loss(self):
        for year in YEARS:
            for kind, words in ((_LAND, "type 5, land"),
                                (_SELF_RENTAL, "type 7, self-rental")):
                with self.subTest(year=year, kind=kind):
                    message = self._refuses(passive(
                        rental(net=-10_000), _odd(10_000, kind), year=year),
                        "rental_properties[1]", words)
                    self.assertNotIn("rental_properties[0]", message)

    def test_a_profit_beside_a_k1_loss(self):
        # The second K-1's rental loss is hidden in its row's net income, and
        # the third's only loss is from an earlier year.
        for loss in ({"ordinary_business_income": -500.0},
                     {"net_rental_real_estate": -500.0, "royalties": 900.0},
                     {"prior_year_passive_loss_carryforward": 500.0}):
            with self.subTest(loss):
                self._refuses(passive(_odd(10_000), k1s=[k1(**loss)]),
                              "rental_properties[0]")

    def test_every_such_rental_is_named(self):
        message = self._refuses(passive(
            _odd(1_000), rental(net=-500), _odd(1, _LAND, "Field")))
        self.assertIn("rental_properties[0]", message)
        self.assertIn("rental_properties[2]", message)

    def test_a_profit_with_no_passive_loss_computes(self):
        for year in YEARS:
            for kind in (_LAND, _SELF_RENTAL):
                with self.subTest(year=year, kind=kind):
                    self.assertEqual(self.agi(passive(
                        _odd(10_000, kind), rental(net=2_000), year=year,
                        k1s=[k1("Own LLC", materially=True,
                                ordinary_business_income=-3_000.0)])),
                        71_000)

    def test_a_loss_on_one_is_treated_as_before(self):
        for kind in (_LAND, _SELF_RENTAL):
            with self.subTest(kind):
                self.assertEqual(self.agi(passive(
                    _odd(-2_000, kind), rental(net=1_000))), 61_000)

    def test_other_kinds_of_rental_are_unchanged(self):
        for kind in (1, 2, 3, 4, 6, 8):
            with self.subTest(kind):
                self.assertEqual(self.agi(passive(
                    _odd(10_000, kind), rental(net=-10_000))), 62_000)


if __name__ == "__main__":
    unittest.main()
