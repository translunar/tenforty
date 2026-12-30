"""Form 8995 — Qualified Business Income Deduction (simplified).

Scope: v1 simple path only. Over-threshold scenarios with nonzero QBI
require Form 8995-A (not implemented) and raise NotImplementedError at
compute time — the gate message carries the full explanation.

net_capital_gain simplification: v1 uses `qualified_dividends + max(0,
net_LTCG)` in place of `qualified_dividends + net_LTCG − net_STCL`.
K-1-only scenarios rarely realize a meaningful STCL worth netting; a
scenario with a meaningful STCL will slightly under-state the deduction.

From 2026 a filer with enough QBI from businesses they materially participate
in deducts at least a minimum (26 U.S.C. 199A(i)). `qbi_deduction` is that
final figure, in every year; `f8995_line_15_qbi_deduction` stays the usual one.
"""
from typing import NamedTuple

from tenforty import positions
from tenforty.attestations import enforce_named_refusal
from tenforty.params.federal import load as load_federal_params
from tenforty.models import K1FanoutData, Scenario
from tenforty.rounding import irs_round

QBI_SEHI = "qbi-sehi-shareholder-reduction"


class SourceRow(NamedTuple):
    """One QBI source: line 1's three columns, and whether the filer
    materially participates in it (None = unanswered)."""
    name: str
    tin: str
    qbi: float
    participates: bool | None
    # The input that answers `participates`, for the refusal to name.
    question: str


_SCHEDULE_C_QUESTION = "schedule_c_businesses[].material_participation"
_SHAREHOLDER_QUESTION = "s_corp_return.shareholders[].material_participation"


