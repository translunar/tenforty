# tests/test_scaffold_year.py
"""Scaffolder generates fail-closed stubs: a scaffolded-but-unfilled year
cannot pass any gate."""
import dataclasses
import runpy
import tempfile
import unittest
from pathlib import Path

from scripts.scaffold_year import scaffold
from tenforty.params.california import CaliforniaParams
from tenforty.params.f8962 import F8962Params
from tenforty.params.federal import FederalParams


class ScaffoldTests(unittest.TestCase):
    def test_creates_params_and_attestation_stubs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            created = scaffold(root, "federal", 2023)
            names = {p.relative_to(root).as_posix() for p in created}
            self.assertEqual(names, {
                "tenforty/params/federal/y2023.py",
                "tenforty/params/f8962/y2023.py",
                "tests/params_attestations/federal_y2023.py",
                "tests/params_attestations/f8962_y2023.py",
            })

    def test_stubs_name_every_params_field(self):
        for jurisdiction, package, cls in (
                ("federal", "federal", FederalParams),
                ("federal", "f8962", F8962Params),
                ("california", "california", CaliforniaParams)):
            with (self.subTest(package=package),
                  tempfile.TemporaryDirectory() as tmp):
                root = Path(tmp)
                scaffold(root, jurisdiction, 2023)
                names = [f.name for f in dataclasses.fields(cls)]
                stub = root / f"tenforty/params/{package}/y2023.py"
                self.assertIn(f"Fields required: {', '.join(names)}.",
                              stub.read_text())
                self.assertIn(f"PARAMS = {cls.__name__}(", stub.read_text())
                attested = runpy.run_path(str(
                    root / f"tests/params_attestations/{package}_y2023.py"
                ))["ATTESTED"]
                self.assertEqual(attested, dict.fromkeys(names))

    def test_params_stub_raises_at_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stubs = [p for p in scaffold(root, "federal", 2023)
                     if "attestations" not in str(p)]
            self.assertEqual(len(stubs), 2)
            for stub in stubs:
                with self.subTest(stub=stub.parent.name):
                    with self.assertRaisesRegex(NotImplementedError, "2023"):
                        runpy.run_path(str(stub))

    def test_attestation_stub_is_all_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (att,) = [p for p in scaffold(root, "california", 2023)
                      if "attestations" in str(p)]
            text = att.read_text()
            self.assertIn("ATTESTED", text)
            self.assertIn("None", text)
            self.assertNotIn("raise", text)

    def test_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold(root, "federal", 2023)
            with self.assertRaises(FileExistsError):
                scaffold(root, "federal", 2023)

    def test_one_existing_target_stops_the_whole_scaffold(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "tests/params_attestations/f8962_y2023.py"
            existing.parent.mkdir(parents=True)
            existing.write_text("# transcribed\n")
            with self.assertRaises(FileExistsError):
                scaffold(root, "federal", 2023)
            self.assertEqual([p for p in root.rglob("*") if p.is_file()],
                             [existing])
