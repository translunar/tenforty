# scripts/diff_pdf_fields.py
"""Diff two blank PDFs' field inventories: names, types and positions.

Year-port triage only. A field can keep its name while the line it sits on
changes meaning (2026 Form 8959 reassigned lines 8-18 under identical
names), and it can do so without moving. So neither matching names nor an
empty "moved" list shows that a mapping still fits. The printed-line test
(tests/test_mapping_printed_lines.py) decides that. Any added, removed or
retyped field means the form needs re-probing with
scripts/probe_pdf_fields.py.

Usage:
    python scripts/diff_pdf_fields.py --old pdfs/federal/2024/f1040sa.pdf \
        --new pdfs/federal/2025/f1040sa.pdf
"""
import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from tenforty.verification.pixels import all_widgets

# pt: an edge that shifts by no more than this has only been nudged.
_NUDGE_PT = 3.0


@dataclass(frozen=True)
class FieldDiff:
    identical: bool
    added: tuple[str, ...]
    removed: tuple[str, ...]
    retyped: tuple[str, ...]


def inventory(pdf: Path) -> dict[str, str]:
    fields = PdfReader(pdf).get_fields() or {}
    return {name: str(field.get("/FT", "?")) for name, field in fields.items()}


def diff(old: dict[str, str], new: dict[str, str]) -> FieldDiff:
    added = tuple(sorted(set(new) - set(old)))
    removed = tuple(sorted(set(old) - set(new)))
    retyped = tuple(sorted(
        name for name in set(old) & set(new) if old[name] != new[name]))
    return FieldDiff(
        identical=not (added or removed or retyped),
        added=added, removed=removed, retyped=retyped,
    )


def moved_fields(old: Path, new: Path) -> tuple[str, ...]:
    """Fields on both PDFs whose page changed or whose edges moved."""
    before = {name: (page, rect) for page, name, rect, _ in all_widgets(old)}
    after = {name: (page, rect) for page, name, rect, _ in all_widgets(new)}
    return tuple(sorted(
        name for name in before.keys() & after.keys()
        if before[name][0] != after[name][0]
        or any(abs(a - b) > _NUDGE_PT
               for a, b in zip(before[name][1], after[name][1]))))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    args = parser.parse_args()
    result = diff(inventory(args.old), inventory(args.new))
    moved = moved_fields(args.old, args.new)
    for name in moved:
        print(f"{'moved':8} {name}")
    if result.identical:
        print(f"NAMES MATCH, {len(moved)} moved. This does not show that the "
              f"lines match: the printed-line test must decide.")
        sys.exit(0)
    for label, names in (("added", result.added), ("removed", result.removed),
                         ("retyped", result.retyped)):
        for name in names:
            print(f"{label:8} {name}")
    print(f"CHANGED: {len(result.added)} added, {len(result.removed)} "
          f"removed, {len(result.retyped)} retyped, "
          f"{len(moved)} moved — re-probe this form")
    sys.exit(1)


if __name__ == "__main__":
    main()
