"""Every mapped field sits beside the printed line its key claims.

test_mapping_fields_on_template.py proves a mapped field exists. It cannot
see a field that exists on the wrong line, which is what a new year's form
produces when the IRS reuses field names. This gate compares each field's
position on the blank form with a table (tests/fixtures/printed_lines/)
transcribed from the printed form by someone who had not seen the mapping.

If a row and a mapping disagree, neither is presumed right: re-read the form.
Never edit a row to agree with the mapping.
"""
import dataclasses
import types
import unittest
from pathlib import Path
from unittest import mock

from tenforty import years as year_manifest
from tenforty.mappings.catalog import CATALOG, field_paths
from tests import _printed_lines as engine
from tests._printed_lines import (
    MISSING, Problem, check, flat_keys, load_table, on_states,
)
from tests.helpers import REPO_ROOT

_TABLES = REPO_ROOT / "tests" / "fixtures" / "printed_lines"
_YEAR = 2026

# Forms with a 2026 mapping that this gate does NOT cover.
_NO_TABLE = ("its 2026 mapping came with the S corporation work (PR #43), "
             "before this gate, and no expected-line table exists yet")
EXCLUDED: dict[str, str] = {"f1120s": _NO_TABLE, "f1120s_k1": _NO_TABLE}

# Tables written before their mapping. An entry must go once the mapping lands.
AWAITING_MAPPING: frozenset[tuple[str, int]] = frozenset()

# Earlier years checked as well.
EARLIER: frozenset[tuple[str, int]] = frozenset({
    ("8959", 2025), *(("f8582", year) for year in range(2021, 2026))})

# (form, year) -> {table key: why no field is mapped to it}
_NO_PRIOR_LOSS = "a return with a prior-year passive loss is refused"
_NO_LIMITED_LOSS = "a return whose passive loss is limited is refused"
_F8582_YEARS = (2021, 2022, 2023, 2024, 2025)
DELIBERATELY_BLANK: dict[tuple[str, int], dict[str, str]] = {
    ("f8582", year): {
        **{f"{group}_{n}_prior_loss": _NO_PRIOR_LOSS
           for group in ("rental", "other") for n in range(1, 6)},
        **{f"{group}_{n}_{cell}": _NO_LIMITED_LOSS
           for group, cells in (
               ("unallowed", ("name", "reported_on", "loss", "ratio",
                              "share")),
               ("allowed", ("name", "reported_on", "loss", "unallowed",
                            "allowed")))
           for n in range(1, 6) for cell in cells},
        **{key: _NO_LIMITED_LOSS for key in (
            "unallowed_total_loss", "unallowed_total_share",
            "allowed_total_loss", "allowed_total_unallowed",
            "allowed_total_allowed")},
    } for year in _F8582_YEARS
}

# (form, year) -> keys whose printed words hold a dollar amount.
PRINTED_AMOUNTS: dict[tuple[str, int], set[str]] = {
    ("f8582", year): {"f8582_allowance_income_ceiling"}
    for year in _F8582_YEARS
}

# (form, year) -> {field path: table key}, for a cell that only a derivation
# or aggregation fills, so that no mapped key names it.
DERIVED_CELLS: dict[tuple[str, int], dict[str, str]] = {}


def _entry(form: str):
    return CATALOG[("federal", form)]


def _table_path(form: str, year: int) -> Path:
    return _TABLES / f"{_entry(form).template_stem}_{year}.yaml"


def _template(form: str, year: int) -> Path:
    return (REPO_ROOT / "pdfs" / "federal" / str(year)
            / f"{_entry(form).template_stem}.pdf")


def _gated() -> set[tuple[str, int]]:
    return EARLIER | {
        (form, _YEAR) for (jurisdiction, form), entry in CATALOG.items()
        if jurisdiction == "federal" and form not in EXCLUDED
        and _YEAR in entry.mapping_cls._MAPPINGS}


def _problems(entry, year: int, table, template: Path) -> dict[str, Problem]:
    """key -> problem, for every mapped key that has a row."""
    states = on_states(entry, year)
    found = {key: check(table[key], path, template, states.get(key))
             for key, path in flat_keys(entry, year).items() if key in table}
    return {key: problem for key, problem in found.items() if problem}


