# scripts/scaffold_year.py
"""Scaffold a new tax year's pack skeleton: a params stub and an attestation
stub for each params package (federal: the main params and Form 8962's).

All stubs are FAIL-CLOSED. The params stub raises at import, so
params.load(), the batteries, and the completeness gate all stay red until
real cited values replace it. The attestation stub is all-None, so the
dual-transcription gate stays red until an air-gapped transcriber fills
it. The scaffolder deliberately does NOT edit tenforty/years.py — declaring
a year in the manifest is a human decision made when the pack is real.

Usage:
    python scripts/scaffold_year.py --jurisdiction federal --year 2023
"""
import argparse
import dataclasses
from pathlib import Path

from tenforty.params.california import CaliforniaParams
from tenforty.params.f8962 import F8962Params
from tenforty.params.federal import FederalParams

# jurisdiction -> its per-year params packages under tenforty/params/. The
# stubs take their field names from the dataclass, so a new param needs no
# edit here.
_PACKAGES: dict[str, dict[str, type]] = {
    "federal": {"federal": FederalParams, "f8962": F8962Params},
    "california": {"california": CaliforniaParams},
}

_PARAMS_STUB = '''\
"""UNFILLED SCAFFOLD for {package} params, tax year {year}.

Replace this raise with PARAMS = {cls}(...) carrying officially cited
values (see docs/runbooks/add-tax-year.md, dual-transcription step).
Fields required: {fields}.
"""
raise NotImplementedError(
    "{package} {year} params are scaffolded but unfilled — "
    "see docs/runbooks/add-tax-year.md"
)
'''

_ATTESTATION_STUB = '''\
"""UNFILLED attestation scaffold for {package} params, tax year {year}.

To be completed by an AIR-GAPPED transcriber (must not read
tenforty/params/*/y20*.py or tests asserting values) from official
publications, one citation comment per value.
"""
SOURCES: tuple[str, ...] = ()

ATTESTED: dict[str, object] = {{
{entries}
}}
'''


def scaffold(root: Path, jurisdiction: str, year: int) -> list[Path]:
    if jurisdiction not in _PACKAGES:
        raise ValueError(f"Unknown jurisdiction {jurisdiction!r}")
    stubs: dict[Path, str] = {}
    for package, cls in _PACKAGES[jurisdiction].items():
        fields = [f.name for f in dataclasses.fields(cls)]
        stubs[root / "tenforty" / "params" / package / f"y{year}.py"] = (
            _PARAMS_STUB.format(package=package, year=year, cls=cls.__name__,
                                fields=", ".join(fields)))
        stubs[root / "tests" / "params_attestations"
              / f"{package}_y{year}.py"] = _ATTESTATION_STUB.format(
            package=package, year=year, entries="\n".join(
                f'    "{name}": None,  # TODO: cite official source'
                for name in fields))
    for path in stubs:
        if path.exists():
            raise FileExistsError(f"{path} already exists — refusing to "
                                  f"overwrite; delete it first if you mean it")
    for path, text in stubs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return list(stubs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jurisdiction", required=True,
                        choices=("federal", "california"))
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).parent.parent)
    args = parser.parse_args()
    for path in scaffold(args.root, args.jurisdiction, args.year):
        print(f"created {path}")
    print("Next: docs/runbooks/add-tax-year.md — fetch assets, "
          "dual-transcribe params, ingest the tax table, diff/probe "
          "mappings, then declare the year in tenforty/years.py.")


if __name__ == "__main__":
    main()
