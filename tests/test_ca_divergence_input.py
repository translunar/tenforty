"""Tests for id-keyed CA Schedule CA (540) divergence scenario input (spec §2.2).

The user supplies only ``{id, amount, note?}`` (plus ``direction`` for BOTH
rows) and a ``reviewed:`` id list; the loader materializes
direction/line/description from the catalog entry. There is ONE input format —
the old free-form ``{source, sch_ca_line, direction, amount, description}`` path
is removed. These tests pin:

- ``resolve_divergence_id`` / ``UnknownDivergenceIdError`` with a did-you-mean
  suggestion (both the ``divergences`` and ``reviewed`` lists validate every id),
- ``materialize_user_divergence`` and its RULED direction rules (2026-07-19),
- ``scenario._load_ca540`` id-keyed parsing, duplicate detection, year-scoping,
- the ``sch_ca._is_section_c`` "Part I line 26" (§179A clean-fuel) fix.
"""

import functools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tenforty import ca_divergences
from tenforty.ca_divergences import (
    SCH_D_ROUTED_LINES,
    CatalogDirection,
    UnknownDivergenceIdError,
    load_catalog,
    materialize_user_divergence,
    resolve_divergence_id,
)
from tenforty.forms import sch_ca
from tenforty.forms.sch_ca import _is_section_c
from tenforty.forms.sch_ca import compute as sch_ca_compute
from tenforty.models import (
    CA540Return,
    CASchCAAdjustment,
    DivergenceDirection,
    DivergenceSource,
)
from tenforty.orchestrator import _ca540_to_yaml_dict
from tenforty.scenario import _load_ca540, load_scenario
from tenforty.years import CALIFORNIA_YEARS
from tests._ca_emit_helpers import REPO_ROOT, emit_ca, make_ca_scenario

# Real 2025 catalog ids used across the tests.
_SUB_ID = "native-american-reservation-income-exclusion-tribal"  # §A 1a, Sub
_SUB_LINE = "Part I §A 1a"
_SUB_DESC = "Native American reservation income exclusion (tribal members in CA Indian country)"
_ADD_ID = "moving-expense-suspended-federally-except-active-duty"  # §C 14, Add
_ADD_LINE = "Part I §C 14"
_BOTH_ID = "hsa-deduction-ca-disallows-also-adds-back-employer-hsa"  # §C 13, Both
_BOTH_LINE = "Part I §C 13"
# Valid in the 2024 catalog, ABSENT from 2025 (year-scoping anchor).
_ONLY_2024_ID = "ca-microbusiness-covid-19-relief-grant-ca-excludes"


# Part II lines tenforty adjusts by itself. Line 8d is a row only in 2021.
AUTOMATIC = ("Part II 5a", "Part II 5e", "Part II 8d", "Part II 29")
# The 50% gift limit, on lines with other rows the filer does enter.
AUTOMATIC_IDS = ("cash-charitable-deduction-cap-federal-60-agi-ca-50-of",
                 "cash-charitable-deduction-cap-federal-60-agi-ca-50-of-2")
# Part II lines whose entries are calculated; the rest are refused.
CALCULATED = ("Part II 4", "Part II 6", "Part II 8a", "Part II 9", "Part II 11",
              "Part II 12", "Part II 13", "Part II 15",
              "Part II 16", "Part II 19", "Part II 20", "Part II 21",
              "Part II 27")
# California joined the federal rule in 2025, so there is nothing to adjust.
SEATING_ID = "college-athletic-seating-rights-disallowed-federally-tcja"


class ResolveDivergenceIdTests(unittest.TestCase):
    def test_known_id_resolves_to_catalog_entry(self):
        entry = resolve_divergence_id(2025, _SUB_ID)
        self.assertEqual(entry.id, _SUB_ID)
        self.assertEqual(entry.sch_ca_line, _SUB_LINE)

    def test_unknown_id_raises_with_did_you_mean(self):
        typo = _SUB_ID[:-1]  # drop the trailing 'l'
        with self.assertRaises(UnknownDivergenceIdError) as ctx:
            resolve_divergence_id(2025, typo)
        msg = str(ctx.exception)
        self.assertIn(typo, msg)
        self.assertIn("2025", msg)
        self.assertIn(_SUB_ID, msg)  # the suggestion