def _findings(entry, year: int, table, template: Path, *,
              blank: dict[str, str], derived: dict[str, str]) -> list[str]:
    """Everything the gate objects to for one form and year."""
    keys = flat_keys(entry, year)
    unnamed = field_paths(entry, year) - set(keys.values())
    out = [f"{path} is filled by a derivation; name its row in DERIVED_CELLS"
           for path in sorted(unnamed - set(derived))]
    out += [f"{path} is in DERIVED_CELLS but is not a derived-only cell"
            for path in sorted(set(derived) - unnamed)]
    out += [f"{key}: mapped, but the table has no row"
            for key in sorted(set(keys) - set(table))]
    used = set(keys) | set(derived.values())
    out += [f"{key}: in the table, but nothing is mapped to it"
            for key in sorted(set(table) - used - set(blank))]
    out += [f"{key}: listed as blank without a row, or while mapped"
            for key in sorted(set(blank) - (set(table) - used))]
    out += [f"{key}: listed as blank without a reason"
            for key, reason in blank.items() if not reason.strip()]
    problems = _problems(entry, year, table, template)
    for path, key in derived.items():
        if key not in table:
            out.append(f"{key}: names a derived cell, but has no row")
        elif problem := check(table[key], path, template):
            problems[key] = problem
    return out + [f"{key}: {p.kind}; the form prints {p.printed!r}"
                  for key, p in sorted(problems.items())]


class PrintedLineGateTests(unittest.TestCase):
    def test_every_mapped_field_sits_on_its_printed_line(self):
        for form, year in sorted(_gated()):
            with self.subTest(form=form, year=year):
                path = _table_path(form, year)
                self.assertTrue(path.exists(), f"no expected-line table {path}")
                self.assertEqual(_findings(
                    _entry(form), year,
                    load_table(path, PRINTED_AMOUNTS.get((form, year), set())),
                    _template(form, year),
                    blank=DELIBERATELY_BLANK.get((form, year), {}),
                    derived=DERIVED_CELLS.get((form, year), {})), [])


class CoverageTests(unittest.TestCase):
    def test_the_gate_checks_something(self):
        self.assertLessEqual({("8959", 2025), ("1040", 2026)}, _gated())

    def test_excluded_forms_are_exactly_the_s_corporation_forms(self):
        self.assertEqual(set(EXCLUDED), set(year_manifest.SCORP_FORMS))
        for form in EXCLUDED:
            with self.subTest(form=form):
                self.assertIn(_YEAR, _entry(form).mapping_cls._MAPPINGS)

    def test_a_table_awaits_a_mapping_only_until_it_lands(self):
        for form, year in sorted(AWAITING_MAPPING):
            with self.subTest(form=form, year=year):
                self.assertTrue(_table_path(form, year).exists())
                self.assertNotIn(year, _entry(form).mapping_cls._MAPPINGS)

    def test_every_table_is_used(self):
        self.assertEqual(
            {path for path in _TABLES.iterdir()},
            {_table_path(*cell) for cell in _gated() | AWAITING_MAPPING})


