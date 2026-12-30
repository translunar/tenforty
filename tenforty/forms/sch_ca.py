"""Schedule CA (540) generic compute kernel.

Routes a list of CASchCAAdjustment entries to their respective Sch CA
lines, sums into Col B (subtractions) and Col C (additions) per line, and
computes CA AGI by NETTING Part I Section C per the form's line-27 arithmetic
(line 27 = line 10 income − line 26 §C adjustments, per column). See the
bug #11 note in :func:`compute`.

Produces compute output keys:
- sch_ca_line_<normalized_line>_col_a: per-line Col A federal passthrough
  (only emitted for lines listed in `_FEDERAL_TO_SCH_CA_COL_A_MAP`)
- sch_ca_line_<normalized_line>_subtractions: per-line Col B sum (raw)
- sch_ca_line_<normalized_line>_additions: per-line Col C sum (raw)
- sch_ca_total_subtractions: NETTED line-27 Col B = Σ §A/§B Col B − Σ §C Col B
- sch_ca_total_additions: NETTED line-27 Col C = Σ §A/§B Col C − Σ §C Col C
- sch_ca_federal_agi: federal AGI passthrough for Line 27 Col A
- sch_ca_ca_agi: federal_agi - net_sub + net_add
"""

import re
from collections import defaultdict
from reportlab.pdfbase.pdfmetrics import stringWidth

from tenforty.ca_divergences import (
    CatalogDirection, is_part_ii_line, load_catalog)
from tenforty.models import (
    CASchCAAdjustment, DivergenceDirection, DivergenceSource, FilingStatus)
from tenforty.params.california import CaliforniaParams
from tenforty.rounding import irs_round, irs_round_product


# Federal compute key → Sch CA line label (Col A passthrough source).
# Maps every federal compute output that has a 1:1 line on Sch CA Part I.
# Section A draws from Form 1040 (consumed via f1040.compute output keys);
# Sections B and C draw from Schedule 1 (consumed via sch_1.compute output
# keys, which are line-keyed `sch_1_line_<N>_<category>`). The kernel
# emits `sch_ca_line_<line>_col_a` for each present-and-truthy federal
# value at compute time; pdf_sch_ca routes those keys to per-line Col A
# cells.
#
# Section B alimony (Line 2a) has no federal compute key — alimony income
# is TCJA-era and not separately reported by the existing federal compute
# layer. Sections of Sch CA that carry only worksheet-supplied values
# (most of §C lines 12, 14, 16, 18, 19a, 23, plus §A line 1 sub-letters)
# are not entered here; their Col A values come from worksheet imports.
_FEDERAL_TO_SCH_CA_COL_A_MAP: dict[str, str] = {
    # Section A — federal Form 1040 income (line-keyed in 1040 output)
    "wages":                                "Part I §A 1z",
    "taxable_interest":                     "Part I §A 2",
    "ordinary_dividends":                   "Part I §A 3",
    "ira_taxable":                          "Part I §A 4",
    "pensions_taxable":                     "Part I §A 5b",
    "social_security_taxable":              "Part I §A 6",
    "capital_gain_loss":                    "Part I §A 7",
    # Section B — federal Schedule 1 additional income
    "sch_1_line_1_taxable_refunds":         "Part I §B 1",
    "sch_1_line_3_business_income":         "Part I §B 3",
    "sch_1_line_4_other_gains":             "Part I §B 4",
    "sch_1_line_5_rental_re_royalty":       "Part I §B 5",
    "sch_1_line_6_farm_income":             "Part I §B 6",
    "sch_1_line_7_unemployment":            "Part I §B 7",
    "sch_1_line_8z_other_income":           "Part I §B 8z",
    # Section C — federal Schedule 1 adjustments to income
    "sch_1_line_11_educator":               "Part I §C 11",
    "sch_1_line_13_hsa":                    "Part I §C 13",
    "sch_1_line_15_se_tax":                 "Part I §C 15",
    "sch_1_line_17_se_health":              "Part I §C 17",
    "sch_1_line_20_ira":                    "Part I §C 20",
    "sch_1_line_21_student_loan_interest":  "Part I §C 21",
}


# Part I Section A prints the federal 1040 "a" line next to each "b" line
# (2a tax-exempt interest, 3a qualified dividends, 4a IRA distributions, 5a
# pensions and annuities, 6a social security benefits). Informational memo cells
# — they feed no total — mirroring the federal 1040 figures.
_FEDERAL_MEMO_MAP: dict[str, str] = {
    "tax_exempt_interest": "sch_ca_memo_line_2a_tax_exempt_interest",
    "qualified_dividends": "sch_ca_memo_line_3a_qualified_dividends",
    "ira_distributions":   "sch_ca_memo_line_4a_ira_distributions",
    "pensions":            "sch_ca_memo_line_5a_pensions",
    "social_security":     "sch_ca_memo_line_6a_social_security",
}


