"""A K-1 that states both material participation and a rental amount.

Rental real estate is passive however much the filer takes part (26 U.S.C.
469(c)(2) and (c)(4)). The exception, for a real estate professional, is not
modeled. For any other rental, tenforty cannot tell whether the limit applies.
"""
import unittest

from tests.passive_returns import YEARS, PassiveCase, k1, passive, rental

_BOXES = ("net_rental_real_estate", "other_net_rental")


def _both(box, amount, name="Building LP", **more):
    return k1(name, materially=True, **{box: amount}, **more)


class RefusalTests(PassiveCase):
    def test_a_loss_or_income_refuses_in_every_year(self):
        for year in YEARS:
            for box in _BOXES:
                for amount in (-40_000.0, 40_000.0, 0.25):
                    with self.subTest(year=year, box=box, amount=amount):
                        message = self.refusal(passive(
                            k1s=[_both(box, amount)], year=year))
                        for words in ("schedule_k1s[0] (Building LP)", box,
                                      "material_participation",
                                      "Do not change either answer"):
                            self.assertIn(words, message)

    def test_each_box_gives_its_own_reason(self):
        real_estate = self.refusal(passive(k1s=[_both(_BOXES[0], -5.0)]))
        for words in ("469(c)(2)", "469(c)(7)", "real estate professional"):
            self.assertIn(words, real_estate)
        other = self.refusal(passive(k1s=[_both(_BOXES[1], -5.0)]))
        self.assertIn("cannot tell whether the passive loss limit", other)
        self.assertNotIn("469(c)", other)

    def test_every_such_k1_is_named_and_no_other(self):
        for box in _BOXES:
            with self.subTest(box):
                message = self.refusal(passive(k1s=[
                    k1("Trading LP", materially=True,
                       ordinary_business_income=6_000.0),
                    _both(box, -1.0, "Second LP"),
                    k1("Third LP", net_rental_real_estate=2_000.0),
                    _both(box, 5.0, "Fourth LP",
                          ordinary_business_income=9.0)]))
                self.assertIn("schedule_k1s[1] (Second LP)", message)
                self.assertIn("schedule_k1s[3] (Fourth LP)", message)
                for other in ("Trading LP", "Third LP", "[0]", "[2]"):
                    self.assertNotIn(other, message)

    def test_either_one_alone_computes(self):
        for year in YEARS:
            with self.subTest(year):
                self.assertEqual(self.agi(passive(
                    rental(net=2_000), year=year, k1s=[
                        k1("Trading LP", materially=True,
                           ordinary_business_income=6_000.0),
                        k1("Building LP", net_rental_real_estate=1_000.0,
                           other_net_rental=500.0)])), 71_500)


if __name__ == "__main__":
    unittest.main()
