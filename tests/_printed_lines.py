"""What a blank IRS form prints beside a field, checked against a table of
what a compute key should sit beside.

The tables (tests/fixtures/printed_lines/) are transcribed from the printed
form by someone who has not seen the mapping, and never hold a field path.

No rule here is a distance limit. A right number can end 11.3 pt from its
field (Schedule D line 6) and a wrong one 12.1 pt away (a Form 8582 worksheet
heading), so distance cannot separate them, and another poppler version may
shift both. A numbered line is instead proved by structure:

* its number is the nearest thing left of the field, with no word and no
  other field between them;
* the same number, followed by the line's own words, starts a line at or
  above the field, under the right Part heading;
* no other line starts in the same margin between that start and the field.

Coordinates are PDF points with y growing upward.
"""
import dataclasses
import functools
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import yaml

from tenforty.verification.pixels import all_widgets

_XHTML = "{http://www.w3.org/1999/xhtml}"
_LINE = re.compile(r"^[1-9]\d?[a-z]?$")
_LABEL = re.compile(r"^([1-9]\d?[a-z]?|[a-z])$")     # or a bare sub-letter
_ROMAN = re.compile(r"^[IVX]+$")
_LEADER = re.compile(r"^[.\s]*$")
_BESIDE_AMOUNT = {"(", ")", "$"}      # printed between a number and its field
_EDGE = 3.0           # pt: text and field edges that touch may overlap this far
_SAME_COLUMN = 5.0    # pt: fields or labels whose left edges differ by less
_BOX_LINE = re.compile(r"^([1-9]\d?[a-z]?|[A-Za-z])$")  # and Schedule E's "A"
_SAME_ROW = 4.0       # pt: words whose bottoms differ by less share a row
_WRAP_ROWS = 3        # rows a caption may wrap over
_HEADING_ROWS = 5     # rows a column heading may wrap over
_WORD_GAP = 8.0       # pt: a wider gap ends a run of caption words
_LETTER_GAP = 4.0     # pt: wider than a space, so not the word "A"
_SAME_TYPE = 0.5      # pt: words whose heights differ by less share a type size


class TableError(ValueError):
    """The table is malformed or says too little to check a field."""


# --- table rows -------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class LineRow:
    """An entry on a numbered line."""
    line: str
    words: str
    part: str | None = None
    column: str | None = None         # header over the entry's column
    row: int | None = None            # nth space down a list
    number_beside_box: bool = True


@dataclasses.dataclass(frozen=True)
class BoxRow:
    """A checkbox, known by the words beside it."""
    words: str
    side: str
    row: str | None = None            # words left of the box on its row
    line: str | None = None           # line of the question the box answers


@dataclasses.dataclass(frozen=True)
class CaptionRow:
    """Any other entry, known by its caption."""
    words: str
    side: str
    row: str | None = None            # letter printed left of a list's row


@dataclasses.dataclass(frozen=True)
class GridRow:
    """An entry in a list whose rows have no number or letter."""
    part: str
    column: str | None                # the whole heading over it, if any
    row: str                          # "1", "2" ... from the top, or "Total"


Row = LineRow | BoxRow | CaptionRow | GridRow

_KINDS: dict[str, tuple[type, set[str], set[str]]] = {
    "line": (LineRow, {"line", "words"},
             {"part", "column", "row", "number_beside_box"}),
    "box": (BoxRow, {"words", "side"}, {"row", "line"}),
    "caption": (CaptionRow, {"words", "side"}, set()),
    "grid": (GridRow, {"part", "row"}, {"column"}),
}
_SIDES = {"right", "left", "above"}
_FIELD_PATH = re.compile(r"\[\d+\]|\b[cf]\d+_\d+|topmostSubform|ReadOrder")
_DOLLARS = re.compile(r"\$\s*\d")


