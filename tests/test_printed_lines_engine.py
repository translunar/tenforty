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
    MISSING, TEXT, WRONG_PLACE, BoxRow, CaptionRow, GridRow, LineRow, Problem,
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


class WrappedColumnHeadingTests(unittest.TestCase):
    """Schedule D prints "Proceeds" over "(sales price)"."""

    def test_a_heading_over_two_rows(self):
        grid = f"{_P1}.Table_PartII[0].Row9[0]"
        for column, own in (("Proceeds (sales price)", "f1_31[0]"),
                            ("Cost (or other basis)", "f1_32[0]"),
                            ("(sales price)", "f1_31[0]"),
                            ("(sales price) Proceeds", None),
                            ("Proceeds (or other basis)", None)):
            for leaf in ("f1_31[0]", "f1_32[0]"):
                with self.subTest(column=column, leaf=leaf):
                    problem = check(LineRow(
                        "9", "Totals for all transactions reported on",
                        "Long-Term Capital Gains and Losses—Generally Assets "
                        "Held More Than One Year", column=column),
                        f"{grid}.{leaf}", _2026 / "f1040sd.pdf")
                    self.assertEqual(problem is None, leaf == own)


class LongColumnHeadingTests(unittest.TestCase):
    """Form 8962 wraps its column headings over up to five rows."""

    def test_each_heading_fits_only_its_own_column(self):
        part = ("Premium Tax Credit Claim and Reconciliation of Advance "
                "Payment of Premium Tax Credit")
        headings = (
            "(c) Monthly contribution amount (amount from line 8b or "
            "alternative marriage monthly calculation)",
            "(d) Monthly maximum premium assistance (subtract (c) from (b); "
            "if zero or less, enter -0-)")
        for n, heading in enumerate(headings):
            for place in range(6):
                with self.subTest(heading, place=place):
                    self.assertEqual(check(
                        LineRow("13", "February", part, heading),
                        f"{_P1}.Part2_Table2[0].BodyRow2[0].f1_{24 + place}[0]",
                        _2026 / "f8962.pdf") is None, place == n + 2)


class PartHeadingTests(unittest.TestCase):
    def test_a_closing_see_instructions_is_not_part_of_the_heading(self):
        heading = ("Short-Term Capital Gains and Losses—Generally Assets "
                   "Held One Year or Less")
        for part, sound in ((heading, True),
                            (f"{heading} (see instructions)", True),
                            (heading.replace("Short", "Long"), False),
                            (heading.removesuffix(" or Less"), False)):
            with self.subTest(part=part):
                problem = check(
                    LineRow("7", "Net short-term capital gain or (loss).",
                            part), f"{_P1}.f1_22[0]", _2026 / "f1040sd.pdf")
                self.assertEqual(problem is None, sound)


    def test_a_closing_continued_is_not_part_of_the_heading(self):
        # Schedule 2's page 2 goes on with Part II.
        for part, sound in (("Additional Taxes", True),
                            ("Additional Taxes (continued)", True),
                            ("Tax", False), ("Taxes", False),
                            ("Additional", False)):
            with self.subTest(part=part):
                problem = check(
                    LineRow("15", "Add lines 4 through 11 and line 14", part),
                    "form1[0].Page2[0].f2_07[0]", _2026 / "f1040s2.pdf")
                self.assertEqual(problem is None, sound)


class BoxOfANumberedQuestionTests(unittest.TestCase):
    """Schedule D's lines 20 and 22 print the same words beside "Yes"."""
    FORM = _2026 / "f1040sd.pdf"
    WORDS = "Yes. Complete the Qualified Dividends and Capital Gain"
    YES_20 = "topmostSubform[0].Page2[0].c2_2[0]"
    YES_22 = "topmostSubform[0].Page2[0].c2_3[0]"

    def _check(self, path, line, words=WORDS):
        return check(BoxRow(words, "right", line=line), path, self.FORM, "/1")

    def test_the_line_tells_them_apart(self):
        for path, line, other in ((self.YES_20, "20", "22"),
                                  (self.YES_22, "22", "20")):
            with self.subTest(line=line):
                self.assertIsNone(self._check(path, line))
                self.assertEqual(self._check(path, other).kind, WRONG_PLACE)

    def test_without_the_line_the_row_says_too_little(self):
        with self.assertRaisesRegex(TableError, "more than one box"):
            self._check(self.YES_20, None)

    def test_the_words_still_count(self):
        self.assertEqual(self._check(
            self.YES_20, "20", "No. Complete the Schedule D").kind,
            WRONG_PLACE)

    def test_a_lettered_line(self):
        # Schedule E lines A and B: one "Yes" and one "No" on each row.
        for box, own in (("c1_1[0]", "A"), ("c1_2[0]", "B")):
            for line in "AB":
                with self.subTest(box=box, line=line):
                    problem = check(BoxRow("Yes", "right", line=line),
                                    f"{_P1}.{box}", _2026 / "f1040se.pdf",
                                    "/1")
                    self.assertEqual(problem is None, line == own)


