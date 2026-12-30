"""The printed-line engine, on real 2026 forms with field paths written out.

These tests judge the engine, so they may name fields. The tables in
tests/fixtures/printed_lines/ must not.
"""
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import _printed_lines as engine
from tests._printed_lines import (
    MISSING, TEXT, WRONG_PLACE, BoxRow, CaptionRow, LineRow, Problem,
    TableError, check, load_table,
)
from tests.helpers import REPO_ROOT

_2026 = REPO_ROOT / "pdfs" / "federal" / "2026"
_F1040 = _2026 / "f1040.pdf"
_P1 = "topmostSubform[0].Page1[0]"
_P2 = "topmostSubform[0].Page2[0]"


class NumberedLineTests(unittest.TestCase):
    def _check(self, line, words, leaf, page=_P1, **more):
        return check(LineRow(line, words, **more), f"{page}.{leaf}", _F1040)

    def test_the_right_field_passes(self):
        self.assertIsNone(self._check("9", "Add lines 1z, 2b,", "f1_73[0]"))

    def test_the_rows_above_and_below_fail(self):
        # Line 20's box is f2_13; 19 and 21 are one row, 12 pt, away.
        words = "Amount from Schedule 3, line 8"
        self.assertIsNone(self._check("20", words, "f2_13[0]", _P2))
        for leaf, number in (("f2_12[0]", "19"), ("f2_14[0]", "21")):
            with self.subTest(leaf=leaf):
                self.assertEqual(self._check("20", words, leaf, _P2),
                                 Problem(WRONG_PLACE, number))

    def test_two_boxes_on_one_row_are_told_apart(self):
        for a, b, a_words, b_words, a_leaf, b_leaf in (
                ("2a", "2b", "Tax-exempt interest", "Taxable interest",
                 "f1_58[0]", "f1_59[0]"),
                ("4a", "4b", "IRA distributions", "Taxable amount",
                 "f1_62[0]", "f1_63[0]")):
            with self.subTest(row=a):
                self.assertIsNone(self._check(a, a_words, a_leaf))
                self.assertIsNone(self._check(b, b_words, b_leaf))
                self.assertEqual(self._check(a, a_words, b_leaf),
                                 Problem(WRONG_PLACE, b))
                self.assertEqual(self._check(b, b_words, a_leaf),
                                 Problem(WRONG_PLACE, a))

    def test_the_write_in_beside_line_16_is_not_line_16(self):
        words = "Tax (see instructions). Check if any from Form(s):"
        self.assertIsNone(self._check("16", words, "f2_09[0]", _P2))
        self.assertEqual(self._check("16", words, "f2_08[0]", _P2),
                         Problem(WRONG_PLACE, ""))

    def test_a_checkbox_between_number_and_field_blocks_the_match(self):
        # The nearest thing printed left of the line 16 write-in is "3", the
        # caption of a checkbox that sits between them.
        form = engine.read_form(_F1040)
        field = form.fields[f"{_P2}.f2_08[0]"]
        self.assertEqual(engine._left_of(form, field)[-1].text, "3")
        self.assertIsNone(engine._number_beside(form, field))

    def test_a_word_between_number_and_field_blocks_the_match(self):
        # Page 1, "Enter type and amount:" stands between "1h" and the space.
        self.assertEqual(
            self._check("1h", "Other earned income", "f1_54[0]"),
            Problem(WRONG_PLACE, ""))

    def test_the_words_must_match(self):
        self.assertEqual(
            self._check("20", "Amount from Schedule 2, line 3", "f2_13[0]",
                        _P2),
            Problem(TEXT, "Amount from Schedule 3, line 8"))

    def test_a_part_must_be_stated_where_the_form_prints_one(self):
        row = LineRow("9", "Enter the following amount for your filing status:")
        with self.assertRaisesRegex(TableError, "Part"):
            check(row, f"{_P1}.f1_11[0]", _2026 / "f8959.pdf")

    def test_the_part_must_match(self):
        words = "Enter the following amount for your filing status:"
        heading = ("Additional Medicare Tax on Railroad Retirement Tax Act "
                   "(RRTA) Compensation")
        for part, expected in (
                (heading, None),
                ("Additional Medicare Tax on Self-Employment Income",
                 Problem(TEXT, heading)),
                ("Additional Medicare Tax", Problem(TEXT, heading))):
            with self.subTest(part=part):
                self.assertEqual(
                    check(LineRow("9", words, part=part),
                          f"{_P1}.f1_11[0]", _2026 / "f8959.pdf"), expected)

    def test_a_repeated_number_and_words_do_not_reach_past_another_line(self):
        # Form 8582 page 1 prints "1c" as a line in Part I and again as a
        # worksheet heading. The worksheet cell under the heading is not
        # line 1c, though "1c" is the nearest thing to its left.
        template = _2026 / "f8582.pdf"
        form = engine.read_form(template)
        (path,) = [p for p in form.fields if p.endswith("f1_50[0]")]
        self.assertEqual(
            engine._number_beside(form, form.fields[path]).text, "1c")
        row = LineRow("1c", "Prior-years' unallowed losses",
                      part="2026 Passive Activity Loss")
        (right,) = [p for p in form.fields if p.endswith("f1_5[0]")]
        self.assertIsNone(check(row, right, template))
        self.assertEqual(check(row, path, template),
                         Problem(WRONG_PLACE, "d"))

    def test_a_field_not_on_the_form(self):
        self.assertEqual(self._check("9", "Add lines", "f1_999[0]"),
                         Problem(MISSING, ""))

    def test_a_checkbox_is_not_an_entry(self):
        # Schedule C prints "32a" right beside a checkbox.
        template = _2026 / "f1040sc.pdf"
        form = engine.read_form(template)
        path = f"{_P1}.c1_7[0]"
        self.assertEqual(
            engine._number_beside(form, form.fields[path]).text, "32a")
        self.assertEqual(
            check(LineRow("32a", "All investment is at risk.",
                          part="Expenses."), path, template),
            Problem(WRONG_PLACE, "a checkbox"))