def load_table(path: Path,
               amounts: frozenset[str] | set[str] = frozenset(),
               ) -> dict[str, Row]:
    """Read a table, refusing anything a transcriber should not have written.
    ``amounts`` names the keys whose printed words hold a dollar amount."""
    raw = yaml.safe_load(Path(path).read_text())
    if not isinstance(raw, dict) or not raw:
        raise TableError(f"{path}: no rows")
    table = {}
    for key, entry in raw.items():
        where = f"{Path(path).name}: {key}"
        if not isinstance(entry, dict) or entry.get("kind") not in _KINDS:
            raise TableError(f"{where}: kind must be one of {sorted(_KINDS)}")
        cls, required, optional = _KINDS[entry["kind"]]
        given = set(entry) - {"kind"}
        if missing := required - given:
            raise TableError(f"{where}: missing {sorted(missing)}")
        if unknown := given - required - optional:
            raise TableError(f"{where}: unknown {sorted(unknown)}")
        for name, value in entry.items():
            if not isinstance(value, str) or not value.strip():
                raise TableError(f"{where}: {name} must be a quoted, "
                                 f"non-empty string, not {value!r}")
        for text in (str(key), *entry.values()):
            if _FIELD_PATH.search(text):
                raise TableError(f"{where}: {text!r} looks like a field path")
            if _DOLLARS.search(text) and key not in amounts:
                raise TableError(f"{where}: {text!r} holds a dollar amount")
        values: dict = {name: entry[name] for name in given}
        if values.get("side", "right") not in _SIDES:
            raise TableError(f"{where}: side must be one of {sorted(_SIDES)}")
        if cls is BoxRow and not _BOX_LINE.match(values.get("line", "1")):
            raise TableError(f"{where}: {values['line']!r} is not a line")
        if cls is GridRow:
            if not re.match(r"^([1-9]\d?|Total)$", values["row"]):
                raise TableError(f"{where}: row is a number or Total")
            values.setdefault("column", None)
        if cls is LineRow:
            if not _LINE.match(values["line"]):
                raise TableError(f"{where}: {values['line']!r} is not a line")
            beside = values.pop("number_beside_box", "yes")
            if beside not in ("yes", "no"):
                raise TableError(f"{where}: number_beside_box is yes or no")
            values["number_beside_box"] = beside == "yes"
            if "row" in values:
                if not values["row"].isdigit():
                    raise TableError(f"{where}: row is a number")
                values["row"] = int(values["row"])
        table[str(key)] = cls(**values)
    return table


# --- the printed page -------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclasses.dataclass(frozen=True)
class Field:
    path: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    on_states: tuple[str, ...]

    @property
    def middle(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclasses.dataclass(frozen=True)
class Form:
    words: tuple[tuple[Word, ...], ...]     # per page, leaders dropped
    fields: dict[str, Field]

    def on_page(self, page: int) -> list[Field]:
        return [f for f in self.fields.values() if f.page == page]


def _pdftotext(template: Path) -> str:
    if shutil.which("pdftotext") is None:
        raise AssertionError(
            "pdftotext not found: install poppler (macOS: brew install "
            "poppler; Ubuntu: apt-get install poppler-utils). The "
            "printed-line test must run; it does not skip.")
    return subprocess.run(["pdftotext", "-bbox", str(template), "-"],
                          check=True, capture_output=True, text=True).stdout


@functools.lru_cache(maxsize=None)
def _read(template: str, _mtime: int) -> Form:
    pages = []
    for page in ElementTree.fromstring(_pdftotext(Path(template))).iter(
            _XHTML + "page"):
        height = float(page.get("height"))
        pages.append(tuple(
            Word(w.text, float(w.get("xMin")), height - float(w.get("yMax")),
                 float(w.get("xMax")), height - float(w.get("yMin")))
            for w in page.iter(_XHTML + "word")
            if w.text and not _LEADER.match(w.text)))
    fields: dict[str, Field] = {}
    for page, path, rect, states in all_widgets(template):
        if path in fields:
            raise AssertionError(f"{template}: {path} has two widgets; the "
                                 f"engine cannot tell which one is meant")
        fields[path] = Field(path, page, *rect, states)
    return Form(tuple(pages), fields)


def read_form(template: Path) -> Form:
    return _read(str(template), Path(template).stat().st_mtime_ns)


# --- small geometry ---------------------------------------------------------

_SAME_CHARACTER = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                                 "–": "-", "—": "-", "‑": "-", "\xa0": " "})