class MaterializeDirectionRuleTests(unittest.TestCase):
    def _entry(self, catalog_id):
        return resolve_divergence_id(2025, catalog_id)

    def test_amount_must_be_positive(self):
        entry = self._entry(_ADD_ID)
        for bad in (0.0, -100.0):
            with self.assertRaises(ValueError) as ctx:
                materialize_user_divergence(entry, bad, None)
            self.assertIn(_ADD_ID, str(ctx.exception))

    def test_add_row_forbids_direction_key(self):
        entry = self._entry(_ADD_ID)
        with self.assertRaises(ValueError) as ctx:
            materialize_user_divergence(entry, 500.0, "add")
        self.assertIn(_ADD_ID, str(ctx.exception))

    def test_sub_row_forbids_direction_key(self):
        entry = self._entry(_SUB_ID)
        with self.assertRaises(ValueError) as ctx:
            materialize_user_divergence(entry, 500.0, "sub")
        self.assertIn(_SUB_ID, str(ctx.exception))

    def test_add_row_materializes_addition(self):
        entry = self._entry(_ADD_ID)
        adj = materialize_user_divergence(entry, 750.0, None)
        self.assertEqual(adj.source, DivergenceSource.USER)
        self.assertEqual(adj.catalog_id, _ADD_ID)
        self.assertEqual(adj.sch_ca_line, _ADD_LINE)
        self.assertEqual(adj.direction, DivergenceDirection.ADDITION)
        self.assertEqual(adj.amount, 750.0)
        self.assertEqual(adj.description, entry.description)

    def test_sub_row_materializes_subtraction(self):
        entry = self._entry(_SUB_ID)
        adj = materialize_user_divergence(entry, 900.0, None)
        self.assertEqual(adj.direction, DivergenceDirection.SUBTRACTION)
        self.assertEqual(adj.source, DivergenceSource.USER)
        self.assertEqual(adj.catalog_id, _SUB_ID)

    def test_both_row_requires_direction(self):
        entry = self._entry(_BOTH_ID)
        with self.assertRaises(ValueError) as ctx:
            materialize_user_divergence(entry, 4300.0, None)
        msg = str(ctx.exception)
        self.assertIn(_BOTH_ID, msg)
        self.assertIn("add", msg)
        self.assertIn("sub", msg)

    def test_both_row_direction_add_materializes_addition(self):
        entry = self._entry(_BOTH_ID)
        adj = materialize_user_divergence(entry, 4300.0, "add")
        self.assertEqual(adj.direction, DivergenceDirection.ADDITION)
        self.assertEqual(adj.catalog_id, _BOTH_ID)

    def test_both_row_direction_sub_materializes_subtraction(self):
        entry = self._entry(_BOTH_ID)
        adj = materialize_user_divergence(entry, 4300.0, "sub")
        self.assertEqual(adj.direction, DivergenceDirection.SUBTRACTION)
        self.assertEqual(adj.sch_ca_line, _BOTH_LINE)

    def test_both_row_bad_direction_value_raises(self):
        entry = self._entry(_BOTH_ID)
        with self.assertRaises(ValueError) as ctx:
            materialize_user_divergence(entry, 4300.0, "plus")
        self.assertIn(_BOTH_ID, str(ctx.exception))

    def test_sch_d_routed_user_divergence_rejected(self):
        # Derive the id list at test time from ALL FIVE year catalogs — do not
        # hardcode ids, so a future Sch-D row inherits the guard automatically.
        sch_d_entries = []
        for year in (2021, 2022, 2023, 2024, 2025):
            for entry in load_catalog(year):
                if entry.sch_ca_line in SCH_D_ROUTED_LINES:
                    sch_d_entries.append(entry)
        self.assertTrue(sch_d_entries, "no Sch-D-routed entries found across 2021-2025 catalogs")

        for entry in sch_d_entries:
            # BOTH rows need a valid direction; ADD/SUB rows need direction=None
            # — the guard fires first regardless, but a valid direction ensures
            # a future reorder of the checks can't turn this into a
            # direction-rule false-pass.
            direction = "add" if entry.direction is CatalogDirection.BOTH else None
            with self.subTest(id=entry.id):
                with self.assertRaises(ValueError) as ctx:
                    materialize_user_divergence(entry, 100.0, direction)
                msg = str(ctx.exception)
                self.assertIn(entry.id, msg)
                self.assertIn("only if it does not apply", msg)
                self.assertIn("reviewed", msg)

    def test_part_i_user_divergence_still_materializes(self):
        # The guard must not over-reach: a non-Sch-D-routed Part I row still
        # materializes. This is already covered by
        # LoadCa540IdKeyedTests.test_happy_path_materializes_from_catalog (via
        # _load_ca540) and MaterializeDirectionRuleTests.test_sub_row_materializes_subtraction
        # (direct materialize_user_divergence call) — both exercise _SUB_ID,
        # "Part I §A 1a", which is not in SCH_D_ROUTED_LINES. Relying on those
        # rather than duplicating; this test asserts the same guarantee directly.
        entry = resolve_divergence_id(2025, _SUB_ID)
        self.assertNotIn(entry.sch_ca_line, SCH_D_ROUTED_LINES)
        adj = materialize_user_divergence(entry, 900.0, None)
        self.assertEqual(adj.source, DivergenceSource.USER)
        self.assertEqual(adj.catalog_id, _SUB_ID)