class CaptionTests(unittest.TestCase):
    def _check(self, words, side, leaf):
        return check(CaptionRow(words, side), f"{_P1}.{leaf}", _F1040)

    def test_above(self):
        self.assertIsNone(self._check("Last name", "above", "f1_15[0]"))
        self.assertIsNotNone(self._check("Last name", "above", "f1_14[0]"))

    def test_above_after_the_letter_of_its_line(self):
        form = _2026 / "f1040sc.pdf"
        words = "Principal business or profession, including product"
        self.assertIsNone(check(CaptionRow(words, "above"),
                                f"{_P1}.f1_3[0]", form))
        for wrong, leaf in ((words, "f1_5[0]"),
                            ("business or profession, including", "f1_3[0]"),
                            ("C " + words, "f1_3[0]")):
            with self.subTest(wrong, leaf=leaf):
                self.assertIsNotNone(check(CaptionRow(wrong, "above"),
                                           f"{_P1}.{leaf}", form))

    def test_left_over_a_wrapped_caption(self):
        self.assertIsNone(self._check(
            "if the qualifying person is a child but not your dependent:",
            "left", "f1_29[0]"))

    def test_left_past_a_checkbox_and_a_wide_gap(self):
        self.assertIsNone(self._check("PSO 3", "left", "f1_67[0]"))
        self.assertIsNotNone(self._check("Rollover", "left", "f1_67[0]"))


class LetteredRowTests(unittest.TestCase):
    """Schedule E's lists: a caption over the column, a letter on each row."""

    _FORM = _2026 / "f1040se.pdf"
    _AF, _GK = f"{_P2}.Table_Line28a-f[0]", f"{_P2}.Table_Line28g-k[0]"
    # caption: the list, and its spaces from row A down
    _COLUMNS = {
        "Number and street": (f"{_P1}.Line1aTable[0]", (3, 8, 13)),
        "Apt. no.": (f"{_P1}.Line1aTable[0]", (4, 9, 14)),
        "ZIP code": (f"{_P1}.Line1aTable[0]", (7, 12, 17)),
        "Type of property (from list below)": (
            f"{_P1}.Table_Line1b[0]", (18, 19, 20)),
        "(a) Name": (_AF, (6, 9, 12, 15)),
        "(b) Enter P for partnership; S for S": (_AF, (7, 10, 13, 16)),
        "(d) Employer identification number": (_AF, (8, 11, 14, 17)),
    }

    def _spaces(self):
        for caption, (table, leaves) in self._COLUMNS.items():
            page = "f1" if table.startswith(_P1) else "f2"
            for letter, n in zip("ABCD", leaves):
                yield caption, letter, f"{table}.Row{letter}[0].{page}_{n}[0]"

    def test_each_space_passes_only_under_its_caption_and_letter(self):
        spaces = list(self._spaces())
        self.assertEqual(len(spaces), 24)
        for caption, letter, _ in spaces:
            for own_caption, own_letter, path in spaces:
                with self.subTest(caption=caption, letter=letter, path=path):
                    self.assertEqual(
                        check(CaptionRow(caption, "above", letter), path,
                              self._FORM) is None,
                        (caption, letter) == (own_caption, own_letter))

    def test_without_a_letter_only_the_top_row_passes(self):
        for caption, letter, path in self._spaces():
            with self.subTest(caption=caption, letter=letter):
                self.assertEqual(
                    check(CaptionRow(caption, "above"), path, self._FORM)
                    is None, letter == "A")

    def test_a_second_list_under_the_first_is_not_its_column(self):
        # Columns (a) and (g) start at the same left edge.
        self.assertIsNotNone(check(
            CaptionRow("(a) Name", "above", "A"),
            f"{self._GK}.RowA[0].f2_18[0]", self._FORM))

    def test_a_checkbox_under_a_caption_wider_than_itself(self):
        captions = {
            "(c) Check if foreign partnership": (2, 5, 8, 11),
            "(e) Check if basis computation is required": (3, 6, 9, 12),
            "(f) Check if any amount is not at risk": (4, 7, 10, 13)}
        boxes = [(caption, letter, f"{self._AF}.Row{letter}[0].c2_{n}[0]")
                 for caption, leaves in captions.items()
                 for letter, n in zip("ABCD", leaves)]
        for caption, letter, _ in boxes:
            for own_caption, own_letter, path in boxes:
                with self.subTest(caption=caption, letter=letter, path=path):
                    self.assertEqual(
                        check(BoxRow(caption, "above", letter), path,
                              self._FORM, "/1") is None,
                        (caption, letter) == (own_caption, own_letter))