def _tokens(text: str) -> list[str]:
    return [t for t in text.translate(_SAME_CHARACTER).split()
            if not _LEADER.match(t)]


def _texts(words) -> list[str]:
    return [t for w in words for t in _tokens(w.text)]


def _starts(words, wanted: str) -> bool:
    want = _tokens(wanted)
    return bool(want) and _texts(words)[:len(want)] == want


def _ends(words, wanted: str) -> bool:
    want = _tokens(wanted)
    return bool(want) and _texts(words)[-len(want):] == want


def _on_row(word: Word, y: float) -> bool:
    return word.y0 - 1 <= y <= word.y1 + 1


def _rows(words) -> list[list[Word]]:
    """Words grouped into rows, top row first, each left to right."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: -w.y0):
        if rows and abs(rows[-1][0].y0 - word.y0) < _SAME_ROW:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda w: w.x0) for row in rows]


def _left_of(form: Form, field: Field) -> list[Word]:
    """The words left of a field in reading order. A wrapped caption can put
    two rows level with one field."""
    return [w for row in _rows(
        w for w in form.words[field.page]
        if _on_row(w, field.middle) and w.x1 <= field.x0 + _EDGE)
        for w in row]


def _field_between(form: Form, field: Field, x0: float, x1: float) -> bool:
    return any(o is not field and o.x0 >= x0 - _EDGE and o.x1 <= x1 + _EDGE
               and o.y0 < field.middle < o.y1
               for o in form.on_page(field.page))


def _number_beside(form: Form, field: Field) -> Word | None:
    """The line number printed beside a field: the nearest thing on its
    left, with nothing but "(" or "$" between them."""
    left = sorted((w for w in _left_of(form, field)
                   if w.text not in _BESIDE_AMOUNT), key=lambda w: w.x0)
    if not left or not _LINE.match(left[-1].text):
        return None
    if _field_between(form, field, left[-1].x1, field.x0):
        return None
    return left[-1]


# --- numbered lines ---------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Problem:
    kind: str          # MISSING, WRONG_PLACE or TEXT
    printed: str       # what the form prints there


MISSING, WRONG_PLACE, TEXT = "MISSING", "WRONG_PLACE", "TEXT"


def _line_text(form: Form, field: Field, start: Word,
               beside: Word | None, listed: bool = False) -> list[Word]:
    """The line's own words: right of its number, left of the field, from
    the number's row down to the field's. The words of a list are printed
    over its spaces, so they may reach the field's right edge."""
    right = field.x1 if listed else field.x0
    return [w for row in _rows(
        w for w in form.words[field.page]
        if w is not start and w is not beside
        and w.x0 >= start.x1 - 1 and w.x1 <= right + _EDGE
        and w.y0 <= start.y0 + _SAME_ROW
        and (w.y0 >= field.middle or _on_row(w, field.middle)))
        for w in row]


def _among_headings(form: Form, field: Field, start: Word,
                    words: str) -> bool:
    """Whether ``words`` open the leftmost block of text right of the line's
    number and over the line's first space. Column headings can share those
    rows, so a wide gap ends a row of the block."""
    first = max((o.y1 for o in form.on_page(field.page)
                 if o.middle < start.y0 and o.x1 > start.x1), default=0.0)
    runs: list[list[Word]] = []
    for row in _rows(w for w in form.words[field.page]
                     if w is not start and w.x0 >= start.x1 - 1
                     and first - _EDGE <= w.y0 <= start.y0 + _SAME_ROW):
        for before, word in zip([None, *row], row):
            if before is None or word.x0 - before.x1 > _WORD_GAP:
                runs.append([])
            runs[-1].append(word)
    left = min((run[0].x0 for run in runs), default=0.0)
    return _starts([w for run in runs if run[0].x0 - left < _SAME_COLUMN
                    for w in run], words)


