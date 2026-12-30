"""The Schedule P (540) amounts, read back from the form and its instructions.

This checks the typing. The second, independent reading is in
tests/params_attestations.
"""

import re
import unittest
from pathlib import Path

from pypdf import PdfReader

from tenforty import years
from tenforty.params import california

ROOT = Path(__file__).resolve().parent.parent / "pdfs" / "california"
SINGLE, JOINT, SEPARATE, HEAD, SURVIVING = (
    "single", "married_filing_jointly", "married_filing_separately",
    "head_of_household", "qualifying_widow")
ROWS = ((SINGLE, HEAD), (JOINT, SURVIVING), (SEPARATE,))


def by_status(amounts):
    return {status: int(amount.replace(",", ""))
            for row, amount in zip(ROWS, amounts, strict=True)
            for status in row}


class SchedulePAmountsTests(unittest.TestCase):
    def each_year(self, check):
        for year in years.CALIFORNIA_YEARS:
            with self.subTest(year=year):
                check(year, california.load(year), (
                    ROOT / str(year) / "sch_p_540-instructions.txt"
                ).read_text())

    def worksheet(self, text, start):
        return re.findall(
            r"\$([\d,]+)", re.search(rf"^{start}.*$", text, re.M)[0])

    def test_exemption_worksheet(self):
        def check(_, params, text):
            for field, start in (
                    ("amt_exemption", r"1\. Enter \$"),
                    ("amt_exemption_reduction_start", r"3\. Enter \$"),
                    ("amt_exemption_gone_at", r"If line 21 \(AMTI\) is equal")):
                self.assertEqual(by_status(self.worksheet(text, start)),
                                 getattr(params, field), field)
            self.assertEqual(
                [f"{params.amt_child_exemption_base:,}"],
                self.worksheet(text, r"7\. Minimum exemption amount"))
            self.assertRegex(text, r"5\. Multiply line 4 by 25( percent|%) "
                                   rf"\({params.amt_exemption_reduction_rate}"
                                   .replace("0.", r"\."))

        self.each_year(check)

    def test_the_exemption_runs_out_where_the_worksheet_says(self):
        def check(_, params, __):
            for status, exemption in params.amt_exemption.items():
                self.assertEqual(
                    params.amt_exemption_gone_at[status],
                    params.amt_exemption_reduction_start[status]
                    + exemption / params.amt_exemption_reduction_rate)

        self.each_year(check)

    def test_business_receipts_limit(self):
        def check(_, params, text):
            self.assertIn(
                "aggregate gross receipts (less returns and allowances) "
                "during the taxable year of less than "
                f"${params.amt_business_receipts_limit:,}", text)

        self.each_year(check)

    def test_the_form_prints_the_same_amounts(self):
        def check(year, params, _):
            text = "\n".join(page.extract_text() for page in PdfReader(
                str(ROOT / str(year) / "sch_p_540.pdf")).pages[:2])
            for field in ("amt_exemption", "amt_exemption_reduction_start",
                          "agi_phaseout_threshold"):
                for amount in getattr(params, field).values():
                    self.assertIn(f"${amount:,}", text, field)
            self.assertIn(f"Multiply line 23 by {params.amt_rate:.1%} (.07)",
                          re.sub(r"\s+", " ", text))
            self.assertIn(f"({params.amt_medical_agi_rate})".replace("0.", ".")
                          , text)

        self.each_year(check)


if __name__ == "__main__":
    unittest.main()
