"""What a paper Form 1040-X packet holds, and in what order.

Instructions for Form 1040-X (Rev. December 2025), page 1: "you must attach, to
your completed Form 1040-X, a completed and updated Form 1040, 1040-SR, or
1040-NR, with your changes." Page 11: new or changed schedules and forms go
behind it "in the order of the 'Attachment Sequence No.' shown in the
upper-right corner"."""
import dataclasses
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from tenforty import pdf_packet, years
from tenforty.forms import f1040x
from tenforty.models import (
    AmendmentCase, FilingStatus, Form1095A, Form1095AMonth, Form1099INT,
    ScheduleCBusiness)
from tenforty.orchestrator import ReturnOrchestrator
from tests.fixtures.spine_battery import (
    build_canonical_wage_investment_rental, build_wages_only)
from tests.helpers import NO_SPECIAL_RATE_FUND_GAIN, REPO_ROOT

FEDERAL = REPO_ROOT / "pdfs" / "federal"
# Emitted key -> template file name.
TEMPLATES = {
    "sch_1": "f1040s1", "sch_2": "f1040s2", "sch_a": "f1040sa",
    "sch_b": "f1040sb", "sch_c": "f1040sc", "sch_d": "f1040sd",
    "f8949": "f8949", "sch_e": "f1040se", "sch_se": "f1040sse",
    "f8995": "f8995", "8959": "f8959", "8962": "f8962", "f8582": "f8582",
    "f4562": "f4562", "f3115": "f3115"}
REQUIRED = "required by the Form 1040-X instructions"


def printed_sequence(template: Path) -> tuple[int, str]:
    """The "Attachment Sequence No." the form itself prints on page 1."""
    text = subprocess.run(
        ["pdftotext", "-l", "1", "-bbox", str(template), "-"],
        capture_output=True, text=True, check=True).stdout
    words = re.findall(r'yMax="[\d.]+">([^<]*)<', text)
    found = {words[i + 2] for i, w in enumerate(words[:-2])
             if w == "Sequence" and words[i + 1] == "No."}
    assert len(found) == 1, (template, found)
    number, letter = re.fullmatch(r"(\d+)([A-Z]?)", found.pop()).groups()
    return int(number), letter


def template(key: str, year: int) -> Path:
    folder = "revision_keyed" if key == "f3115" else str(year)
    return FEDERAL / folder / f"{TEMPLATES[key]}.pdf"


class PrintedOrderTests(unittest.TestCase):
    def test_packet_order_is_the_order_the_forms_print(self):
        keys = [m.key for m in pdf_packet.FEDERAL_INDIVIDUAL.members]
        self.assertEqual(keys[0], "1040")
        forms = [k for k in keys[1:] if not k.endswith("_stmt")]
        self.assertEqual(set(forms), set(TEMPLATES))
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                self.assertEqual(forms, sorted(
                    forms, key=lambda k: printed_sequence(template(k, year))))


class AmendedPacketTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.orch = ReturnOrchestrator(
            REPO_ROOT / "spreadsheets", self.tmp / "work")

    def _packet(self, original, amended):
        results = self.orch.compute_federal(original)
        filed = self.tmp / "filed.yaml"
        filed.write_text(yaml.safe_dump(
            {k: results[k] for k in f1040x.REQUIRED_FILED_KEYS}))
        out = self.tmp / f"packet_{original.config.year}"
        manifest = self.orch.run_amendment_packet(
            original, amended, AmendmentCase(
                year=original.config.year, explanation="Corrected.",
                original_refund_received=0.0, original_refund_applied=0.0,
                original_tax_paid=0.0),
            filed, self.tmp / "unused.yaml", out)
        # Everything listed is there, and nothing else is.
        self.assertEqual({p.name for p in out.iterdir()},
                         {m.filename for m in manifest.mailed_files}
                         | {"packet_manifest.txt"})
        return manifest, (out / "packet_manifest.txt").read_text()

    def test_the_1040_goes_along_when_only_a_schedule_changes(self):
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                original = build_canonical_wage_investment_rental(year)
                amended = dataclasses.replace(original, form1099_int=[
                    dataclasses.replace(f, payer="Renamed Example Bank")
                    for f in original.form1099_int])
                manifest, text = self._packet(original, amended)
                self.assertEqual(
                    [(m.filename, m.reason) for m in manifest.mailed_files],
                    [(f"f1040x_{year}.pdf", "amendment form"),
                     (f"f1040_{year}.pdf", REQUIRED),
                     (f"f1040sb_{year}.pdf", "changed")])
                self.assertIn(
                    f"  - f1040_{year}.pdf: corrected Form 1040 [{REQUIRED}]",
                    text)

    def test_the_1040_goes_along_when_nothing_changes(self):
        original = build_wages_only(2024, FilingStatus.SINGLE)
        manifest, _ = self._packet(original, original)
        self.assertEqual([m.filename for m in manifest.mailed_files],
                         ["f1040x_2024.pdf", "f1040_2024.pdf"])
        note, = [c for c in manifest.caveats if "selection is empty" in c]
        self.assertIn("only the corrected Form 1040", note)

    def test_the_rest_follows_in_attachment_sequence_order(self):
        for year in (2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                original = build_canonical_wage_investment_rental(year)
                amended = dataclasses.replace(
                    original,
                    form1099_int=[Form1099INT(
                        payer="Synthetic Bank", interest=3_000.0)],
                    form1099_div=[dataclasses.replace(
                        f, capital_gain_distributions=700.0,
                        **NO_SPECIAL_RATE_FUND_GAIN)
                        for f in original.form1099_div],
                    schedule_c_businesses=[ScheduleCBusiness(
                        description="Example Route", business_code="541990",
                        gross_receipts=30_000.0,
                        material_participation=True)],
                    form_1095a=Form1095A(months=tuple(
                        Form1095AMonth(premium=500.0, slcsp=500.0, aptc=400.0)
                        for _ in range(12))))
                amended.config.acknowledges_qbi_below_threshold = True
                manifest, _ = self._packet(original, amended)
                names = [m.filename for m in manifest.mailed_files]
                self.assertEqual(names[:2], [
                    f"f1040x_{year}.pdf", f"f1040_{year}.pdf"])
                numbers = [printed_sequence(FEDERAL / str(year) / (
                    re.sub(rf"(_\d+)?_{year}(_\d+)?\.pdf$", "", n) + ".pdf"))
                    for n in names[2:]]
                self.assertEqual(numbers, sorted(numbers), names)
                # Name order and sequence order differ, so this can fail.
                self.assertIn((9, ""), numbers)
                self.assertIn((73, ""), numbers)
                self.assertIn((1, ""), numbers)


if __name__ == "__main__":
    unittest.main()