def _part_above(form: Form, page: int, start: Word) -> list[Word] | None:
    """The words of the Part heading a line sits under, or None. Where two
    headings share a row (Form 4868) the one at or left of the line wins.
    Tops are compared, since a heading in large type reaches below the line
    number level with it (Schedule B line 5)."""
    for number in range(page, -1, -1):
        rows = _rows(form.words[number])
        for i in range(len(rows) - 1, -1, -1):
            begins = [n for n, word in enumerate(rows[i][:-1])
                      if word.text == "Part" and _ROMAN.match(rows[i][n + 1].text)
                      and (n == 0 or word.x0 - rows[i][n - 1].x1 > _WORD_GAP)
                      and (number < page or word.y1 > start.y1 - _SAME_ROW)
                      and (number < page or word.y0 > start.y0 + _SAME_ROW
                           or word.x1 < start.x0)]
            if not begins:
                continue
            n = next((n for n in reversed(begins)
                      if rows[i][n].x0 <= start.x0 + _WORD_GAP), begins[-1])
            end = next((m for m in begins if m > n), None)
            title = rows[i][n + 2:end]
            if title and _same_type(title[0], rows[i][n]):
                return title
            below = _title_below(rows[i + 1:], rows[i][n].x0)
            if title and not _LINE.match(title[0].text) and not (
                    below and _same_type(below[0], rows[i][n])):
                return title
            return below
    return None


def _title_below(rows: list[list[Word]], left: float) -> list[Word]:
    """Schedule B prints other words beside "Part I" and the title below,
    on one or more rows. The smaller type under the title ends it."""
    title: list[Word] = []
    for row in rows:
        run = [w for w in row if w.x0 >= left - _EDGE]
        if not run or abs(run[0].x0 - left) >= _SAME_COLUMN:
            continue
        if title and not _same_type(run[0], title[0]):
            break
        end = next((m for m in range(1, len(run))
                    if run[m].x0 - run[m - 1].x1 > _WORD_GAP), None)
        title += run[:end]
    return title


def _same_type(a: Word, b: Word) -> bool:
    return abs((a.y1 - a.y0) - (b.y1 - b.y0)) <= _SAME_TYPE


def _same_line(label: str, line: str) -> bool:
    """"25b" may be printed in full or as a bare "b" under 25a."""
    return label == line or label == line.lstrip("0123456789")


def _number_above(form: Form, field: Field, row: LineRow) -> Word | None:
    """The line's number when it and the line's words are printed over the
    field (Form 4868 lines 1 to 3). Only the row directly over it counts, so
    nothing can be printed in between."""
    nearest = next(iter(_caption(form, field, "above")), [])
    return (nearest[0] if _starts(nearest, f"{row.line} {row.words}")
            else None)