def _part_ii_rows():
    return [(year, entry) for year in CALIFORNIA_YEARS
            for entry in load_catalog(year)
            if entry.sch_ca_line.startswith("Part II ")]


def _refused_rows():
    return [(year, entry) for year, entry in _part_ii_rows()
            if entry.sch_ca_line not in CALCULATED or entry.entry_refused
            or entry.id in AUTOMATIC_IDS]


def _is_automatic(entry):
    return entry.sch_ca_line in AUTOMATIC or entry.id in AUTOMATIC_IDS


def _block(entry, amount=1_000.0):
    """The scenario entry a filer would write for one catalog row."""
    both = entry.direction is CatalogDirection.BOTH
    return {"id": entry.id, "amount": amount,
            **({"direction": "add"} if both else {})}


class PartIIRefusalTests(unittest.TestCase):
    """Part II adjusts itemized deductions. Such a row used to change
    California AGI instead, in the wrong direction (issue #48)."""

    def setUp(self):
        # Each lookup reads the year's catalog file; read it once here.
        cached = functools.lru_cache(load_catalog)
        for module in (ca_divergences, sch_ca):
            patch = mock.patch.object(module, "load_catalog", cached)
            patch.start()
            self.addCleanup(patch.stop)

    def _refusal(self, entry, year):
        with self.assertRaises(ValueError) as ctx:
            _load_ca540({"divergences": [entry]}, year)
        return str(ctx.exception)

    def test_part_ii_user_divergence_rejected(self):
        self.assertEqual(len(_part_ii_rows()), 173)
        rows = _refused_rows()
        self.assertEqual(len(rows), 43)
        for year, entry in rows:
            with self.subTest(year=year, id=entry.id):
                message = self._refusal(_block(entry), year)
                self.assertIn(entry.id, message)
                self.assertIn(entry.sch_ca_line, message)
                self.assertEqual(
                    "already makes this adjustment" in message,
                    _is_automatic(entry))
                self.assertEqual(
                    "cannot apply yet" in message
                    and "`reviewed:`" in message,
                    not _is_automatic(entry)
                    and entry.entry_refused is None)

    def test_seating_rights_are_refused_with_the_reason_in_2025_only(self):
        block = {"id": SEATING_ID, "amount": 500.0}
        message = self._refusal(block, 2025)
        self.assertIn("does not apply", message)
        self.assertIn("January 1, 2025", message)
        self.assertNotIn("outside tenforty", message)
        for year in range(2021, 2025):
            with self.subTest(year=year):
                loaded, = _load_ca540(
                    {"divergences": [block]}, year).divergences
                self.assertEqual(loaded.sch_ca_line, "Part II 11")

    def test_seating_rights_still_load_as_reviewed_in_2025(self):
        loaded = _load_ca540({"reviewed": [SEATING_ID]}, 2025)
        self.assertEqual(loaded.reviewed_divergence_ids, (SEATING_ID,))

    def test_every_calculated_row_loads_on_its_own_line(self):
        refused = {(y, e.id) for y, e in _refused_rows()}
        seen = 0
        for year, entry in _part_ii_rows():
            if (year, entry.id) not in refused:
                seen += 1
                with self.subTest(year=year, id=entry.id):
                    loaded, = _load_ca540(
                        {"divergences": [_block(entry, 5_000.0)]},
                        year).divergences
                    self.assertEqual(loaded.sch_ca_line, entry.sch_ca_line)
                    self.assertEqual(loaded.amount, 5_000.0)
        self.assertEqual(seen, 130)

    def test_a_reviewed_part_ii_id_changes_nothing(self):
        federal = {"agi": 80_000.0}
        without = sch_ca_compute(_load_ca540({"use_tax": 1.0}, 2025),
                                 federal, 2025)
        for year, entry in _part_ii_rows():
            if year == 2025:
                with self.subTest(id=entry.id):
                    reviewed = _load_ca540(
                        {"use_tax": 1.0, "reviewed": [entry.id]}, year)
                    self.assertEqual(
                        sch_ca_compute(reviewed, federal, year), without)

    def test_every_part_i_row_is_still_accepted(self):
        seen = 0
        for year in CALIFORNIA_YEARS:
            for entry in load_catalog(year):
                if entry.sch_ca_line.startswith("Part I "):
                    seen += 1
                    with self.subTest(year=year, id=entry.id):
                        loaded = _load_ca540(
                            {"divergences": [_block(entry)]}, year)
                        self.assertEqual(len(loaded.divergences), 1)
        self.assertGreater(seen, 800)

    def test_an_entry_from_a_resolved_file_gets_the_same_message(self):
        # Written by tenforty itself, then copied into a California file.
        for year, entry in _refused_rows():
            if entry.sch_ca_line in CALCULATED:
                continue  # asked for an `id` first, like a Part I entry
            with self.subTest(year=year, id=entry.id):
                written, = _ca540_to_yaml_dict(CA540Return(divergences=[
                    CASchCAAdjustment(
                        source=DivergenceSource.CATALOG_AUTO,
                        sch_ca_line=entry.sch_ca_line,
                        direction=DivergenceDirection.ADDITION, amount=1_000.0,
                        description=entry.description,
                        catalog_id=entry.id)]))["divergences"]
                self.assertEqual(self._refusal(written, year),
                                 self._refusal(_block(entry), year))

    def test_a_hand_written_line_without_an_id_gets_the_message(self):
        for line, applied in (("Part II 8", False), ("Part II line 8", False),
                              ("Part II 5a", True), ("Part II line 5e", True),
                              ("Part II 8d", True)):
            with self.subTest(line=line):
                message = self._refusal(
                    {"sch_ca_line": line, "amount": 5.0}, 2025)
                self.assertIn(line, message)
                self.assertEqual(
                    "already makes this adjustment" in message, applied)

    def test_a_part_i_entry_without_an_id_still_asks_for_one(self):
        self.assertIn("must be a mapping with an `id` key", self._refusal(
            {"sch_ca_line": _SUB_LINE, "amount": 5.0}, 2025))
        for line in CALCULATED:
            with self.subTest(line=line):
                self.assertIn("must be a mapping with an `id` key",
                              self._refusal({"sch_ca_line": line,
                                             "amount": 5.0}, 2025))

    def test_both_california_files_refuse(self):
        entry = next(e for y, e in _part_ii_rows()
                     if y == 2025 and e.id == SEATING_ID)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            combined = yaml.safe_load(
                (REPO_ROOT / "tests/fixtures/simple_w2.yaml").read_text())
            combined["config"]["year"] = 2025
            combined["ca540"] = {"divergences": [_block(entry)]}
            path = tmp / "combined.yaml"
            path.write_text(yaml.safe_dump(combined))
            with self.assertRaisesRegex(ValueError, entry.id):
                load_scenario(path)
            (tmp / "out").mkdir()
            with self.assertRaisesRegex(ValueError, entry.id):
                emit_ca(make_ca_scenario(2025), tmp / "out",
                        ca540={"divergences": [_block(entry)]})
            self.assertEqual(list((tmp / "out").glob("*.pdf")), [])