def _normalize_line(sch_ca_line: str) -> str:
    """Convert 'Part I §B 8z' style to 'part_i_b_8z' for compute key suffix."""
    return (sch_ca_line.lower()
            .replace("§", "")
            .replace(" ", "_")
            .strip("_"))


def _is_section_c(sch_ca_line: str) -> bool:
    """True iff ``sch_ca_line`` is a Part I Section C (adjustments) line.

    Section C lines label as ``"Part I §C <n>"`` (e.g. "Part I §C 14",
    "Part I §C 24b"). The §179A clean-fuel row labels as ``"Part I line 26"``
    (line 26 is the Section-C TOTAL line, and §179A is an adjustment-to-income),
    so it is ALSO Section C — a Col-B entry there RAISES CA AGI like every other
    §C adjustment (line 26 is subtracted to form line 27). Every other Part I
    line is income: Sections A and B, incl. the 2021 "Part I line 1" §A
    sub-letter. ``compute`` refuses a line outside Part I before this is asked.
    """
    return sch_ca_line.startswith("Part I §C") or sch_ca_line == "Part I line 26"


def compute(ca540, federal_results: dict, year: int) -> dict:
    if ca540 is None:
        return {}
    auto = derive_auto_divergences(federal_results, year, ca540=ca540)
    all_divergences = list(ca540.divergences) + auto
    # Only Part I feeds line 27 and so California AGI. The trailing space
    # matters: "Part II" also starts with "Part I".
    if outside := [adj.sch_ca_line for adj in all_divergences
                   if not adj.sch_ca_line.startswith("Part I ")]:
        raise ValueError(
            f"Schedule CA (540): only a Part I line may adjust California "
            f"AGI; got {', '.join(map(repr, outside))}.")
    subtractions = defaultdict(float)
    additions = defaultdict(float)
    for adj in all_divergences:
        bucket = subtractions if adj.direction == DivergenceDirection.SUBTRACTION else additions
        bucket[adj.sch_ca_line] += adj.amount

    out = {}
    for line, amount in subtractions.items():
        key = f"sch_ca_line_{_normalize_line(line)}_subtractions"
        out[key] = irs_round(amount)
    for line, amount in additions.items():
        key = f"sch_ca_line_{_normalize_line(line)}_additions"
        out[key] = irs_round(amount)

    for fed_key, sch_ca_line in _FEDERAL_TO_SCH_CA_COL_A_MAP.items():
        amount = federal_results.get(fed_key, 0.0)
        if amount:
            key = f"sch_ca_line_{_normalize_line(sch_ca_line)}_col_a"
            out[key] = irs_round(amount)

    for fed_key, memo_key in _FEDERAL_MEMO_MAP.items():
        amount = federal_results.get(fed_key, 0.0)
        if amount:
            out[memo_key] = irs_round(amount)

    # ── BUG #11: Section-C sign inversion (found 2026-07-19 via the CA
    #    divergence content-audit §C-frame check). ────────────────────────────
    # The retired code used a FLAT total: ca_agi = federal_agi - Σ(all Col B)
    # + Σ(all Col C), summing EVERY section's Col B/C together. That
    # SIGN-INVERTS every Part I Section C (adjustments) divergence.
    #
    # The Schedule CA (540) form NETS Section C. Part I:
    #   line 10 = Σ Sections A + B (income), per column,
    #   line 26 = Σ Section C (adjustments to income), per column,
    #   line 27 = line 10 − line 26, PER COLUMN A, B, and C.
    # (Verified on the 2021-2025 Schedule CA (540) forms — every edition's
    #  line 27 reads "Total. Subtract line 26 from line 10 in columns A, B, and
    #  C"; see cframe-investigate.md.)
    #
    # So a §C Col-B entry sits on line 26 and is SUBTRACTED from the income
    # subtotal → it RAISES CA AGI, the OPPOSITE of a §A/§B Col-B entry. Partition
    # Part I by section and put the NETTED line-27 values into the two existing
    # total keys (no line-10 / line-26 cells are mapped, so no new keys — see
    # cframe-investigate.md Deliverable 1). Every zero-§C scenario nets to the
    # income totals → byte-identical to the flat formula.
    income_sub = income_add = 0.0  # line 10 Col B / Col C  (§A + §B)
    adj_sub = adj_add = 0.0        # line 26 Col B / Col C  (§C)
    for adj in all_divergences:
        if _is_section_c(adj.sch_ca_line):
            if adj.direction == DivergenceDirection.SUBTRACTION:
                adj_sub += adj.amount
            else:
                adj_add += adj.amount
        else:
            if adj.direction == DivergenceDirection.SUBTRACTION:
                income_sub += adj.amount
            else:
                income_add += adj.amount

    net_sub = income_sub - adj_sub  # line 27 Col B = line 10 − line 26
    net_add = income_add - adj_add  # line 27 Col C = line 10 − line 26
    out["sch_ca_total_subtractions"] = irs_round(net_sub)
    out["sch_ca_total_additions"] = irs_round(net_add)

    federal_agi = federal_results.get("agi", 0.0)
    out["sch_ca_federal_agi"] = irs_round(federal_agi)
    out["sch_ca_ca_agi"] = irs_round(federal_agi - net_sub + net_add)
    out.update(part_i_printed_totals(out, year))
    return out


