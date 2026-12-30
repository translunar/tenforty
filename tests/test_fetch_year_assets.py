# tests/test_fetch_year_assets.py
"""URL-plan construction and download validation for year assets.

Network access is NOT tested here (downloads are a user-approved step);
these tests cover the deterministic parts: URL construction and the
fetched-file validation that guards against 404 HTML pages.
"""
import contextlib
import http.client
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from reportlab.pdfgen import canvas

from scripts.fetch_year_assets import (
    AssetStatus,
    Download,
    build_download_plan,
    check_federal_form_year,
    exit_code,
    federal_docs,
    fetch,
    validate_pdf,
)
from tenforty import years as year_manifest
from tenforty.mappings.catalog import CATALOG
from tests.helpers import REPO_ROOT

_FEDERAL = REPO_ROOT / "pdfs" / "federal"


def _pdf(title: str | None, text: str = "Form 1040") -> bytes:
    """A one-page PDF over the fetcher's 50KB floor."""
    out = io.BytesIO()
    page = canvas.Canvas(out, pageCompression=0)
    if title is not None:
        page.setTitle(title)
    page.drawString(72, 700, text)
    for _ in range(1_200):
        page.drawString(72, 72, "filler to pass the size floor")
    page.showPage()
    page.save()
    return out.getvalue()


def _not_found(url: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, 404, "Not Found", None, None)


class DownloadPlanTests(unittest.TestCase):
    def test_federal_plan_uses_irs_prior_year_scheme(self):
        plan = build_download_plan("federal", 2023)
        by_dest = {d.dest.name: d.url for d in plan}
        self.assertEqual(
            by_dest["f1040.pdf"],
            "https://www.irs.gov/pub/irs-prior/f1040--2023.pdf")
        self.assertEqual(
            by_dest["i1040tt.pdf"],
            "https://www.irs.gov/pub/irs-prior/i1040tt--2023.pdf")
        # Every federal destination lands under pdfs/federal/2023/.
        for d in plan:
            self.assertIn("pdfs/federal/2023", str(d.dest))

    def test_federal_plan_covers_all_templates_plus_tax_table(self):
        plan = build_download_plan("federal", 2023)
        names = {d.dest.name for d in plan}
        self.assertEqual(names, {
            "f1040.pdf", "f1040s1.pdf", "f1040s2.pdf", "f1040sa.pdf",
            "f1040sb.pdf", "f1040sc.pdf", "f1040sd.pdf", "f1040se.pdf",
            "f1040sse.pdf", "f8949.pdf", "f4562.pdf", "f4868.pdf",
            "f8582.pdf", "f8959.pdf", "f8962.pdf", "f8995.pdf",
            "f1120s.pdf", "f1120s_k1.pdf", "i1040tt.pdf",
        })

    def test_federal_list_is_the_catalog_plus_the_tax_table(self):
        for year in (2021, 2025, 2026):
            with self.subTest(year=year):
                expected = {
                    f"{entry.template_stem}.pdf"
                    for (jurisdiction, form), entry in CATALOG.items()
                    if jurisdiction == "federal"
                    and year_manifest.form_supported_in_year(form, year)}
                self.assertEqual({dest for _, dest in federal_docs(year)},
                                 expected | {"i1040tt.pdf"})

    def test_a_form_below_its_policy_floor_is_not_fetched(self):
        dests = {dest for _, dest in federal_docs(2020)}
        self.assertIn("f1040.pdf", dests)
        self.assertNotIn("f1040sc.pdf", dests)

    def test_f1120s_k1_url_uses_f1120ssk_stem(self):
        # The IRS source stem for Schedule K-1 (Form 1120-S) is f1120ssk for
        # every year (irs-prior/f1120ssk--YYYY.pdf). The earlier f1120sk1 stem
        # never existed — it 404s — and the bug went unexercised because the
        # 2024/2025 K-1 blanks were already on disk and the fetcher skips
        # existing files. The on-disk destination stays f1120s_k1.pdf.
        for year in (2023, 2024, 2025):
            with self.subTest(year=year):
                by_dest = {d.dest.name: d.url
                           for d in build_download_plan("federal", year)}
                self.assertEqual(
                    by_dest["f1120s_k1.pdf"],
                    f"https://www.irs.gov/pub/irs-prior/f1120ssk--{year}.pdf")

    def test_federal_tax_table_stem_switches_to_p1040_from_2025(self):
        # The IRS discontinued the standalone i1040tt document after tax
        # year 2024 and moved the Tax Table into p1040; the on-disk
        # role-name (i1040tt.pdf) stays stable, only the source stem moves.
        by_dest_2024 = {d.dest.name: d.url
                        for d in build_download_plan("federal", 2024)}
        by_dest_2025 = {d.dest.name: d.url
                        for d in build_download_plan("federal", 2025)}
        self.assertEqual(
            by_dest_2024["i1040tt.pdf"],
            "https://www.irs.gov/pub/irs-prior/i1040tt--2024.pdf")
        self.assertEqual(
            by_dest_2025["i1040tt.pdf"],
            "https://www.irs.gov/pub/irs-prior/p1040--2025.pdf")

    def test_california_plan_uses_ftb_scheme(self):
        plan = build_download_plan("california", 2023)
        by_dest = {d.dest.name: d.url for d in plan}
        self.assertEqual(
            by_dest["f540.pdf"],
            "https://www.ftb.ca.gov/forms/2023/2023-540.pdf")
        self.assertIn("tax_table.pdf", by_dest)

    def test_unknown_jurisdiction_raises(self):
        with self.assertRaises(ValueError):
            build_download_plan("texas", 2023)