def _check_line(form: Form, field: Field, row: LineRow,
                on_state: str | None = None) -> Problem | None:
    if not row.number_beside_box and row.column is None and (
            above := _number_above(form, field, row)):
        return _check_part(form, field, above, row)
    beside = _number_beside(form, field)
    listed = row.row is not None and row.column is None
    if row.column is None and row.number_beside_box and not listed:
        if beside is None or beside.text != row.line:
            return Problem(WRONG_PLACE, beside.text if beside else "")
    page = form.words[field.page]
    starts = sorted((w for w in page
                     if w is not beside and _same_line(w.text, row.line)
                     and w.x1 <= field.x0 and w.y1 >= field.middle),
                    key=lambda w: w.y0)
    if not starts:
        return Problem(TEXT, "")
    start = next((s for s in starts
                  if _starts(_line_text(form, field, s, beside, listed),
                             row.words)
                  or (row.column is not None
                      and _among_headings(form, field, s, row.words))), None)
    if start is None:
        return Problem(TEXT, " ".join(
            _texts(_line_text(form, field, starts[0], beside, listed))[:8]))
    if intruder := _line_between(form, field, start):
        return Problem(WRONG_PLACE, intruder)
    if problem := _check_part(form, field, start, row):
        return problem
    if row.column is not None:
        return (_check_column(form, field, start, row)
                or (_check_state(field, on_state) if field.on_states else None))
    if listed:
        return _check_list(form, field, start, row)
    if not row.number_beside_box and beside is not None and beside is not start:
        raise TableError(f"line {row.line}: a number is printed beside the "
                         f"box, so number_beside_box cannot be no")
    if not row.number_beside_box and _part_above(
            form, field.page, dataclasses.replace(
                start, x0=field.x0, x1=field.x1)) != _part_above(
                    form, field.page, start):
        return Problem(WRONG_PLACE, "another Part")
    if not row.number_beside_box and any(
            o.x1 > start.x0 and o.x1 <= field.x0 + _EDGE
            and o.y0 < field.middle < o.y1
            for o in form.on_page(field.page) if o is not field):
        return Problem(WRONG_PLACE, "another space on its left")
    return None


def _heading_name(texts: list[str]) -> list[str]:
    """A Part heading without a closing "(see instructions)" or "See
    instructions." or, on a later page, "(continued)"."""
    for note in (_tokens("(see instructions)"), _tokens("See instructions."),
                 _tokens("(continued)")):
        if texts[-len(note):] == note:
            return texts[:-len(note)]
    return texts


def _check_part(form: Form, field: Field, start: Word,
                row: LineRow) -> Problem | None:
    heading = _part_above(form, field.page, start)
    if heading is not None:
        if row.part is None:
            raise TableError(f"line {row.line}: the form prints a Part "
                             f"heading above it; the table must state it")
        if (_heading_name(_texts(heading))
                != _heading_name(_tokens(row.part))):
            return Problem(TEXT, " ".join(_texts(heading)))
    elif row.part is not None:
        return Problem(TEXT, "no Part heading")
    return None


def _line_between(form: Form, field: Field, start: Word,
                  label: re.Pattern = _LABEL) -> str | None:
    """Another line's number, in the same margin as ``start``, printed below
    it and no lower than the field."""
    for word in form.words[field.page]:
        if (word is not start and label.match(word.text)
                # Numbers line up on the left or, as 9 over 10, on the right.
                and min(abs(word.x0 - start.x0),
                        abs(word.x1 - start.x1)) < _SAME_COLUMN
                and word.y0 < start.y0 - _SAME_ROW
                and word.y1 > field.middle):
            return word.text
    return None


def _check_list(form: Form, field: Field, start: Word,
                row: LineRow) -> Problem | None:
    """A list with no heading over it, such as payers' names. Its first space
    may start after the line's words, so only the right edges line up."""
    if _field_between(form, field, start.x1, field.x0):
        return Problem(WRONG_PLACE, "another space on its left")
    spaces = [o for o in form.on_page(field.page)
              if not o.on_states and abs(o.x1 - field.x1) < _SAME_COLUMN
              and field.y0 <= o.y0 and o.middle < start.y1]
    if len(spaces) != row.row:
        return Problem(WRONG_PLACE, f"row {len(spaces)}")
    return None