class LoadCa540IdKeyedTests(unittest.TestCase):
    def test_unknown_id_in_divergences_raises_with_suggestion(self):
        typo = _SUB_ID[:-1]
        data = {"divergences": [{"id": typo, "amount": 100.0}]}
        with self.assertRaises(UnknownDivergenceIdError) as ctx:
            _load_ca540(data, 2025)
        self.assertIn(_SUB_ID, str(ctx.exception))

    def test_unknown_id_in_reviewed_raises_with_suggestion(self):
        typo = _SUB_ID[:-1]
        data = {"reviewed": [typo]}
        with self.assertRaises(UnknownDivergenceIdError) as ctx:
            _load_ca540(data, 2025)
        self.assertIn(_SUB_ID, str(ctx.exception))

    def test_duplicate_id_in_divergences_raises_naming_id(self):
        data = {
            "divergences": [
                {"id": _ADD_ID, "amount": 100.0},
                {"id": _ADD_ID, "amount": 200.0},
            ]
        }
        with self.assertRaises(ValueError) as ctx:
            _load_ca540(data, 2025)
        self.assertIn(_ADD_ID, str(ctx.exception))

    def test_year_scoped_id_valid_in_adjacent_year_rejected(self):
        # Valid in 2024, absent from 2025.
        resolve_divergence_id(2024, _ONLY_2024_ID)  # sanity: exists in 2024
        data = {"divergences": [{"id": _ONLY_2024_ID, "amount": 100.0}]}
        with self.assertRaises(UnknownDivergenceIdError) as ctx:
            _load_ca540(data, 2025)
        self.assertIn(_ONLY_2024_ID, str(ctx.exception))

    def test_happy_path_materializes_from_catalog(self):
        data = {"divergences": [{"id": _SUB_ID, "amount": 1234.0}]}
        ca540 = _load_ca540(data, 2025)
        self.assertEqual(len(ca540.divergences), 1)
        adj = ca540.divergences[0]
        self.assertEqual(adj.source, DivergenceSource.USER)
        self.assertEqual(adj.catalog_id, _SUB_ID)
        self.assertEqual(adj.sch_ca_line, _SUB_LINE)
        self.assertEqual(adj.direction, DivergenceDirection.SUBTRACTION)
        self.assertEqual(adj.description, _SUB_DESC)
        self.assertEqual(adj.amount, 1234.0)  # amount from user

    def test_note_passthrough(self):
        data = {
            "divergences": [
                {"id": _SUB_ID, "amount": 500.0, "note": "from the 2025 tribal statement"}
            ]
        }
        ca540 = _load_ca540(data, 2025)
        self.assertEqual(ca540.divergences[0].note, "from the 2025 tribal statement")

    def test_both_row_direction_sub_through_loader(self):
        data = {
            "divergences": [
                {"id": _BOTH_ID, "amount": 4300.0, "direction": "sub"}
            ]
        }
        ca540 = _load_ca540(data, 2025)
        adj = ca540.divergences[0]
        self.assertEqual(adj.direction, DivergenceDirection.SUBTRACTION)
        self.assertEqual(adj.catalog_id, _BOTH_ID)

    def test_reviewed_ids_recorded(self):
        data = {"reviewed": [_SUB_ID, _ADD_ID]}
        ca540 = _load_ca540(data, 2025)
        self.assertEqual(ca540.reviewed_divergence_ids, (_SUB_ID, _ADD_ID))

    def test_empty_divergences_and_reviewed_byte_identical(self):
        # Today's behavior: no ca540 divergences, empty reviewed tuple.
        ca540 = _load_ca540({"estimated_payments": 100.0}, 2025)
        self.assertEqual(ca540.divergences, [])
        self.assertEqual(ca540.reviewed_divergence_ids, ())
        self.assertEqual(ca540.estimated_payments, 100.0)

    def test_none_block_returns_none(self):
        self.assertIsNone(_load_ca540(None, 2025))


