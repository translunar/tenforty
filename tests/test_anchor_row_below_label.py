"""ROW_BELOW_LABEL: a field on the row directly below a print-once phrase,
with a blank gap between them. Schedule D line 22 prints one between its
question and the "Yes" box, 0.6 pt more than a wrapped label allows."""
import unittest

from tenforty.declarations import registry
from tenforty.declarations.anchors import LabelRelation, NearLabel
from tenforty.verification import anchors
from tests.helpers import REPO_ROOT

_YEARS = (2021, 2022, 2023, 2024, 2025)
_P2 = "topmostSubform[0].Page2[0]."
_ANSWERS = {"17": "c2_1[0]", "17(No)": "c2_1[1]",
            "20": "c2_2[0]", "20(No)": "c2_2[1]",
            "22": "c2_3[0]", "22(No)": "c2_3[1]"}


def _template(year):
    return REPO_ROOT / "pdfs" / "federal" / str(year) / "f1040sd.pdf"


class BoundaryTests(unittest.TestCase):
    """Both sides of every bound. Boxes are x0, y0, x1, y1, y going up."""
    PHRASE = (64.8, 300.0, 254.2, 311.0)

    def _ok(self, x0=66.8, top=286.0):
        return anchors._near_label(
            NearLabel("p", LabelRelation.ROW_BELOW_LABEL), "F",
            (x0, top - 8, x0 + 8, top), self.PHRASE) is None

    def test_the_gap(self):
        self.assertTrue(self._ok())
        self.assertTrue(self._ok(top=300.0))
        self.assertFalse(self._ok(top=300.01))
        self.assertTrue(self._ok(top=300.01 - anchors.NEXT_ROW_PT))
        self.assertFalse(self._ok(top=300.0 - anchors.NEXT_ROW_PT))

    def test_the_field_begins_under_the_phrase(self):
        left = 64.8 - anchors.COLUMN_PT
        self.assertTrue(self._ok(x0=left + 0.01))
        self.assertFalse(self._ok(x0=left))
        self.assertTrue(self._ok(x0=254.19))
        self.assertFalse(self._ok(x0=254.2))


class ScheduleDAnswerPlacementTests(unittest.TestCase):
    def test_each_answer_is_placed_and_every_other_box_refused(self):
        for year in _YEARS:
            lines = {ln.line: ln for ln in
                     registry.for_form(("federal", "sch_d"), year).lines}
            for line in _ANSWERS:
                for other, box in _ANSWERS.items():
                    with self.subTest(year=year, line=line, box=other):
                        finding = anchors.evaluate(
                            lines[line].anchor, _P2 + box, _template(year))
                        if other == line:
                            self.assertIsNone(finding)
                        else:
                            self.assertIsNotNone(finding)


if __name__ == "__main__":
    unittest.main()
