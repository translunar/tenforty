"""Form 8582 — Passive Activity Loss Limitations.

Computes the current-year allowed passive loss and the per-activity
suspended amount that carries forward to next year's scenario.

v1 scope:
- Special allowance per IRC §469(i)(5) — varies by filing status:
    * single/mfj/hoh/qss: $25,000 base, phaseout $100k-$150k MAGI.
    * mfs, lived APART from spouse ALL year: $12,500 base,
      phaseout $50k-$75k MAGI.
    * mfs, lived WITH spouse any time: $0.
- Each Sch E Part I rental (one per printed column A/B/C) is its own
  passive activity. Income and loss come from that column's printed line 21,
  so a loss on any column reaches the limitation.
- The §469(i) allowance covers rental real estate only, and only where the
  filer says they actively participated: a rental, or a passive K-1's
  net_rental_real_estate.
- K-1 passive activities (material_participation=False) contribute
  passive income and loss, plus prior-year carryforward.
- No real-estate-professional rules (IRC §469(c)(7)): every rental is
  passive regardless of hours. The filer is asked, and "yes" refuses.

Consumes upstream["sch_e"] for Sch E Part I results — does NOT
re-invoke forms.sch_e.compute, avoiding circular layering.
"""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain, combinations

from tenforty.forms import sch_e as form_sch_e
from tenforty.forms import sch_e_part_ii as form_sch_e_part_ii
from tenforty.models import FilingStatus, K1FanoutData, Scenario, ScheduleK1
from tenforty.rounding import irs_round


# The K-1 business boxes that are NOT rental real estate (box 2). Every
# business box the Schedule E Part II row nets, less `net_rental_real_estate`.
_NON_RENTAL_REAL_ESTATE_BOXES = (
    "ordinary_business_income", "other_net_rental", "royalties",
    "other_income",
)


def _allowance_terms(status: FilingStatus) -> tuple[float, float, float]:
    """The largest allowance, and the modified AGI where it starts to shrink
    and where it is gone."""
    if status == FilingStatus.MARRIED_FILING_SEPARATELY:
        return 12_500.0, 50_000.0, 75_000.0
    return 25_000.0, 100_000.0, 150_000.0


def special_allowance(
    magi: float,
    filing_status: FilingStatus,
    mfs_lived_with_spouse_any_time: bool,
) -> float:
    """Per IRC §469(i)(5). Returns unrounded allowance float.

    filing_status table:
    - single / mfj / hoh / qss: base=$25,000, phaseout $100k-$150k MAGI.
    - mfs, lived apart all year:  base=$12,500, phaseout $50k-$75k MAGI.
    - mfs, lived with spouse any time: $0 (no allowance).
    """
    if (filing_status == FilingStatus.MARRIED_FILING_SEPARATELY
            and mfs_lived_with_spouse_any_time):
        return 0.0
    base, phaseout_start, phaseout_end = _allowance_terms(filing_status)
    if magi >= phaseout_end:
        return 0.0
    if magi <= phaseout_start:
        return base
    return max(0.0, base - 0.5 * (magi - phaseout_start))


def _rental_nets(
        scenario: Scenario, sch_e_upstream: dict) -> list[tuple[str, int]]:
    """(address, printed line 21) of every Schedule E Part I rental, kept by
    position, never merged by name: two rentals may share an address. With no
    Schedule E result at all there are no figures to read; with one, a column
    whose line 21 is missing is a wiring fault, not a zero."""
    out = []
    for letter, rp in form_sch_e.printed_columns(scenario):
        key = form_sch_e.line_21_key(letter)
        if sch_e_upstream and key not in sch_e_upstream:
            raise KeyError(
                f"Form 8582: the Schedule E result carries no {key!r} for "
                f"rental property {rp.address!r}; its passive income or "
                f"loss cannot be read.")
        out.append((rp.address, int(sch_e_upstream.get(key, 0))))
    return out


