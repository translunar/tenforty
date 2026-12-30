# Add a Tax Year (either direction: next year or backfill)

The support grid is year × form. This runbook adds a YEAR. To add a
COMPONENT across years instead, run the same steps with the loop
inverted (the year-extension harness design round calls this "Component
ports: the transpose"; it is a local design-round document, not shipped).

Every step ends in a machine check. If a check goes red, the port is not
done — no step may be satisfied by weakening its check.

## 0. Delta review (the legislative-shape fence) — HUMAN JUDGMENT

Read the year's Rev. Proc. (federal) / FTB booklet "What's New" section
(California) against the params schema (`params/federal/__init__.py`,
`params/california/__init__.py`) and form-revision list. Question: does
anything this year NOT FIT the existing dataclass shapes or form set?
(Precedent: OBBBA turned the scalar SALT cap into a phaseout structure.)
If yes: STOP — that's a schema/design change to spec first, not a port.

Compare every line of every form with last year's, not only the new amounts:
a line can keep its number and change its meaning. Record each document you
used as FINAL or DRAFT. A draft can show what is coming; it is never a source
for a param or a mapping.

## 1. Fetch assets — USER STEP (downloads)

    python scripts/fetch_year_assets.py --jurisdiction federal --year YYYY
    python scripts/fetch_year_assets.py --jurisdiction california --year YYYY

Optional: download the year's XLS workbook from incometaxspreadsheet.com
to spreadsheets/federal/YYYY/1040.xlsx (enables the acceptance gate).
The script tries every file and reports each one: final, draft only, missing,
REJECTED or UNREACHABLE. It rejects a federal PDF whose title does not state
the year, or whose text has a draft mark; the IRS's current-form URL can
still serve last year's edition. Never copy a file into `pdfs/` by hand
without the same check (`check_federal_form_year`).

An incomplete set is a report, not a failure: forms become final at different
times. "Draft only" links to a draft that may be for another year.
Check: nothing is REJECTED or UNREACHABLE (exit 0), and each form still
missing is listed as waiting.

## 2. Scaffold

    python scripts/scaffold_year.py --jurisdiction federal --year YYYY
    python scripts/scaffold_year.py --jurisdiction california --year YYYY

The federal scaffold also creates the Form 8962 stubs. Fields come from the
params dataclasses.
Check: stubs exist; params import raises (fail-closed).

## 3. Dual-transcribe params (Layer 1)

Transcriber A fills `params/<juris>/yYYYY.py` from official publications,
every value cited. Transcriber B — AIR-GAPPED: never reads A's module,
any params y-module, or tests/ — fills the attestation stub the same way.

B's brief gives only each field's definition, the question and the citation.
It never gives a value, and never describes the answer ("one status differs",
"there is a phase-out"). Someone other than its author checks it for leaks
before it is sent. Anyone who has read the delta review, or transcribed a
form that prints the year's amounts, cannot be B.
Check: `pytest tests/test_params_attestation.py` green. Disagreement →
human adjudication, never edit-to-agree.

## 4. Ingest the tax table (Layer 2)

    python scripts/ingest_tax_table.py --jurisdiction federal --year YYYY
    python scripts/ingest_tax_table.py --jurisdiction california --year YYYY

Check: `pytest tests/test_tax_table_oracle.py` green — the published
table and the transcribed brackets now cross-validate each other.

## 5. Diff / probe mappings (Layer 4)

For each form (stems in `tenforty/mappings/catalog.py`):

    python scripts/diff_pdf_fields.py \
        --old pdfs/<juris>/PREV/<stem>.pdf --new pdfs/<juris>/YYYY/<stem>.pdf

The differ is triage. It lists renamed and moved fields; it cannot say that a
mapping still fits. Neither matching names nor unmoved fields prove a line:
2026 Form 8959 kept every field name while lines 8-18 changed meaning, and
line 17's field did not even move.

For each form, in this order:

1. **Expected-line table, written first.** Its author must not have seen the
   mapping. Give them a folder holding images and text of the blank form and a
   brief: the compute keys, a plain meaning for each, and the row format. Leave
   the PDF out, because it contains the field names. Someone else checks the
   brief for leaks. The brief's row format must include these rules:
   - For a label on the left of its box (`side: left`), `words` is the last
     words before the box, up to eight, not the first.
   - When a line's number is printed only at the start of the line, and not
     right beside the entry box, add `number_beside_box: no`.
   - For a list of blank spaces, such as Schedule B's payers, write one row
     per space, with `row` counting from the top. Give `column` only if a
     heading is printed over that column.
   - For a Yes or No box under a column heading, write a `kind: line` row with
     `column: "Yes"` or `"No"`, not a caption: the heading alone fits every box
     in the column. Add `row` if the line has more than one box there.

   Commit the table to
   `tests/fixtures/printed_lines/<stem>_YYYY.yaml` with every row unchanged.
2. **Mapping, from the form.** Probe
   (`python scripts/probe_pdf_fields.py --pdf pdfs/<juris>/YYYY/<stem>.pdf`),
   render, read the markers, and write the mapping from what you SEE. Commit
   the probe PDF as evidence. Never type a field name you didn't probe. Share an earlier year's payload only if it then
   passes step 3.
   A form with a "name(s)" line takes it from
   `tenforty/filing/names.py::printed_names`, which names both spouses of a
   joint return and refuses names that do not fit the box.
3. **Printed-line test.** `tests/test_mapping_printed_lines.py` compares the
   two. If they disagree, neither is presumed right: re-read the form. Never
   edit a row to agree with the mapping.

A form in `tenforty/declarations/forms.py` also needs a declaration for the
new year, or its emit refuses. Write its line inventory with
`tenforty.declarations.inventory.write`, derive the year from the last one,
and run the harness checks on a real print as `tests/test_sch_b_2026.py` does.
If the person who wrote the mapping also writes the declaration, it is not
independent evidence of the mapping; the printed-line table is.

The printed-line test covers federal individual forms from 2026. For other
forms and earlier years, only a rendered-position read is evidence.
Check: `pytest tests/test_mapping_fields_on_template.py
tests/test_mapping_printed_lines.py` green.

From 2026, `tenforty/form_1040_sources.py` refuses a Form 1040 line whose
amount comes from a form that is not in the return. Forms that feed Schedule 1
or Schedule 2 are not covered yet: they rely on their own emit gates. When a
year's Schedule 1 or Schedule 2 mapping lands, give its lines the same check
(for Schedule 2: Forms 8959 and 8962, and Schedule SE).

RENUMBERING TRAP (the reason the marker-probe is mandatory for CHANGED
forms): the IRS reassigns EXISTING field names to different lines between
years, so a mapped path can EXIST on the new template at the WRONG line.
Path existence, `diff_pdf_fields` name-set equality, and `/Rect` coordinate
matching are NOT evidence — a wrong-but-existing path passes all of them.
Only a rendered-position read (or a filled-emit read-back) is evidence.
  SECOND-ORDER COROLLARY (subtler, and it bites cross-year inheritance):
  an IDENTICAL field-NAME inventory across two years does NOT imply an
  identical field-to-LINE assignment. A form can keep every field name and
  still shift which line each sits on (e.g. Form 1120-S Schedule K: line 16a
  "Tax-exempt interest income" is f3_42 in 2023 but f3_43 in 2024/2025 —
  same 48-name inventory, one-field line shift). So a payload is shared
  safely only once it is verified on THAT year's own template. When you correct one
  year's cell against another's, filled-emit BOTH templates before trusting
  either — an adjudication is a hypothesis until each render confirms it.

## 6. Declare the year

Add YYYY to the tuples in `tenforty/years.py` (and `WORKBOOK_YEARS` if
step 1's workbook happened). For California: copy the prior-year packaged
divergence catalog to
`tenforty/params/california/divergences/yYYYY.yaml`, do a conformity review
against the new year's FTB Pub 1001, and adjust rows (ids stay stable across
years) until the schema gates pass — conformity changes are HUMAN JUDGMENT.
There is no `.fods` regeneration: the catalog YAML is the single
runtime-loaded source of truth (`tenforty/ca_divergences.py` loads it).
Check: `pytest tests/test_year_completeness_gate.py` green — this is the
"year is complete" bit flipping on. Attestation-window failures here mean
a law-scope review (see the gate's message), not a mechanical extension.

### Compute-only first

When params and tables are ready but some forms are not final, put the year in
`FEDERAL_COMPUTE_ONLY_YEARS` instead. Figures compute; nothing prints. Before
doing so, make sure the year refuses, by name and before any file is written:

- printing any form, naming the forms still missing;
- an amended return (`amendable_federal_years()` includes compute-only years);
- any return that would need a workbook the year does not have;
- a California return, if California is not ready.

Move the year to `FEDERAL_YEARS` only when every form has a final template and
a tested mapping. `KNOWN_GAPS` is not a way to declare it early.

## 7. Full fast suite

    PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/ -m "not oracle" -q -n 4 --dist load

## 8. Acceptance gate, if a workbook exists (Layer 6, slow)

PRISTINE-WORKBOOK smoke FIRST (before wiring the year): a vendor workbook
is an oracle only after it is proven blank. Open the untouched download and
verify every data-entry region is empty (e.g. scan the F8949 lot columns
AJ–AP on 8949A/8949B — they must hold only header text, no stray numbers)
and that computed outputs sit at their zero/base state. Distributed vendor
files ship with stray example data left in otherwise-empty cells (a TY2023
workbook carried a hardcoded -2,800 at 8949A!AP115, the last row of the
box-D sum range, which silently understated capital gain). Anything nonblank
in a data-entry region is junk to clear (surgical, documented) — NOT a rule
difference.

Then wire the year (`F1040.INPUTS/OUTPUTS[YYYY] = inherit(PREV, {})`,
`SHEET_MAP[YYYY] = dict(SHEET_MAP[PREV])`) and run the native-vs-oracle
cell-drift smoke over one scenario before the full gate: a residual
mismatch you cannot attribute to a moved cell is a STOP-and-report.

    python -m pytest tests/test_f1040_spine_oracle.py -v

This is the oracle tier: run it strictly serial, never with `-n` (soffice has
a single global slot).

Penny-parity for every workbook year, including the new one.

If no final workbook exists, all of this evidence stands in for it:

- the two independent transcriptions and the published tax table;
- returns worked by hand from the printed forms, one for each new rule and
  each filing status, by someone who has not read the code; run them again
  when a draft form becomes final;
- the same inputs run with the prior year's params against its workbook,
  wherever the law did not change.

Do not describe the year as workbook-checked until this gate has run on a
final workbook.

## 9. Reconciliation, if a return was filed for YYYY (Layer 7)

    python scripts/reconcile_federal.py ...   # see script --help
    python scripts/reconcile_ca540.py ...

External, PII-isolated, non-gating. Mismatches are adjudication
candidates in either direction (the filed return may be the wrong side).
