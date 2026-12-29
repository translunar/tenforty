# tests/test_diff_pdf_fields.py
"""Field-inventory differ: names, widget types and positions. Its verdict is
triage only. Matching names do not show that a field is still on the same
printed line, and neither does an unmoved field; the printed-line test
decides that."""
import contextlib
import io
import unittest
from unittest import mock

from scripts.diff_pdf_fields import diff, inventory, main, moved_fields
from tests.helpers import REPO_ROOT


class DiffLogicTests(unittest.TestCase):
    def test_identical_inventories(self):
        inv = {"a[0]": "/Tx", "b[0]": "/Btn"}
        result = diff(inv, dict(inv))
        self.assertTrue(result.identical)
        self.assertEqual(result.added, ())
        self.assertEqual(result.removed, ())
        self.assertEqual(result.retyped, ())

    def test_added_removed_retyped(self):
        old = {"a[0]": "/Tx", "b[0]": "/Btn", "c[0]": "/Tx"}
        new = {"a[0]": "/Tx", "b[0]": "/Tx", "d[0]": "/Tx"}
        result = diff(old, new)
        self.assertFalse(result.identical)
        self.assertEqual(result.added, ("d[0]",))
        self.assertEqual(result.removed, ("c[0]",))
        self.assertEqual(result.retyped, ("b[0]",))


class InventoryTests(unittest.TestCase):
    def test_real_template_self_diff_is_identical(self):
        template = REPO_ROOT / "pdfs" / "federal" / "2025" / "f1040sa.pdf"
        inv = inventory(template)
        self.assertGreater(len(inv), 10)
        self.assertTrue(diff(inv, inventory(template)).identical)


def _template(year: int, stem: str):
    return REPO_ROOT / "pdfs" / "federal" / str(year) / f"{stem}.pdf"


class MovedFieldsTests(unittest.TestCase):
    def _moved(self, stem: str) -> set[str]:
        return {path.split(".")[-1] for path in moved_fields(
            _template(2025, stem), _template(2026, stem))}

    def test_form_8959_kept_its_names_and_moved_sixteen_fields(self):
        self.assertTrue(diff(inventory(_template(2025, "f8959")),
                             inventory(_template(2026, "f8959"))).identical)
        moved = self._moved("f8959")
        self.assertEqual(
            moved, {f"f1_{n}[0]" for n in (*range(10, 19), *range(20, 27))}
        )
        # Line 17's field did not move, yet the line means something else in
        # 2026: an unmoved field proves nothing either.
        self.assertNotIn("f1_19[0]", moved)

    def test_a_one_point_nudge_is_not_a_move(self):
        self.assertEqual(self._moved("f1040sb"), set())


class ReportTests(unittest.TestCase):
    def _run(self, stem: str) -> tuple[int, str]:
        out = io.StringIO()
        argv = ["diff_pdf_fields.py", "--old", str(_template(2025, stem)),
                "--new", str(_template(2026, stem))]
        with (mock.patch("sys.argv", argv), contextlib.redirect_stdout(out),
              self.assertRaises(SystemExit) as stop):
            main()
        return stop.exception.code, out.getvalue()

    def test_matching_names_are_not_called_safe(self):
        code, text = self._run("f8959")
        self.assertEqual(code, 0)
        self.assertNotIn("inherit", text)
        self.assertIn("printed-line test", text)
        self.assertEqual(text.count("moved    "), 16)

    def test_changed_names_exit_1(self):
        code, text = self._run("f1040")
        self.assertEqual(code, 1)
        self.assertIn("CHANGED: 57 added, 47 removed", text)