def _check_column(form: Form, field: Field, start: Word,
                  row: LineRow) -> Problem | None:
    over = [r for r in _rows(
        w for w in form.words[field.page]
        if w.y0 >= field.y1 - _EDGE and w.x1 > field.x0 and w.x0 < field.x1)]
    want = _tokens(row.column)
    header, below = None, []
    for n in range(len(over)):          # top row first: keep the lowest match
        for last in range(n, min(n + _HEADING_ROWS, len(over))):
            texts = _texts([w for r in over[n:last + 1] for w in r])
            if any(texts[i:i + len(want)] == want for i in range(len(texts))):
                header, below = over[last][0], over[last + 1:]
                break
    if header is None:
        return Problem(WRONG_PLACE, " ".join(_texts(over[-1])) if over else "")
    # A heading that is only a letter repeats down the page: it is another
    # list's when anything is printed between it and the field.
    if len(row.column) == 1 and (nearer := [
            w for r in below for w in r if not _LABEL.match(w.text)
            and w.text not in _BESIDE_AMOUNT]):
        return Problem(WRONG_PLACE, " ".join(_texts(nearer)[:8]))
    if row.row is not None:
        top = min(header.y0, start.y1)
        column = sorted((o for o in form.on_page(field.page)
                         if bool(o.on_states) == bool(field.on_states)
                         and abs(o.x0 - field.x0) < _SAME_COLUMN
                         and field.y0 <= o.y0 and o.middle < top),
                        key=lambda o: -o.y0)
        if len(column) != row.row:
            return Problem(WRONG_PLACE, f"row {len(column)}")
    elif field.on_states:
        own = [o for o in form.on_page(field.page)
               if o.on_states and abs(o.x0 - field.x0) < _SAME_COLUMN
               and o.middle < start.y1 and not _line_between(form, o, start)]
        if len(own) > 1:
            raise TableError(f"line {row.line}: {len(own)} boxes under "
                             f"{row.column!r}; the table must state the row")
    return None


def _check_grid(form: Form, field: Field, row: GridRow) -> Problem | None:
    top = _top_of_list(form, field)
    title = _part_above(form, field.page,
                        Word("", top.x0, top.y0, top.x1, top.y1))
    if title is None or (_heading_name(_texts(title))
                         != _heading_name(_tokens(row.part))):
        return Problem(WRONG_PLACE, " ".join(_texts(title or [])))
    heading = _texts(_column_heading(form, top, title[0]))
    if heading != _tokens(row.column or ""):
        return Problem(WRONG_PLACE, " ".join(heading))
    left = _texts(_left_of(form, field))
    if row.row == "Total" or left:
        if row.row != "Total" or left[:1] not in (["Total"], ["Total."]):
            return Problem(WRONG_PLACE, " ".join(left[:8]))
        return None
    number = sum(o.page == field.page and abs(o.x0 - field.x0) < _SAME_COLUMN
                 and field.y0 <= o.y0 <= top.y0 for o in form.fields.values())
    return (None if str(number) == row.row
            else Problem(WRONG_PLACE, f"row {number}"))


def _column_heading(form: Form, top: Field, title: Word) -> list[Word]:
    """The words over a list's first space and under its Part heading, up to
    the first gap between rows: a heading over several columns is above it."""
    block: list[list[Word]] = []
    for row in reversed(_rows(
            w for w in form.words[top.page]
            if top.x0 <= (w.x0 + w.x1) / 2 <= top.x1
            and w.y0 >= top.y1 - _EDGE and w.y1 <= title.y0 + _EDGE)):
        if block and row[0].y0 - block[0][0].y1 > _EDGE:
            break
        block.insert(0, row)
    return [w for row in block for w in row]


# --- captions and checkboxes ------------------------------------------------

