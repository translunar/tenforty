# tests/test_years_manifest.py
"""The manifest is the single source of truth for year support.

Structural invariants only — whether a declared year actually has a
complete pack is the (future) completeness gate's job, not this test's.
"""
import unittest
from unittest import mock

from tenforty import years
from tenforty import years as year_manifest


class YearManifestTests(unittest.TestCase):
    def test_year_tuples_are_sorted_ints(self):
        for name in ("FEDERAL_YEARS", "FEDERAL_COMPUTE_ONLY_YEARS",
                     "CALIFORNIA_YEARS",
                     "CALIFORNIA_COMPUTE_ONLY_YEARS", "WORKBOOK_YEARS"):
            with self.subTest(tuple=name):
                years = getattr(year_manifest, name)
                self.assertTrue(all(isinstance(y, int) for y in years))
                self.assertEqual(tuple(sorted(years)), years)

    def test_workbook_years_subset_of_supported_federal(self):
        # A workbook year must be a SUPPORTED federal year — full PDF-pack
        # (FEDERAL_YEARS) OR compute-only (FEDERAL_COMPUTE_ONLY_YEARS). A
        # compute-only year may still carry a vendor workbook as a BONUS
        # acceptance oracle (penny-parity over its declared surface) even
        # though it emits no PDF pack — e.g. TY2021, whose workbook is wired
        # as a bounded partial (Form 8582 tab absent -> excluded keys).
        supported = (set(year_manifest.FEDERAL_YEARS)
                     | set(year_manifest.FEDERAL_COMPUTE_ONLY_YEARS))
        self.assertTrue(set(year_manifest.WORKBOOK_YEARS) <= supported)

    def test_compute_only_disjoint_from_full_california(self):
        self.assertEqual(
            set(year_manifest.CALIFORNIA_COMPUTE_ONLY_YEARS)
            & set(year_manifest.CALIFORNIA_YEARS),
            set())

    def test_compute_only_disjoint_from_full_federal(self):
        # A federal year is either fully supported (PDF pack) or compute-only,
        # never both — no silent half-support in the federal grid either.
        self.assertEqual(
            set(year_manifest.FEDERAL_COMPUTE_ONLY_YEARS)
            & set(year_manifest.FEDERAL_YEARS),
            set())

    def test_compute_only_forms_exclude_scorp(self):
        # The compute-only federal form set is the individual-return family;
        # the S-corp pair belongs to the S-corp packet workstream's tier.
        self.assertNotIn("f1120s", year_manifest.FEDERAL_COMPUTE_ONLY_FORMS)
        self.assertNotIn("f1120s_k1", year_manifest.FEDERAL_COMPUTE_ONLY_FORMS)
        self.assertEqual(
            set(year_manifest.FEDERAL_COMPUTE_ONLY_FORMS),
            set(year_manifest.FEDERAL_FORMS) - {"f1120s", "f1120s_k1"})

    def test_form_sets_nonempty_and_unique(self):
        for name in ("FEDERAL_FORMS", "CALIFORNIA_FORMS"):
            with self.subTest(tuple=name):
                forms = getattr(year_manifest, name)
                self.assertGreater(len(forms), 0)
                self.assertEqual(len(set(forms)), len(forms))

    def test_describe_joins_sorted(self):
        self.assertEqual(year_manifest.describe((2025, 2021, 2024)),
                         "2021, 2024, 2025")

    def test_f8962_in_federal_forms(self):
        # Form 8962 (Premium Tax Credit) joined the individual-return family;
        # it auto-joins FEDERAL_COMPUTE_ONLY_FORMS via the derivation since
        # it is not an S-corp form.
        self.assertIn("f8962", year_manifest.FEDERAL_FORMS)
        self.assertIn("f8962", year_manifest.FEDERAL_COMPUTE_ONLY_FORMS)

    def test_schedule_c_family_floor_is_2021(self):
        # The Schedule C family carries its own floor, one year below the
        # general new-feature floor (Juno 2026-10-08 dual-posture program).
        self.assertEqual(year_manifest.SCHEDULE_C_FAMILY_FLOOR_YEAR, 2021)
        self.assertEqual(year_manifest.SCHEDULE_C_FAMILY_YEARS,
                         (2021, 2022, 2023, 2024, 2025))
        self.assertTrue(set(year_manifest.SCHEDULE_C_FAMILY_YEARS)
                        <= set(year_manifest.FEDERAL_YEARS))

    def test_policy_year_floor_registry(self):
        # The general floor is unchanged; only the three Schedule C family
        # forms sit below it. The exact-dict pin means a fourth form cannot
        # join (or leave) the registry without this test being edited.
        self.assertEqual(year_manifest.NEW_FEATURE_FLOOR_YEAR, 2022)
        self.assertEqual(
            year_manifest.POLICY_YEAR_FLOORS,
            {"sch_2": 2021, "sch_se": 2021, "sch_c": 2021})
        self.assertTrue(year_manifest.form_supported_in_year("sch_2", 2021))
        self.assertTrue(year_manifest.form_supported_in_year("sch_2", 2022))
        # A form with no floor is supported in every year.
        self.assertTrue(year_manifest.form_supported_in_year("1040", 2021))

    def test_form_supported_in_year_honours_a_floor_above_the_year(self):
        # No registered floor sits above a federal year any more, so the
        # False branch is exercised against a synthetic floor.
        with mock.patch.dict(year_manifest.POLICY_YEAR_FLOORS,
                             {"sch_2": 2022}):
            self.assertFalse(
                year_manifest.form_supported_in_year("sch_2", 2021))
            self.assertTrue(
                year_manifest.form_supported_in_year("sch_2", 2022))