def compute(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    params = load_federal_params(scenario.config.year)
    fanout = upstream.get("k1_fanout") or K1FanoutData.empty()
    f1040 = upstream.get("f1040", {})

    taxable_income = float(f1040.get("taxable_income_before_qbi_deduction", 0))
    net_cap_gain = float(f1040.get("net_capital_gain", 0))
    threshold = params.for_status(scenario.config.filing_status).qbi_threshold

    # Schedule C QBI component (aggregated, computed once — plan D5). Each
    # sole-proprietor business contributes QBI = net profit less the allocable
    # §164(f) half-SE-tax deduction and the §162(l) SE-health deduction (both
    # reduce QBI); because Form 8995 aggregates every component before the 20%
    # limit, the aggregate Schedule C QBI equals Σ(net profit) − (total
    # half-SE-tax) − (SE-health), which is what we add here alongside the K-1
    # fanout's qbi_aggregate.
    #
    # NO floor: a Schedule C net loss is a NEGATIVE QBI component. It nets
    # against the other components on line 1/2, the 20% component is taken on
    # the floored line 4, and whatever is left negative carries forward on
    # line 16 (see below). Flooring the component here would print a zero on
    # line 1 and silently drop the carryforward. In a profit year the
    # component cannot go negative from the subtractions: half-SE-tax is a
    # fraction of the profit, and the §162(l) guard in forms/sch_1.py refuses
    # an SE-health deduction above (net profit − half-SE-tax).
    #
    # D5 + D4 — SE-health attribution is safe: subtracting the WHOLE
    # scenario-level self_employed_health_insurance_deduction from this single
    # aggregated Schedule C component is correct precisely because Task 7's
    # §162(l) guard refuses whenever SE-health is nonzero AND there are two or
    # more businesses. So a nonzero se_health here always attributes to exactly
    # one business — there is no multi-business allocation to get wrong.
    sch_c = upstream.get("sch_c", {})
    sch_se = upstream.get("sch_se", {})
    sch_c_net = float(sch_c.get("sch_c_line_31_net_profit_total", 0.0))
    half_se = float(sch_se.get("sch_se_line_13_half_deduction", 0.0))
    se_health = float(scenario.config.self_employed_health_insurance_deduction)
    # Ruling D (Juno): the SE-health deduction reduces QBI only through the
    # Schedule C business it is attributable to (the §162(l) guard ties it
    # to a single business). With no Schedule C row there is nothing for it
    # to reduce here: it stays on Schedule 1 and never reaches Form 8995
    # (D(i)). With any K-1 QBI row, _k1_sehi_reduction decides: the S
    # corporation shape consults the contested position, and every other
    # shape is refused (the plan's establishing business is unmodeled).
    has_sch_c_row = any(
        result.get("sch_c_line_31_net_profit")
        for result in sch_c.get("sch_c_businesses", []))
    sch_c_qbi = sch_c_net - half_se - (se_health if has_sch_c_row else 0.0)
    # The reduction comes off the K-1's row before anything aggregates it,
    # so the 8995-A threshold gate and lines 1-2 all see the same figure.
    k1_reduction = _k1_sehi_reduction(scenario, se_health)
    qbi_total = fanout.qbi_aggregate - k1_reduction + sch_c_qbi
    # 1040 line 3a TOTAL (1099-DIV + K-1). Previously this read
    # fanout.qualified_dividends_aggregate, which carries ONLY the K-1
    # component — so line 12 omitted every 1099-DIV qualified dividend and
    # the line-14 income limit came out too high.
    #
    # STRICT read (no silent default): upstream["f1040"] must carry
    # "qualified_dividends", the authoritative 1040 line 3a total. The two
    # legitimate producers are the orchestrator's compute-time stub
    # (orchestrator.py, f1040_stub) and forms.f1040_spine.compute_spine's
    # output dict (the emit path's upstream). A silent `.get(..., 0)`
    # default is exactly what let the emit path — whose upstream is built
    # from the finished 1040 results dict — quietly compute Form 8995 line
    # 12 as 0 while the compute path got the real number. With a silent
    # default, ANY upstream that lacks this key quietly reproduces that
    # bug; with a strict read, such a gap becomes a loud error instead of a
    # wrong number.
    if "qualified_dividends" not in f1040:
        raise KeyError(
            "upstream[\"f1040\"] is missing \"qualified_dividends\" (the "
            "authoritative 1040 line 3a total: 1099-DIV + K-1 qualified "
            "dividends). Form 8995 line 12 requires this figure. Legitimate "
            "producers are the orchestrator's compute-time f1040 stub and "
            "forms.f1040_spine.compute_spine's output dict (the emit "
            "path's upstream). Do not default this to 0 — a silent default "
            "is what previously let the PDF-emit path compute line 12 as 0 "
            "while the compute path computed the correct nonzero total."
        )
    qualified_divs = float(f1040["qualified_dividends"])

    if (qbi_total > 0
            and taxable_income > threshold
            and not scenario.config.acknowledges_qbi_below_threshold):
        raise NotImplementedError(
            f"Taxable income before QBI ({taxable_income:.0f}) exceeds the "
            f"Form 8995 simple-path threshold ({threshold}) for filing "
            f"status {scenario.config.filing_status.value}, and the "
            f"scenario has {qbi_total:.0f} of QBI. Form 8995-A "
            "is not implemented in tenforty v1. Set "
            "`acknowledges_qbi_below_threshold: true` ONLY if you have "
            "confirmed that the simple-path formula is correct for your "
            "return; otherwise this return cannot be produced by v1."
        )

    rows = _source_rows(scenario, sch_c, fanout, sch_c_qbi, half_se,
                        se_health, k1_reduction)
    # Line 2 combines lines 1i-1v AS PRINTED: the sum of each row's
    # whole-dollar QBI (ruled: the vendor workbook's own line-2 formula
    # rounds each row, then sums). line_1 is that total, the line-2 feed.
    line_1 = sum(row.qbi for row in rows)
    # IRS Form 8995 line 2: "Total qualified business income or (loss).
    # Combine lines 1i through 1v." This is a PRINTED line (PDF-mapped in
    # tenforty/mappings/pdf_f8995.py, field f1_18) -- it must show the true,
    # UNFLOORED combine of line 1, even in a loss year, or the filed form
    # contradicts itself (line 1 shows a loss but line 2 claims the combine
    # is zero). combined_qbi is the same unfloored total; it is NOT line_2
    # itself, it is the value line_2 *would feed forward as* on the real
    # form's line 4 ("Total qualified business income. Combine lines 2 and
    # 3. If zero or less, enter -0-.") -- line 3 there is the prior-year QBI
    # loss carryforward IN, an input channel v1 does not model yet (see
    # program ledger; deliberately out of scope for this fix), so the
    # combine tenforty models is just line_1 alone. Floor THAT at 0 before it
    # feeds the 20% component below: an unfloored negative combine would
    # otherwise flow straight through line_3 -> line_6 -> line_15 and
    # produce a QBI deduction that is negative -- i.e. one that *increases*
    # taxable income, which is the defect this fix corrects. The floor must
    # apply downstream of the printed line_2, not to it.
    combined_qbi = line_1
    line_2 = combined_qbi
    floored_qbi = max(0, combined_qbi)
    line_3 = irs_round(0.20 * floored_qbi)
    line_4 = 0
    line_5 = 0
    line_6 = line_3 + line_5

    # FORM lines 3, 4, 7, 8 (the combine lines). The compute keys above are one
    # tier off their printed lines (ticket (cc)), so these NEW values are keyed
    # by their TRUE form line numbers (see the seam table in
    # mappings/pdf_f8995.py).
    #   form 3: prior-year QBI (loss) carryforward IN. NO input channel exists
    #           for it yet (see the line-16 note above), so v1 prints 0.
    #   form 4: combine(form 2, form 3), "If zero or less, enter -0-".
    #   form 7: prior-year REIT/PTP (loss) carryforward IN — likewise 0.
    #   form 8: combine(form 6, form 7), floored at 0 — form 6 is `line_4` above.
    form_line_3 = 0
    form_line_4 = max(0, line_2 + form_line_3)
    form_line_7 = 0
    form_line_8 = max(0, line_4 + form_line_7)

    # IRS Form 8995 line 16: "Total qualified business (loss) carryforward.
    # Combine lines 2 and 3. If greater than zero, enter -0-." This is the
    # mirror image of the floored_qbi floor above: whatever the floor
    # applied to combined_qbi removes becomes the loss carried to next year.
    # SIGN CONVENTION:
    # stored NEGATIVE (or 0), matching how the IRS form itself reports this
    # carryforward -- a loss year yields a negative number here, e.g. -30,000
    # QBI carries forward as -30,000, not +30,000. Write-only in v1: computed
    # and surfaced in the returned dict, consumed by nothing downstream yet
    # (the matching prior-year-loss INPUT channel is the deferred follow-up
    # noted above). Mirrors the existing write-only-carryforward pattern in
    # forms/f8582.py's `per_activity_carryforwards`.
    line_16_qbi_loss_carryforward = min(0, combined_qbi)

    # i8995 (2024), Line 11: "...line 11, minus... line 12", no floor;
    # adjudicated 2026-10-04. The zero floor belongs to line 13's "If zero or
    # less, enter -0-" (applied below). Producers that only supply the
    # floored figure (workbook path, direct callers) fall back to it.
    line_11 = irs_round(float(f1040.get(
        "taxable_income_before_qbi_deduction_unfloored", taxable_income)))
    # max(0, ...) is a boundary contract on `upstream`, not a redundant guard:
    # `upstream` is a public dict any caller can populate, and today's
    # producers (both the compute path's `_preamble.net_capital_gain` and the
    # emit path) already floor net_capital_gain at 0 before it reaches here,
    # so this branch is unreachable *through today's producers* alone. It also
    # matches the form: a net capital LOSS contributes nothing to line 12, it
    # never subtracts qualified dividends. Pinned by
    # F8995NetCapitalGainFloorBoundaryTests.test_negative_net_capital_gain_floored_at_upstream_boundary
    # in tests/test_f8995_compute.py, which populates upstream directly.
    line_12 = irs_round(max(0, net_cap_gain) + qualified_divs)
    line_13 = max(0, line_11 - line_12)
    line_14 = irs_round(0.20 * line_13)

    line_15 = min(line_6, line_14)

    out = {
        **scenario.config.pdf_header(),
        "f8995_line_1_qbi": line_1,
        "f8995_line_2_total_qbi": line_2,
        "f8995_line_3_component": line_3,
        "f8995_line_4_reit_ptp": line_4,
        "f8995_line_5_reit_ptp_component": line_5,
        "f8995_line_6_total_before_limit": line_6,
        "f8995_line_11_taxable_income": line_11,
        "f8995_line_12_net_capital_gain": line_12,
        "f8995_line_13_subtract": line_13,
        "f8995_line_14_income_limit": line_14,
        "f8995_line_15_qbi_deduction": line_15,
        "f8995_line_16_qbi_loss_carryforward": line_16_qbi_loss_carryforward,
    }
    # Keys named by TRUE FORM line (not the tier-off names above).
    out["f8995_line_3_prior_qbi_loss_carryforward"] = form_line_3
    out["f8995_line_4_total_qbi"] = form_line_4
    out["f8995_line_7_prior_reit_ptp_loss_carryforward"] = form_line_7
    out["f8995_line_8_total_reit_ptp"] = form_line_8
    for letter, row in zip(ROWS, rows):
        out[f"f8995_line_1{letter}_name"] = row.name
        out[f"f8995_line_1{letter}_tin"] = row.tin
        out[f"f8995_line_1{letter}_qbi"] = row.qbi
    # 1040 line 13.
    out["qbi_deduction"] = _with_minimum(line_15, rows, params)
    return out


def _with_minimum(usual: int, rows: list[SourceRow], params) -> int:
    """The larger of the usual deduction and the 26 U.S.C. 199A(i) minimum,
    when active QBI earns the minimum.

    The minimum is not cut by the taxable income limit on lines 11-14. An
    unanswered business is asked about only when its answer changes the
    deduction.

    Prior-year QBI losses have no input (line 3 prints 0). Whether one would
    reduce active QBI is unsettled, and must be settled before one is added."""
    minimum = params.qbi_minimum_deduction
    required = params.qbi_minimum_active_income
    if minimum is None or usual >= minimum:
        return usual
    stated = sum(row.qbi for row in rows if row.participates)
    unanswered = [row for row in rows if row.participates is None]
    lowest = stated + sum(min(0, row.qbi) for row in unanswered)
    highest = stated + sum(max(0, row.qbi) for row in unanswered)
    if lowest >= required:
        return minimum
    if highest < required:
        return usual
    enforce_named_refusal(
        "qbi_minimum_participation_unanswered",
        {"f8995": {"participation_unanswered": [
            f"{row.name!r} (`{row.question}`)" for row in unanswered]}})
    raise AssertionError("unreachable: an unanswered business refuses above")


# Form 8995 line 1 prints five business rows, i-v.
ROWS = ("i", "ii", "iii", "iv", "v")


def _schedule_c_rows(scenario: Scenario, sch_c: dict, sch_c_qbi: float,
                     half_se: float, se_health: float
                     ) -> list[SourceRow]:
    """The Schedule C rows of Form 8995 line 1: description, the
    taxpayer's SSN, and that business's own QBI, in filing order.

    One business: its QBI is the Schedule C QBI component (net profit -
    half-SE-tax - SE-health), exactly as before.

    Two or more (ruling C, Juno): the deductible half of SE tax is
    allocated across the businesses "on a proportionate basis to the gross
    income received from the trade or business" (Treas. Reg.
    §1.199A-3(b)(1)(vi)), the gross income being each business's Schedule
    C line 7. The regulation attributes the deduction to the extent the
    business's gross income "is taken into account in calculating the
    allowable deduction"; in tenforty's modeled scope only Schedule C
    income enters Schedule SE (forms/sch_se reads only Schedule C net
    profit, and acknowledges_no_partnership_se_earnings attests no
    partnership SE earnings), so K-1 businesses take no share. A loss
    business with receipts takes its share; a zero-gross-income business
    takes none. Each business with nonzero net profit or a nonzero share is
    a row; each row rounds on its own (line 2 sums the rounded rows).

    Not this rule: a qualified business LOSS nets against the positive-QBI
    businesses in proportion to their net income (§1.199A-1(c)(2)(iii)),
    which governs netting and carryforward, not this split."""
    pairs = list(zip(scenario.schedule_c_businesses,
                     sch_c.get("sch_c_businesses", [])))
    with_profit = [(biz, result) for biz, result in pairs
                   if result.get("sch_c_line_31_net_profit")]
    # A business takes part in the split if it has net profit or gross
    # income (a zero-net business with receipts takes a share).
    active = [(biz, result) for biz, result in pairs
              if result.get("sch_c_line_31_net_profit")
              or result.get("sch_c_line_7_gross_income")]
    ssn = str(scenario.config.ssn)
    if len(active) <= 1:
        if with_profit:
            biz = with_profit[0][0]
            return [SourceRow(str(biz.description), ssn, sch_c_qbi,
                              biz.material_participation,
                              _SCHEDULE_C_QUESTION)]
        if sch_c_qbi:
            raise ValueError(
                f"Form 8995: a Schedule C QBI component of {sch_c_qbi} with "
                "no Schedule C business of nonzero net profit to print it "
                "on: upstream['sch_c'] disagrees with the scenario's "
                "businesses.")
        return []
    if se_health:
        # Unreachable through the producers: forms/sch_1's §162(l) guard
        # refuses an SE-health deduction with two or more businesses.
        raise NotImplementedError(
            "Form 8995: an SE-health deduction with two or more Schedule C "
            "businesses has no ruled allocation (the §162(l) guard refuses "
            "it upstream).")
    gross = [float(result.get("sch_c_line_7_gross_income") or 0)
             for _, result in pairs]
    total_gross = sum(gross)
    if half_se and total_gross <= 0:
        raise ValueError(
            "Form 8995: a half-SE-tax deduction with no Schedule C gross "
            "income to allocate it by.")
    rows = []
    for (biz, result), income in zip(pairs, gross):
        net = float(result.get("sch_c_line_31_net_profit") or 0)
        share = half_se * income / total_gross if half_se else 0.0
        if net or share:
            rows.append(SourceRow(str(biz.description), ssn, net - share,
                                  biz.material_participation,
                                  _SCHEDULE_C_QUESTION))
    return rows


def _k1_sehi_reduction(scenario: Scenario, se_health: float) -> float:
    """How much of the self-employed health insurance deduction comes off
    the K-1 QBI row (0 when none does).

    Only a return with both the deduction and K-1 QBI is in question. On
    the S corporation shape (positions.POSITIONS[QBI_SEHI].reached_when:
    no Schedule C business and no K-1 QBI but an S corporation's) the
    return's election decides (phase-2 ruling): no-reduction leaves the
    K-1's QBI whole; irs-faq subtracts the whole deduction from that K-1's
    row, with no floor (a negative row nets and carries forward like any
    qualified business loss). With two or more S corporation K-1s the
    irs-faq election is refused: which entity's premiums sourced the
    deduction is not modeled, and no authority allocates it. Every other
    shape is refused whatever is elected."""
    if not (se_health and any(k1.qbi_amount for k1 in scenario.schedule_k1s)):
        return 0.0
    if not positions.POSITIONS[QBI_SEHI].reached_when(scenario):
        raise NotImplementedError(
            "Form 8995: a self-employed health insurance deduction "
            f"({se_health}) on a return with K-1 qualified business income "
            "and a Schedule C business or a K-1 other than an S "
            "corporation's. Which business established the health plan is "
            "not modeled (it may be a Schedule C business, a partnership or "
            "the S corporation), so which QBI the deduction reduces is "
            "unknown, and tenforty does not guess. The contested position "
            f"{QBI_SEHI} (tenforty.positions) is consulted only when the "
            "deduction can come from an S corporation alone: no Schedule C "
            "business and no K-1 qualified business income but an S "
            "corporation's.")
    choice = positions.election(scenario, QBI_SEHI)
    if choice == "no-reduction":
        return 0.0
    s_corp_k1s = [k1 for k1 in scenario.schedule_k1s if k1.qbi_amount]
    if len(s_corp_k1s) > 1:
        raise NotImplementedError(
            f"Form 8995: under the irs-faq election for {QBI_SEHI}, the "
            f"self-employed health insurance deduction ({se_health}) "
            "reduces the QBI of the S corporation whose premiums sourced "
            f"it, and this return has {len(s_corp_k1s)} S corporation K-1s "
            "with QBI. Which entity's premiums sourced the deduction is not "
            "an input tenforty models, and how the reduction is allocated "
            "among them is unruled law (no authority supports a pro-rata "
            "split), so this return is refused until the positions lane "
            "models that attribution.")
    return se_health


def _source_rows(scenario: Scenario, sch_c: dict, fanout: K1FanoutData,
                 sch_c_qbi: float, half_se: float, se_health: float,
                 k1_reduction: float = 0.0
                 ) -> list[SourceRow]:
    """Form 8995 line 1, one row per QBI source (Juno's ruling): (a) name,
    (b) TIN, (c) that source's OWN qualified business income, whole dollars.

    Filing order: the Schedule C business (with nonzero net profit) first,
    then each K-1 with nonzero QBI.
      Schedule C: business description + the TAXPAYER'S SSN (Schedule C
        instructions: never an LLC EIN); its QBI is the Schedule C QBI
        component (net profit - half-SE-tax - SE-health), which is that one
        business's QBI when it is the only one.
      K-1: entity_name + entity_ein; its QBI is its own qbi_amount, less
        ``k1_reduction`` (the irs-faq election's SEHI reduction; nonzero
        only with exactly one K-1 carrying QBI).
    More than five sources need an attached statement: refused until
    built."""
    sources = _schedule_c_rows(scenario, sch_c, sch_c_qbi, half_se,
                               se_health)
    k1_rows = [SourceRow(str(k1.entity_name), str(k1.entity_ein),
                         k1.qbi_amount,
                         k1.material_participation
                         if k1.material_participation_stated else None,
                         _SHAREHOLDER_QUESTION)
               for k1 in scenario.schedule_k1s if k1.qbi_amount]
    if abs(sum(row.qbi for row in k1_rows) - fanout.qbi_aggregate) > 0.005:
        raise ValueError(
            "Form 8995: the K-1 fanout's qbi_aggregate "
            f"({fanout.qbi_aggregate}) is not the sum of the scenario's K-1 "
            "qbi_amount values, so line 2 would contradict the printed rows.")
    if k1_reduction:
        row, = k1_rows
        k1_rows = [row._replace(qbi=row.qbi - k1_reduction)]
    sources = sources + k1_rows
    if len(sources) > len(ROWS):
        raise NotImplementedError(
            f"Form 8995 per-source rows: {len(sources)} QBI sources exceed "
            "line 1's five rows. The sources beyond five belong on an "
            "attached statement, which is not built yet (lane f8995 "
            "multi-source row 1, phase S).")
    return [row._replace(qbi=irs_round(row.qbi)) for row in sources]