class LineWordsAmongHeadingsTests(unittest.TestCase):
    """A line whose own words share their rows with the column headings."""

    _FORM = _2026 / "f1040se.pdf"
    _DAYS = f"{_P1}.Table_Line2[0]"
    _GK = f"{_P2}.Table_Line28g-k[0]"

    def _check(self, path, **changes):
        line_2 = LineRow(
            "2", "For each rental real estate property listed above,",
            part="Income or Loss From Rental Real Estate and Royalties",
            column="Personal use days", row=1)
        return check(dataclasses.replace(line_2, **changes), path, self._FORM)

    def test_words_that_wrap_beside_a_heading(self):
        path = f"{self._DAYS}.RowB[0].f1_24[0]"
        self.assertIsNone(self._check(path, row=2))
        self.assertIsNotNone(self._check(path, row=1))
        self.assertIsNotNone(self._check(path, row=2,
                                         column="Fair rental days"))
        self.assertIsNotNone(self._check(path, row=2, line="3"))
        for words in ("above, report the number of fair rental",
                      "For each rental real estate property owned",
                      "Personal use", "Type of property"):
            with self.subTest(words):
                self.assertIsNotNone(self._check(path, row=2, words=words))

    def test_words_printed_a_row_below_the_number(self):
        columns = {
            "(g) Passive loss allowed (attach Form 8582 if required)": 18,
            "(i) Nonpassive loss allowed (see Schedule K-1)": 20,
            "(k) Nonpassive income from Schedule K-1": 22}
        line_28 = dict(
            line="28", words="(a) Name",
            part="Income or Loss From Partnerships and S Corporations")
        for column in columns:
            for leaf in columns.values():
                for n, letter in enumerate("ABCD"):
                    path = f"{self._GK}.Row{letter}[0].f2_{leaf + 5 * n}[0]"
                    with self.subTest(column=column, path=path):
                        self.assertEqual(
                            self._check(path, **line_28, column=column,
                                        row=2) is None,
                            leaf == columns[column] and letter == "B")

    def test_a_total_under_the_list_is_not_its_line(self):
        self.assertIsNotNone(self._check(
            f"{_P2}.f2_42[0]", line="28", words="(a) Name",
            part="Income or Loss From Partnerships and S Corporations",
            column="(k) Nonpassive income from Schedule K-1", row=5))


class PropertyGridTests(unittest.TestCase):
    """Schedule E lines 5 to 12 under columns A, B and C. The letters are
    also printed higher on the page, beside lines 1a, 1b and 2."""

    _LINES = {"8": ("Commissions", 43), "9": ("Insurance", 46),
              "10": ("Legal and other professional fees", 49),
              "11": ("Management fees", 52)}

    def test_each_cell_passes_only_on_its_line_and_column(self):
        for line, (words, _) in self._LINES.items():
            for column in "ABC":
                row = LineRow(
                    line, words, column=column,
                    part="Income or Loss From Rental Real Estate and Royalties")
                for own_line, (_, leaf) in self._LINES.items():
                    for n, own_column in enumerate("ABC"):
                        path = (f"{_P1}.Table_Expenses[0].Line{own_line}[0]"
                                f".f1_{leaf + n}[0]")
                        with self.subTest(line=line, column=column, path=path):
                            self.assertEqual(
                                check(row, path, _2026 / "f1040se.pdf")
                                is None,
                                (line, column) == (own_line, own_column))


