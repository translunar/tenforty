"""The names a form prints in its "name(s)" box.

A joint return names both spouses, in the order Form 1040 prints them. Forms
from ``years.BOTH_NAMES_FIRST_YEAR`` on should take their name line from
``printed_names``; earlier years print the filer's name alone.
"""
from pathlib import Path

from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from tenforty.models import FilingStatus, TaxReturnConfig, parse_filing_status

_MULTILINE = 1 << 12
_FONT = "Helvetica-Bold"    # the metrics of the IRS forms' HelveticaLTStd-Bold
_PADDING = 2.0              # pt between a box's edge and its text


def names_on_return(config: TaxReturnConfig) -> tuple[str, ...]:
    """The filer, then the spouse if the return is joint."""
    if parse_filing_status(config.filing_status) is not (
            FilingStatus.MARRIED_FILING_JOINTLY):
        return (config.full_name,)
    spouse = " ".join(part.strip() for part in (
        config.spouse_first_name, config.spouse_middle_initial,
        config.spouse_last_name) if part.strip())
    return (config.full_name, spouse)


def _box(template: Path, field_path: str) -> tuple[float, float, float, bool]:
    """A text box's usable width, height, font size, and whether it wraps."""
    field = (PdfReader(str(template)).get_fields() or {})[field_path]
    widget = field.indirect_reference.get_object()
    x0, y0, x1, y1 = (float(n) for n in widget["/Rect"])
    appearance = str(widget["/DA"]).split()
    size = float(appearance[appearance.index("Tf") - 1])
    return (x1 - x0 - 2 * _PADDING, y1 - y0, size,
            bool(int(widget.get("/Ff", 0)) & _MULTILINE))


def printed_names(config: TaxReturnConfig, template: Path,
                  field_path: str, form: str) -> str:
    """The names as they fit the form's box: on one line, or one name to a
    line where the box holds two. Refuses names the box would cut off."""
    names = names_on_return(config)
    width, height, size, wraps = _box(template, field_path)
    layouts = [(" & ".join(names),)]
    if wraps and height >= 2 * size * 1.2:
        layouts.append(names)
    for lines in layouts:
        if all(stringWidth(line, _FONT, size) <= width for line in lines):
            return "\n".join(lines)
    raise NotImplementedError(
        f"names_do_not_fit: {form} has room for {width:.0f} points in its "
        f"name box, and {' & '.join(names)!r} is longer. tenforty will not "
        f"print a name that is cut off. Shorten the names in the scenario "
        f"config (for example, drop a middle initial), or prepare this "
        f"form outside tenforty. Nothing was written.")
