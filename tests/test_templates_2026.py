"""The 2026 individual-return templates are the final IRS documents.

Each committed file is pinned to the bytes the IRS serves at its 2026 URL
and passes the fetcher's year and draft check. Forms with no final 2026
version are listed as waiting, so a draft or last year's edition cannot be
dropped in unnoticed. 2026 is not in FEDERAL_YEARS; these files support
nothing by themselves.
"""
import hashlib
import unittest

from scripts.fetch_year_assets import (
    build_download_plan,
    check_federal_form_year,
)
from tenforty import years as year_manifest
from tenforty.mappings.catalog import CATALOG
from tests.helpers import REPO_ROOT

_DIR = REPO_ROOT / "pdfs" / "federal" / "2026"

# template stem -> SHA-256 of irs.gov/pub/irs-prior/<stem>--2026.pdf,
# downloaded 2026-12-28.
FINAL: dict[str, str] = {
    "f1040":
        "b9c7d6f6027374fdd5dc4688bd9c8b1098084fabe719910aa2607c8e897ee2ef",
    "f1040s1":
        "975a0829bf951d2fd8e9120a7e24b795eed4d7651b0fd5969cca2c7188cb62c7",
    "f1040s2":
        "f77ecdf5d4cd5096e544e4f93c3263bbb0bd444f4dc20b08c627b6d01190ae88",
    "f1040sb":
        "f4b1827b12113dcdc2b5e14181b3c658fa5553a277dea02e5106000b592815af",
    "f1040sc":
        "cc44e7d1150e54d991835814c1191f60a32617730ca9e50e6f532b51293a86b4",
    "f1040sd":
        "740d5abb79630ef1ef30e2b199e53685b666f9ec8aaf3137b221204eca6d0f9e",
    "f1040se":
        "e42733cb9e7e8de228a0d8d98a0194600d62d344db5e41c77fe3f8b66e64dafa",
    "f1040sse":
        "a42f5a19c0e84a966a49b5f4ca021d3f49c4fda2e087da0b00bf2003525f8655",
    "f4868":
        "e04fba59dd856bb8d430567053836f5c1d290749f7bc68d3e9e8848d660568b5",
    "f8582":
        "0eb48cf44c2631dfba8fcbc750b4bee620a79235da0f3901630647924deb97cc",
    "f8959":
        "ee48624dcd7a58e11f907e6c9ff832df605a536d6f286724683467f9bc6717fe",
    "f8962":
        "19388aeb13202fbffcc118935845fdf8d5499d17e832a4476997e65a3a8cca53",
}

# No final 2026 version on 2026-12-28. Move an entry to FINAL when the IRS
# posts it.
WAITING: frozenset[str] = frozenset({"f1040sa", "f4562", "f8949", "f8995"})


class Templates2026Tests(unittest.TestCase):
    def test_every_individual_form_is_final_or_waiting(self):
        individual = {entry.template_stem
                      for (jurisdiction, form), entry in CATALOG.items()
                      if jurisdiction == "federal"
                      and form not in year_manifest.SCORP_FORMS}
        self.assertEqual(set(FINAL) | WAITING, individual)
        self.assertEqual(set(FINAL) & WAITING, set())

    def test_final_templates_are_the_irs_documents(self):
        urls = {item.dest.stem: item.url
                for item in build_download_plan("federal", 2026)}
        for stem, sha256 in FINAL.items():
            with self.subTest(form=stem):
                path = _DIR / f"{stem}.pdf"
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(), sha256)
                check_federal_form_year(path, 2026)
                self.assertEqual(
                    urls[stem],
                    f"https://www.irs.gov/pub/irs-prior/{stem}--2026.pdf")

    def test_waiting_forms_have_no_2026_template(self):
        for stem in sorted(WAITING):
            with self.subTest(form=stem):
                self.assertFalse((_DIR / f"{stem}.pdf").exists())


if __name__ == "__main__":
    unittest.main()