# ── Part I printed section totals (ruling A1) ──────────────────────────────
#
# The page's section totals (lines 1z, 9a, 10, 25, 26) and the line 1a
# Column A wages, each a compute key the mapping places 1:1. Every total sums
# the PRINTED per-line keys (each already rounded), the same membership the
# page shows -- so line 10 - line 26 is what the page foots. This is not the
# line 27 net above (sch_ca_total_subtractions / sch_ca_total_additions),
# which the kernel computes from the raw divergences (see the bug #11 note).

_SUFFIX = {"A": "col_a", "B": "subtractions", "C": "additions"}

# Member blocks by key pattern (key = sch_ca_line_<pattern>_<suffix>).
# Line 1 block: 2022+ lines 1a-1i and the 1z subtotal; 2021's single
# un-lettered line 1.
_LINE_1_BLOCK = r"part_i_(a_1[a-z]|line_1)"
_SECTION_A_REST = r"part_i_a_(2|3|4|5b|6|7)"
_SECTION_B_MAIN = r"part_i_b_(1|2a|3|4|5|6|7)"
_LINE_8_BLOCK = r"part_i_b_8[a-z]"           # -> line 9a
_LINE_9B_BLOCK = r"part_i_b_9b\d"            # Col B only, joins line 10 Col B
_SECTION_C_MAIN = r"part_i_c_(1[1-8]|19a|2[0-3])"
_LINE_24_BLOCK = r"part_i_c_24[a-z]"         # -> line 25
_LINE_26_OWN = r"part_i_line_26"             # the §179A row posts at line 26 itself
PART_I_MEMBER_PATTERNS = (
    _LINE_1_BLOCK, _SECTION_A_REST, _SECTION_B_MAIN, _LINE_8_BLOCK,
    _LINE_9B_BLOCK, _SECTION_C_MAIN, _LINE_24_BLOCK, _LINE_26_OWN)

# (printed line, member blocks, columns, absent when no member is present).
# Lines 10 and 26 always print (0 when empty); 1z, 9a and 25 are blank when
# nothing posts to their block. 1z Column A is the federal wages key itself.
_PART_I_TOTALS = (
    ("1z", (_LINE_1_BLOCK,), "BC", True),
    ("9a", (_LINE_8_BLOCK,), "ABC", True),
    ("25", (_LINE_24_BLOCK,), "ABC", True),
    ("10", (_LINE_1_BLOCK, _SECTION_A_REST, _SECTION_B_MAIN, _LINE_8_BLOCK),
     "ABC", False),
    ("26", (_SECTION_C_MAIN, _LINE_24_BLOCK, _LINE_26_OWN), "ABC", False),
)
# Line 10 Column B also takes line 9b (Column B only).
_LINE_10_COL_B_EXTRA = (_LINE_9B_BLOCK,)

# Whether the year's form prints a lettered line 1a (2021 prints one
# un-lettered line 1).
_PRINTS_LINE_1A = {2021: False, 2022: True, 2023: True, 2024: True, 2025: True}

LINE_1A_WAGES_COL_A = "sch_ca_line_part_i_1a_wages_col_a"


def part_i_total_key(line: str, column: str) -> str:
    """The compute key of a printed Part I section total ("10", "B")."""
    return f"sch_ca_line_part_i_{line}_total_{_SUFFIX[column]}"


def part_i_printed_totals(values: dict, year: int) -> dict:
    """The printed Part I section totals and the line 1a Column A wages."""
    out = {}
    for line, blocks, columns, absent_when_empty in _PART_I_TOTALS:
        for column in columns:
            extra = _LINE_10_COL_B_EXTRA if (line, column) == ("10", "B") else ()
            rx = re.compile(
                rf"sch_ca_line_({'|'.join(blocks + extra)})_{_SUFFIX[column]}")
            members = [k for k in values if rx.fullmatch(k)]
            if absent_when_empty and not members:
                continue
            out[part_i_total_key(line, column)] = sum(
                values[k] for k in members)
    # Line 1a Column A is Form 1040 line 1a (W-2 wages): the same figure the
    # 1z subtotal carries, since lines 1b-1i have no federal source.
    wages = values.get("sch_ca_line_part_i_a_1z_col_a")
    if _PRINTS_LINE_1A[year] and wages is not None:
        out[LINE_1A_WAGES_COL_A] = wages
    return out