class GridTests(unittest.TestCase):
    """Form 8582's lists of activities, whose rows have no number or letter."""

    _FORM = _2026 / "f8582.pdf"
    _IV = "Complete This Part Before Part I, Lines 1a, 1b, and 1c."
    _VI = "Use This Part if an Amount Is Shown on Part II, Line 9."
    _VII = "Allocation of Unallowed Losses."

    def _cells(self):
        """(part, column, row) -> field, over three lists."""
        place = ("Form or schedule and line number to be reported on "
                 "(see instructions)")
        for part, table, leaf, columns, totals in (
                (self._IV, f"{_P1}.Table_PartIV[0]", 20, (
                    "Name of activity", "(a) Net income (line 1a)",
                    "(b) Net loss (line 1b)", "(c) Unallowed loss (line 1c)",
                    "(d) Gain", "(e) Loss"),
                 {"(a) Net income (line 1a)": "Table_PartIV[0].Row6[0].f1_50",
                  "(c) Unallowed loss (line 1c)":
                      "Table_PartIV[0].Row6[0].f1_52"}),
                (self._VI, f"{_P2}.Table_PartVI[0]", 36, (
                    "Name of activity", place, "(a) Loss", "(b) Ratio",
                    "(c) Special allowance",
                    "(d) Subtract column (c) from column (a)."),
                 {"(a) Loss": "f2_66", "(c) Special allowance": "f2_68",
                  "(d) Subtract column (c) from column (a).": "f2_69"}),
                (self._VII, f"{_P2}.Table_PartVII[0]", 70, (
                    "Name of activity", place, "(a) Loss", "(b) Ratio",
                    "(c) Unallowed loss"),
                 {"(a) Loss": "f2_95", "(c) Unallowed loss": "f2_97"})):
            page = table.split(".Table")[0]
            for row in range(5):
                for n, column in enumerate(columns):
                    number = leaf + len(columns) * row + n
                    yield (part, column, str(row + 1)), (
                        f"{table}.Row{row + 1}[0]."
                        f"f{1 if page == _P1 else 2}_{number}[0]")
            for column, name in totals.items():
                yield (part, column, "Total"), f"{page}.{name}[0]"

    def test_each_cell_passes_only_in_its_own_place(self):
        cells = list(self._cells())
        self.assertEqual(len(cells), 92)
        for place, _ in cells:
            for own, path in cells:
                with self.subTest(place=place, path=path):
                    part, column, row = place
                    self.assertEqual(check(GridRow(part, column, row), path,
                                           self._FORM) is None, place == own)

    def test_a_list_with_no_column_headings(self):
        """Schedule C Part V. Its two columns cannot be told apart."""
        form = _2026 / "f1040sc.pdf"
        part = ("Other Expenses. List below business expenses not included "
                "on lines 8–27a, or line 30.")
        for row in range(1, 10):
            for place in range(1, 10):
                for leaf in (13 + 2 * place, 14 + 2 * place):
                    with self.subTest(row=row, leaf=leaf):
                        self.assertEqual(check(
                            GridRow(part, None, str(row)),
                            f"{_P2}.f2_{leaf}[0]", form) is None,
                            row == place)
        for wrong, leaf in ((GridRow(part, None, "10"), 33),       # line 48
                            (GridRow(part, "Amount", "1"), 16),
                            (GridRow("Cost of Goods Sold", None, "1"), 16)):
            with self.subTest(wrong):
                self.assertIsNotNone(check(wrong, f"{_P2}.f2_{leaf}[0]", form))

    def test_a_heading_left_out_of_the_row_is_not_overlooked(self):
        self.assertIsNotNone(check(
            GridRow(self._VI, None, "1"),
            f"{_P2}.Table_PartVI[0].Row1[0].f2_40[0]", self._FORM))

    def test_part_of_a_heading_is_not_enough(self):
        path = f"{_P2}.Table_PartVI[0].Row1[0].f2_40[0]"
        self.assertIsNone(check(
            GridRow(self._VI, "(c) Special allowance", "1"), path, self._FORM))
        for column in ("allowance", "(c) Special", "Special allowance"):
            with self.subTest(column):
                self.assertIsNotNone(check(
                    GridRow(self._VI, column, "1"), path, self._FORM))


class LoadTableTests(unittest.TestCase):
    def _load(self, text, amounts=frozenset()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.yaml"
            path.write_text(text)
            return load_table(path, amounts)

    def test_a_good_table(self):
        self.assertEqual(
            self._load('k: {kind: line, line: "1a", words: "Wages"}'),
            {"k": LineRow("1a", "Wages")})

    def test_a_grid(self):
        for row in ("3", "Total"):
            self.assertEqual(
                self._load('k: {kind: grid, part: "P", column: "(a)", '
                           f'row: "{row}"}}'), {"k": GridRow("P", "(a)", row)})
        self.assertEqual(self._load('k: {kind: grid, part: "P", row: "1"}'),
                         {"k": GridRow("P", None, "1")})

    def test_printed_words_may_hold_an_amount_only_for_a_named_key(self):
        text = 'k: {kind: line, line: "5", words: "Enter $1,000"}'
        self.assertEqual(self._load(text, {"k"}),
                         {"k": LineRow("5", "Enter $1,000")})
        for keys in (set(), {"other"}):
            with self.assertRaises(TableError):
                self._load(text, keys)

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
            "grid row in words":
                'k: {kind: grid, part: "P", column: "(a)", row: "last"}',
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