def _caption(form: Form, field: Field, side: str) -> list[list[Word]]:
    """Every reading of the words on one side of a field: the nearest row
    alone, then with the rows it may have wrapped from or onto."""
    page = form.words[field.page]
    if side == "above":
        # A heading is wider than the checkbox under it: read the words
        # nearer to this space than to the ones beside it.
        low, high = _reach(form, field)
        rows = _rows(w for w in page if w.y0 >= field.y1 - _EDGE
                     and (low < (w.x0 + w.x1) / 2 < high if field.on_states
                          else field.x0 - _EDGE <= w.x0 < field.x1))
        # A row above another field is that field's caption, not this one's.
        over = [o.middle for o in form.on_page(field.page) if o is not field
                and o.x0 < field.x1 and o.x1 > field.x0
                and o.middle > field.y1]
        rows = [row for row in rows if row[0].y0 < min(over, default=1e9)]
        near = rows[-_WRAP_ROWS:]
        return [[w for row in near[-n:] for w in row]
                for n in range(1, len(near) + 1)]
    readings = []
    if side == "right":
        others = [o.x0 for o in form.on_page(field.page) if o is not field
                  and o.x0 >= field.x1 and o.y0 < field.middle < o.y1]
        stop = min(others, default=float("inf"))
        # Two rows of a wrapped caption can both be level with the field.
        for row in _rows(w for w in page if _on_row(w, field.middle)
                         and field.x1 - _EDGE <= w.x0 < stop):
            below = _rows(w for w in page if w.y1 <= row[0].y0 + _EDGE
                          and row[0].x0 - _EDGE <= w.x0 < stop)
            readings += [row + [w for r in below[:n] for w in r]
                         for n in range(_WRAP_ROWS)]
        return readings
    for row in reversed(_rows(_left_of(form, field))):
        run = [row[-1]]
        for word in reversed(row[:-1]):
            if run[0].x0 - word.x1 > _WORD_GAP and not _field_between(
                    form, field, word.x1, run[0].x0):
                break
            run.insert(0, word)
        above = _rows(w for w in page if w.y0 >= run[0].y1 - _EDGE
                      and run[0].x0 - _EDGE <= w.x0 < field.x0)
        readings += [row] + [
            [w for r in above[len(above) - n:] for w in r] + run
            for n in range(1, _WRAP_ROWS)]
    return readings


def _reach(form: Form, field: Field) -> tuple[float, float]:
    """Halfway to the space on each side of this one."""
    def centre(f: Field) -> float:
        return (f.x0 + f.x1) / 2
    others = [centre(o) for o in form.on_page(field.page) if o is not field
              and o.y0 < field.middle < o.y1]
    own = centre(field)
    return ((own + max((x for x in others if x < own),
                       default=float("-inf"))) / 2,
            (own + min((x for x in others if x > own),
                       default=float("inf"))) / 2)


def _top_of_list(form: Form, field: Field) -> Field:
    """The first space of the unbroken column ``field`` is in: the same left
    edge, and nothing printed or fillable between one space and the next."""
    while True:
        over = min((o for o in form.on_page(field.page)
                    if o.y0 >= field.y1 - _EDGE
                    and o.x0 < field.x1 and o.x1 > field.x0),
                   key=lambda o: o.y0, default=None)
        if (over is None or abs(over.x0 - field.x0) >= _SAME_COLUMN
                or bool(over.on_states) != bool(field.on_states)
                or any(field.middle < w.y0 and w.y1 < over.y1
                       and w.x0 < field.x1 and w.x1 > field.x0
                       for w in form.words[field.page])):
            return field
        field = over


def _caption_matches(form: Form, field: Field, words: str, side: str) -> bool:
    match = _ends if side == "left" else _starts
    readings = _caption(form, field, side)
    if side == "above":
        # Schedule C prints the line's letter, set apart, before its caption.
        readings += [r[1:] for r in readings
                     if len(r) > 1 and re.match(r"^[A-Z]$", r[0].text)
                     and r[1].x0 - r[0].x1 > _LETTER_GAP]
    return any(match(reading, words) for reading in readings)


def _printed(form: Form, field: Field, side: str) -> str:
    readings = _caption(form, field, side)
    texts = _texts(readings[0]) if readings else []
    return " ".join(texts[-8:] if side == "left" else texts[:8])


def _check_question(form: Form, field: Field, line: str) -> Problem | None:
    """The box belongs to the numbered (or lettered) line nearest above it."""
    start = min((w for w in form.words[field.page]
                 if w.text == line and w.x1 <= field.x0
                 and w.y1 >= field.middle),
                key=lambda w: w.y0, default=None)
    if start is None:
        return Problem(WRONG_PLACE, "")
    after = _line_between(form, field, start, _BOX_LINE)
    return Problem(WRONG_PLACE, after) if after else None