class ColumnTests(unittest.TestCase):
    _SCH_D = _2026 / "f1040sd.pdf"
    _PART = ("Short-Term Capital Gains and Losses—Generally Assets Held One "
             "Year or Less (see instructions)")
    _ROW_1B = f"{_P1}.Table_PartI[0].Row1b[0]"

    def _schedule_d(self, path, column="(h)", line="1b"):
        return check(LineRow(line, "Totals for all transactions reported on",
                             part=self._PART, column=column),
                     path, self._SCH_D)

    def test_the_right_column_passes(self):
        self.assertIsNone(self._schedule_d(f"{self._ROW_1B}.f1_10[0]"))
        self.assertIsNone(self._schedule_d(f"{self._ROW_1B}.f1_7[0]", "(d)"))

    def test_the_wrong_column_fails(self):
        self.assertEqual(
            self._schedule_d(f"{self._ROW_1B}.f1_9[0]").kind, WRONG_PLACE)

    def test_the_rows_above_and_below_fail(self):
        for path in (f"{_P1}.Table_PartI[0].Row1a[0].f1_6[0]",
                     f"{_P1}.Table_PartI[0].Row2[0].f1_14[0]"):
            with self.subTest(path=path):
                self.assertIn(self._schedule_d(path).kind, (WRONG_PLACE, TEXT))

    def test_a_loss_printed_in_parentheses(self):
        self.assertIsNone(check(
            LineRow("6", "Short-term capital loss carryover.",
                    part=self._PART), f"{_P1}.f1_21[0]", self._SCH_D))

    def test_the_nth_row_of_a_list(self):
        row = LineRow("1", "List name of payer.", part="Interest",
                      column="Amount", row=2)
        template = _2026 / "f1040sb.pdf"
        self.assertIsNone(check(row, f"{_P1}.f1_06[0]", template))
        self.assertEqual(check(row, f"{_P1}.f1_08[0]", template),
                         Problem(WRONG_PLACE, "row 3"))