class ScorpTiersTests(unittest.TestCase):
    def test_scorp_federal_years_declared(self):
        self.assertEqual(year_manifest.SCORP_FEDERAL_YEARS,
                         (2021, 2022, 2023, 2024, 2025, 2026))

    def test_ca_scorp_years_declared(self):
        self.assertEqual(year_manifest.CA_SCORP_YEARS,
                         (2021, 2022, 2023, 2024, 2025))

    def test_scorp_forms_split_out_of_federal(self):
        self.assertEqual(year_manifest.SCORP_FORMS, ("f1120s", "f1120s_k1"))
        self.assertNotIn("f1120s", year_manifest.FEDERAL_FORMS)
        self.assertNotIn("f1120s_k1", year_manifest.FEDERAL_FORMS)

    def test_ca_scorp_forms_declared(self):
        self.assertEqual(year_manifest.CA_SCORP_FORMS, ("f100s", "f100s_k1"))


class AmendmentTierTests(unittest.TestCase):
    def test_amendment_forms_declared(self):
        self.assertEqual(years.AMENDMENT_FORMS, ("f1040x", "schedule_x"))

    def test_f1040x_is_revision_keyed(self):
        # f1040x files on the current 1040-X revision for every amendable year.
        self.assertIn("f1040x", years.AMENDMENT_TEMPLATE_REVISIONS)
        self.assertRegex(years.AMENDMENT_TEMPLATE_REVISIONS["f1040x"], r"^rev-")

    def test_schedule_x_is_year_keyed(self):
        # The FTB publishes a per-year Schedule X, so it is year-keyed and owes
        # no revision tag — it must NOT appear in AMENDMENT_TEMPLATE_REVISIONS.
        self.assertNotIn("schedule_x", years.AMENDMENT_TEMPLATE_REVISIONS)

    def test_amendable_years_derive_from_support(self):
        self.assertEqual(
            years.amendable_federal_years(),
            tuple(sorted(years.FEDERAL_YEARS
                         + years.FEDERAL_COMPUTE_ONLY_YEARS)))
        self.assertEqual(
            years.amendable_california_years(),
            tuple(sorted(years.CALIFORNIA_YEARS
                         + years.CALIFORNIA_COMPUTE_ONLY_YEARS)))