# Part II line 30: "the larger of line 29 or your standard deduction ...
# Transfer the amount on line 30 to Form 540, line 18" -- the Form 540 line
# 18 deduction itself, printed only when Part II is on the page (line 28
# present). Computed at the CA assembly point, which holds Form 540.
PART_II_LINE_30 = "sch_ca_line_part_ii_30"


def part_ii_line_30_keys(values: dict) -> dict:
    if values.get("sch_ca_line_part_ii_28") is None:
        return {}
    deduction = values.get("f540_deduction")
    return {} if deduction is None else {PART_II_LINE_30: deduction}


# The box at the top of Part II ("Check the box if you did NOT itemize for
# federal but will itemize for California"), and the federal Schedule A that
# must then be attached: its values, printed as a form of its own.
ITEMIZES_FOR_CA_ONLY = "sch_ca_part_ii_itemizes_for_california_only"
ATTACHED_SCHEDULE_A = "sch_ca_attached_federal_schedule_a"


def federal_itemization_applied(federal_results: dict) -> bool:
    """True iff the federal return APPLIED itemized deductions.

    ``schedule_a_total`` is the RAW Schedule A total and is emitted even when
    the standard deduction won (a filer with a little mortgage interest below
    the standard deduction still has a positive ``schedule_a_total``). The
    signal for "itemized was actually taken" is ``applied_deduction ==
    schedule_a_total`` — ``applied_deduction`` is the standard deduction or the
    Schedule A total, whichever the return used, on both the native-spine and
    workbook federal result dicts. A non-itemizer gift settles it alone: the
    two amounts can be equal on a standard-deduction return. When this is
    false, a filer may still itemize for California only.
    """
    if federal_results.get("charitable_nonitemizer"):
        return False
    total = federal_results.get("schedule_a_total", 0)
    return total > 0 and federal_results.get("applied_deduction") == total


# Federal Schedule A lines this Part II has no California rule for. Each is
# zero on every return forms.sch_a.compute produces today; a nonzero amount
# would need its own Col B / Col C treatment, so it refuses rather than pass
# through unadjusted.
_PART_II_UNMODELED_FEDERAL_LINES = (
    ("sch_a_line_6_other_taxes", "6"),
    ("sch_a_line_15_casualty", "15"),
    ("sch_a_line_16_other", "16"),
)


def _part_ii_key(line: str, column: str | None = None) -> str:
    key = f"sch_ca_line_part_ii_{line}"
    return key if column is None else f"{key}_{column}"


# The boxes beside lines 6, 21 and 27 that ask what the amount is: the width
# in points that text can use, on every year's form (Helvetica 10).
TYPE_BOX_WIDTH = {"6": 87, "21": 109, "27": 216}
SEE_STATEMENT = "See statement"
STATEMENT_LINES = ("21", "27")
# What prints there when the filer gives no note.
PRINTED_TYPES = {
    "foreign-property-tax-suspended-federally-ca-allows": "Foreign prop. tax",
    "utility-loan-interest-ca-allows": "Utility loan interest",
    "expenses-of-income-taxed-only-by-ca":
        "Expenses of income taxed only by California",
    "expenses-of-income-not-taxed-by-ca":
        "Expenses of income not taxed by California",
}


def split_parts(adjustments) -> tuple[list, list]:
    """The entries that adjust income (Part I) and those that adjust itemized
    deductions (Part II). Only the first kind may reach California AGI."""
    part_i, part_ii = [], []
    for adj in adjustments:
        (part_ii if is_part_ii_line(adj.sch_ca_line) else part_i).append(adj)
    return part_i, part_ii


def _signed(adj) -> float:
    return (adj.amount if adj.direction is DivergenceDirection.ADDITION
            else -adj.amount)


def _type_keys(line: str, entries: list) -> dict:
    """The box saying what a line's amount is. One item prints its name; more
    than one, or a name too long for the box, prints "See statement" and the
    statement lists them."""
    if not entries:
        return {}
    for adj in entries:
        if not (adj.note or "").strip() and adj.catalog_id not in PRINTED_TYPES:
            raise ValueError(
                f"divergence {adj.catalog_id!r}: Schedule CA (540) Part II "
                f"line {line} asks for the type of each expense. Say what it "
                f"is in the entry's `note`.")
    rows = tuple(((adj.note or "").strip() or PRINTED_TYPES[adj.catalog_id],
                  irs_round(_signed(adj))) for adj in entries)
    key = f"{_part_ii_key(line)}_type"
    if (len(rows) == 1 and stringWidth(rows[0][0], "Helvetica", 10)
            <= TYPE_BOX_WIDTH[line]):
        return {key: rows[0][0]}
    return {key: SEE_STATEMENT, f"{_part_ii_key(line)}_statement_rows": rows}