class ListWithoutAHeadingTests(unittest.TestCase):
    """Schedule B's payer names: blank spaces under the line's own words, with
    no heading over them. The amounts beside them do have one."""
    _SCH_B = _2026 / "f1040sb.pdf"
    _INTEREST = ("1", "List name of payer. If any interest is from", "Interest")
    _DIVIDENDS = ("5", "List name of payer:", "Ordinary Dividends")

    def _payer(self, line, field, row):
        number, words, part = line
        return check(LineRow(number, words, part=part, row=row),
                     f"{_P1}.{field}", self._SCH_B)

    def test_each_payer_space(self):
        for line, field, row in (
                (self._INTEREST, "Line1_ReadOrder[0].f1_03[0]", 1),
                (self._INTEREST, "f1_05[0]", 2),
                (self._INTEREST, "f1_29[0]", 14),
                (self._DIVIDENDS, "ReadOrderControl[0].f1_34[0]", 1),
                (self._DIVIDENDS, "f1_36[0]", 2),
                (self._DIVIDENDS, "f1_62[0]", 15)):
            with self.subTest(field=field):
                self.assertIsNone(self._payer(line, field, row))

    def test_a_neighbouring_space_fails(self):
        self.assertEqual(self._payer(self._INTEREST, "f1_07[0]", 2),
                         Problem(WRONG_PLACE, "row 3"))

    def test_the_amount_beside_the_payer_fails(self):
        self.assertEqual(
            self._payer(self._INTEREST, "f1_06[0]", 2).kind, WRONG_PLACE)

    def test_a_payer_in_the_other_part_fails(self):
        self.assertIsNotNone(self._payer(self._INTEREST, "f1_36[0]", 2))
        self.assertIsNotNone(self._payer(self._DIVIDENDS, "f1_05[0]", 2))

    def test_a_part_heading_on_two_rows_is_read_whole(self):
        row = LineRow("6", "Add the amounts on line 5. Enter the",
                      part="Ordinary Dividends")
        self.assertIsNone(check(row, f"{_P1}.f1_64[0]", self._SCH_B))
        self.assertEqual(
            check(LineRow(row.line, row.words, part="Ordinary"),
                  f"{_P1}.f1_64[0]", self._SCH_B),
            Problem(TEXT, "Ordinary Dividends"))


class NumberAboveTheSpaceTests(unittest.TestCase):
    """Form 4868 Part I: the space is under its own number and words."""
    _F4868 = _2026 / "f4868.pdf"
    _PART_I = f"{_P1}.PartI_ReadOrder[0]"

    def _check(self, line, words, field, part="Identification"):
        return check(LineRow(line, words, part=part, number_beside_box=False),
                     f"{self._PART_I}.{field}", self._F4868)

    def test_each_numbered_space(self):
        for line, words, field in (
                ("1", "Your name(s) (see instructions)", "f1_4[0]"),
                ("2", "Your social security number", "f1_9[0]"),
                ("3", "Spouse's social security number", "f1_10[0]")):
            with self.subTest(line=line):
                self.assertIsNone(self._check(line, words, field))

    def test_a_space_under_another_line_fails(self):
        own = ("2", "Your social security number")
        self.assertIsNotNone(self._check(*own, "f1_10[0]"))
        self.assertIsNotNone(self._check(
            "3", "Spouse's social security number", "f1_9[0]"))
        # The address and city are lower down, under the name's space.
        for field in ("f1_5[0]", "f1_6[0]", "f1_7[0]", "f1_8[0]", "f1_9[0]"):
            with self.subTest(field=field):
                self.assertIsNotNone(self._check(
                    "1", "Your name(s) (see instructions)", field))

    def test_an_amount_in_the_part_beside_it_fails(self):
        for field in ("f1_11[0]", "f1_13[0]"):
            with self.subTest(field=field):
                self.assertEqual(check(
                    LineRow("1", "Your name(s) (see instructions)",
                            part="Identification", number_beside_box=False),
                    f"{_P1}.{field}", self._F4868),
                    Problem(WRONG_PLACE, "another Part"))

    def test_a_caption_belongs_only_to_the_space_under_it(self):
        for words, own in (("Address (see instructions)", "f1_5[0]"),
                           ("City, town, or post office", "f1_6[0]")):
            for field in ("f1_4[0]", "f1_5[0]", "f1_6[0]", "f1_9[0]"):
                with self.subTest(words=words, field=field):
                    problem = check(CaptionRow(words, "above"),
                                    f"{self._PART_I}.{field}", self._F4868)
                    self.assertEqual(problem is None, field == own)

    def test_a_caption_in_between_fails(self):
        # The form as printed, with the name's own space taken away.
        form = engine.read_form(self._F4868)
        fields = {path: f for path, f in form.fields.items()
                  if not path.endswith("f1_4[0]")}
        with mock.patch.object(engine, "_read", lambda *_: engine.Form(
                form.words, fields)):
            self.assertIsNotNone(self._check(
                "1", "Your name(s) (see instructions)", "f1_5[0]"))

    def test_the_part_heading_still_counts(self):
        self.assertEqual(
            self._check("2", "Your social security number", "f1_9[0]",
                        part="Individual Income Tax"),
            Problem(TEXT, "Identification"))

    def test_a_row_that_expects_the_number_beside_the_box_fails(self):
        self.assertEqual(check(
            LineRow("2", "Your social security number", part="Identification"),
            f"{self._PART_I}.f1_9[0]", self._F4868).kind, WRONG_PLACE)