class ValidatePdfTests(unittest.TestCase):
    def test_rejects_html_masquerading_as_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "x.pdf"
            bad.write_bytes(b"<html>Not Found</html>" * 5_000)
            with self.assertRaises(ValueError):
                validate_pdf(bad)

    def test_rejects_tiny_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            small = Path(tmp) / "x.pdf"
            small.write_bytes(b"%PDF-1.7 tiny")
            with self.assertRaises(ValueError):
                validate_pdf(small)

    def test_accepts_pdf_magic_over_50kb(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok = Path(tmp) / "x.pdf"
            ok.write_bytes(b"%PDF-1.7" + b"\x00" * 60_000)
            validate_pdf(ok)  # no raise


class FederalFormYearTests(unittest.TestCase):
    def _check(self, data: bytes, year: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.pdf"
            path.write_bytes(data)
            check_federal_form_year(path, year)

    def test_accepts_the_right_year(self):
        self._check(_pdf("2026 Form 1040"), 2026)

    def test_rejects_last_years_form(self):
        with self.assertRaisesRegex(ValueError, "2025 Form 1040"):
            self._check(_pdf("2025 Form 1040"), 2026)

    def test_rejects_an_empty_or_missing_title(self):
        for title in (None, "", "   ", "untitled", "Form 1040 (2026)"):
            with self.subTest(title=title):
                with self.assertRaisesRegex(ValueError, "title"):
                    self._check(_pdf(title), 2026)

    def test_rejects_draft_marks(self):
        for text in ("DRAFT AS OF", "Caution: DRAFT-NOT FOR FILING",
                     "NOT FOR FILING"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "draft"):
                    self._check(_pdf("2026 Form 1040", text), 2026)

    def test_rejects_an_unreadable_pdf(self):
        with self.assertRaises(ValueError):
            self._check(b"%PDF-1.7" + b"\x00" * 60_000, 2026)

    def test_a_missing_pdftotext_is_not_a_verdict_on_the_file(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "poppler"):
                self._check(_pdf("2026 Form 1040"), 2026)

    def test_every_committed_year_keyed_template_passes(self):
        checked = []
        for folder in sorted(_FEDERAL.iterdir()):
            if not folder.name.isdigit():
                continue
            for path in sorted(folder.glob("*.pdf")):
                if path.name.endswith(".probe.pdf"):
                    continue
                with self.subTest(year=folder.name, file=path.name):
                    check_federal_form_year(path, int(folder.name))
                checked.append((folder.name, path.name))
        self.assertIn(("2025", "f1040.pdf"), checked)
        # The tax table is a booklet, not a form, and its title changed from
        # "Instruction 1040" to "Publication 1040" in 2025.
        for year in ("2021", "2022", "2023", "2024", "2025"):
            self.assertIn((year, "i1040tt.pdf"), checked)

    def test_a_committed_booklet_fails_for_another_year(self):
        with self.assertRaisesRegex(ValueError, "title"):
            check_federal_form_year(_FEDERAL / "2025" / "i1040tt.pdf", 2026)


class FetchTests(unittest.TestCase):
    """No network: the opener is a dict of canned responses."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _item(self, stem: str) -> Download:
        return Download(
            url=f"https://www.irs.gov/pub/irs-prior/{stem}--2026.pdf",
            dest=self.root / "2026" / f"{stem}.pdf",
            form_year=2026,
            draft_url=f"https://www.irs.gov/pub/irs-dft/{stem}--dft.pdf")

    def _fetch(self, stems, responses, **kwargs):
        self.requested = []

        def opener(url):
            self.requested.append(url)
            response = responses.get(url.rsplit("/", 1)[-1], _not_found(url))
            if isinstance(response, Exception):
                raise response
            return response
        with contextlib.redirect_stdout(io.StringIO()):
            return fetch([self._item(s) for s in stems], dry_run=False,
                         opener=opener, **kwargs)

    def _on_disk(self):
        return sorted(p.name for p in self.root.rglob("*") if p.is_file())

    def test_reports_every_file_and_saves_only_the_final_ones(self):
        results = self._fetch(
            ["missing", "drafted", "stale", "cut", "down", "final"],
            {"drafted--dft.pdf": _pdf("2026 Form 1", "DRAFT"),
             "stale--2026.pdf": _pdf("2025 Form 1"),
             "final--2026.pdf": _pdf("2026 Form 1"),
             "down--2026.pdf": urllib.error.URLError("no route"),
             "cut--2026.pdf": http.client.IncompleteRead(b"%PDF")})
        self.assertEqual(
            {r.dest.stem: r.status for r in results},
            {"missing": AssetStatus.MISSING,
             "drafted": AssetStatus.DRAFT_ONLY,
             "stale": AssetStatus.REJECTED,
             "final": AssetStatus.FINAL,
             "down": AssetStatus.UNREACHABLE,
             "cut": AssetStatus.UNREACHABLE})
        self.assertEqual(self._on_disk(), ["final.pdf"])

    def test_a_draft_is_reported_with_a_warning_about_its_year(self):
        # The IRS draft URL names no year: it may hold another year's draft.
        (result,) = self._fetch(["x"], {"x--dft.pdf": _pdf("2027 Form 1")})
        self.assertIs(result.status, AssetStatus.DRAFT_ONLY)
        self.assertIn("a draft is posted; check its year", result.detail)
        self.assertIn("/irs-dft/x--dft.pdf", result.detail)

    def test_a_stalled_server_times_out(self):
        with (mock.patch("urllib.request.urlopen",
                         side_effect=TimeoutError("timed out")) as urlopen,
              contextlib.redirect_stdout(io.StringIO())):
            (result,) = fetch([self._item("slow")], dry_run=False)
        self.assertIs(result.status, AssetStatus.UNREACHABLE)
        self.assertEqual(urlopen.call_args.kwargs, {"timeout": 60})

    def test_a_file_already_on_disk_is_checked_not_trusted_or_replaced(self):
        dest = self._item("old").dest
        dest.parent.mkdir(parents=True)
        for title, status in (("2026 Form 1", AssetStatus.FINAL),
                              ("2025 Form 1", AssetStatus.REJECTED)):
            with self.subTest(title=title):
                data = _pdf(title)
                dest.write_bytes(data)
                (result,) = self._fetch(["old"], {})
                self.assertIs(result.status, status)
                self.assertEqual(self.requested, [])
                self.assertEqual(dest.read_bytes(), data)

    def test_exit_code(self):
        for status, code in ((AssetStatus.FINAL, 0),
                             (AssetStatus.DRAFT_ONLY, 0),
                             (AssetStatus.MISSING, 0),
                             (AssetStatus.REJECTED, 1),
                             (AssetStatus.UNREACHABLE, 1)):
            with self.subTest(status=status):
                self.assertEqual(exit_code([status, AssetStatus.FINAL]), code)

    def test_refuses_an_unofficial_host_before_any_request(self):
        requested = []
        plan = [self._item("ok"),
                Download(url="https://example.com/x.pdf",
                         dest=self.root / "x.pdf")]
        with self.assertRaisesRegex(ValueError, "non-official"):
            fetch(plan, dry_run=False, opener=requested.append)
        self.assertEqual(requested, [])

    def test_dry_run_requests_nothing(self):
        requested = []
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fetch([self._item("ok")], dry_run=True,
                                   opener=requested.append), [])
        self.assertEqual(requested, [])


class PlanChecksTests(unittest.TestCase):
    def test_federal_items_carry_the_year_and_draft_check(self):
        for item in build_download_plan("federal", 2026):
            with self.subTest(dest=item.dest.name):
                self.assertEqual(item.form_year, 2026)
                self.assertIn("/irs-dft/", item.draft_url)

    def test_california_items_keep_the_size_and_magic_checks_only(self):
        for item in build_download_plan("california", 2025):
            with self.subTest(dest=item.dest.name):
                self.assertIsNone(item.form_year)
                self.assertIsNone(item.draft_url)
