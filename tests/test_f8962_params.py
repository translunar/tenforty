import dataclasses
import unittest

from tenforty.params.f8962 import F8962Params, load


def _denies_the_credit_at_exactly_400(params) -> bool:
    """The law denies the credit only ABOVE 400% of the poverty line, and
    compute reads that off line 5 being 401. A year whose worksheet also
    enters 401 at exactly 400% would deny it to a filer who is allowed it."""
    return (params.credit_income_ceiling_applies
            and params.line5_400_boundary_inclusive)


class F8962ParamsTests(unittest.TestCase):
    def test_loads_every_amendable_year(self):
        from tenforty import years as year_manifest
        for year in year_manifest.amendable_federal_years():
            with self.subTest(year=year):
                p = load(year)
                self.assertIsInstance(p, F8962Params)
                self.assertEqual(p.year, year)

    def test_unsupported_year_raises(self):
        with self.assertRaises(ValueError):
            load(1999)

    def test_unemployment_rule_only_2021(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                self.assertEqual(load(year).unemployment_rule, year == 2021)

    def test_line5_400_boundary_inclusive_only_2021(self):
        # 2021 Worksheet 2: "Is the result 400 or more? Yes -> enter 401"
        # (inclusive). 2022-2025 Worksheet 2: "more than 400% of the
        # federal poverty line -> enter 401" (strict).
        self.assertIs(load(2021).line5_400_boundary_inclusive, True)
        for year in (2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                self.assertIs(load(year).line5_400_boundary_inclusive, False)

    def test_no_year_denies_the_credit_at_exactly_400(self):
        from tenforty import years as year_manifest
        for year in year_manifest.amendable_federal_years():
            with self.subTest(year=year):
                self.assertFalse(_denies_the_credit_at_exactly_400(load(year)))

    def test_denying_at_exactly_400_is_caught(self):
        self.assertTrue(_denies_the_credit_at_exactly_400(dataclasses.replace(
            load(2025), credit_income_ceiling_applies=True,
            line5_400_boundary_inclusive=True)))

    def test_repayment_limited_agrees_with_the_bands(self):
        # An empty table must never be what signals full repayment: it could
        # also mean "not transcribed".
        from tenforty import years as year_manifest
        for year in year_manifest.amendable_federal_years():
            p = load(year)
            with self.subTest(year=year):
                self.assertIs(p.repayment_limited,
                              all(p.repayment_caps.values()))
                self.assertIs(p.repayment_limited,
                              any(p.repayment_caps.values()))

    def test_applicable_figure_domain_edges_declared(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            p = load(year)
            with self.subTest(year=year):
                self.assertIn(p.applicable_figure_floor_pct, p.applicable_figures)
                self.assertIn(p.applicable_figure_ceiling_pct, p.applicable_figures)

    def test_repayment_caps_ascending_bands(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            bands = load(year).repayment_caps["single"]
            bounds = [b for b, _ in bands]
            with self.subTest(year=year):
                self.assertEqual(bounds, sorted(bounds))
