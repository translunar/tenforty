# scripts/fetch_year_assets.py
"""Download a tax year's blank-form PDFs + tax-table instructions from the
official IRS / FTB URL schemes into pdfs/<jurisdiction>/<year>/.

DOWNLOADS ARE A USER-APPROVED STEP. Agents must not run this without the
user's explicit go-ahead. Only irs.gov and ftb.ca.gov hosts are permitted.

Every file in the plan is tried, then reported as final, draft-only,
missing, rejected or unreachable. An incomplete set is a report, not a
failure: forms become final at different times. A download is checked in a
temporary folder and moved into pdfs/ only if it passes; a draft is never
saved. Files already on disk are checked too, and never replaced.

The federal list is derived from tenforty/mappings/catalog.py. The IRS
prior-year scheme is stable: irs.gov/pub/irs-prior/<stem>--<year>.pdf (the
tax-table stem is year-dependent -- see _federal_tax_table_stem). The FTB
scheme is ftb.ca.gov/forms/<year>/<year>-<doc>.pdf. If the FTB renames a
document (they occasionally do), edit _CALIFORNIA_DOCS.

Usage:
    python scripts/fetch_year_assets.py --jurisdiction federal --year 2023
    python scripts/fetch_year_assets.py --jurisdiction california --year 2023 --dry-run
"""
import argparse
import enum
import http.client
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from tenforty.mappings.catalog import CATALOG
from tenforty.years import form_supported_in_year

_REPO_ROOT = Path(__file__).parent.parent
_PDFS = _REPO_ROOT / "pdfs"

# Catalog template stem -> IRS stem, where the two differ. Schedule K-1 (Form
# 1120-S) is "f1120ssk" at the IRS for every year.
_IRS_STEMS = {"f1120s_k1": "f1120ssk"}

# The federal tax table's IRS source stem is year-dependent: the standalone
# "i1040tt" document was discontinued after tax year 2024 and the Tax Table
# folded into "p1040". The on-disk destination stays i1040tt.pdf for every
# year — a stable role-name that the ingester and year packs rely on — so
# only the URL stem moves, not the filename.
_FEDERAL_TAX_TABLE_DEST = "i1040tt.pdf"


def _federal_tax_table_stem(year: int) -> str:
    return "i1040tt" if year <= 2024 else "p1040"


def federal_docs(year: int) -> list[tuple[str, str]]:
    """(IRS stem, destination filename) for every federal form the catalog
    supports in ``year``, plus the tax table."""
    stems = [entry.template_stem
             for (jurisdiction, form), entry in CATALOG.items()
             if jurisdiction == "federal" and form_supported_in_year(form, year)]
    return ([(_IRS_STEMS.get(stem, stem), f"{stem}.pdf") for stem in stems]
            + [(_federal_tax_table_stem(year), _FEDERAL_TAX_TABLE_DEST)])


# (FTB doc suffix, destination filename).
_CALIFORNIA_DOCS: list[tuple[str, str]] = [
    ("540", "f540.pdf"),
    ("540-schedule-ca", "sch_ca.pdf"),
    ("540-schedule-d", "sch_d_540.pdf"),
    ("540-taxtable", "tax_table.pdf"),      # Layer-2 oracle source
    ("540-tax-rate-schedules", "tax_rate_schedules.pdf"),
]

_ALLOWED_HOSTS = ("https://www.irs.gov/", "https://www.ftb.ca.gov/")


@dataclass(frozen=True)
class Download:
    url: str
    dest: Path
    form_year: int | None = None    # federal: the year the PDF must state
    draft_url: str | None = None    # federal: where the IRS posts the draft


class AssetStatus(enum.Enum):
    FINAL = "final"
    DRAFT_ONLY = "draft only"
    MISSING = "missing"
    REJECTED = "REJECTED"
    UNREACHABLE = "UNREACHABLE"


@dataclass(frozen=True)
class AssetResult:
    dest: Path
    status: AssetStatus
    detail: str = ""


def build_download_plan(jurisdiction: str, year: int) -> list[Download]:
    if jurisdiction == "federal":
        return [
            Download(
                url=f"https://www.irs.gov/pub/irs-prior/{stem}--{year}.pdf",
                dest=_PDFS / "federal" / str(year) / dest_name,
                form_year=year,
                draft_url=f"https://www.irs.gov/pub/irs-dft/{stem}--dft.pdf",
            )
            for stem, dest_name in federal_docs(year)
        ]
    if jurisdiction == "california":
        return [
            Download(
                url=f"https://www.ftb.ca.gov/forms/{year}/{year}-{doc}.pdf",
                dest=_PDFS / "california" / str(year) / dest_name,
            )
            for doc, dest_name in _CALIFORNIA_DOCS
        ]
    raise ValueError(f"Unknown jurisdiction {jurisdiction!r} "
                     f"(expected 'federal' or 'california')")