class SectionCLine26ClassificationTests(unittest.TestCase):
    """The §179A clean-fuel row sits at 'Part I line 26' (the §C total line) and
    is an adjustment-to-income, so it must classify as Section C, not income."""

    def test_part_i_line_26_is_section_c(self):
        self.assertIs(_is_section_c("Part I line 26"), True)

    def test_regular_section_c_still_true(self):
        self.assertIs(_is_section_c("Part I §C 14"), True)

    def test_income_line_still_false(self):
        self.assertIs(_is_section_c("Part I §A 2"), False)

    def test_line_26_subtraction_raises_ca_agi(self):
        # A §179A-style Column-B subtraction on 'Part I line 26' is a §C
        # adjustment: it lands on line 26, is SUBTRACTED to form line 27, so the
        # netted Col B goes negative and CA AGI RISES (§C semantics).
        adj = CASchCAAdjustment(
            source=DivergenceSource.USER,
            sch_ca_line="Part I line 26",
            direction=DivergenceDirection.SUBTRACTION,
            amount=5_000.0,
            description="§179A clean-fuel adjustment",
            catalog_id="clean-fuel-179a-example",
        )
        result = sch_ca_compute(
            ca540=CA540Return(divergences=[adj]),
            federal_results={"agi": 100_000.0},
            year=2025,
        )
        self.assertEqual(result["sch_ca_total_subtractions"], -5_000.0)
        self.assertEqual(result["sch_ca_ca_agi"], 105_000.0)


if __name__ == "__main__":
    unittest.main()