class CheckboxInAColumnTests(unittest.TestCase):
    """Schedule B Part III: Yes and No boxes under two headings."""
    _SCH_B = _2026 / "f1040sb.pdf"
    _PART = "Foreign Accounts and Trusts"
    _7A = LineRow("7a", "At any time during 2026, did you have", part=_PART,
                  column="No", row=1)
    _8 = LineRow("8", "During 2026, did you receive a distribution from,",
                 part=_PART, column="No")
    _YES_7A, _NO_7A = (f"{_P1}.TagcorrectingSubform[0].c1_1[{n}]"
                       for n in (0, 1))
    _YES_FBAR, _NO_FBAR = (f"{_P1}.c1_2[{n}]" for n in (0, 1))
    _YES_8, _NO_8 = (f"{_P1}.c1_3[{n}]" for n in (0, 1))

    def _check(self, row, field, state="/2"):
        return check(row, field, self._SCH_B, state)

    def test_only_its_own_no_passes(self):
        follow_up = dataclasses.replace(self._7A, row=2)
        for row, own in ((self._7A, self._NO_7A), (follow_up, self._NO_FBAR),
                         (self._8, self._NO_8)):
            for field in (self._YES_7A, self._NO_7A, self._YES_FBAR,
                          self._NO_FBAR, self._YES_8, self._NO_8):
                with self.subTest(line=row.line, row=row.row, field=field):
                    problem = self._check(row, field)
                    (self.assertIsNone if field == own
                     else self.assertIsNotNone)(problem)

    def test_the_other_on_state_fails(self):
        self.assertEqual(self._check(self._8, self._NO_8, "/1"),
                         Problem(WRONG_PLACE, "on state /2, not /1"))

    def test_two_boxes_in_the_column_need_the_row(self):
        row = dataclasses.replace(self._7A, row=None)
        for field in (self._NO_7A, self._NO_FBAR):
            with self.subTest(field=field), self.assertRaisesRegex(
                    TableError, "must state the row"):
                self._check(row, field)

    def test_a_checkbox_needs_the_column(self):
        self.assertEqual(
            self._check(dataclasses.replace(self._8, column=None), self._NO_8),
            Problem(WRONG_PLACE, "a checkbox"))


class NumberNotBesideTheBoxTests(unittest.TestCase):
    _F4868 = _2026 / "f4868.pdf"
    _ROW = LineRow("4", "Estimate of total tax liability for 2026",
                   part="Individual Income Tax", number_beside_box=False)

    def test_form_4868(self):
        self.assertIsNone(check(self._ROW, f"{_P1}.f1_11[0]", self._F4868))
        self.assertEqual(
            check(self._ROW, f"{_P1}.f1_12[0]", self._F4868).printed, "5")

    def test_it_cannot_excuse_a_form_that_repeats_the_number(self):
        with self.assertRaisesRegex(TableError, "number_beside_box"):
            check(LineRow("9", "Add lines 1z, 2b,", number_beside_box=False),
                  f"{_P1}.f1_73[0]", _F1040)