def _check_subtraction(line: str, subtraction: int, federal: int) -> None:
    """Column B takes something out of the federal amount in column A."""
    if subtraction and not federal:
        raise ValueError(
            f"Schedule CA (540) Part II line {line}: column B removes "
            f"{subtraction:,}, but tenforty has no federal amount on that "
            f"line, so there is nothing to remove. If the federal return "
            f"does deduct it, prepare this California return outside "
            f"tenforty.")
    if subtraction > federal:
        raise ValueError(
            f"Schedule CA (540) Part II line {line}: column B removes "
            f"{subtraction:,}, more than the federal {federal:,}.")


def _part_ii_must_equal(line: str, what: str, printed: int, expected: int):
    if printed != expected:
        raise ValueError(
            f"Schedule CA (540) Part II does not foot at line {line}: {what} "
            f"is {printed}, expected {expected}.")


def _high_income_reduction(
        line_28: int, protected: int, agi: int,
        params: CaliforniaParams, filing_status: FilingStatus) -> int:
    """Line 9 of the Itemized Deductions Worksheet (line 29 instructions):
    the smaller of a share of line 28 less the ``protected`` federal amounts,
    and a share of federal AGI over the filing status's line."""
    over = agi - params.for_status(filing_status).agi_phaseout_threshold
    reachable = line_28 - protected
    if over <= 0 or reachable <= 0:
        return 0
    return min(irs_round(reachable * params.itemized_limit_deduction_rate),
               irs_round(over * params.itemized_limit_agi_rate))


# An easement's limit for California: 26 U.S.C. 170(b)(1)(C)(i) as of January 1,
# 2015 (R&TC 17024.5); also printed in the 2024 and 2025 line 12 instructions.
_EASEMENT_LIMIT_PCT = 0.30


def gifts_only_california_counts(part_ii) -> float:
    return sum(adj.amount for adj in part_ii
               if adj.sch_ca_line.split()[-1] in ("11", "12", "13")
               and adj.direction is DivergenceDirection.ADDITION)


def _gift_lines(sch_a_results, entered, own, params, full_gifts):
    """Lines 11, 12 and 13, and what is left to carry to later years.

    Lines 11 and 12 (all years): "California limits the amount of your
    deduction to 50% of your federal AGI." The limit covers this year's cash
    gifts, then the easement California allows, then the carryover: gifts of
    the year come before carryovers (26 U.S.C. 170(d)(1)). Line 11 starts from
    ``full_gifts``, what the filer gave before any federal limit, because
    column A holds only what the federal return deducted.
    """
    federal = sch_a_results.get("sch_a_line_11_charity_cash", 0)
    noncash = sch_a_results.get("sch_a_line_12_charity_noncash", 0)
    given = federal if full_gifts is None else full_gifts
    disallowed = entered("11", DivergenceDirection.SUBTRACTION)
    _check_subtraction("11", disallowed, given)
    seating = entered("11", DivergenceDirection.ADDITION)
    line_12, line_13 = own("12", noncash), own("13")
    agi = max(0, sch_a_results.get("sch_a_line_2_agi", 0))
    # Line 12's only addition is the 2023 easement.
    easement_limit = irs_round_product(agi, _EASEMENT_LIMIT_PCT)
    if line_12["additions"] > easement_limit:
        raise ValueError(
            f"Schedule CA (540) Part II line 12: the conservation easement of "
            f"{line_12['additions']:,} is more than California's limit, 30% "
            f"of federal adjusted gross income, {easement_limit:,}. Enter no "
            f"more than that. The rest carries to later California returns, "
            f"and tenforty does not track it.")

    wanted = (given - disallowed + seating,
              noncash - line_12["subtractions"] + line_12["additions"],
              line_13["additions"])
    if params is None:
        allowed = wanted
    else:
        room = irs_round_product(agi, params.charitable_agi_limit_rate)
        allowed = []
        for amount in wanted:
            allowed.append(min(amount, room))
            room -= allowed[-1]
    line_11 = {"col_a": federal, "additions": seating,
               "subtractions": federal + seating - allowed[0]}
    # Column C of lines 12 and 13 is the additional amount deducted.
    for line, amount, limited in ((line_12, wanted[1], allowed[1]),
                                  (line_13, wanted[2], allowed[2])):
        line["additions"] -= amount - limited
        if line["additions"] < 0:
            line["subtractions"] -= line["additions"]
            line["additions"] = 0
    return line_11, line_12, line_13, sum(wanted) - sum(allowed)


