"""End-to-end amendment-packet emit tests (spec §3/§4/§6).

Drives ``ReturnOrchestrator.run_amendment_packet`` over synthetic original +
amended scenario twins, reopens the REAL filled PDFs, and reads distinctive
values back. Native throughout (no soffice): the amendment assembly is
arithmetic over two already-validated runs and the emit is a straight
PdfFiller fill against the committed 1040-X / Schedule X templates.

The ONE sanctioned recompute-as-filed spot is ``_write_federal_filed`` /
``_write_ca_filed`` below: the filed-values files are written FROM THE ORIGINAL
run's outputs, inside the test, because the test controls both sides of the
amendment. It is done nowhere else.
"""
import dataclasses
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import yaml
from pypdf import PdfReader

from tenforty import years
from tenforty.amendment import OutOfScopeAmendmentError
from tenforty.forms import f1040x as form_f1040x
from tenforty.forms import schedule_x as form_schedule_x
from tenforty.mappings.pdf_f1040x import PdfF1040X
from tenforty.mappings.pdf_f540 import PdfF540
from tenforty.mappings.pdf_sch_2 import PdfSch2
from tenforty.mappings.pdf_sch_c import PdfSchC
from tenforty.mappings.pdf_sch_se import PdfSchSe
from tenforty.mappings.pdf_schedule_x import PdfScheduleX
from tenforty.models import (
    AmendmentCase,
    CA540Return,
    FilingStatus,
    Form1095A,
    Form1095AMonth,
    Form1099INT,
    ItemizedDeductions,
    Scenario,
    ScheduleCBusiness,
    ScheduleK1,
    TaxReturnConfig,
    VoluntaryContribution,
    W2,
)
from tenforty.orchestrator import (
    _CA_COMPUTE_ONLY_NOTE,
    _FEDERAL_COMPUTE_ONLY_NOTE,
    ReturnOrchestrator,
)
from tenforty.params.federal import load as load_federal_params
from tenforty.scenario import _load_ca540
from tests._ca_emit_helpers import NO_MINIMUM_TAX_ITEMS
from tests.fixtures.spine_battery import (
    build_canonical_wage_investment_rental,
    build_charitable_nonitemizer_2021,
    build_wages_only,
)
from tests.helpers import (
    CA_SCOPE_OUT_FIELDS,
    needs_libreoffice,
    scope_out_attestation_defaults,
)

REPO_ROOT = Path(__file__).parent.parent
_REVISION = years.AMENDMENT_TEMPLATE_REVISIONS["f1040x"]


def _with_ca(scenario):
    """CA-resident twin of a battery scenario: flip every CA scope-out True,
    state full-year health care coverage (required to emit the 540) and attach
    a CA540Return that states line 112 as 0 (filed and paid on time — required
    to emit a balance-due 540) so the CA pipeline runs."""
    cfg = dataclasses.replace(
        scenario.config, full_year_health_care_coverage=True,
        **{k: True for k in CA_SCOPE_OUT_FIELDS})
    return dataclasses.replace(
        scenario, config=cfg, ca540=CA540Return(
            interest_and_penalties=0.0, **NO_MINIMUM_TAX_ITEMS))


def _bump_interest(scenario, amount):
    """Amended twin differing in ONE income component (taxable interest)."""
    return dataclasses.replace(
        scenario, form1099_int=[Form1099INT(payer="Synthetic Bank", interest=amount)])


def _wages_and_interest_only(scenario):
    """Strip the scenario to wages + interest so Sch B's ONLY trigger is the
    interest threshold (the canonical's $5k dividends would keep Sch B alive)."""
    return dataclasses.replace(
        scenario, form1099_div=[], form1099_b=[], rental_properties=[])


def _build_eic_eligible_qbi_scenario(k1_qbi_amount: float) -> Scenario:
    """Single filer, low enough wages to be EIC-eligible, sent down
    `_compute_1040_via_workbook` (the oracle path Bug #6 fixes) by the test
    that uses it, plus an S-corp K-1 so Form 8995 yields a nonzero QBI
    deduction.

    Wages $8,000 + K-1 ordinary business income (== `k1_qbi_amount`) keeps
    the EIC cheap-ceiling-gate estimate under the 2025 single/0-dependent
    ceiling ($26,214) for both the $10,000 and $15,000 K-1 amounts this test
    uses.
    """
    defaults = scope_out_attestation_defaults()
    for name in (
        "acknowledges_qbi_below_threshold",
        "acknowledges_unlimited_at_risk",
        "basis_tracked_externally",
        "acknowledges_no_partnership_se_earnings",
        "acknowledges_no_section_1231_gain",
        "acknowledges_no_more_than_four_k1s",
        "acknowledges_no_k1_credits",
        "acknowledges_no_section_179",
        "acknowledges_no_estate_trust_k1",
    ):
        defaults[name] = True
    defaults["prior_year_itemized"] = False
    cfg = TaxReturnConfig(
        digital_assets=False,
        year=2025,
        filing_status=FilingStatus.SINGLE,
        birthdate="1980-01-01",
        state="TX",
        first_name="Bob", last_name="Example", ssn="000-00-0002",
        **defaults,
    )
    return Scenario(
        config=cfg,
        w2s=[W2(
            employer="Synthetic Employer", wages=8_000.0,
            federal_tax_withheld=500.0, ss_wages=8_000.0,
            ss_tax_withheld=496.0, medicare_wages=8_000.0,
            medicare_tax_withheld=116.0,
        )],
        schedule_k1s=[ScheduleK1(
            entity_name="Fake S-Corp Inc", entity_ein="00-0000000",
            entity_type="s_corp", material_participation=True,
            ordinary_business_income=k1_qbi_amount, qbi_amount=k1_qbi_amount,
        )],
    )


def _read_v(pdf_path, field_path):
    """Read one AcroForm field's /V, normalizing thousands-comma / dollar."""
    fields = PdfReader(str(pdf_path)).get_fields() or {}
    got = fields[field_path].get("/V") or ""
    return str(got).replace(",", "").replace("$", "").strip()


class AmendmentPacketEmitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets",
            work_dir=self.tmp / "work",
        )

    def tearDown(self):
        self._tmp.cleanup()

    # --- filed-values files: the one sanctioned recompute-as-filed spot -----
    def _write_federal_filed(self, original_scenario, extra=None):
        """Write the federal Column-A file from the ORIGINAL run's outputs."""
        results = self.orch.compute_federal(original_scenario)
        data = {k: results[k] for k in form_f1040x.REQUIRED_FILED_KEYS}
        if extra:
            data.update(extra)
        path = self.tmp / "federal_filed.yaml"
        path.write_text(yaml.safe_dump(data))
        return path, results

    def _balance_withholding(self, scenario):
        """Rebuild the scenario's single W-2 so federal withholding EXACTLY
        covers the computed tax → the return has a zero refund/owed balance, so
        a null self-amendment's tail is exactly zero (line 16, amount-paid-with-
        original, is an unsourced v1 zero)."""
        tax = self.orch.compute_federal(scenario)["total_tax"]
        w2 = dataclasses.replace(
            scenario.w2s[0], federal_tax_withheld=float(tax))
        return dataclasses.replace(scenario, w2s=[w2])

    def _write_ca_filed(self, original_scenario, original_federal):
        """Write the CA Column-A file from the ORIGINAL CA run's net position."""
        ca = self.orch._compute_ca_results(
            original_scenario, original_scenario.ca540, original_federal)
        path = self.tmp / "ca_filed.yaml"
        path.write_text(yaml.safe_dump(
            {"f540_total_liability": ca["f540_total_liability"]}))
        return path, ca

    # ------------------------------------------------------------------ tests
    def test_happy_path_full_emit_year(self):
        """Full-emit year (2024) + CA side, amended by one income component.

        Asserts the changed federal forms AND ONLY those attach, both amendment
        forms + the complete amended 540 emit, the manifest lists each mailed
        file with a reason, and three distinctive 1040-X values + the Schedule X
        balance read back from the REAL PDFs."""
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        amended = _bump_interest(original, 3_000.0)  # original interest 2_000

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2024, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # (a) amendment forms + complete amended 540 present.
        for name in ("f1040x_2024.pdf", "f540_amended_2024.pdf",
                     "schedule_x_2024.pdf", "packet_manifest.txt"):
            self.assertTrue((out / name).exists(), f"missing {name}")

        # (b) changed federal forms attach; the UNCHANGED ones do NOT.
        self.assertTrue((out / "f1040sb_2024.pdf").exists())   # sch_b changed
        self.assertFalse((out / "f1040sd_2024.pdf").exists())  # sch_d unchanged
        self.assertFalse((out / "f1040se_2024.pdf").exists())  # sch_e unchanged
        self.assertFalse((out / "f1040s1_2024.pdf").exists())  # sch_1 unchanged

        # (c) manifest lists each mailed file, with a reason.
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertEqual(by_name["f1040x_2024.pdf"].reason, "amendment form")
        self.assertEqual(by_name["f1040sb_2024.pdf"].reason, "changed")
        self.assertEqual(
            by_name["f540_amended_2024.pdf"].reason, "complete amended return")
        # Schedule CA mails with the amended 540; Schedule D (540) does not —
        # no CA capital-gain adjustment, so it is neither written nor listed.
        self.assertEqual(by_name["sch_ca_2024.pdf"].reason, "complete amended return")
        self.assertTrue((out / "sch_ca_2024.pdf").exists())
        self.assertNotIn("sch_d_540_2024.pdf", by_name)
        self.assertFalse((out / "sch_d_540_2024.pdf").exists())
        self.assertEqual(by_name["schedule_x_2024.pdf"].reason, "amendment form")
        # No compute-only notes on a full-emit year.
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)
        # The standing spec §4 caveat is always present.
        self.assertTrue(any("preparer must confirm" in c for c in manifest.caveats))
        manifest_txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("f1040sb_2024.pdf", manifest_txt)
        self.assertIn("f540_amended_2024.pdf", manifest_txt)

        # (d) read back REAL values: recompute the corrected picture the packet
        # used and compare the assembler's figures to what the PDFs carry.
        corrected_fed = self.orch.compute_federal(amended)
        expected_x = form_f1040x.assemble(
            {k: orig_fed[k] for k in form_f1040x.REQUIRED_FILED_KEYS},
            corrected_fed, case)
        xmap = PdfF1040X.get_mapping(_REVISION)
        f1040x_pdf = out / "f1040x_2024.pdf"
        # Column-B AGI delta == the +$1,000 interest bump.
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line1_b"]))), 1_000)
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line1_b"]))),
            round(expected_x["f1040x_line1_b"]))
        # Line 22 (refund on this return) round-trips.
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line22"]))),
            round(expected_x["f1040x_line22"]))
        # Part II explanation passes through verbatim.
        self.assertEqual(
            _read_v(f1040x_pdf, xmap["f1040x_explanation"]),
            "Corrected taxable interest income.")

        # Schedule X balance line (L7 amount you owe) round-trips.
        corrected_ca = self.orch._compute_ca_results(
            amended, amended.ca540, corrected_fed)
        expected_sx = form_schedule_x.assemble_ca(
            {"f540_total_liability": orig_ca["f540_total_liability"]},
            corrected_ca, case)
        smap = PdfScheduleX.get_mapping(2024)
        self.assertEqual(
            int(float(_read_v(out / "schedule_x_2024.pdf", smap["schedule_x_line7"]))),
            round(expected_sx["schedule_x_line7"]))

    def test_no_form_that_is_filed_on_its_own_mails(self):
        """Form 4868's estimate moves with the tax, so it always looks
        changed; an extension request has no place in an amended return."""
        for year in years.FEDERAL_YEARS:
            with self.subTest(year=year):
                original = _wages_and_interest_only(
                    build_canonical_wage_investment_rental(year))
                original = _bump_interest(original, 1_000.0)
                filed_path, _ = self._write_federal_filed(original)
                out = self.tmp / f"packet_{year}"
                manifest = self.orch.run_amendment_packet(
                    original, _bump_interest(original, 3_000.0),
                    AmendmentCase(
                        year=year, explanation="Corrected interest.",
                        original_refund_received=0.0,
                        original_refund_applied=0.0, original_tax_paid=0.0),
                    filed_path, self.tmp / "unused_ca.yaml", out)
                mailed = {m.filename for m in manifest.mailed_files}
                self.assertIn(f"f1040sb_{year}.pdf", mailed)
                self.assertNotIn("4868", " ".join(mailed))
                self.assertEqual(manifest.dropped, ())
                self.assertEqual({p.name for p in out.iterdir()},
                                 mailed | {"packet_manifest.txt"})
                self.assertNotIn(
                    "4868", (out / "packet_manifest.txt").read_text())

    def test_happy_path_mfj_2025_native_with_amended_540(self):
        """declare-2025 (deferred from ca-2025): a married-filing-jointly 2025
        return -- now on the native spine -- amended by one income component,
        with the CA side. Both amendment forms and the complete amended 540
        emit, the changed form attaches, and the 1040-X Column B delta and
        the Schedule X balance read back from the REAL PDFs."""
        mfj = FilingStatus.MARRIED_FILING_JOINTLY
        base = _with_ca(build_wages_only(2025, mfj))
        original = dataclasses.replace(base, form1099_int=[
            Form1099INT(payer="Synthetic Bank", interest=2_000.0)])
        amended = _bump_interest(original, 3_000.0)
        self.assertTrue(self.orch._scenario_in_spine_scope(original))

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2025, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0,
            original_tax_paid=0.0,
            ca_original_refund_received=max(
                0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        for name in ("f1040x_2025.pdf", "f540_amended_2025.pdf",
                     "schedule_x_2025.pdf", "packet_manifest.txt"):
            self.assertTrue((out / name).exists(), f"missing {name}")
        self.assertTrue((out / "f1040sb_2025.pdf").exists())   # sch_b changed
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertEqual(by_name["f1040x_2025.pdf"].reason, "amendment form")
        self.assertEqual(by_name["f1040sb_2025.pdf"].reason, "changed")
        self.assertEqual(
            by_name["f540_amended_2025.pdf"].reason, "complete amended return")
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)

        xmap = PdfF1040X.get_mapping(_REVISION)
        self.assertEqual(
            int(float(_read_v(out / "f1040x_2025.pdf",
                              xmap["f1040x_line1_b"]))), 1_000)
        corrected_fed = self.orch.compute_federal(amended)
        corrected_ca = self.orch._compute_ca_results(
            amended, amended.ca540, corrected_fed)
        expected_sx = form_schedule_x.assemble_ca(
            {"f540_total_liability": orig_ca["f540_total_liability"]},
            corrected_ca, case)
        smap = PdfScheduleX.get_mapping(2025)
        self.assertEqual(
            int(float(_read_v(out / "schedule_x_2025.pdf",
                              smap["schedule_x_line7"]))),
            round(expected_sx["schedule_x_line7"]))

    def test_the_manifest_carries_the_california_gift_carryover(self):
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        agi = round(self.orch.compute_federal(original)["agi"])
        amended = dataclasses.replace(
            original,
            itemized_deductions=dataclasses.replace(
                original.itemized_deductions or ItemizedDeductions(),
                charitable_contributions=float(agi)),
            charitable_gifts_all_cash_to_public_charities=True)
        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        manifest = self.orch.run_amendment_packet(
            original, amended, AmendmentCase(
                year=2024, explanation="Added gifts.",
                original_refund_received=0.0, original_refund_applied=0.0,
                original_tax_paid=0.0,
                ca_original_refund_received=max(
                    0.0, -orig_ca["f540_total_liability"]),
                ca_original_refund_applied=0.0),
            filed_path, ca_filed_path, self.tmp / "packet")
        note, = [c for c in manifest.caveats if c.startswith("California: $")]
        self.assertIn(f"${agi - round(agi / 2):,}", note)

    def test_the_manifest_says_schedule_p_must_be_attached(self):
        # The home equity interest is on Schedule P line 4, and line 21 is
        # over the exemption.
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        entry = {"id": "100k-hel-interest-suspended-federally-unless-used-for",
                 "amount": 12_000.0}
        amended = dataclasses.replace(
            original, ca540=dataclasses.replace(
                original.ca540, divergences=[
                    *original.ca540.divergences,
                    *_load_ca540({"divergences": [entry]}, 2024).divergences]))
        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        manifest = self.orch.run_amendment_packet(
            original, amended, AmendmentCase(
                year=2024, explanation="Added home equity interest.",
                original_refund_received=0.0, original_refund_applied=0.0,
                original_tax_paid=0.0,
                ca_original_refund_received=max(
                    0.0, -orig_ca["f540_total_liability"]),
                ca_original_refund_applied=0.0),
            filed_path, ca_filed_path, self.tmp / "packet")
        note, = [c for c in manifest.caveats if "Schedule P (540)" in c]
        self.assertIn("Line 4: 12,000", note)
        self.assertIn("Line 4: 12,000", (
            self.tmp / "packet" / "packet_manifest.txt").read_text())

    def test_manifest_ca_divergences_three_buckets(self):
        """The packet manifest carries a CA Schedule CA divergences section with
        THREE buckets, each row rendered with its citation (spec §2.6):

          * Auto-applied (catalog-derived) — here the RRB Tier 1/2 auto row,
            fired by ca540.rrb_tier_1_2_amount, with its amount + Pub 1001 page.
          * User-supplied — an id-keyed USER divergence, with its amount, its
            citation, AND the filer's note.
          * Reviewed and not applicable — a reviewed_divergence_ids entry,
            resolved to the catalog description + citation.

        Reads the rendered ``packet_manifest.txt`` back (placement discipline):
        the exact bucket-header and row lines must appear."""
        from tenforty.ca_divergences import (
            materialize_user_divergence,
            resolve_divergence_id,
        )

        year = 2024
        # USER divergence (an ADD/SUB row — no direction key) + a filer note.
        user_id = "us-treasury-fed-obligation-interest-excluded-by-ca"
        user_div = dataclasses.replace(
            materialize_user_divergence(
                resolve_divergence_id(year, user_id), 1_234.0, None),
            note="filer-entered per broker statement")
        reviewed_id = "mutual-fund-muni-interest-federal-fully-excludes-ca-only"
        # RRB auto row fires off ca540.rrb_tier_1_2_amount (a ca540_field auto).
        rrb_entry = resolve_divergence_id(
            year, "railroad-retirement-tier-1-2-ca-excludes-rtc-17087")
        user_entry = resolve_divergence_id(year, user_id)
        reviewed_entry = resolve_divergence_id(year, reviewed_id)

        ca540 = CA540Return(
            interest_and_penalties=0.0, **NO_MINIMUM_TAX_ITEMS,
            rrb_tier_1_2_amount=5_000.0,
            divergences=[user_div],
            reviewed_divergence_ids=(reviewed_id,),
        )
        base = _with_ca(build_canonical_wage_investment_rental(year))
        original = dataclasses.replace(base, ca540=ca540)
        amended = dataclasses.replace(
            _bump_interest(original, 3_000.0), ca540=ca540)

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=year, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # (a) the trail is populated with exactly the three buckets.
        trail = manifest.ca_divergences
        self.assertEqual(
            [r.catalog_id for r in trail.auto_applied], [rrb_entry.id])
        self.assertEqual(
            [r.catalog_id for r in trail.user_supplied], [user_entry.id])
        self.assertEqual(
            [r.catalog_id for r in trail.reviewed_not_applicable],
            [reviewed_entry.id])

        # (b) read the rendered text back — exact header + row lines per bucket.
        txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("California Schedule CA divergences:", txt)

        self.assertIn("  Auto-applied (catalog-derived):", txt)
        self.assertIn(
            f"    - {rrb_entry.id}: {rrb_entry.description} "
            f"— $5,000.00 [Pub 1001 p.{rrb_entry.pub1001_page}]",
            txt,
        )

        self.assertIn("  User-supplied:", txt)
        self.assertIn(
            f"    - {user_entry.id}: {user_entry.description} "
            f"— $1,234.00 [Pub 1001 p.{user_entry.pub1001_page}] "
            f"— note: filer-entered per broker statement",
            txt,
        )

        self.assertIn("  Reviewed and not applicable:", txt)
        self.assertIn(
            f"    - {reviewed_entry.id}: {reviewed_entry.description} "
            f"[Pub 1001 p.{reviewed_entry.pub1001_page}]",
            txt,
        )

    def test_happy_path_full_emit_ca_2021(self):
        """2021 full-emit CA side, amended by one income component (mirrors
        ``test_happy_path_full_emit_year`` for year 2021).

        2021 is now a full-emit CALIFORNIA_YEARS member (its f540/sch_ca/
        sch_d_540 emit packs landed), so the complete amended 540 REALLY emits
        — the CA compute-only note is ABSENT, not stubbed. Asserts the changed
        federal form AND ONLY it attaches, both amendment forms + the complete
        amended 540 emit, the manifest reasons, and the Schedule X balance
        reads back from the REAL PDF."""
        original = _with_ca(build_canonical_wage_investment_rental(2021))
        amended = _bump_interest(original, 3_000.0)  # original interest 2_000

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2021, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # (a) amendment forms + complete amended 540 present.
        for name in ("f1040x_2021.pdf", "f540_amended_2021.pdf",
                     "schedule_x_2021.pdf", "packet_manifest.txt"):
            self.assertTrue((out / name).exists(), f"missing {name}")

        # (b) changed federal forms attach; the UNCHANGED ones do NOT.
        self.assertTrue((out / "f1040sb_2021.pdf").exists())   # sch_b changed
        self.assertFalse((out / "f1040sd_2021.pdf").exists())  # sch_d unchanged
        self.assertFalse((out / "f1040se_2021.pdf").exists())  # sch_e unchanged
        self.assertFalse((out / "f1040s1_2021.pdf").exists())  # sch_1 unchanged

        # (c) manifest lists each mailed file, with a reason.
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertEqual(by_name["f1040x_2021.pdf"].reason, "amendment form")
        self.assertEqual(by_name["f1040sb_2021.pdf"].reason, "changed")
        self.assertEqual(
            by_name["f540_amended_2021.pdf"].reason, "complete amended return")
        # Schedule CA mails with the amended 540; Schedule D (540) does not —
        # no CA capital-gain adjustment, so it is neither written nor listed.
        self.assertEqual(by_name["sch_ca_2021.pdf"].reason, "complete amended return")
        self.assertTrue((out / "sch_ca_2021.pdf").exists())
        self.assertNotIn("sch_d_540_2021.pdf", by_name)
        self.assertFalse((out / "sch_d_540_2021.pdf").exists())
        self.assertEqual(by_name["schedule_x_2021.pdf"].reason, "amendment form")
        # No compute-only notes: the CA attachment is really emitted, not
        # stubbed — the MISSING-attachment note is ABSENT.
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)
        # The standing spec §4 caveat is always present.
        self.assertTrue(any("preparer must confirm" in c for c in manifest.caveats))
        manifest_txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("f1040sb_2021.pdf", manifest_txt)
        self.assertIn("f540_amended_2021.pdf", manifest_txt)

        # (d) read back a REAL value: the Schedule X balance line (L7 amount
        # you owe) round-trips against the assembler's figure.
        corrected_fed = self.orch.compute_federal(amended)
        corrected_ca = self.orch._compute_ca_results(
            amended, amended.ca540, corrected_fed)
        expected_sx = form_schedule_x.assemble_ca(
            {"f540_total_liability": orig_ca["f540_total_liability"]},
            corrected_ca, case)
        smap = PdfScheduleX.get_mapping(2021)
        self.assertEqual(
            int(float(_read_v(out / "schedule_x_2021.pdf", smap["schedule_x_line7"]))),
            round(expected_sx["schedule_x_line7"]))

    def test_happy_path_full_emit_ca_2022(self):
        """2022 full-emit CA side, amended by one income component (mirrors
        ``test_happy_path_full_emit_year`` for year 2022).

        2022 is now a full-emit CALIFORNIA_YEARS member (its f540/sch_ca/
        sch_d_540 emit packs landed), so the complete amended 540 REALLY emits
        — the CA compute-only note is ABSENT, not stubbed. Asserts the changed
        federal form AND ONLY it attaches, both amendment forms + the complete
        amended 540 emit, the manifest reasons, and the Schedule X balance
        reads back from the REAL PDF."""
        original = _with_ca(build_canonical_wage_investment_rental(2022))
        amended = _bump_interest(original, 3_000.0)  # original interest 2_000

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2022, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # (a) amendment forms + complete amended 540 present.
        for name in ("f1040x_2022.pdf", "f540_amended_2022.pdf",
                     "schedule_x_2022.pdf", "packet_manifest.txt"):
            self.assertTrue((out / name).exists(), f"missing {name}")

        # (b) changed federal forms attach; the UNCHANGED ones do NOT.
        self.assertTrue((out / "f1040sb_2022.pdf").exists())   # sch_b changed
        self.assertFalse((out / "f1040sd_2022.pdf").exists())  # sch_d unchanged
        self.assertFalse((out / "f1040se_2022.pdf").exists())  # sch_e unchanged
        self.assertFalse((out / "f1040s1_2022.pdf").exists())  # sch_1 unchanged

        # (c) manifest lists each mailed file, with a reason.
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertEqual(by_name["f1040x_2022.pdf"].reason, "amendment form")
        self.assertEqual(by_name["f1040sb_2022.pdf"].reason, "changed")
        self.assertEqual(
            by_name["f540_amended_2022.pdf"].reason, "complete amended return")
        # Schedule CA mails with the amended 540; Schedule D (540) does not —
        # no CA capital-gain adjustment, so it is neither written nor listed.
        self.assertEqual(by_name["sch_ca_2022.pdf"].reason, "complete amended return")
        self.assertTrue((out / "sch_ca_2022.pdf").exists())
        self.assertNotIn("sch_d_540_2022.pdf", by_name)
        self.assertFalse((out / "sch_d_540_2022.pdf").exists())
        self.assertEqual(by_name["schedule_x_2022.pdf"].reason, "amendment form")
        # No compute-only notes: the CA attachment is really emitted, not
        # stubbed — the MISSING-attachment note is ABSENT.
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)
        # The standing spec §4 caveat is always present.
        self.assertTrue(any("preparer must confirm" in c for c in manifest.caveats))
        manifest_txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("f1040sb_2022.pdf", manifest_txt)
        self.assertIn("f540_amended_2022.pdf", manifest_txt)

        # (d) read back a REAL value: the Schedule X balance line (L7 amount
        # you owe) round-trips against the assembler's figure.
        corrected_fed = self.orch.compute_federal(amended)
        corrected_ca = self.orch._compute_ca_results(
            amended, amended.ca540, corrected_fed)
        expected_sx = form_schedule_x.assemble_ca(
            {"f540_total_liability": orig_ca["f540_total_liability"]},
            corrected_ca, case)
        smap = PdfScheduleX.get_mapping(2022)
        self.assertEqual(
            int(float(_read_v(out / "schedule_x_2022.pdf", smap["schedule_x_line7"]))),
            round(expected_sx["schedule_x_line7"]))

    def test_null_self_amendment(self):
        """amended == original → only the amendment form (1040-X) mails, Column B
        is all zero, the changed-forms selection is empty, the refund/owed tail
        is zero, and the manifest SAYS the selection is empty.

        A form_1095a block (Sch 2 Part I excess-APTC repayment) rides on BOTH
        sides via its OWN filed key (f8962_repayment), not a guard key, and
        the null invariant — including the new L6/L8/L10/L11 sourcing — still
        holds when filed == corrected.
        """
        block = Form1095A(months=tuple(
            Form1095AMonth(premium=500.0, slcsp=500.0, aptc=400.0)
            for _ in range(12)))
        base = dataclasses.replace(
            build_canonical_wage_investment_rental(2024), form_1095a=block)
        # Balance federal withholding to total_tax + f8962_repayment (not just
        # total_tax) so the tail — which now nets Sch 2 Part I into L11 — is
        # exactly zero for this self-amendment.
        prelim = self.orch.compute_federal(base)
        self.assertGreater(prelim["f8962_repayment"], 0)  # actually exercises Sch 2
        target = prelim["total_tax"] + prelim["f8962_repayment"]
        w2 = dataclasses.replace(base.w2s[0], federal_tax_withheld=float(target))
        original = dataclasses.replace(base, w2s=[w2])
        amended = original  # exact self-amendment

        filed_path, orig_fed = self._write_federal_filed(original)
        # Overlay the modeled Sch 2 Part I component under its own key — not
        # folded into a guard key.
        data = yaml.safe_load(filed_path.read_text())
        data["f8962_repayment"] = orig_fed["f8962_repayment"]
        filed_path.write_text(yaml.safe_dump(data))

        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2024, explanation="No changes.",
            original_refund_received=0.0, original_refund_applied=0.0)
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # The 1040-X and the always-attached 1040 mail; nothing else.
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["f1040_2024.pdf", "f1040x_2024.pdf", "packet_manifest.txt"])
        # Empty selection: no "changed"/"new" mailed files.
        self.assertEqual(
            [mf for mf in manifest.mailed_files
             if mf.reason in ("changed", "new")], [])
        self.assertTrue(any(
            "selection is empty" in c for c in manifest.caveats))

        # Column B all zero; refund/owed tail zero.
        xmap = PdfF1040X.get_mapping(_REVISION)
        f1040x_pdf = out / "f1040x_2024.pdf"
        for line in ("f1040x_line1_b", "f1040x_line5_b", "f1040x_line11_b"):
            self.assertEqual(
                int(float(_read_v(f1040x_pdf, xmap[line]) or "0")), 0)
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line20"]) or "0")), 0)
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line22"]) or "0")), 0)

        # Lines 6/7/8/10 aren't PDF-mapped yet (out of this task's scope), so
        # verify their null-invariance directly on the assembled dict.
        expected_x = form_f1040x.assemble(data, orig_fed, case)
        for line in ("6", "7", "8", "10", "11"):
            self.assertEqual(
                expected_x[f"f1040x_line{line}_b"], 0,
                msg=f"line {line}_b should be 0 in the null self-amendment")

    def test_f8962_repayment_rides_own_key_e2e(self):
        """A filed-values file carrying f8962_repayment as ITS OWN key (not
        folded into other_taxes) assembles cleanly against a corrected
        scenario whose form_1095a block yields a DIFFERENT repayment: no
        OutOfScopeAmendmentError, f8962 is selected as a changed federal
        form, and A+B=C holds on the modeled Sch 2 lines (6/8/10/11)."""
        def _months(aptc):
            return tuple(
                Form1095AMonth(premium=500.0, slcsp=500.0, aptc=aptc)
                for _ in range(12))

        base = build_canonical_wage_investment_rental(2024)
        original = dataclasses.replace(
            base, form_1095a=Form1095A(months=_months(400.0)))
        amended = dataclasses.replace(
            base, form_1095a=Form1095A(months=_months(450.0)))

        orig_fed = self.orch.compute_federal(original)
        self.assertNotEqual(
            orig_fed["f8962_repayment"],
            self.orch.compute_federal(amended)["f8962_repayment"])

        filed_path, _ = self._write_federal_filed(original)
        data = yaml.safe_load(filed_path.read_text())
        data["f8962_repayment"] = orig_fed["f8962_repayment"]
        filed_path.write_text(yaml.safe_dump(data))

        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2024, explanation="Corrected Form 1095-A APTC.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        out = self.tmp / "packet"

        # No OutOfScopeAmendmentError: f8962_repayment rides its own key now,
        # not the other_taxes guard.
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # f8962 selected as a changed federal form (repayment differs).
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertIn("f8962_2024.pdf", by_name)
        self.assertEqual(by_name["f8962_2024.pdf"].reason, "changed")
        # Schedule 2 carries the repayment on line 1a, so it changes with it.
        self.assertIn("f1040s2_2024.pdf", by_name)
        self.assertEqual(by_name["f1040s2_2024.pdf"].reason, "changed")

        # A+B=C on the modeled Sch 2 lines.
        corrected_fed = self.orch.compute_federal(amended)
        expected_x = form_f1040x.assemble(data, corrected_fed, case)
        for line in ("6", "7", "8", "10", "11"):
            a = expected_x[f"f1040x_line{line}_a"]
            b = expected_x[f"f1040x_line{line}_b"]
            c = expected_x[f"f1040x_line{line}_c"]
            self.assertEqual(a + b, c, msg=f"line {line}: {a} + {b} != {c}")

        # Line 11 IS PDF-mapped; the fill round-trips the sourced total.
        xmap = PdfF1040X.get_mapping(_REVISION)
        f1040x_pdf = out / "f1040x_2024.pdf"
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line11_c"]))),
            round(expected_x["f1040x_line11_c"]))

    def test_adding_a_schedule_c_business_selects_and_renders_its_forms(self):
        """Twin scenarios differing ONLY in a Schedule C business: the
        amendment selects Sch C / SE / 2 / 8995 as new (Sch 1 changed) and
        the filled PDFs carry the corrected figures."""
        original = build_canonical_wage_investment_rental(2024)
        amended = dataclasses.replace(
            original,
            config=dataclasses.replace(
                original.config, acknowledges_qbi_below_threshold=True),
            schedule_c_businesses=[ScheduleCBusiness(
                description="Synthetic Consulting", business_code="541990",
                gross_receipts=30_000.0, supplies=4_000.0,
                material_participation=True)])
        filed_path, _ = self._write_federal_filed(original)
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2024, explanation="Added omitted self-employment income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        out = self.tmp / "packet"

        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        for name in ("f1040sc_1_2024.pdf", "f1040sse_2024.pdf",
                     "f1040s2_2024.pdf", "f8995_2024.pdf"):
            self.assertIn(name, by_name)
            self.assertEqual(by_name[name].reason, "new", msg=name)
        self.assertIn("f1040s1_2024.pdf", by_name)
        self.assertEqual(by_name["f1040s1_2024.pdf"].reason, "changed")

        corrected = self.orch.compute_federal(amended)
        self.assertGreater(corrected["sch_se_line_12_se_tax"], 0)
        c_map = PdfSchC.get_mapping(2024)
        se_map = PdfSchSe.get_mapping(2024)
        s2_map = PdfSch2.get_mapping(2024)
        self.assertEqual(
            int(float(_read_v(out / "f1040sc_1_2024.pdf",
                              c_map["sch_c_line_31_net_profit"]))),
            round(corrected["sch_1_line_3_business_income"]))
        self.assertEqual(
            _read_v(out / "f1040sc_1_2024.pdf",
                    c_map["sch_c_line_a_description"]),
            "Synthetic Consulting")
        self.assertEqual(
            int(float(_read_v(out / "f1040sse_2024.pdf",
                              se_map["sch_se_line_12_se_tax"]))),
            round(corrected["sch_se_line_12_se_tax"]))
        self.assertEqual(
            int(float(_read_v(out / "f1040s2_2024.pdf",
                              s2_map["sch_2_line_4_se_tax"]))),
            round(corrected["sch_se_line_12_se_tax"]))

    def _ty2021_schedule_c_amendment(self):
        original = build_canonical_wage_investment_rental(2021)
        amended = dataclasses.replace(
            original,
            config=dataclasses.replace(
                original.config, acknowledges_qbi_below_threshold=True),
            schedule_c_businesses=[ScheduleCBusiness(
                description="Synthetic Consulting",
                gross_receipts=30_000.0, supplies=4_000.0,
                material_participation=True)])
        filed_path, _ = self._write_federal_filed(original)
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2021, explanation="Added omitted self-employment income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        return original, amended, case, filed_path, ca_filed_path

    def test_ty2021_schedule_c_amendment_renders_the_family(self):
        original, amended, case, filed_path, ca_filed_path = (
            self._ty2021_schedule_c_amendment())
        out = self.tmp / "packet"

        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        for name in ("f1040sc_1_2021.pdf", "f1040sse_2021.pdf",
                     "f1040s2_2021.pdf"):
            self.assertIn(name, by_name)
            self.assertEqual(by_name[name].reason, "new", msg=name)
        corrected = self.orch.compute_federal(amended)
        self.assertGreater(corrected["sch_se_line_12_se_tax"], 0)
        self.assertEqual(
            int(float(_read_v(
                out / "f1040sc_1_2021.pdf",
                PdfSchC.get_mapping(2021)["sch_c_line_31_net_profit"]))),
            round(corrected["sch_1_line_3_business_income"]))
        self.assertEqual(
            int(float(_read_v(
                out / "f1040sse_2021.pdf",
                PdfSchSe.get_mapping(2021)["sch_se_line_12_se_tax"]))),
            round(corrected["sch_se_line_12_se_tax"]))
        self.assertEqual(
            int(float(_read_v(
                out / "f1040s2_2021.pdf",
                PdfSch2.get_mapping(2021)["sch_2_line_4_se_tax"]))),
            round(corrected["sch_se_line_12_se_tax"]))

    def test_schedule_c_amendment_outside_the_family_hits_the_year_floor(self):
        # The amendment entry shares the emit chokepoint: with 2021 taken
        # out of years.SCHEDULE_C_FAMILY_YEARS the same amendment refuses.
        original, amended, case, filed_path, ca_filed_path = (
            self._ty2021_schedule_c_amendment())
        with unittest.mock.patch.object(
                years, "SCHEDULE_C_FAMILY_YEARS", (2022, 2023, 2024, 2025)):
            with self.assertRaises(NotImplementedError) as cm:
                self.orch.run_amendment_packet(
                    original, amended, case, filed_path, ca_filed_path,
                    self.tmp / "refused")
        self.assertIn("2022, 2023, 2024, 2025", str(cm.exception))

    def test_ruling2_out_of_scope_guard_propagates(self):
        """A filed-values file carrying a nonzero out-of-scope guard key
        (schedule_1a_deduction) → the assembler's OutOfScopeAmendmentError
        propagates out of run_amendment_packet unswallowed.

        Migrated off estimated_payments: the federal spine now emits
        ``estimated_tax_payments`` (line 26), so 1040-X line 13 is SOURCED,
        not guarded — a nonzero estimated_payments no longer refuses. The
        propagation demo moved to schedule_1a_deduction (line 4b, Schedule
        1-A tips/overtime/car-loan-interest/seniors), which remains
        unmodeled and stays in ``_OUT_OF_SCOPE_FILED_KEYS``.
        """
        original = build_canonical_wage_investment_rental(2024)
        amended = _bump_interest(original, 3_000.0)
        filed_path, _ = self._write_federal_filed(
            original, extra={"schedule_1a_deduction": 500.0})
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2024, explanation="x",
            original_refund_received=0.0, original_refund_applied=0.0)
        with self.assertRaises(OutOfScopeAmendmentError):
            self.orch.run_amendment_packet(
                original, amended, case, filed_path, ca_filed_path,
                self.tmp / "packet")

    def test_dropped_form_appears_in_manifest_and_not_attached(self):
        """The corrected run drops a form the original carried (Sch B, when the
        amended return removes the interest that put it over threshold) →
        that form is in the manifest's dropped class and is NOT attached."""
        original = _wages_and_interest_only(
            build_canonical_wage_investment_rental(2024))  # interest 2_000 only
        amended = _bump_interest(original, 0.0)  # no interest → Sch B drops

        filed_path, _ = self._write_federal_filed(original)
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2024, explanation="Removed erroneous interest.",
            original_refund_received=0.0, original_refund_applied=0.0)
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        self.assertIn("sch_b", manifest.dropped)
        self.assertFalse((out / "f1040sb_2024.pdf").exists())
        manifest_txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("sch_b: no longer applies", manifest_txt)

    def test_federal_2021_is_now_full_emit_no_compute_only_note(self):
        """2021 is a REAL full-emit federal year now: its individual-form emit
        packs exist (federal-2021-emit Tasks 2-3), so a real 2021 amendment
        selects and EMITS its changed federal attachments — no synthetic
        manifest patch. The federal compute-only NOTE, which fires only in the
        ``else`` of ``year in years.FEDERAL_YEARS``, is therefore ABSENT.

        Mirrors ``test_happy_path_full_emit_year`` (2024) for a federal-only
        2021 case: the changed federal form attaches, an UNCHANGED form does
        NOT, the note is absent at the same manifest level Task 1 pinned
        (``assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)``) — now
        backed by a real full-emit run — and a distinctive 1040-X value reads
        back from the REAL PDF.
        """
        # Precondition: 2021 really is a full-emit federal year (Task 1 move).
        self.assertIn(2021, years.FEDERAL_YEARS)

        original = build_canonical_wage_investment_rental(2021)  # federal-only
        amended = _bump_interest(original, 3_000.0)  # original interest 2_000

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2021, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        out = self.tmp / "packet"
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)

        # (a) amendment form + manifest present.
        for name in ("f1040x_2021.pdf", "packet_manifest.txt"):
            self.assertTrue((out / name).exists(), f"missing {name}")

        # (b) the changed federal form EMITS; UNCHANGED ones do NOT.
        self.assertTrue((out / "f1040sb_2021.pdf").exists())   # sch_b changed
        self.assertFalse((out / "f1040sd_2021.pdf").exists())  # sch_d unchanged
        self.assertFalse((out / "f1040se_2021.pdf").exists())  # sch_e unchanged

        # (c) manifest lists each mailed file with a reason.
        by_name = {mf.filename: mf for mf in manifest.mailed_files}
        self.assertEqual(by_name["f1040x_2021.pdf"].reason, "amendment form")
        self.assertEqual(by_name["f1040sb_2021.pdf"].reason, "changed")
        manifest_txt = (out / "packet_manifest.txt").read_text()
        self.assertIn("f1040sb_2021.pdf", manifest_txt)

        # (d) BOTH directions: the changed attachment emitted (above) AND the
        # federal compute-only note is ABSENT — at the manifest level Task 1
        # pinned, now backed by a real full-emit run. (No CA side either.)
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)
        # The standing spec §4 caveat is always present.
        self.assertTrue(any("preparer must confirm" in c for c in manifest.caveats))

        # (e) read back a REAL 1040-X value: Column-B AGI delta == the +$1,000
        # interest bump.
        corrected_fed = self.orch.compute_federal(amended)
        expected_x = form_f1040x.assemble(
            {k: orig_fed[k] for k in form_f1040x.REQUIRED_FILED_KEYS},
            corrected_fed, case)
        xmap = PdfF1040X.get_mapping(_REVISION)
        f1040x_pdf = out / "f1040x_2021.pdf"
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line1_b"]))), 1_000)
        self.assertEqual(
            int(float(_read_v(f1040x_pdf, xmap["f1040x_line1_b"]))),
            round(expected_x["f1040x_line1_b"]))

    def test_federal_compute_only_note_machinery_via_synthetic_manifest(self):
        """The federal compute-only-note MACHINERY stays tested even though no
        real federal compute-only year remains — a future backfill can re-enter
        the tier, and its note must still emit. A SYNTHETIC manifest fixture
        reconstructs the pre-move state for 2021: removed from FEDERAL_YEARS
        (so the orchestrator takes the compute-only ``else`` branch) AND added
        to FEDERAL_COMPUTE_ONLY_YEARS (so the params loader — which gates on
        FEDERAL_YEARS + FEDERAL_COMPUTE_ONLY_YEARS — still resolves 2021's real
        params, tax table, and 1040-X mapping). Both the orchestrator and the
        params loader read these as live attributes of the ``years`` module, so
        patching the module attributes reaches every consumer.

        Precondition: the tier really is empty (else this fixture would be
        masking a still-populated tier rather than synthesizing one)."""
        self.assertEqual(years.FEDERAL_COMPUTE_ONLY_YEARS, ())

        original = build_canonical_wage_investment_rental(2021)  # federal-only
        amended = _bump_interest(original, 3_000.0)
        # Build the filed-values file under the REAL manifest (2021 computes).
        filed_path, _ = self._write_federal_filed(original)
        ca_filed_path = self.tmp / "unused_ca.yaml"
        ca_filed_path.write_text(yaml.safe_dump({"f540_total_liability": 0.0}))
        case = AmendmentCase(
            year=2021, explanation="x",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        out = self.tmp / "packet"

        synthetic_federal = tuple(
            y for y in years.FEDERAL_YEARS if y != 2021)
        synthetic_compute_only = tuple(sorted(
            set(years.FEDERAL_COMPUTE_ONLY_YEARS) | {2021}))
        with unittest.mock.patch.object(
                years, "FEDERAL_YEARS", synthetic_federal), \
             unittest.mock.patch.object(
                years, "FEDERAL_COMPUTE_ONLY_YEARS", synthetic_compute_only):
            manifest = self.orch.run_amendment_packet(
                original, amended, case, filed_path, ca_filed_path, out)

        self.assertIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertTrue((out / "f1040x_2021.pdf").exists())
        # No year-keyed individual-form attachments for a compute-only year.
        self.assertFalse((out / "f1040_2021.pdf").exists())
        self.assertFalse((out / "f1040sb_2021.pdf").exists())

    def test_ca_2021_2022_now_full_emit_ca_no_compute_only_note(self):
        """2021 and 2022 are now full-emit CALIFORNIA_YEARS members
        (ca-2021-2022-emit Task 1 manifest move), so the orchestrator's CA
        branch gate — ``if year in years.CALIFORNIA_YEARS`` — takes the
        full-emit path and the ``else`` that appends ``_CA_COMPUTE_ONLY_NOTE``
        is unreachable for them. This is asserted at the MANIFEST level, not by
        driving a real full-emit CA amendment: the 2021/2022 CA emit packs
        (probe-certified f540/sch_ca/sch_d_540 mappings) are owed by later
        tasks (Tasks 2-3), so a real full-emit CA run would raise until they
        land — exactly the situation the federal side was in when its Task 1
        pinned the analogous federal note-absence at the manifest level (see
        ``test_federal_2021_is_now_full_emit_no_compute_only_note``, which only
        flipped to a real run once the federal packs existed). The predicate
        below is the exact one the orchestrator branches on, so it is a live
        check, not a tautology."""
        for year in (2021, 2022):
            with self.subTest(year=year):
                self.assertIn(year, years.CALIFORNIA_YEARS)
                self.assertNotIn(year, years.CALIFORNIA_COMPUTE_ONLY_YEARS)

    def test_ca_compute_only_note_machinery_via_synthetic_manifest(self):
        """The CA compute-only-note MACHINERY stays tested even though no real
        CA compute-only year remains after the Task 1 move — a future backfill
        can re-enter the tier, and its note must still emit. A SYNTHETIC
        manifest fixture reconstructs the pre-move state for 2022: removed from
        CALIFORNIA_YEARS (so the orchestrator takes the compute-only ``else``
        branch that appends ``_CA_COMPUTE_ONLY_NOTE``) AND added to
        CALIFORNIA_COMPUTE_ONLY_YEARS (so the CA params loader — which gates on
        CALIFORNIA_YEARS + CALIFORNIA_COMPUTE_ONLY_YEARS — still resolves 2022's
        real params). Both the orchestrator and the params loader read these as
        live attributes of the ``years`` module, so patching the module
        attributes reaches every consumer. Schedule X still emits (its per-year
        pack exists for every amendable CA year); the complete amended 540 does
        NOT (the compute-only branch never calls ``_emit_ca_pdfs_internal``).

        Precondition: the tier really is empty (else this fixture would be
        masking a still-populated tier rather than synthesizing one)."""
        self.assertEqual(years.CALIFORNIA_COMPUTE_ONLY_YEARS, ())

        original = _with_ca(build_canonical_wage_investment_rental(2022))
        amended = _bump_interest(original, 3_000.0)

        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2022, explanation="x",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0,
            ca_original_refund_received=max(0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0)
        out = self.tmp / "packet"

        synthetic_california = tuple(
            y for y in years.CALIFORNIA_YEARS if y != 2022)
        synthetic_compute_only = tuple(sorted(
            set(years.CALIFORNIA_COMPUTE_ONLY_YEARS) | {2022}))
        with unittest.mock.patch.object(
                years, "CALIFORNIA_YEARS", synthetic_california), \
             unittest.mock.patch.object(
                years, "CALIFORNIA_COMPUTE_ONLY_YEARS", synthetic_compute_only):
            manifest = self.orch.run_amendment_packet(
                original, amended, case, filed_path, ca_filed_path, out)

        self.assertIn(_CA_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertNotIn(_FEDERAL_COMPUTE_ONLY_NOTE, manifest.caveats)
        self.assertTrue((out / "schedule_x_2022.pdf").exists())
        self.assertFalse((out / "f540_amended_2022.pdf").exists())

    def test_2021_filed_12b_reproduced_in_column_c(self):
        """2021 line-12b non-itemizer charitable ($250) survives amendment:
        a null self-amendment of ``build_charitable_nonitemizer_2021(2021)``
        carries the 12b through BOTH Column A (as filed) and Column C
        (corrected) via the EXISTING grid — NO 1040-X line change is needed.
        The spine folds ``charitable_nonitemizer`` into ``total_deductions``
        (1040-X line 2), which reduces ``taxable_income`` (1040-X line 5).

        2021 is FEDERAL_COMPUTE_ONLY (no PDF attachments render), so this
        test drives ``form_f1040x.assemble`` directly rather than the full
        ``run_amendment_packet`` — the assembler-level assertion is exactly
        what "Column C reproduces the filed 12b" requires; the surrounding
        compute-only packet plumbing is already covered by
        ``test_federal_compute_only_year_note`` above.

        Why this scenario SURVIVES the load guards (tenforty/scenario.py):
        it is SINGLE filing status + STANDARD deduction (no itemized_
        deductions block) + $250 <= the 2021 single-filer $300 cap — the
        ONLY combination that passes all three 12b guards: the non-single
        scope-out (`filing_status is not FilingStatus.SINGLE` -> refuse),
        the over-cap guard (`charitable_cash_nonitemizer > cap` -> refuse),
        and the conservative itemizer guard in `_validate_charitable_itemizer`
        (nonzero 12b + a supplied `itemized_deductions` block -> refuse). Any
        other combination (married, itemized, or > $300) is refused at LOAD,
        before an amendment could even be attempted.

        Hand-derived expected values (team-lead pin — NOT read back from the
        assembler's own output):
          Scenario: single filer, one W-2, wages = $60,000, no other income
          or adjustments -> AGI = $60,000 (wages is the only total-income
          component and there are no above-the-line adjustments in this
          scenario, so AGI = total_income = wages verbatim).
          standard deduction 2021 single = load_federal_params(2021)
              .standard_deduction["single"] = $12,550.
          12b (charitable_nonitemizer) = $250 (under the $300 single cap).
          => line-2 total_deductions (Column C) = 12,550 + 250 = $12,800.
          => line-5 taxable income (Column C) = 60,000 - 12,800 = $47,200
             (no QBI deduction: the scenario carries no business income, so
             the Form 8995 component of the taxable-income line is 0).
        Because this is a null self-amendment (corrected == filed), the SAME
        hand-derived figures also reproduce on Column A (line2_a/line5_a) and
        Column B nets to zero — asserted below as well.
        """
        original = build_charitable_nonitemizer_2021(2021)
        amended = original  # null self-amendment: 12b rides through unchanged

        filed_path, orig_fed = self._write_federal_filed(original)
        filed = yaml.safe_load(filed_path.read_text())
        corrected_fed = self.orch.compute_federal(amended)

        case = AmendmentCase(
            year=2021,
            explanation="No changes; confirms 2021 line-12b non-itemizer "
                        "charitable deduction carries through the amendment.",
            original_refund_received=0.0, original_refund_applied=0.0, original_tax_paid=0.0)
        out = form_f1040x.assemble(filed, corrected_fed, case)

        agi = 60_000.0
        standard_deduction_2021_single = float(
            load_federal_params(2021).standard_deduction["single"])
        self.assertEqual(standard_deduction_2021_single, 12_550.0)
        charitable_12b = 250.0
        expected_total_deductions = standard_deduction_2021_single + charitable_12b
        expected_taxable_income = agi - expected_total_deductions

        # Column C (corrected) reproduces the hand-derived figures.
        self.assertEqual(out["f1040x_line2_c"], expected_total_deductions)
        self.assertEqual(out["f1040x_line5_c"], expected_taxable_income)

        # Column A (as filed) carries the SAME 12b-inclusive figures — the
        # filed return already claimed 12b, so Column A must show it too.
        self.assertEqual(out["f1040x_line2_a"], expected_total_deductions)
        self.assertEqual(out["f1040x_line5_a"], expected_taxable_income)

        # Column B (net change) is zero — a null self-amendment changes
        # nothing, including the 12b figure.
        self.assertEqual(out["f1040x_line2_b"], 0)
        self.assertEqual(out["f1040x_line5_b"], 0)

    # Oracle-routed (out-of-spine) amendment → workbook path → requires LibreOffice; oracle-tier.
    @needs_libreoffice
    def test_oracle_routed_qbi_amendment_line2_is_12c_exclusive(self):
        """Bug #6 regression: an oracle-routed amendment with QBI > 0 must
        show 1040-X line 2 (total_deductions) as the 12c-EXCLUSIVE figure on
        BOTH Column A (as filed) and Column C (corrected) — not the
        14-inclusive (12c + QBI) figure the oracle path emitted pre-fix
        (which would have double-counted QBI once line 4a/13 was added back
        on top, per the assembler's L3 = L1 - L2 and L5 = AGI - L2 - QBI-
        adjacent arithmetic driven off `total_deductions`).

        Scenario (`_build_eic_eligible_qbi_scenario`): single filer, wages
        $8,000 (well under the 2025 EIC-ceiling gate's threshold even after
        adding K-1 income). Since the childless-EITC routing change such a
        return computes natively, so the test FORCES `_compute_1040_via_workbook`
        (ruling R-S6-4) — the oracle path this bug fixes — and verifies both
        twins took it, not assumed.
        Original K-1: ordinary_business_income = qbi_amount = $10,000 -> AGI
        $18,000, QBI deduction $450 (binding limit: 20% of the $2,250
        taxable-income-before-QBI, not 20% of the $10,000 QBI itself).
        Amended K-1: bumped to $15,000 -> AGI $23,000, QBI deduction $1,450.
        The standard deduction ($15,750, single) is unchanged by the K-1
        bump, so 12c-exclusive total_deductions is $15,750 on BOTH sides;
        pre-fix, the oracle path's (buggy, 14-inclusive) total_deductions
        would have been $16,200 (original) / $17,200 (amended) instead —
        wrong on line 2, and wrong differently on each side.

        NOTE — two separate, pre-existing gaps surfaced while building this
        test have since been FIXED IN PRODUCTION, so this test now consumes
        the real oracle-routed result directly (no in-test workarounds):
        (#7) `tenforty/forms/f1040.py::compute` used to pop
        `_qbi_deduction_1040` into a local var and never re-emit the key
        under its original name, so `compute_federal()` results for ANY
        oracle-routed scenario were missing `_qbi_deduction_1040` —
        one of `form_f1040x.REQUIRED_FILED_KEYS` (feeds 1040-X line 4a).
        `f1040.compute` now re-emits it, normalized, alongside `qbi_deduction`.
        (#8) The oracle path used to leave `f8959_tax_total` (Additional
        Medicare Tax, Sch 2 Part II) as `None` rather than 0 when it doesn't
        apply, present-as-None rather than absent, which defeats
        `assemble()`'s `.get(key, 0.0)` default and TypeErrors on
        `None - 0.0`. `f1040.compute` now normalizes `f8959_tax_total`
        None -> 0.
        """
        original = _build_eic_eligible_qbi_scenario(10_000.0)
        amended = _build_eic_eligible_qbi_scenario(15_000.0)

        # ROUTING IS FORCED (ruling R-S6-4): a real TY2025 single EIC-possible
        # return now computes natively (2025 single is a declared
        # childless-EIC cell), so both twins are sent down the workbook path
        # explicitly — the subject is that path's translation — with the
        # TY2025 figures below untouched. This test follows the workbook
        # translation's own lifetime for TY2025.
        from unittest import mock
        workbook_calls = []
        real = ReturnOrchestrator._compute_1040_via_workbook

        def spy(self_, *args, **kwargs):
            workbook_calls.append(args)
            return real(self_, *args, **kwargs)
        with mock.patch.object(ReturnOrchestrator, "_scenario_in_spine_scope",
                               return_value=False), \
                mock.patch.object(ReturnOrchestrator,
                                  "_compute_1040_via_workbook", spy):
            orig_fed = self.orch.compute_federal(original)
            corrected_fed = self.orch.compute_federal(amended)
        # Both twins went through the workbook translation, not assumed.
        self.assertEqual(len(workbook_calls), 2)
        self.assertGreater(orig_fed["qbi_deduction"], 0)
        self.assertGreater(corrected_fed["qbi_deduction"], 0)
        self.assertNotEqual(orig_fed["qbi_deduction"], corrected_fed["qbi_deduction"])

        filed = {k: orig_fed[k] for k in form_f1040x.REQUIRED_FILED_KEYS}
        corrected = dict(corrected_fed)

        case = AmendmentCase(
            year=2025, explanation="Corrected K-1 qualified business income.",
            original_refund_received=0.0, original_refund_applied=0.0)
        out = form_f1040x.assemble(filed, corrected, case)

        applied_deduction = 15_750.0  # 2025 single standard deduction
        self.assertEqual(orig_fed["applied_deduction"], applied_deduction)
        self.assertEqual(corrected_fed["applied_deduction"], applied_deduction)

        # Line 2, Column A and C: 12c-exclusive, identical on both sides (the
        # standard deduction doesn't move when only the K-1 QBI changes).
        self.assertEqual(out["f1040x_line2_a"], applied_deduction)
        self.assertEqual(out["f1040x_line2_c"], applied_deduction)
        self.assertEqual(out["f1040x_line2_b"], 0)


# --- Printed header set (defect N18) -----------------------------------------
# Every path below is a LITERAL AcroForm field name, read off the template and
# confirmed by rendering a marker fill of the page. They are deliberately NOT
# read through the mapping: a read-through only fails when a path is missing
# from the template, never when it names the wrong (but existing) cell.
_X_P1 = "topmostSubform[0].Page1[0]."
_X_ADDR = _X_P1 + "Address_ReadOrder[0]."
_F1040X_FIRST_AND_INITIAL = _X_P1 + "f1_03[0]"
_F1040X_LAST_NAME = _X_P1 + "f1_04[0]"
_F1040X_SSN = _X_P1 + "f1_05[0]"
_F1040X_STREET = _X_ADDR + "f1_09[0]"
_F1040X_CITY = _X_ADDR + "f1_11[0]"
_F1040X_STATE = _X_ADDR + "f1_12[0]"
_F1040X_ZIP = _X_ADDR + "f1_13[0]"
# "Amended return filing status" row, left to right: (field, on-state).
_F1040X_FILING_STATUS_BOXES = {
    FilingStatus.SINGLE: (_X_P1 + "c1_3[0]", "/1"),
    FilingStatus.MARRIED_FILING_JOINTLY: (_X_P1 + "c1_3[1]", "/2"),
    FilingStatus.MARRIED_FILING_SEPARATELY: (_X_P1 + "c1_3[2]", "/3"),
    FilingStatus.HEAD_OF_HOUSEHOLD: (_X_P1 + "c1_3[3]", "/4"),
    FilingStatus.QUALIFYING_WIDOW: (_X_P1 + "c1_3[4]", "/5"),
}
# Schedule X per year: (name, SSN, Part II line 1 box m "Other").
_SCHEDULE_X_HEADER = {
    2021: ("1002", "1003", "1029 CB"),
    2022: ("1002", "1003", "1029 CB"),
    2023: ("1001", "1002", "1027 CB"),
    2024: ("Sch X Form 1001", "Sch X Form 1002", "Sch X Form 1027 CB"),
    2025: ("Sch X Form 1001", "Sch X Form 1002", "Sch X Form 1027 CB"),
}
# Form 540 "Check here if this is an AMENDED return." per year.
_F540_AMENDED_BOX = {
    2021: "1001 CB", 2022: "1001 CB", 2023: "1001 CB",
    2024: "540-1001 CB", 2025: "540_form_1001 CB",
}


def _with_identity(scenario, **overrides):
    """Give a battery scenario a distinctive synthetic header: every value is
    unique in the packet, so a cell holding the wrong one cannot pass."""
    cfg = dataclasses.replace(
        scenario.config,
        first_name="Zelda", middle_initial="Q", last_name="Marker",
        ssn="000-00-0417",
        address="417 Synthetic Blvd", address_city="Faketown",
        address_state="CA", address_zip="90417",
        **overrides)
    return dataclasses.replace(scenario, config=cfg)


def _checked(pdf_path, suffix=""):
    """Every button field on the PDF whose value is an on-state."""
    fields = PdfReader(str(pdf_path)).get_fields() or {}
    return {
        name for name, f in fields.items()
        if f.get("/FT") == "/Btn" and name.endswith(suffix)
        and str(f.get("/V") or "/Off") != "/Off"
    }


class AmendedProblemAnswerTests(unittest.TestCase):
    def test_a_problem_answer_is_refused_before_anything_is_written(self):
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        amended = dataclasses.replace(original, config=dataclasses.replace(
            original.config, acknowledges_no_ca_nol_carryover=False))
        self._refused(original, amended, "acknowledges_no_ca_nol_carryover")

    def test_so_is_a_missing_minimum_tax_answer(self):
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        for name in NO_MINIMUM_TAX_ITEMS:
            with self.subTest(answer=name):
                self._refused(original, dataclasses.replace(
                    original, ca540=dataclasses.replace(
                        original.ca540, **{name: None})), name)

    def _refused(self, original, amended, names):
        tmp = Path(tempfile.mkdtemp())
        orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets", work_dir=tmp / "work")
        with self.assertRaisesRegex(
                NotImplementedError, names):
            orch.run_amendment_packet(
                original, amended, None, tmp / "none", tmp / "none",
                tmp / "packet")
        self.assertFalse((tmp / "packet").exists())


class AmendedContributionTests(unittest.TestCase):
    """Booklets 2021-2025, amended return instructions: "You cannot amend
    voluntary contributions. Enter the amount from your original return." """

    def _packet(self, original, amended, year=2024, original_ca=True):
        def with_gifts(scenario, gifts):
            return dataclasses.replace(scenario, ca540=CA540Return(
                interest_and_penalties=0.0, **NO_MINIMUM_TAX_ITEMS,
                voluntary_contributions=[
                    VoluntaryContribution(code, amount)
                    for code, amount in gifts]))

        base = _with_ca(build_canonical_wage_investment_rental(year))
        filed = with_gifts(base, original)
        corrected = with_gifts(_bump_interest(base, 3_000.0), amended)
        tmp = Path(tempfile.mkdtemp())
        orch = ReturnOrchestrator(
            spreadsheets_dir=REPO_ROOT / "spreadsheets", work_dir=tmp / "work")
        federal = orch.compute_federal(filed)
        california = orch._compute_ca_results(filed, filed.ca540, federal)
        paths = []
        for name, results, keys in (
                ("fed", federal, form_f1040x.REQUIRED_FILED_KEYS),
                ("ca", california, form_schedule_x.REQUIRED_CA_FILED_KEYS)):
            paths.append(tmp / f"{name}.yaml")
            paths[-1].write_text(yaml.safe_dump(
                {key: float(results[key]) for key in keys}))
        if not original_ca:
            filed = dataclasses.replace(filed, ca540=None)
        self.out = tmp / "packet"
        orch.run_amendment_packet(filed, corrected, AmendmentCase(
            year=year, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0,
            original_tax_paid=0.0,
            ca_original_refund_received=max(
                0.0, -california["f540_total_liability"]),
            ca_original_refund_applied=0.0), *paths, self.out)
        return PdfReader(
            str(self.out / f"f540_amended_{year}.pdf")).get_fields()

    def test_a_changed_gift_is_refused_before_anything_is_written(self):
        for year in (2021, 2022, 2023, 2024, 2025):
            with self.subTest(year=year):
                with self.assertRaises(ValueError) as ctx:
                    self._packet([("401", 20.0), ("405", 5.0)],
                                 [("401", 25.0), ("405", 5.0)], year)
                message = str(ctx.exception)
                for part in ("401 (Alzheimer", "from $20 to $25",
                             "You cannot amend voluntary contributions. Enter "
                             "the amount from your original return."):
                    self.assertIn(part, message)
                self.assertNotIn("405", message)
                self.assertFalse(self.out.exists())

    def test_added_dropped_and_moved_gifts_are_refused(self):
        for original, amended, named in (
                ([], [("403", 9.0)], ("403 (",)),
                ([("403", 9.0)], [], ("403 (",)),
                # The same total on line 110, given to another fund.
                ([("403", 9.0)], [("407", 9.0)], ("403 (", "407 ("))):
            with self.subTest(original=original, amended=amended):
                with self.assertRaises(ValueError) as ctx:
                    self._packet(original, amended)
                for fund in named:
                    self.assertIn(fund, str(ctx.exception))

    def test_an_original_with_no_california_block_gave_nothing(self):
        with self.assertRaisesRegex(ValueError, r"401 \("):
            self._packet([], [("401", 5.0)], original_ca=False)

    def test_the_same_printed_lines_are_allowed(self):
        # Another order, other cents, and one gift split in two.
        fields = self._packet(
            [("401", 20.0), ("405", 5.0)],
            [("405", 5.4), ("401", 10.2), ("401", 9.9)])
        mapping = PdfF540.get_mapping(2024)
        self.assertEqual(
            [fields[mapping[key]]["/V"] for key in (
                "f540_contribution_401", "f540_contribution_405",
                "f540_voluntary_contributions")], ["20", "5", "25"])


class AmendmentPacketHeaderTests(unittest.TestCase):
    """The amendment packet prints who is amending: name, SSN, address and
    filing status on the 1040-X; name, SSN and a Part II reason on Schedule X;
    the AMENDED box on the amended 540."""

    setUp = AmendmentPacketEmitTests.setUp
    tearDown = AmendmentPacketEmitTests.tearDown
    _write_federal_filed = AmendmentPacketEmitTests._write_federal_filed
    _write_ca_filed = AmendmentPacketEmitTests._write_ca_filed

    def _emit(self, year, **identity_overrides):
        original = _with_identity(
            _with_ca(build_canonical_wage_investment_rental(year)),
            **identity_overrides)
        amended = _bump_interest(original, 3_000.0)
        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=year, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0,
            original_tax_paid=0.0,
            ca_original_refund_received=max(
                0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        out = self.tmp / f"packet_{year}"
        self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path, out)
        return out

    def test_f1040x_prints_name_ssn_address_and_filing_status(self):
        for year in years.amendable_federal_years():
            with self.subTest(year=year):
                pdf = self._emit(year) / f"f1040x_{year}.pdf"
                self.assertEqual(
                    _read_v(pdf, _F1040X_FIRST_AND_INITIAL), "Zelda Q")
                self.assertEqual(_read_v(pdf, _F1040X_LAST_NAME), "Marker")
                # A 9-cell comb field: digits only, as on the Form 1040.
                self.assertEqual(_read_v(pdf, _F1040X_SSN), "000000417")
                self.assertEqual(
                    _read_v(pdf, _F1040X_STREET), "417 Synthetic Blvd")
                self.assertEqual(_read_v(pdf, _F1040X_CITY), "Faketown")
                self.assertEqual(_read_v(pdf, _F1040X_STATE), "CA")
                self.assertEqual(_read_v(pdf, _F1040X_ZIP), "90417")
                box, on = _F1040X_FILING_STATUS_BOXES[FilingStatus.SINGLE]
                self.assertEqual(_read_v(pdf, box), on)
                # Exactly one filing-status box.
                status_boxes = {
                    b for b, _ in _F1040X_FILING_STATUS_BOXES.values()}
                self.assertEqual(_checked(pdf) & status_boxes, {box})

    def test_schedule_x_prints_name_ssn_and_other_reason(self):
        for year in years.amendable_california_years():
            with self.subTest(year=year):
                pdf = self._emit(year) / f"schedule_x_{year}.pdf"
                name, ssn, other = _SCHEDULE_X_HEADER[year]
                self.assertEqual(_read_v(pdf, name), "Zelda Q Marker")
                self.assertEqual(_read_v(pdf, ssn), "000-00-0417")
                self.assertEqual(_read_v(pdf, other), "/Yes")
                # "Other" is the ONLY Part II reason checked.
                self.assertEqual(_checked(pdf, " CB"), {other})

    def test_amended_540_checks_the_amended_box(self):
        for year in years.CALIFORNIA_YEARS:
            with self.subTest(year=year):
                pdf = self._emit(year) / f"f540_amended_{year}.pdf"
                self.assertEqual(
                    _read_v(pdf, _F540_AMENDED_BOX[year]), "/Yes")

    def test_original_540_leaves_the_amended_box_unchecked(self):
        """The box is the amended return's alone: the same scenario emitted as
        an original 540 leaves it off."""
        for year in years.CALIFORNIA_YEARS:
            with self.subTest(year=year):
                scenario = _with_identity(
                    _with_ca(build_canonical_wage_investment_rental(year)))
                federal = self.orch.compute_federal(scenario)
                ca = self.orch._compute_ca_results(
                    scenario, scenario.ca540, federal)
                pdfs = self.orch._emit_ca_pdfs_internal(
                    scenario, ca, self.tmp / f"original_{year}")
                self.assertIn(
                    _read_v(pdfs["f540"], _F540_AMENDED_BOX[year]),
                    ("", "/Off"))


class AmendmentPacketValuesTests(unittest.TestCase):
    """``run_amendment_packet`` hands back the assembled Form 1040-X and
    Schedule X values on its manifest, so a caller can summarize a packet
    without re-assembling it."""

    setUp = AmendmentPacketEmitTests.setUp
    tearDown = AmendmentPacketEmitTests.tearDown
    _write_federal_filed = AmendmentPacketEmitTests._write_federal_filed
    _write_ca_filed = AmendmentPacketEmitTests._write_ca_filed

    def test_manifest_carries_the_assembled_amendment_values(self):
        original = _with_ca(build_canonical_wage_investment_rental(2024))
        amended = _bump_interest(original, 3_000.0)
        filed_path, orig_fed = self._write_federal_filed(original)
        ca_filed_path, orig_ca = self._write_ca_filed(original, orig_fed)
        case = AmendmentCase(
            year=2024, explanation="Corrected taxable interest income.",
            original_refund_received=0.0, original_refund_applied=0.0,
            original_tax_paid=0.0,
            ca_original_refund_received=max(
                0.0, -orig_ca["f540_total_liability"]),
            ca_original_refund_applied=0.0,
        )
        manifest = self.orch.run_amendment_packet(
            original, amended, case, filed_path, ca_filed_path,
            self.tmp / "packet")

        corrected_fed = self.orch.compute_federal(amended)
        expected_x = form_f1040x.assemble(
            {k: orig_fed[k] for k in form_f1040x.REQUIRED_FILED_KEYS},
            corrected_fed, case)
        expected_sx = form_schedule_x.assemble_ca(
            {"f540_total_liability": orig_ca["f540_total_liability"]},
            self.orch._compute_ca_results(amended, amended.ca540, corrected_fed),
            case)
        # The whole of both assemblers' output, and nothing else.
        self.assertEqual(
            dict(manifest.values), {**expected_x, **expected_sx})
        # Spot checks on named keys, against independent facts of the case.
        self.assertEqual(manifest.values["f1040x_line1_b"], 1_000)
        self.assertIn("f1040x_line20_amount_owed", manifest.values)
        self.assertIn("f1040x_line22_refund", manifest.values)
        self.assertIn("schedule_x_line7_amount_owed", manifest.values)
        self.assertIn("schedule_x_line11_refund", manifest.values)
        self.assertEqual(
            manifest.values["schedule_x_explanation"],
            "Corrected taxable interest income.")

    def test_values_do_not_enter_manifest_equality_or_the_printed_manifest(self):
        from tenforty.orchestrator import PacketManifest
        bare = PacketManifest(
            year=2024, mailed_files=(), dropped=(), caveats=())
        carrying = PacketManifest(
            year=2024, mailed_files=(), dropped=(), caveats=(),
            values={"f1040x_line20_amount_owed": 417})
        self.assertEqual(dict(bare.values), {})
        self.assertEqual(bare, carrying)
        self.assertEqual(hash(bare), hash(carrying))
        self.assertEqual(bare.render(), carrying.render())


if __name__ == "__main__":
    unittest.main()