# Schedule 1 deductions that the line 6 instructions leave out of modified AGI.
# 26 U.S.C. 469(i)(3)(E) names the IRA and student loan interest deductions but
# NOT the deductible part of self-employment tax. The instructions do, and they
# decide what goes on the line: do not drop it to match the statute. Adding it
# back can only make the allowance smaller.
DEDUCTIONS_ADDED_BACK = (
    "sch_1_line_15_se_tax",
    "sch_1_line_20_ira",                        # always 0 today
    "sch_1_line_21_student_loan_interest",      # always 0 today
)


def _agi_for_line_6(scenario: Scenario, f1040: dict) -> float:
    """Adjusted gross income before the deductions modified AGI leaves out. The
    passive loss, also left out, is added back where the net is known. tenforty
    supports no other item on the instructions' list."""
    if (scenario.schedule_c_businesses
            and "sch_1_line_15_se_tax" not in f1040):
        raise KeyError(
            "Form 8582 line 6: the Form 1040 result carries no "
            "'sch_1_line_15_se_tax' on a return with a Schedule C.")
    return float(f1040["magi"] + sum(
        f1040.get(key) or 0 for key in DEDUCTIONS_ADDED_BACK))


def compute(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    fanout = upstream.get("k1_fanout") or K1FanoutData.empty()
    f1040_upstream = upstream.get("f1040", {})
    # Modified AGI drives the special allowance, and a missing figure is NOT
    # zero: zero grants the maximum allowance. The arithmetic below still
    # runs on 0 so the form's other lines exist, but the result is flagged,
    # and the passive_loss_allowance_unknown_magi refusal stops any return
    # that has a passive loss to limit.
    magi_known = "magi" in f1040_upstream
    agi = _agi_for_line_6(scenario, f1040_upstream) if magi_known else 0.0
    sch_e_upstream = upstream.get("sch_e", {})

    passive_activities: list[dict] = [
        {
            "entity_name": a.entity_name,
            "income": a.income,
            "loss": a.loss,
            "prior_carryforward": a.prior_carryforward,
        }
        for a in fanout.passive_activities
    ]

    # Every Sch E Part I rental is one passive activity, from its own
    # column's printed line 21.
    for address, rental_net in _rental_nets(scenario, sch_e_upstream):
        passive_activities.append({
            "entity_name": address,
            "income": max(0, rental_net),
            "loss": max(0, -rental_net),
            "prior_carryforward": 0,
        })

    passive_income_total = sum(a["income"] for a in passive_activities)
    passive_loss_total = sum(a["loss"] for a in passive_activities)
    prior_carryforward_total = sum(
        a["prior_carryforward"] for a in passive_activities
    )
    # Losses the allowance cannot cover, for the refusal ledger's message
    # (passive_loss_limitation_not_applied). They are taken BOX BY BOX across
    # the passive K-1s, not from the netted Schedule E rows: a K-1 whose
    # rental real estate income hides an ordinary loss in its row net still
    # contributes that loss here.
    non_rental_boxes = [
        irs_round(getattr(k1, box))
        for k1 in scenario.schedule_k1s if not k1.material_participation
        for box in _NON_RENTAL_REAL_ESTATE_BOXES
    ]
    non_rental_loss_total = sum(-v for v in non_rental_boxes if v < 0)
    non_rental_income_total = sum(v for v in non_rental_boxes if v > 0)

    # Form 8582 MAGI (line 6) = AGI minus net passive activity. Subtracting a
    # negative net (losses > income) adds the loss back, which is intentional.
    net_passive = passive_income_total - passive_loss_total - prior_carryforward_total
    magi = max(0.0, agi - net_passive)

    def most_at(modified_agi: float) -> float:
        return special_allowance(
            magi=modified_agi,
            filing_status=scenario.config.filing_status,
            mfs_lived_with_spouse_any_time=bool(
                scenario.config.mfs_lived_with_spouse_any_time))

    activities = _activities(scenario, sch_e_upstream, fanout)
    allowance, flags = _capped_to_active_rentals(
        irs_round(most_at(magi)), activities, prior_carryforward_total)
    if needed := _professional_answers_needed(
            activities, prior_carryforward_total, agi, most_at):
        flags["f8582_professional_unanswered"] = needed

    if maybe := _income_that_may_not_be_passive(
            scenario, sch_e_upstream, activities, prior_carryforward_total):
        flags["f8582_income_maybe_not_passive"] = maybe

    total_passive_loss = passive_loss_total + prior_carryforward_total
    allowed_loss = min(
        passive_income_total + allowance, total_passive_loss,
    )
    suspended_total = total_passive_loss - allowed_loss

    per_activity_carryforwards = []
    for a in passive_activities:
        activity_total_loss = a["loss"] + a["prior_carryforward"]
        if total_passive_loss > 0:
            suspended = irs_round(
                activity_total_loss * (suspended_total / total_passive_loss),
            )
        else:
            suspended = 0
        if suspended:
            per_activity_carryforwards.append({
                "entity_name": a["entity_name"],
                "suspended_amount": suspended,
            })

    return {
        **scenario.config.pdf_header(),
        "f8582_line_1a_activities_with_income": passive_income_total,
        "f8582_line_1b_activities_with_loss": passive_loss_total,
        "f8582_line_1c_prior_year_unallowed_loss": prior_carryforward_total,
        "f8582_line_1d_combine": (
            passive_income_total - passive_loss_total - prior_carryforward_total
        ),
        "f8582_line_11_allowed_loss": allowed_loss,
        "f8582_special_allowance": allowance,
        "f8582_non_rental_passive_loss": non_rental_loss_total,
        "f8582_non_rental_passive_income": non_rental_income_total,
        "per_activity_carryforwards": per_activity_carryforwards,
        # Present only when unknown, so a known-MAGI result is unchanged.
        **({} if magi_known else {"f8582_magi_unknown": True}),
        **flags,
    }


_LIST_ROWS = 5      # activities each of Parts IV, V and VI has room for


# --- Each passive activity on its own ---------------------------------------


@dataclass(frozen=True)
class _Activity:
    name: str
    net: int
    reported_on: str
    active: bool | None     # rental real estate, actively participated in;
                            # None when the filer has not said
    question: str = ""      # the input that says
    # The input that says whether it is nonpassive, when that is unanswered.
    professional_question: str = ""


def _activities(scenario: Scenario, sch_e: dict,
                fanout: K1FanoutData) -> list[_Activity]:
    """Every passive activity with income or loss. A K-1's rental real estate
    box is an activity of its own; the rest is its Schedule E row less that
    box, so the two add to the row."""
    out = [
        _Activity(name, net, "Sch. E, line 22", rental.actively_participated,
                  f"rental_properties[{i}].actively_participated",
                  f"rental_properties[{i}].materially_participated_as_real_estate_professional"
                  if rental.materially_participated_as_real_estate_professional
                  is None else "")
        for i, (rental, (name, net)) in enumerate(zip(
            scenario.rental_properties, _rental_nets(scenario, sch_e),
            strict=True))]
    passive = [(i, k1) for i, k1 in enumerate(scenario.schedule_k1s)
               if not k1.material_participation]
    for (i, k1), row in zip(passive, fanout.passive_activities, strict=True):
        rental = irs_round(k1.net_rental_real_estate)
        rest = int(row.income - row.loss) - rental
        out += [
            _Activity(k1.entity_name, rental, "Sch. E, line 28",
                      k1.actively_participated,
                      f"schedule_k1s[{i}].actively_participated"),
            _Activity(k1.entity_name, rest, "Sch. E, line 28", False)]
    return [a for a in out if a.net]


def _capped_to_active_rentals(
        most: int, activities: list[_Activity], prior: float,
) -> tuple[int, dict]:
    """The special allowance: no more than the net loss from rental real
    estate with active participation, nor than the overall loss (line 4). An
    unanswered activity counts as not active; it is named when its answer
    could change the allowance."""
    overall = max(0, -sum(a.net for a in activities))

    def allowance(active_net: int) -> int:
        return min(most, overall, max(0, -active_net))

    known = sum(a.net for a in activities if a.active)
    unanswered = [a for a in activities if a.active is None]
    least = known + sum(max(0, a.net) for a in unanswered)
    greatest = known + sum(min(0, a.net) for a in unanswered)
    # With a prior-year loss the return is refused whatever the answers.
    matters = not prior and allowance(least) != allowance(greatest)
    return allowance(known), (
        {"f8582_participation_unanswered": [a.question for a in unanswered]}
        if matters else {})


def _professional_answers_needed(
        activities: list[_Activity], prior: float, agi: float,
        most_at: Callable[[float], float]) -> list[str]:
    """The unanswered real estate professional questions that could change the
    tax: "true" takes a rental out of the passive activities, and the losses
    that are left may no longer be allowed in full. Every combination of
    answers is tried; Schedule E has room for three rentals.

    Nothing is asked when a loss is limited with every answer "no", since the
    return is then refused whatever the answers."""
    unanswered = [a for a in activities if a.professional_question]

    def allowed_in_full(nonpassive: frozenset[str]) -> bool:
        left = [a for a in activities
                if a.professional_question not in nonpassive]
        loss = -sum(a.net for a in left)
        return loss <= 0 or (
            loss <= -sum(a.net for a in left if a.active)
            and loss <= irs_round(most_at(max(0.0, agi + loss))))

    if prior or not allowed_in_full(frozenset()):
        return []
    questions = [a.professional_question for a in unanswered]
    return [q for q in questions if any(
        allowed_in_full(others) and not allowed_in_full(others | {q})
        for others in map(frozenset, chain.from_iterable(
            combinations([o for o in questions if o != q], n)
            for n in range(len(questions)))))]


# Schedule E line 1b codes whose net income may be recharacterized as not
# passive: "Rental of property if less than 30% of the unadjusted basis of the
# property is subject to depreciation", and "Rental of property to a nonpassive
# activity".
_MAYBE_NONPASSIVE_INCOME = {5: "land", 7: "self-rental"}


def _income_that_may_not_be_passive(
        scenario: Scenario, sch_e: dict, activities: list[_Activity],
        prior: float) -> list[str]:
    """Rentals whose profit might not be able to absorb the passive losses.
    With no passive loss, now or carried in, it makes no difference."""
    if not prior and all(a.net >= 0 for a in activities):
        return []
    return [
        f"rental_properties[{i}] (type {rental.property_type}, "
        f"{_MAYBE_NONPASSIVE_INCOME[rental.property_type]})"
        for i, (rental, (_, net)) in enumerate(zip(
            scenario.rental_properties, _rental_nets(scenario, sch_e),
            strict=True))
        if net > 0 and rental.property_type in _MAYBE_NONPASSIVE_INCOME]


def is_needed(scenario: Scenario) -> bool:
    """Whether any passive activity has a loss, now or carried in. A K-1's
    rental real estate box is judged apart from the rest of the K-1, as
    `_activities` lists it: other income there does not hide its loss."""
    def has_loss(k1: ScheduleK1) -> bool:
        rental = irs_round(k1.net_rental_real_estate)
        return bool(
            rental < 0 or form_sch_e_part_ii._k1_row_total(k1) < rental
            or irs_round(k1.prior_year_passive_loss_carryforward))
    return form_sch_e.has_any_net_loss(scenario) or any(
        has_loss(k1) for k1 in scenario.schedule_k1s
        if not k1.material_participation)


def _refuse_a_full_list(part: str, activities: list[_Activity]) -> None:
    if len(activities) > _LIST_ROWS:
        raise NotImplementedError(
            f"form_8582_list_full: Form 8582 {part} has room for "
            f"{_LIST_ROWS} activities and this return has "
            f"{len(activities)}: {', '.join(a.name for a in activities)}. "
            f"tenforty does not add pages to the form. Prepare this form "
            f"outside tenforty.")


def _shares(total: int, losses: list[int]) -> list[int]:
    """``total`` divided in proportion to ``losses``, in whole dollars that
    add up to it: the largest fractions are rounded up."""
    whole = sum(losses)
    shares = [total * loss // whole for loss in losses]
    by_fraction = sorted(range(len(losses)),
                         key=lambda i: -(total * losses[i] % whole))
    for i in by_fraction[:total - sum(shares)]:
        shares[i] += 1
    return shares


def _group_values(list_key: str, lines: tuple[str, str, str, str],
                  activities: list[_Activity]) -> dict:
    """One group's list (Part IV or V) and its four Part I lines. A group with
    no activity stays blank."""
    if not activities:
        return {}
    out: dict = {}
    for n, a in enumerate(activities, 1):
        kind, overall = (("income", "overall_gain") if a.net > 0
                         else ("loss", "overall_loss"))
        out |= {f"{list_key}_{n}_name": a.name,
                f"{list_key}_{n}_{kind}": abs(a.net),
                f"{list_key}_{n}_{overall}": abs(a.net)}
    income = sum(a.net for a in activities if a.net > 0)
    loss = sum(-a.net for a in activities if a.net < 0)
    # A prior-year loss never gets here: the return is refused.
    for column, line, amount in zip(
            ("income", "loss", "prior_loss"), lines, (income, loss, 0)):
        out[f"{list_key}_total_{column}"] = out[line] = amount
    out[lines[3]] = income - loss
    return out


def printed_values(scenario: Scenario, upstream: dict[str, dict]) -> dict:
    """What the form prints. Unlike `compute`, lines 1a to 1c hold only rental
    real estate with active participation; other activities go on 2a to 2c.

    Call it after the passive_loss_limitation_not_applied check: every loss is
    then allowed in full, so Parts VII to IX, which divide a loss that is not
    allowed, have nothing to show and stay blank."""
    activities = _activities(
        scenario, upstream["sch_e"], upstream["k1_fanout"])
    if unanswered := [a.question for a in activities if a.active is None]:
        raise ValueError(
            f"Form 8582 was about to print without {', '.join(unanswered)}. "
            f"The emit refusals must run first.")
    rentals = [a for a in activities if a.active]
    others = [a for a in activities if not a.active]
    _refuse_a_full_list("Part IV", rentals)
    _refuse_a_full_list("Part V", others)
    net = sum(a.net for a in (*rentals, *others))
    out = {
        **scenario.config.pdf_header(),
        **_group_values("rental", (
            "f8582_line_1a_activities_with_income",
            "f8582_line_1b_activities_with_loss",
            "f8582_line_1c_prior_year_unallowed_loss",
            "f8582_line_1d_combine"), rentals),
        **_group_values("other", (
            "f8582_other_income", "f8582_other_loss",
            "f8582_other_prior_year_unallowed_loss",
            "f8582_other_combine"), others),
        "f8582_overall_gain_or_loss": net,
    }
    if net >= 0:        # "If this line is zero or more, stop here"
        return out

    limit, _, ceiling = _allowance_terms(scenario.config.filing_status)
    loss = max(0, min(-sum(a.net for a in rentals), -net))          # line 4
    magi = max(0, irs_round(
        _agi_for_line_6(scenario, upstream["f1040"]) - net))       # line 6
    out |= {"f8582_loss_for_allowance": loss,
            "f8582_allowance_income_ceiling": irs_round(ceiling),
            "f8582_modified_agi": magi}
    allowance = 0
    if magi < ceiling:
        below = irs_round(ceiling) - magi
        most = irs_round(min(limit, below * 0.5))
        allowance = min(loss, most)
        out |= {"f8582_income_below_ceiling": below,
                "f8582_allowance_limit": most}
    income = sum(a.net for a in (*rentals, *others) if a.net > 0)
    if income + allowance != income - net:
        raise ValueError(
            f"Form 8582 line 11 would allow {income + allowance:,} of "
            f"{income - net:,} in passive losses. A limited loss must be "
            f"refused before the form is filled.")
    out |= {"f8582_special_allowance_printed": allowance,
            "f8582_total_income": income,
            "f8582_line_11_allowed_loss": income + allowance}

    with_loss = [a for a in rentals if a.net < 0]
    whole = sum(-a.net for a in with_loss)
    shares = _shares(allowance, [-a.net for a in with_loss])
    for n, (a, share) in enumerate(zip(with_loss, shares), 1):
        out |= {f"allowance_{n}_name": a.name,
                f"allowance_{n}_reported_on": a.reported_on,
                f"allowance_{n}_loss": -a.net,
                f"allowance_{n}_ratio": f"{-a.net / whole:.4f}",
                f"allowance_{n}_share": share,
                f"allowance_{n}_remaining": -a.net - share}
    return out | {"allowance_total_loss": whole,
                  "allowance_total_share": allowance,
                  "allowance_total_remaining": whole - allowance}