class BoxTests(unittest.TestCase):
    _QUESTION = "dispose of a digital asset (or a financial interest in"

    def _digital(self, leaf, words="Yes", row=_QUESTION, state="/1"):
        return check(BoxRow(words, "right", row), f"{_P1}.{leaf}", _F1040,
                     state)

    def test_yes_and_no(self):
        self.assertIsNone(self._digital("c1_10[0]"))
        self.assertIsNone(self._digital("c1_10[1]", "No", state="/2"))
        self.assertEqual(self._digital("c1_10[1]"),
                         Problem(WRONG_PLACE, "No"))

    def test_a_repeated_caption_needs_its_row(self):
        with self.assertRaisesRegex(TableError, "more than one box"):
            self._digital("c1_10[0]", row=None)

    def test_another_questions_yes_fails(self):
        self.assertEqual(
            self._digital("c1_10[0]", row="another person to discuss").kind,
            WRONG_PLACE)

    def test_the_on_state_must_be_the_boxs_own(self):
        for state in ("/2", None):
            with self.subTest(state=state):
                self.assertEqual(self._digital("c1_10[0]", state=state).kind,
                                 WRONG_PLACE)

    def test_both_rows_of_a_wrapped_caption_level_with_the_box(self):
        # Text two points higher, as another poppler version may report it.
        real = engine._read

        def higher(template, mtime):
            form = real(template, mtime)
            return engine.Form(tuple(tuple(
                dataclasses.replace(w, y0=w.y0 + 2, y1=w.y1 + 2)
                for w in page) for page in form.words), form.fields)

        lived_apart = BoxRow("Check if your filing status is MFS or", "right")
        with mock.patch.object(engine, "_read", higher):
            self.assertIsNone(
                check(lived_apart, f"{_P1}.c1_34[0]", _F1040, "/1"))
            self.assertIsNotNone(
                check(lived_apart, f"{_P1}.c1_8[0]", _F1040, "/1"))

    def test_same_last_part_different_field(self):
        # c1_8[0] is HOH on the 2025 form's page and Single on 2026's.
        single = BoxRow("Single", "right")
        self.assertIsNone(check(single, f"{_P1}.c1_8[0]", _F1040, "/1"))
        self.assertEqual(
            check(single, f"{_P1}.c1_8[0]",
                  REPO_ROOT / "pdfs/federal/2025/f1040.pdf", "/4").printed,
            "Head of household (HOH)")


class CaptionTests(unittest.TestCase):
    def _check(self, words, side, leaf):
        return check(CaptionRow(words, side), f"{_P1}.{leaf}", _F1040)

    def test_above(self):
        self.assertIsNone(self._check("Last name", "above", "f1_15[0]"))
        self.assertIsNotNone(self._check("Last name", "above", "f1_14[0]"))

    def test_left_over_a_wrapped_caption(self):
        self.assertIsNone(self._check(
            "if the qualifying person is a child but not your dependent:",
            "left", "f1_29[0]"))

    def test_left_past_a_checkbox_and_a_wide_gap(self):
        self.assertIsNone(self._check("PSO 3", "left", "f1_67[0]"))
        self.assertIsNotNone(self._check("Rollover", "left", "f1_67[0]"))


class LoadTableTests(unittest.TestCase):
    def _load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.yaml"
            path.write_text(text)
            return load_table(path)

    def test_a_good_table(self):
        self.assertEqual(
            self._load('k: {kind: line, line: "1a", words: "Wages"}'),
            {"k": LineRow("1a", "Wages")})

    def test_bad_tables(self):
        for name, text in {
            "empty": "",
            "unknown kind": 'k: {kind: "field", words: "x"}',
            "missing attribute": 'k: {kind: line, line: "1"}',
            "unknown attribute":
                'k: {kind: line, line: "1", words: "x", page: "1"}',
            "unquoted number": 'k: {kind: line, line: 1, words: "x"}',
            "unquoted no": 'k: {kind: box, side: "right", words: No}',
            "not a line": 'k: {kind: line, line: "Part I", words: "x"}',
            "field path": 'k: {kind: caption, side: "above", words: "f1_14"}',
            "full path":
                'k: {kind: caption, side: "above", words: "Page1[0].x"}',
            "dollar amount":
                'k: {kind: line, line: "1", words: "Enter $1,000"}',
            "bad side": 'k: {kind: caption, side: "below", words: "x"}',
            "row not a number":
                'k: {kind: line, line: "1", words: "x", row: "last"}',
            "leftover questions": 'questions: ["unsure"]',
        }.items():
            with self.subTest(name), self.assertRaises(TableError):
                self._load(text)


class MissingToolTests(unittest.TestCase):
    def test_no_pdftotext_is_a_failure(self):
        engine._read.cache_clear()
        self.addCleanup(engine._read.cache_clear)
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(AssertionError, "install poppler"):
                check(CaptionRow("Last name", "above"), f"{_P1}.f1_15[0]",
                      _F1040)


if __name__ == "__main__":
    unittest.main()