def _check_box(form: Form, field: Field, row: BoxRow,
               on_state: str | None) -> Problem | None:
    captioned = (_top_of_list(form, field)
                 if row.side == "above" and row.row is not None else field)
    if not _caption_matches(form, captioned, row.words, row.side):
        return Problem(WRONG_PLACE, _printed(form, captioned, row.side))
    if row.line is not None and (
            problem := _check_question(form, field, row.line)):
        return problem
    if row.row is None:
        for other in form.on_page(field.page):
            if (other is not field and other.on_states
                    and (row.line is None
                         or _check_question(form, other, row.line) is None)
                    and _caption_matches(form, other, row.words, row.side)):
                raise TableError(f"{row.words!r} labels more than one box on "
                                 f"the page; the table must state the row")
    else:
        left, want = _texts(_left_of(form, field)), _tokens(row.row)
        if not any(left[i:i + len(want)] == want for i in range(len(left))):
            return Problem(WRONG_PLACE, " ".join(left[-8:]))
    return _check_state(field, on_state)


def _check_state(field: Field, on_state: str | None) -> Problem | None:
    if on_state not in field.on_states:
        return Problem(WRONG_PLACE, f"on state {', '.join(field.on_states)}, "
                                    f"not {on_state}")
    return None


def check(row: Row, field_path: str, template: Path,
          on_state: str | None = None) -> Problem | None:
    """None when ``field_path`` sits where ``row`` says."""
    form = read_form(template)
    field = form.fields.get(field_path)
    if field is None:
        return Problem(MISSING, "")
    # A Yes or No box may be a line's entry, under a column heading.
    columned = isinstance(row, LineRow) and row.column is not None
    if bool(field.on_states) != isinstance(row, BoxRow) and not columned:
        return Problem(WRONG_PLACE,
                       "a checkbox" if field.on_states else "not a checkbox")
    if isinstance(row, LineRow):
        return _check_line(form, field, row, on_state)
    if isinstance(row, BoxRow):
        return _check_box(form, field, row, on_state)
    if isinstance(row, GridRow):
        return _check_grid(form, field, row)
    if row.row is not None:
        left = _texts(_left_of(form, field))
        if left[:1] != [row.row]:
            return Problem(WRONG_PLACE, " ".join(left[:8]))
        field = _top_of_list(form, field)
    if _caption_matches(form, field, row.words, row.side):
        return None
    return Problem(WRONG_PLACE, _printed(form, field, row.side))


# --- mappings ---------------------------------------------------------------

def flat_keys(entry, year: int) -> dict[str, str]:
    """compute key -> field path. Repeater cells are "section.row.cell"."""
    payload = entry.mapping_cls.get_mapping(year)
    flat = dict(payload.get("scalars", payload)
                if "scalars" in payload else payload)
    if "scalars" in payload:
        if extra := set(payload) - {"scalars", "repeaters"}:
            raise AssertionError(f"unknown mapping sections {sorted(extra)}")
        for section, rows in payload.get("repeaters", {}).items():
            for number, cells in enumerate(rows, 1):
                for cell, path in cells.items():
                    flat[f"{section}.{number}.{cell}"] = path
    if wrong := [k for k, v in flat.items() if not isinstance(v, str)]:
        raise AssertionError(f"mapping cells with no single path: {wrong}")
    return flat


def on_states(entry, year: int) -> dict[str, str]:
    cls = entry.mapping_cls
    states = getattr(cls, "get_checkbox_states", None)
    out = dict(states(year)) if states else {}
    if hasattr(cls, "get_line_27_cells"):       # Schedule E states its own
        out["sch_e_line_27_no"] = cls.get_line_27_cells(year)[False][1]
        out |= {f"sch_e_part_ii_row_{letter}_basis_computation_box": on
                for letter, (_, on) in
                cls.get_basis_computation_cells(year).items()}
    return out