class GateObjectsTests(unittest.TestCase):
    """The gate's own objections, on a sound pair altered one way at a time."""

    def setUp(self):
        self.table = load_table(_table_path("8959", 2025))

    def _findings(self, *, entry=None, blank=None, derived=None):
        return _findings(entry or _entry("8959"), 2025, self.table,
                         _template("8959", 2025), blank=blank or {},
                         derived=derived or {})

    def _deriving(self, path):
        cls = types.SimpleNamespace(
            get_mapping=_entry("8959").mapping_cls.get_mapping,
            get_derivations=lambda year: {path: None})
        return types.SimpleNamespace(mapping_cls=cls)

    def test_the_unaltered_pair_is_clean(self):
        self.assertEqual(self._findings(), [])

    def test_a_mapped_key_without_a_row(self):
        del self.table["f8959_line_4"]
        self.assertEqual(self._findings(),
                         ["f8959_line_4: mapped, but the table has no row"])

    def test_a_row_nothing_is_mapped_to(self):
        self.table["extra"] = self.table["f8959_line_4"]
        self.assertEqual(
            self._findings(),
            ["extra: in the table, but nothing is mapped to it"])
        self.assertEqual(self._findings(blank={"extra": "no input"}), [])
        self.assertEqual(self._findings(blank={"extra": " "}),
                         ["extra: listed as blank without a reason"])

    def test_a_blank_entry_for_a_mapped_key(self):
        self.assertEqual(
            self._findings(blank={"f8959_line_4": "x"}),
            ["f8959_line_4: listed as blank without a row, or while mapped"])

    def test_a_row_for_the_wrong_line(self):
        self.table["f8959_line_4"] = dataclasses.replace(
            self.table["f8959_line_4"], line="3")
        self.assertEqual(self._findings(),
                         ["f8959_line_4: WRONG_PLACE; the form prints '4'"])

    def test_a_cell_only_a_derivation_fills(self):
        path = "topmostSubform[0].Page1[0].f1_6[0]"     # line 4's field
        entry = self._deriving(path)
        self.assertEqual(self._findings(entry=entry), [])
        payload = entry.mapping_cls.get_mapping(2025)
        entry.mapping_cls.get_mapping = lambda year: {
            "scalars": {k: v for k, v in payload["scalars"].items()
                        if k != "f8959_line_4"}, "repeaters": {}}
        self.assertEqual(self._findings(entry=entry), [
            f"{path} is filled by a derivation; name its row in "
            f"DERIVED_CELLS",
            "f8959_line_4: in the table, but nothing is mapped to it"])
        self.assertEqual(
            self._findings(entry=entry, derived={path: "f8959_line_4"}), [])
        self.assertIn(
            "f8959_line_3: WRONG_PLACE; the form prints '4'",
            self._findings(entry=entry, derived={path: "f8959_line_3"}))
        self.assertIn("nowhere: names a derived cell, but has no row",
                      self._findings(entry=entry, derived={path: "nowhere"}))

    def test_a_derived_cell_entry_for_a_mapped_field(self):
        path = "topmostSubform[0].Page1[0].f1_6[0]"
        self.assertEqual(
            self._findings(derived={path: "f8959_line_4"}),
            [f"{path} is in DERIVED_CELLS but is not a derived-only cell"])


class NegativeControl1040Tests(unittest.TestCase):
    """The 2025 mapping on the 2026 form: 30 fields misplaced, 11 missing."""

    NEW_IN_2026 = {
        "us_work_authorized_yes", "us_work_authorized_no",
        "spouse_us_work_authorized_yes", "spouse_us_work_authorized_no",
        "charitable_nonitemizer", "eic_declined",
        "total_tax_with_form_1062", "other_payments_after_schedule_3a",
    }
    MISSING = {
        "filing_status_single", "filing_status_mfj", "filing_status_mfs",
        "third_party_designee_no", "hoh_lived_apart_from_spouse",
        "federal_withheld", "american_opportunity_credit", "overpaid",
        "refund", "refund_routing_number", "refund_account_number",
    }
    # key -> what the 2026 form prints beside the 2025 field
    MISPLACED = {
        "filing_status_hoh": "Single",
        "filing_status_qss": "Married filing jointly (even if only one had",
        # The line 6c lump-sum election box, whose caption is on its left.
        "sch_d_not_required": "",
        "qbi_deduction": "12f",
        "deductions_plus_qbi": "13b",
        "taxable_income": "14",
        # The write-in beside line 16, which has no number of its own.
        "total_tax": "",
        "schedule2_tax": "16",
        "tax_plus_schedule2": "17",
        "child_tax_credit": "18",
        "schedule3_credits": "19",
        "total_credits": "20",
        "tax_after_credits": "21",
        "other_taxes": "22",
        "tax_liability_line24": "23",
        "federal_withheld_w2": "24a",
        "federal_withheld_1099": "24b",
        "federal_withheld_other": "24c",
        "estimated_tax_payments": "25b",
        "eic": "25d",
        "additional_child_tax_credit": "26",
        "adoption_credit_8839": "27a",
        "schedule3_payments": "28",
        "total_other_payments": "29",
        "total_payments": "30",
        # The third-party designee's Yes and No.
        "refund_account_type_checking": "Yes. Complete below.",
        "refund_account_type_savings": "No",
        "applied_to_next_year": "33",
        "amount_owed": "34",
        "estimated_tax_penalty": "35a",
    }

    def test_exactly_these_fail_and_the_other_forty_pass(self):
        entry, table = _entry("1040"), load_table(_table_path("1040", 2026))
        self.assertEqual(set(table) - set(flat_keys(entry, 2025)),
                         self.NEW_IN_2026)
        self.assertLessEqual(set(flat_keys(entry, 2025)), set(table))
        problems = _problems(entry, 2025, table, _template("1040", 2026))
        self.assertEqual({k for k, p in problems.items() if p.kind == MISSING},
                         self.MISSING)
        self.assertEqual({k: p.printed for k, p in problems.items()
                          if p.kind != MISSING}, self.MISPLACED)
        self.assertEqual((len(self.MISPLACED), len(self.MISSING),
                          len(table) - len(self.NEW_IN_2026) - len(problems)),
                         (30, 11, 40))


