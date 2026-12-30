import unittest
from decimal import Decimal

from tenforty.rounding import irs_round, round4, round5


class IrsRoundTests(unittest.TestCase):
    def test_below_half_rounds_down(self):
        self.assertEqual(irs_round(20.49), 20)
        self.assertEqual(irs_round(20.01), 20)

    def test_half_rounds_up(self):
        self.assertEqual(irs_round(20.50), 21)
        self.assertEqual(irs_round(21.50), 22)
        self.assertEqual(irs_round(0.5), 1)
        self.assertEqual(irs_round(1.5), 2)

    def test_above_half_rounds_up(self):
        self.assertEqual(irs_round(20.99), 21)
        self.assertEqual(irs_round(20.51), 21)

    def test_whole_numbers_pass_through(self):
        self.assertEqual(irs_round(20), 20)
        self.assertEqual(irs_round(0), 0)

    def test_negative_half_rounds_away_from_zero(self):
        # IRS rule for negatives is uncommon (1040 amounts are usually non-negative),
        # but keep "half away from zero" symmetry so callers can rely on it.
        self.assertEqual(irs_round(-20.5), -21)
        self.assertEqual(irs_round(-20.49), -20)

    def test_accepts_int_input(self):
        self.assertEqual(irs_round(15000), 15000)

    def test_binary_noise_under_a_half_dollar_rounds_up(self):
        # Exactly 897.50 and 112.50; as floats, a hair under each.
        for amount, want in ((sum((1.93, 515.18, 380.39)), 898),
                             (12_500 * 0.009, 113)):
            with self.subTest(amount=amount):
                self.assertLess(amount, want - 0.5)
                self.assertEqual(irs_round(amount), want)
                self.assertEqual(irs_round(-amount), -want)

    def test_an_amount_really_under_a_half_dollar_rounds_down(self):
        # Setting it to cents first would round twice, and give 101.
        # The last is 138,538,308.63 x 0.07219 exactly: cents times a
        # five-place rate has seven decimals, so six would be too few.
        for amount, want in ((100.497, 100), (100.4999, 100),
                             (10_001_080.4999997, 10_001_080)):
            with self.subTest(amount=amount):
                self.assertEqual(irs_round(amount), want)
                self.assertEqual(irs_round(-amount), -want)

    def test_every_cent_amount_rounds_exactly(self):
        for dollars in (0, 1, 1_234, 99_999_999, 10**12):
            for cents in range(100):
                exact = Decimal(dollars * 100 + cents) / 100
                want = dollars + (cents >= 50)
                with self.subTest(exact=exact):
                    self.assertEqual(irs_round(float(exact)), want)
                    self.assertEqual(irs_round(-float(exact)), -want)

    def test_whole_numbers_of_any_size_are_unchanged(self):
        for amount in (2**52 - 1, 10**15, 10**18):
            with self.subTest(amount=amount):
                self.assertEqual(irs_round(amount), amount)
                self.assertEqual(irs_round(-amount), -amount)


class Round4Tests(unittest.TestCase):
    def test_below_half_rounds_down(self):
        self.assertEqual(round4(0.12344), 0.1234)

    def test_half_rounds_up(self):
        self.assertEqual(round4(0.12345), 0.1235)

    def test_above_half_rounds_up(self):
        self.assertEqual(round4(0.12346), 0.1235)

    def test_negative_half_rounds_away_from_zero(self):
        self.assertEqual(round4(-0.12345), -0.1235)

    def test_whole_number_passes_through(self):
        self.assertEqual(round4(1.0), 1.0)


class Round5Tests(unittest.TestCase):
    def test_below_half_rounds_down(self):
        self.assertEqual(round5(0.123454), 0.12345)

    def test_half_rounds_up(self):
        self.assertEqual(round5(0.123455), 0.12346)

    def test_above_half_rounds_up(self):
        self.assertEqual(round5(0.123456), 0.12346)

    def test_negative_half_rounds_away_from_zero(self):
        self.assertEqual(round5(-0.123455), -0.12346)