def validate_pdf(path: Path) -> None:
    data = path.read_bytes()
    if not data.startswith(b"%PDF"):
        raise ValueError(f"{path}: not a PDF (magic bytes {data[:8]!r}) — "
                         f"likely a 404/HTML page; check the URL scheme")
    if len(data) < 50_000:
        raise ValueError(f"{path}: only {len(data)} bytes — too small to be "
                         f"a real IRS/FTB form; check the URL scheme")


# "Do not file" is not here: the final Form 1120-S prints it.
_DRAFT_MARK = re.compile(r"\bDRAFT\b|\bNOT FOR FILING\b")


def check_federal_form_year(path: Path, year: int) -> None:
    """Raise ValueError unless ``path`` is the final IRS document for ``year``.

    The IRS titles every year-keyed form and the tax-table booklet
    "<year> ...". A PDF with no title is rejected: its year is unproved.
    """
    try:
        metadata = PdfReader(path).metadata
        title = str((metadata.title if metadata else None) or "").strip()
    except PyPdfError as exc:
        raise ValueError(f"{path}: unreadable PDF ({exc})") from exc
    if re.match(rf"{year}\b", title) is None:
        raise ValueError(f"{path}: PDF title {title!r} does not start with "
                         f"{year}; it is not proved to be the {year} document")
    if shutil.which("pdftotext") is None:
        raise RuntimeError("pdftotext not found: install poppler. Draft "
                           "marks cannot be checked without it.")
    try:
        text = subprocess.run(["pdftotext", str(path), "-"], check=True,
                              capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"{path}: pdftotext cannot read it "
                         f"({exc.stderr.strip()[:200]})") from exc
    mark = _DRAFT_MARK.search(text)
    if mark is not None:
        raise ValueError(f"{path}: prints the draft mark {mark.group(0)!r}")


def _check(path: Path, item: Download) -> None:
    validate_pdf(path)
    if item.form_year is not None:
        check_federal_form_year(path, item.form_year)


def _require_official(url: str) -> None:
    if not url.startswith(_ALLOWED_HOSTS):
        raise ValueError(f"Refusing non-official host: {url}")


_TIMEOUT_SECONDS = 60


def _read_url(url: str) -> bytes:
    with urllib.request.urlopen(  # noqa: S310 — hosts allowlisted by fetch
            url, timeout=_TIMEOUT_SECONDS) as response:
        _require_official(response.geturl())       # a redirect may leave them
        return response.read()


def _posted(url: str, opener: Callable[[str], bytes]) -> bytes | None:
    """The document at ``url``, or None when the server says 404."""
    try:
        return opener(url)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _fetch_one(item: Download, opener: Callable[[str], bytes]) -> AssetResult:
    if item.dest.exists():
        _check(item.dest, item)
        return AssetResult(item.dest, AssetStatus.FINAL, "already on disk")
    data = _posted(item.url, opener)
    if data is None:
        if item.draft_url and _posted(item.draft_url, opener) is not None:
            return AssetResult(item.dest, AssetStatus.DRAFT_ONLY,
                               "a draft is posted; check its year: "
                               + item.draft_url)
        return AssetResult(item.dest, AssetStatus.MISSING, item.url)
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / item.dest.name
        candidate.write_bytes(data)
        _check(candidate, item)
        item.dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(candidate, item.dest)
    return AssetResult(item.dest, AssetStatus.FINAL, item.url)


def fetch(plan: list[Download], *, dry_run: bool,
          opener: Callable[[str], bytes] = _read_url) -> list[AssetResult]:
    """Try every item and report each one; nothing stops the run early
    except an unofficial host, which is refused before any request."""
    for item in plan:
        for url in filter(None, (item.url, item.draft_url)):
            _require_official(url)
    results = []
    for item in plan:
        if dry_run:
            print(f"DRY RUN  {item.url}  ->  {item.dest}")
            continue
        try:
            result = _fetch_one(item, opener)
        except ValueError as exc:
            result = AssetResult(item.dest, AssetStatus.REJECTED, str(exc))
        except (OSError, http.client.HTTPException) as exc:
            # URLError, HTTPError and timeouts are OSErrors; a cut-off
            # response is not.
            result = AssetResult(item.dest, AssetStatus.UNREACHABLE,
                                 f"{item.url}: {exc}")
        print(f"{result.status.value:11}  {item.dest.name}  {result.detail}")
        results.append(result)
    return results


def exit_code(statuses: Iterable[AssetStatus]) -> int:
    """1 when a file was rejected or a server could not be read. A form that
    is not final yet is news, not an error."""
    failures = {AssetStatus.REJECTED, AssetStatus.UNREACHABLE}
    return 1 if failures & set(statuses) else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jurisdiction", required=True,
                        choices=("federal", "california"))
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    results = fetch(build_download_plan(args.jurisdiction, args.year),
                    dry_run=args.dry_run)
    sys.exit(exit_code(r.status for r in results))


if __name__ == "__main__":
    main()