def compute_part_ii_itemized(
        sch_a_results: dict, adjustments=(),
        params: CaliforniaParams | None = None,
        filing_status: FilingStatus | None = None,
        full_gifts: int | None = None) -> dict:
    """Schedule CA (540) Part II — California itemized deductions.

    Start from the federal Schedule A line amounts (``sch_a_results`` — the
    dict returned by ``forms.sch_a.compute``), make the adjustments every
    return needs, and add the filer's own Part II entries (``adjustments``)
    on lines 4, 6, 8a, 9, 11-13, 15, 16, 19-21 and 27:

    - **Medical (Part II lines 1–4).** Without an entry, CA conforms to the federal
      7.5%-of-AGI floor AND — per the 2024 Schedule CA (540) form — Part II
      line 2's printed instruction is "Enter amount from federal Form 1040 or
      1040-SR, line 11" (FEDERAL AGI). So lines 1–4 replicate federal
      Schedule A exactly: CA medical is the federal medical deductible,
      passed through unchanged. (Recomputing the floor against CA AGI would
      be wrong — the form uses federal AGI.)
    - **Taxes (Part II lines 5–7).** CA disallows the deduction of state and
      local *income* tax (federal line 5a) and applies NO SALT cap. So CA
      deductible taxes = property + personal-property tax, uncapped, with the
      state-income-tax portion excluded.
    - **Mortgage insurance premiums (line 8d, 2021 only).** Not deductible in
      California: Col B takes out the whole federal line 8d.
    - **Mortgage (line 8).** The federal value passes through. A filer whose
      mortgage interest was limited federally enters the difference on 8a.
    - **Charity (lines 11–14).** Limited to 50% of federal AGI, starting from
      ``full_gifts``; the excess is ``ca_charitable_carryover``.
    - **The filer's entries.** Column B may not exceed the line's federal
      amount. Line 27 is one signed amount.

    The caller decides whether the filer itemizes for California
    (``ReturnOrchestrator._california_itemized``).

    Besides the four section sums and ``ca_itemized_total``, the result
    carries the figures the form PRINTS, keyed
    ``sch_ca_line_part_ii_<line>[_col_a|_subtractions|_additions]``: Col A is
    the federal Schedule A line, Col B / Col C the California adjustment.
    The taxes adjustment follows the rule printed on line 5e (the same
    wording on the 2021–2025 forms): Col B of 5a and of 5e is the line-5a
    state income tax; Col C of 5e is line 5d less line 5e Col A — the amount
    the federal cap took off. Line 7 then nets (A − B + C) to property plus
    personal-property tax, which is the section sum above.

    Input-driven detail lines (1–3, 5a–5c, 6, 8a, 8d, 9, 11, 12, 15, 16, 27,
    and Col B and Col C of 8e, 10 and 11–14) are emitted only when nonzero, so
    an unused line stays blank; computed lines are always emitted.
    Lines 19–25 (expenses over 2% of federal AGI) are emitted only with an
    entry on lines 19–21.

    Line 29 is line 28 less the high-income reduction, and is the deduction
    Form 540 compares with the standard deduction. The reduction needs
    ``filing_status``; without one, line 29 equals line 28.

    Raises ``NotImplementedError`` for a nonzero federal line with no Part II
    rule here, and ``ValueError`` naming the line when the printed figures do
    not foot to the federal Schedule A or to the section sums.
    """
    def fed(key):
        return sch_a_results.get(key, 0)

    for key, line in _PART_II_UNMODELED_FEDERAL_LINES:
        if fed(key):
            raise NotImplementedError(
                f"Schedule CA (540) Part II line {line}: federal Schedule A "
                f"line {line} is {fed(key)}, and no California adjustment "
                f"rule is implemented for that line.")

    entries = defaultdict(list)
    for adj in adjustments:
        entries[adj.sch_ca_line.split()[-1]].append(adj)

    def entered(line, direction):
        return irs_round(sum(adj.amount for adj in entries[line]
                             if adj.direction is direction))

    def own(line, federal=0):
        """A line's three columns: the federal amount and the entries."""
        subtraction = entered(line, DivergenceDirection.SUBTRACTION)
        _check_subtraction(line, subtraction, federal)
        return {"col_a": federal, "subtractions": subtraction,
                "additions": entered(line, DivergenceDirection.ADDITION)}

    def add_up(*lines):
        return {col: sum(line[col] for line in lines)
                for col in ("col_a", "subtractions", "additions")}

    def net(line):
        return line["col_a"] - line["subtractions"] + line["additions"]

    # --- The printed lines, built from the federal lines by the form's rules.
    medical = fed("sch_a_line_4_medical_deductible")
    # Added expenses share the federal line's floor, 7.5% of federal AGI.
    ca_medical = max(0, fed("sch_a_line_1_medical_gross")
                     + entered("4", DivergenceDirection.ADDITION)
                     - fed("sch_a_line_3_medical_floor"))
    line_4 = {"col_a": medical, "subtractions": 0,
              "additions": ca_medical - medical if entries["4"] else 0}
    line_5a = fed("sch_a_line_5a_state_income_tax")
    line_5b = fed("sch_a_line_5b_property_tax")
    line_5c = fed("sch_a_line_5c_personal_property_tax")
    line_5d = line_5a + line_5b + line_5c
    # State/local income tax (line 5a) is disallowed; no CA SALT cap applies.
    line_5e = {"col_a": fed("sch_a_line_5e_salt_capped"),
               "subtractions": line_5a,
               "additions": line_5d - fed("sch_a_line_5e_salt_capped")}
    line_6 = own("6", fed("sch_a_line_6_other_taxes"))
    line_7 = add_up(line_5e, line_6)
    line_8a = own("8a", fed("sch_a_line_8a_mortgage_interest"))
    line_8d = {"col_a": fed("sch_a_line_8d_mortgage_insurance"),
               "subtractions": fed("sch_a_line_8d_mortgage_insurance"),
               "additions": 0}
    line_8e = add_up(line_8a, line_8d)
    line_9 = own("9")
    line_10 = add_up(line_8e, line_9)
    line_11, line_12, line_13, ca_carryover = _gift_lines(
        sch_a_results, entered, own, params, full_gifts)
    line_14 = add_up(line_11, line_12, line_13)
    line_15 = own("15", fed("sch_a_line_15_casualty"))
    line_16 = own("16", fed("sch_a_line_16_other"))
    line_17 = add_up(line_4, line_7, line_10, line_14, line_15, line_16)
    line_18 = net(line_17)
    line_19, line_20, line_21 = (
        entered(line, DivergenceDirection.ADDITION)
        for line in ("19", "20", "21"))
    line_22 = line_19 + line_20 + line_21
    line_24 = line_25 = 0
    if line_22:
        line_24 = irs_round(max(0, fed("sch_a_line_2_agi"))
                            * params.misc_deduction_agi_floor_rate)
        line_25 = max(0, line_22 - line_24)
    line_26 = line_18 + line_25
    line_27 = irs_round(sum(_signed(adj) for adj in entries["27"]))
    if -line_27 > line_26:
        raise ValueError(
            f"Schedule CA (540) Part II line 27 removes {-line_27:,}, more "
            f"than the {line_26:,} on line 26.")
    line_28 = line_26 + line_27
    line_29 = line_28
    if filing_status is not None:
        # Protected: federal lines 4, 9 and 15. Gambling losses on line 16 are
        # too, but a federal line 16 amount is refused above.
        line_29 -= _high_income_reduction(
            line_28, medical + line_9["col_a"] + line_15["col_a"],
            fed("sch_a_line_2_agi"), params, filing_status)

    # The same deduction by section, from the federal lines and the entries.
    def adjusted(line):
        return irs_round(sum(_signed(adj) for adj in entries[line]))

    ca_taxes = line_5b + line_5c + adjusted("6")
    mortgage = (fed("sch_a_line_8a_mortgage_interest")
                + adjusted("8a") + adjusted("9"))
    charity = net(line_11) + net(line_12) + net(line_13)
    total = (net(line_4) + ca_taxes + mortgage + charity
             + adjusted("15") + adjusted("16") + adjusted("27") + line_25)

    # Col A must be the federal Schedule A, line for line.
    for line, printed, key in (
        ("5d", line_5d, "sch_a_line_5d_salt_sum"),
        ("7", line_7["col_a"], "sch_a_line_7_taxes_total"),
        ("10", line_10["col_a"], "sch_a_line_10_interest_total"),
        ("14", line_14["col_a"], "sch_a_line_14_charity_total"),
        ("17", line_17["col_a"], "sch_a_line_17_total"),
    ):
        _part_ii_must_equal(
            line, "Col A", printed, fed(key))
    # Each section's printed net (A − B + C) must be the section sum, and
    # line 28 the total Form 540 line 18 takes.
    for line, printed, expected in (
            ("4", net(line_4), ca_medical if entries["4"] else medical),
            ("7", net(line_7), ca_taxes), ("10", net(line_10), mortgage),
            ("14", net(line_14), charity)):
        _part_ii_must_equal(
            line, "Col A less Col B plus Col C", printed, expected)
    _part_ii_must_equal("28", "line 26 plus line 27", line_28, total)

    def columns(line, amounts):
        return {_part_ii_key(line, col): n for col, n in amounts.items()}

    printed = {
        _part_ii_key("4", "col_a"): medical,
        _part_ii_key("5d", "col_a"): line_5d,
        **columns("5e", line_5e),
        **columns("7", line_7),
        _part_ii_key("8e", "col_a"): line_8e["col_a"],
        _part_ii_key("10", "col_a"): line_10["col_a"],
        _part_ii_key("14", "col_a"): line_14["col_a"],
        **columns("17", line_17),
        _part_ii_key("18"): line_18,
        _part_ii_key("26"): line_26,
        _part_ii_key("28"): line_28,
        _part_ii_key("29"): line_29,
    }
    detail = {
        _part_ii_key("5a", "col_a"): line_5a,
        _part_ii_key("5a", "subtractions"): line_5a,
        _part_ii_key("5b", "col_a"): line_5b,
        _part_ii_key("5c", "col_a"): line_5c,
        _part_ii_key("4", "additions"): line_4["additions"],
        **columns("6", line_6),
        **columns("8a", line_8a),
        **columns("8d", line_8d),
        **columns("8e", line_8e),
        **columns("9", line_9),
        **columns("10", line_10),
        **columns("11", line_11),
        **columns("12", line_12),
        _part_ii_key("13", "additions"): line_13["additions"],
        _part_ii_key("14", "subtractions"): line_14["subtractions"],
        _part_ii_key("14", "additions"): line_14["additions"],
        **columns("15", line_15),
        **columns("16", line_16),
        _part_ii_key("19"): line_19,
        _part_ii_key("20"): line_20,
        _part_ii_key("21"): line_21,
        _part_ii_key("27"): line_27,
    }
    if fed("sch_a_line_1_medical_gross") or entries["4"]:
        detail.update({
            _part_ii_key("1"): fed("sch_a_line_1_medical_gross"),
            _part_ii_key("2"): fed("sch_a_line_2_agi"),
            _part_ii_key("3"): fed("sch_a_line_3_medical_floor"),
        })
    printed.update({key: amount for key, amount in detail.items() if amount})
    if entries["27"]:
        printed[_part_ii_key("27")] = line_27  # two items can net to 0
    if line_22:
        printed.update({
            _part_ii_key("22"): line_22,
            _part_ii_key("23"): fed("sch_a_line_2_agi"),
            _part_ii_key("24"): line_24,
            _part_ii_key("25"): line_25,
        })
    for line in ("6", "21", "27"):
        printed.update(_type_keys(line, entries[line]))

    return {
        "sch_ca_part_ii_medical": net(line_4),
        "sch_ca_part_ii_taxes": ca_taxes,
        "sch_ca_part_ii_mortgage": mortgage,
        "sch_ca_part_ii_charity": charity,
        "ca_itemized_total": line_29,
        **({"ca_charitable_carryover": ca_carryover} if ca_carryover else {}),
        **printed,
    }