class NegativeControl8959Tests(unittest.TestCase):
    """The 2025 mapping and table on the 2026 form, whose field names and
    line numbers are the same while lines 8-18 mean something else."""

    # Each still has its own number beside it; words or Part gave it away.
    MEANING_CHANGED = {f"f8959_line_{n}" for n in range(8, 19)}
    # "railroad retirement (RRTA)" became "RRTA"; the meaning is the same.
    WORDING = {"f8959_line_23"}

    def test_exactly_these_fail_and_the_other_fourteen_pass(self):
        entry, table = _entry("8959"), load_table(_table_path("8959", 2025))
        problems = _problems(entry, 2025, table, _template("8959", 2026))
        self.assertEqual(set(problems), self.MEANING_CHANGED | self.WORDING)
        self.assertEqual(
            set(table) - set(problems),
            {"taxpayer_name", "taxpayer_ssn"} | {
                f"f8959_line_{n}" for n in (*range(1, 8), *range(19, 23), 24)})
        self.assertEqual({p.kind for p in problems.values()}, {engine.TEXT})
        # Lines 9 and 16 kept their words; only the Part heading differs.
        rrta = ("Additional Medicare Tax on Railroad Retirement Tax Act "
                "(RRTA) Compensation")
        self.assertEqual(problems["f8959_line_9"].printed, rrta)
        self.assertEqual(problems["f8959_line_16"].printed,
                         "Additional Medicare Tax on Self-Employment Income")


class ShiftedTextTests(unittest.TestCase):
    """Another poppler version may report text a little higher or lower."""

    def test_two_points_in_any_direction_change_no_result(self):
        real = engine._read
        for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2), (0, -1)):
            def shifted(template, mtime, dx=dx, dy=dy):
                form = real(template, mtime)
                return engine.Form(tuple(tuple(
                    dataclasses.replace(w, x0=w.x0 + dx, x1=w.x1 + dx,
                                        y0=w.y0 + dy, y1=w.y1 + dy)
                    for w in page) for page in form.words), form.fields)

            result = unittest.TestResult()
            suite = unittest.TestSuite()
            for case in (PrintedLineGateTests, NegativeControl1040Tests,
                         NegativeControl8959Tests):
                suite.addTests(
                    unittest.TestLoader().loadTestsFromTestCase(case))
            with mock.patch.object(engine, "_read", shifted):
                suite.run(result)
            with self.subTest(dx=dx, dy=dy):
                self.assertEqual(result.testsRun, 3)
                self.assertEqual(result.failures + result.errors, [])


class MissingToolTests(unittest.TestCase):
    def test_the_gate_fails_and_never_skips_without_pdftotext(self):
        engine._read.cache_clear()
        self.addCleanup(engine._read.cache_clear)
        result = unittest.TestResult()
        suite = unittest.TestSuite()
        for case in (PrintedLineGateTests, NegativeControl1040Tests,
                     NegativeControl8959Tests):
            suite.addTests(unittest.TestLoader().loadTestsFromTestCase(case))
        with mock.patch("shutil.which", return_value=None):
            suite.run(result)
        # One failure for each gated form, and one for each control.
        self.assertEqual((len(result.failures), result.errors, result.skipped),
                         (len(_gated()) + 2, [], []))
        for _, trace in result.failures:
            self.assertIn("install poppler", trace)


if __name__ == "__main__":
    unittest.main()
