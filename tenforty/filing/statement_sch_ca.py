"""Render the statement for Schedule CA (540) Part II line 21 or line 27.

The form asks for the type of each amount beside the line, and its line 21
instructions say to attach a statement when they do not all fit."""
from pathlib import Path
from typing import Sequence

from tenforty.filing.statement_other_deductions import (
    render_other_deductions_statement,
)
from tenforty.models import OtherDeductionComponent

_LINE_NAMES = {"21": "Other Expenses", "27": "Other Adjustments"}


def render_sch_ca_statement(
    name: str, ssn: str, year: int, line: str,
    rows: Sequence[tuple[str, int]], output_path: Path,
) -> Path:
    """Render ``rows`` ((type, amount) pairs) to ``output_path``."""
    return render_other_deductions_statement(
        name, ssn, year,
        [OtherDeductionComponent(description=label, amount=amount)
         for label, amount in rows],
        output_path,
        title=(f"Schedule CA (540), Part II, Line {line} — "
               f"{_LINE_NAMES[line]} Statement"),
        subtitle=f"(California — Tax Year {year})",
        total_label=f"Total (Schedule CA (540), Part II, line {line})",
        name_label="Name(s) shown on return",
        id_label="Your social security number")