def derive_auto_divergences(
    federal_results: dict, year: int, ca540=None
) -> list[CASchCAAdjustment]:
    """Generate mechanical divergences from the packaged CA divergence catalog.

    Sources the catalog's ``auto:`` rows for ``year`` (via ``load_catalog``) and
    fires each whose keyed value is positive:

    - ``federal_key`` rows (UI, SS, state-tax refund) read
      ``federal_results[federal_key]`` — keys produced by f1040.compute /
      sch_1.compute — and fire with no user input.
    - ``ca540_field`` rows (RRB, PFL) read ``getattr(ca540, ca540_field)``:
      federal compute does not separately surface these (RRB is lumped into
      ``pensions_taxable`` / 1040 line 5b; PFL is reported on 1099-G alongside
      UI without separation), so the taxpayer supplies them on ``CA540Return``.
      These fire only when ``ca540`` is provided AND the field is positive.

    Emitted divergences carry ``source=CATALOG_AUTO`` and ``catalog_id=<row
    id>``; amount / line / direction / description are the migrated catalog
    values (behavior-preserving vs the retired hardcoded tuples).
    """
    divergences: list[CASchCAAdjustment] = []

    for entry in load_catalog(year):
        if entry.auto is None:
            continue
        direction = (
            DivergenceDirection.SUBTRACTION
            if entry.direction is CatalogDirection.SUB
            else DivergenceDirection.ADDITION
        )
        if entry.auto.federal_key is not None:
            amount = federal_results.get(entry.auto.federal_key, 0.0)
        elif ca540 is not None:
            amount = getattr(ca540, entry.auto.ca540_field) or 0.0
        else:
            continue
        if amount > 0:
            divergences.append(CASchCAAdjustment(
                source=DivergenceSource.CATALOG_AUTO,
                sch_ca_line=entry.sch_ca_line,
                direction=direction,
                amount=amount,
                description=entry.description,
                catalog_id=entry.id,
            ))

    return divergences
