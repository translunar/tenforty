"""Render the 'Form 1120-S, Line N — Other Deductions Statement' page.

Form 1120-S has a line "Other deductions (attach statement)", whose number
depends on the year (``years.f1120s_other_deductions_line``); the IRS
provides no form for the statement, so tenforty synthesizes a one-page
itemization from the scenario's ``other_deductions_components``. The
description/amount rows foot to that line's total by construction (see
``other_deductions_footing_problem``)."""
from pathlib import Path
from typing import Sequence

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

from tenforty.models import OtherDeductionComponent
from tenforty.rounding import irs_round
from tenforty.years import f1120s_other_deductions_line

_ROWS_PER_PAGE_LIMIT = 30  # single-page statement; refuse rather than overflow


def _money(x: float) -> str:
    return f"{irs_round(x):,}"


def components_total(components: Sequence[OtherDeductionComponent]) -> int:
    """Sum of per-item ``irs_round`` amounts — the convention f1120s uses for
    every printed line, so the statement total is a sum of printed figures."""
    return sum(irs_round(c.amount) for c in components)


def other_deductions_footing_problem(
        components: Sequence[OtherDeductionComponent],
        other_deductions: float) -> str | None:
    """Return a refusal message if non-empty ``components`` do not foot to the
    rounded ``other_deductions`` total, else None. Empty components never
    mismatch here (their absence is an emit-time concern)."""
    if not components:
        return None
    stmt, line = components_total(components), irs_round(other_deductions)
    if stmt != line:
        return (
            "s_corp_return.deductions.other_deductions_components sum to "
            f"{stmt} (after per-item rounding) but other_deductions rounds "
            f"to {line}; the attached statement must foot to the form.")
    return None


def render_other_deductions_statement(
    entity_name: str, ein: str, year: int,
    components: Sequence[OtherDeductionComponent], output_path: Path,
    *, title: str | None = None,
    subtitle: str | None = None,
    total_label: str | None = None,
    name_label: str = "Corporation's name",
    id_label: str = "Corporation's EIN",
) -> Path:
    """Render the statement to ``output_path``. Deterministic (invariant=1,
    fixed creator/producer), like ``render_199a_statement_a``. The title and
    total label default to the Form 1120-S line of ``year``, and the header
    labels to the corporation's; an individual's statement (the Schedule 1
    line 8z statement) passes its own. The 1120-S and 100S
    statement bytes are pinned (tests/test_statement_other_deductions.py)."""
    if not components:
        raise ValueError("other-deductions statement needs at least one row")
    if len(components) > _ROWS_PER_PAGE_LIMIT:
        raise ValueError(
            f"other-deductions statement supports at most "
            f"{_ROWS_PER_PAGE_LIMIT} rows on one page; got {len(components)}")
    if title is None:
        line = f1120s_other_deductions_line(year)
        title = f"Form 1120-S, Line {line} — Other Deductions Statement"
    if total_label is None:
        line = f1120s_other_deductions_line(year)
        total_label = f"Total other deductions (Form 1120-S, line {line})"
    c = canvas.Canvas(str(output_path), pagesize=letter, invariant=1)
    c.setTitle(f"{title} {year}")
    c.setCreator("tenforty")
    c.setProducer("tenforty")

    left, right = 1 * inch, 7.5 * inch
    y = 10.2 * inch
    c.setFont("Helvetica-Bold", 13)
    c.drawString(left, y, title)
    y -= 0.26 * inch
    c.setFont("Helvetica", 10)
    c.drawString(left, y, subtitle or f"(Other deductions — Tax Year {year})")
    y -= 0.45 * inch

    for label, value in [(name_label, entity_name),
                         (id_label, ein),
                         ("Tax year", str(year))]:
        c.drawString(left, y, f"{label}:")
        c.drawString(left + 2.2 * inch, y, str(value))
        y -= 0.24 * inch

    y -= 0.2 * inch
    c.setFont("Helvetica-Bold", 10)
    c.drawString(left, y, "Description")
    c.drawRightString(right, y, "Amount")
    y -= 0.08 * inch
    c.line(left, y, right, y)
    y -= 0.26 * inch

    c.setFont("Helvetica", 10)
    for comp in components:
        c.drawString(left + 0.15 * inch, y, comp.description)
        c.drawRightString(right, y, _money(comp.amount))
        y -= 0.26 * inch

    y -= 0.05 * inch
    c.line(left, y, right, y)
    y -= 0.26 * inch
    c.setFont("Helvetica-Bold", 10)
    c.drawString(left + 0.15 * inch, y, total_label)
    c.drawRightString(right, y, f"{components_total(components):,}")
    c.showPage()
    c.save()
    return output_path


def render_ca_100s_other_deductions_statement(
    entity_name: str, ein: str, year: int,
    components: Sequence[OtherDeductionComponent], output_path: Path,
) -> Path:
    """The same itemization titled for California Form 100S Schedule F line 20
    (a pass-through of the federal other-deductions figure)."""
    return render_other_deductions_statement(
        entity_name, ein, year, components, output_path,
        title="Form 100S, Schedule F, Line 20 — Other Deductions Statement",
        subtitle=f"(Other deductions — California — Tax Year {year})",
        total_label="Total other deductions (Form 100S, Schedule F, line 20)")
