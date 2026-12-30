"""A depreciation difference goes on the Schedule CA line its income is on.

Schedule CA (540) instructions, 2021-2025, Part I Section B: line 5 (rentals)
sends the filer to line 3 (business) for how to figure the adjustment, and
takes the result on line 5. The rows are written for line 3.
"""

import dataclasses
import tempfile
import unittest
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty.ca_divergences import DEPRECIATION_ROWS, load_catalog
from tenforty.mappings.pdf_sch_ca import PdfSchCa
from tenforty.models import EntityType, RentalProperty, ScheduleCBusiness, ScheduleK1
from tenforty.verification import emit_manifest
from tests._ca_emit_helpers import NO_MINIMUM_TAX_ITEMS
from tests._ca_fixtures import _make_ca_withholding_scenario, _write_ca_yaml

YEARS = (2021, 2022, 2023, 2024, 2025)
BONUS = "bonus-depreciation-30-50-100-ca-doesn-t-conform"
LINE = "sch_ca_line_part_i_b_{}_{}"

RENTAL = {"rental_properties": [RentalProperty(
    address="1 Example Ave", property_type=1, fair_rental_days=365,
    personal_use_days=0, rents_received=20_000.0)]}
BUSINESS = {"schedule_c_businesses": [ScheduleCBusiness(
    description="Synthetic Services", business_code="541990",
    gross_receipts=20_000.0, material_participation=True)]}
K1 = {"schedule_k1s": [ScheduleK1(
    entity_name="Synthetic LP", entity_ein="00-0000000",
    entity_type=EntityType.PARTNERSHIP, material_participation=True,
    material_participation_stated=True, ordinary_business_income=5_000.0)]}


def entry(row=BONUS, amount=500, **more):
    return {"id": row, "amount": amount, "direction": "add", **more}


class DepreciationLineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = emit_manifest._orchestrator(self.tmp / "work")

    def california(self, income, *entries, year=2025, federal_yaml=None):
        base = _make_ca_withholding_scenario()
        scenario = dataclasses.replace(
            base, ca540=None, **income, config=dataclasses.replace(
                base.config, year=year, digital_assets=False,
                acknowledges_unlimited_at_risk=True,
                basis_tracked_externally=True,
                acknowledges_no_k1_credits=True))
        path = _write_ca_yaml({"ca540": {
            "interest_and_penalties": 0, **NO_MINIMUM_TAX_ITEMS,
            "divergences": list(entries),
            "reviewed": ["federal-k-1-items-differ-from-ca-k-1-ca-k-1-required"]
            if "schedule_k1s" in income else []}}, self.tmp)
        with emit_manifest._no_workbook():
            return self.orch.run_full_california_return(
                scenario, path, self.tmp / "out", federal_yaml)

    def assertLines(self, results, business=None, rental=None, column="additions"):
        self.assertEqual(business, results.get(LINE.format(3, column)))
        self.assertEqual(rental, results.get(LINE.format(5, column)))

    def test_each_kind_of_income_gets_its_own_line_every_year(self):
        for year in YEARS:
            for name, income, where in (
                    ("rental", RENTAL, {"rental": 500}),
                    ("K-1", K1, {"rental": 500}),
                    ("rental and K-1", {**RENTAL, **K1}, {"rental": 500}),
                    ("business", BUSINESS, {"business": 500}),
                    ("business and K-1", {**BUSINESS, **K1},
                     {"business": 500})):
                with self.subTest(name, year=year):
                    results, _ = self.california(income, entry(), year=year)
                    self.assertLines(results, **where)

    def test_the_rental_line_prints_and_the_business_line_does_not(self):
        for year in YEARS:
            with self.subTest(year=year):
                _, printed = self.california(RENTAL, entry(), year=year)
                fields = PdfReader(str(printed["sch_ca"])).get_fields()
                mapping = PdfSchCa.get_mapping(year)
                self.assertEqual("500", fields[
                    mapping[LINE.format(5, "additions")]].get("/V"))
                self.assertIn(fields[
                    mapping[LINE.format(3, "additions")]].get("/V"),
                    (None, ""))

    def test_a_subtraction_moves_too(self):
        results, _ = self.california(
            RENTAL, {**entry(), "direction": "sub"})
        self.assertLines(results, rental=500, column="subtractions")

    def test_the_total_is_the_same_on_either_line(self):
        both = {**RENTAL, **BUSINESS}
        rental, _ = self.california(both, entry(activity="rental"))
        business, _ = self.california(both, entry(activity="business"))
        self.assertLines(rental, rental=500)
        self.assertLines(business, business=500)
        self.assertEqual(rental["f540_ca_agi"], business["f540_ca_agi"])

    def test_both_kinds_of_income_need_an_answer(self):
        with self.assertRaisesRegex(ValueError, "activity.*business.*rental"):
            self.california({**RENTAL, **BUSINESS}, entry())

    def test_one_row_can_be_entered_for_each(self):
        results, _ = self.california(
            {**RENTAL, **BUSINESS}, entry(activity="rental", amount=300),
            entry(activity="business", amount=200))
        self.assertLines(results, business=200, rental=300)
        rental, unnamed = entry(activity="rental"), entry()
        for pair in ((rental, rental), (rental, unnamed), (unnamed, rental),
                     (unnamed, unnamed)):
            with self.subTest(pair), self.assertRaisesRegex(
                    ValueError, "Duplicate"):
                self.california(RENTAL, *pair)

    def test_an_activity_the_return_does_not_have_is_refused(self):
        for income, activity in ((RENTAL, "business"), (BUSINESS, "rental")):
            with self.subTest(activity), self.assertRaisesRegex(
                    ValueError, f"activity: {activity}"):
                self.california(income, entry(activity=activity))

    def test_activity_is_only_for_these_rows_and_these_words(self):
        with self.assertRaisesRegex(ValueError, "`activity`"):
            self.california(RENTAL, entry(activity="farm"))
        with self.assertRaisesRegex(ValueError, "`activity`"):
            self.california(RENTAL, entry(
                "federal-ira-basis-may-differ-from-ca-basis-residency-se",
                activity="rental"))

    def test_other_business_rows_stay_where_they_are(self):
        results, _ = self.california(RENTAL, entry(
            "ca-apportionment-formula-vs-federal-business-income"))
        self.assertLines(results, business=500)

    def test_the_saved_copy_shows_the_line_used(self):
        self.california(RENTAL, entry(),
                        federal_yaml=self.tmp / "return.yaml")
        saved = yaml.safe_load(
            (self.tmp / "out" / "return.ca-resolved.yaml").read_text())
        self.assertEqual(["Part I §B 5"], [
            d["sch_ca_line"] for d in saved["ca540"]["divergences"]
            if d["catalog_id"] == BONUS])

    def test_every_row_is_a_business_line_row_in_the_catalog(self):
        for row in DEPRECIATION_ROWS:
            with self.subTest(row):
                lines = {e.sch_ca_line for year in YEARS
                         for e in load_catalog(year) if e.id == row}
                self.assertEqual({"Part I §B 3"}, lines)


if __name__ == "__main__":
    unittest.main()
