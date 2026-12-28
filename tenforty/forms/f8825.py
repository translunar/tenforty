"""Federal Form 8825 — Rental Real Estate Income and Expenses of a
Partnership or an S Corporation (Rev. December 2025).

Computes per-property rental income, expenses, and net income/loss (lines
2a-19) for up to 8 properties (columns A-H), plus entity-level summary
totals (lines 20a, 20b, 21, 22a, 23). Line 23 flows to Form 1120-S
Schedule K line 2 (net rental real estate income/loss).

Applies to tax years 2025+ (IRS Form 8825 instructions require Rev. November
2018 for tax years beginning in 2018-2024, which has different line numbering
and is not bundled; earlier years fail closed).

Rounding election: matches Form 1120-S (`f1120s.py`) and Schedule SE R10 —
every printed line is IRS-rounded to whole dollars first, and every subtotal
(line 2c, line 18, line 19, line 20a, line 20b, line 23) is summed from its
printed integer operands so the form foots on the page.
"""

import calendar
import math

from tenforty import years
from tenforty.models import Form8825Data, Form8825Property, SCorpReturn
from tenforty.rounding import irs_round

MAX_FORM_8825_PROPERTIES = 8
PROPERTY_SLOTS: tuple[str, ...] = ("a", "b", "c", "d", "e", "f", "g", "h")

# IRS Form 8825 (Rev. Dec 2025) Line 1(c) "Other information" codes:
# E is explicitly reserved on the form. A, B, F, and I require supplemental
# descriptions/attachments that tenforty does not emit.
_RESERVED_OTHER_INFO_CODES: frozenset[str] = frozenset({"E"})
_UNSUPPORTED_STATEMENT_CODES: frozenset[str] = frozenset({"A", "B", "F", "I"})
_SUPPORTED_OTHER_INFO_CODES: frozenset[str] = frozenset({"C", "D", "G", "H"})

_EXPENSE_ATTRS: tuple[str, ...] = (
    "advertising",
    "auto_and_travel",
    "cleaning_and_maintenance",
    "commissions",
    "insurance",
    "interest",
    "legal_and_professional",
    "taxes",
    "repairs",
    "utilities",
    "wages_and_salaries",
    "depreciation",
    "other_expenses",
)


def _is_finite_number(val: object) -> bool:
    return (
        not isinstance(val, bool)
        and isinstance(val, (int, float))
        and math.isfinite(val)
    )


def validate_form_8825(data: Form8825Data, year: int) -> None:
    """Validate Form 8825 inputs fail-closed (shared by YAML load and compute)."""
    if year < years.FORM_8825_MIN_YEAR:
        raise NotImplementedError(
            f"Form 8825 (Rev. December 2025) applies only to tax years "
            f"{years.FORM_8825_MIN_YEAR}+; tax year {year} requires Form 8825 "
            "(Rev. November 2018), which has different line numbering and is "
            "not bundled in tenforty."
        )
    if not data.properties:
        raise ValueError(
            "s_corp_return.rental_real_estate.properties must contain at "
            "least one rental real estate property (or omit "
            "rental_real_estate)."
        )
    if len(data.properties) > MAX_FORM_8825_PROPERTIES:
        raise NotImplementedError(
            f"Form 8825 has {MAX_FORM_8825_PROPERTIES} property columns (A-H) "
            f"and continuation sheets are not supported; got "
            f"{len(data.properties)} properties."
        )
    if len(data.properties) > 1 and not data.single_rental_activity:
        raise NotImplementedError(
            f"s_corp_return.rental_real_estate lists {len(data.properties)} "
            "properties without single_rental_activity=true. IRS Form 1120-S "
            "instructions require per-activity passive reporting statements "
            "on Schedule K and Schedule K-1 when multiple rental activities "
            "exist; set single_rental_activity: true only if the properties "
            "are grouped as a single rental activity."
        )
    if not _is_finite_number(data.net_gain_loss_4797):
        raise ValueError(
            "s_corp_return.rental_real_estate.net_gain_loss_4797 must be a "
            f"finite number; got {data.net_gain_loss_4797!r}"
        )
    if data.net_gain_loss_4797 != 0:
        raise NotImplementedError(
            "s_corp_return.rental_real_estate.net_gain_loss_4797 is nonzero, "
            "but Form 8825 line 21 requires an attached Form 4797 and "
            "separation of ordinary vs. section 1231 pass-through gains, "
            "which tenforty does not model."
        )
    if not _is_finite_number(data.passthrough_net_rental):
        raise ValueError(
            "s_corp_return.rental_real_estate.passthrough_net_rental must be "
            f"a finite number; got {data.passthrough_net_rental!r}"
        )
    if data.passthrough_net_rental != 0:
        raise NotImplementedError(
            "s_corp_return.rental_real_estate.passthrough_net_rental is "
            "nonzero, but Form 8825 line 22b requires reporting each "
            "pass-through partnership, estate, or trust's name and EIN, "
            "which tenforty does not model. Set it to 0 or prepare this "
            "return outside tenforty."
        )

    max_days = 366 if calendar.isleap(year) else 365
    for idx, prop in enumerate(data.properties):
        where = f"s_corp_return.rental_real_estate.properties[{idx}]"
        if not isinstance(prop.address, str) or not prop.address.strip():
            raise ValueError(f"{where}.address must be a non-blank string")
        if (isinstance(prop.property_type, bool)
                or not isinstance(prop.property_type, int)
                or not (1 <= prop.property_type <= 8)):
            raise ValueError(
                f"{where}.property_type must be an integer 1-8; "
                f"got {prop.property_type!r}"
            )
        if prop.property_type == 8:
            raise NotImplementedError(
                f"{where}.property_type=8 ('Other') requires a supplemental "
                "property-type description that tenforty does not emit."
            )
        if prop.other_info_code is not None:
            if not isinstance(prop.other_info_code, str):
                raise ValueError(
                    f"{where}.other_info_code must be a string or null; "
                    f"got {prop.other_info_code!r}"
                )
            code = prop.other_info_code.upper()
            if code in _RESERVED_OTHER_INFO_CODES:
                raise ValueError(
                    f"{where}.other_info_code={code!r} is reserved on IRS "
                    "Form 8825 (Rev. December 2025) and cannot be entered."
                )
            if code in _UNSUPPORTED_STATEMENT_CODES:
                raise NotImplementedError(
                    f"{where}.other_info_code={code!r} requires supplemental "
                    "Form 8825 detail/statements that tenforty does not emit."
                )
            if code not in _SUPPORTED_OTHER_INFO_CODES:
                raise ValueError(
                    f"{where}.other_info_code must be one of "
                    f"{sorted(_SUPPORTED_OTHER_INFO_CODES)} or null; "
                    f"got {prop.other_info_code!r}"
                )
        for day_key in ("fair_rental_days", "personal_use_days"):
            day_val = getattr(prop, day_key)
            if (isinstance(day_val, bool)
                    or not isinstance(day_val, int)
                    or not (0 <= day_val <= max_days)):
                raise ValueError(
                    f"{where}.{day_key} must be an integer 0-{max_days} for "
                    f"tax year {year}; got {day_val!r}"
                )
        if prop.fair_rental_days + prop.personal_use_days > max_days:
            raise ValueError(
                f"{where}: fair_rental_days ({prop.fair_rental_days}) + "
                f"personal_use_days ({prop.personal_use_days}) exceeds "
                f"{max_days} days in tax year {year}."
            )
        if prop.personal_use_days > max(14, 0.10 * prop.fair_rental_days):
            raise NotImplementedError(
                f"{where}: personal_use_days ({prop.personal_use_days}) "
                f"exceeds the IRC §280A dwelling-unit threshold "
                f"(greater of 14 days or 10% of fair_rental_days={prop.fair_rental_days}); "
                "§280A expense allocation and loss limitation are not modeled."
            )
        if not _is_finite_number(prop.gross_rents) or prop.gross_rents < 0:
            raise ValueError(
                f"{where}.gross_rents must be a finite non-negative number; "
                f"got {prop.gross_rents!r}"
            )
        if prop.gross_rents > 0 and prop.fair_rental_days == 0:
            raise ValueError(
                f"{where}: gross_rents ({prop.gross_rents}) is positive "
                "but fair_rental_days is 0."
            )
        if not _is_finite_number(prop.other_income):
            raise ValueError(
                f"{where}.other_income must be a finite number; "
                f"got {prop.other_income!r}"
            )
        for attr in _EXPENSE_ATTRS:
            val = getattr(prop, attr)
            if not _is_finite_number(val) or val < 0:
                raise ValueError(
                    f"{where}.{attr} must be a finite non-negative number; "
                    f"got {val!r}"
                )
        if prop.property_type == 5 and getattr(prop, _EXPENSE_ATTRS[11]) > 0:
            raise ValueError(
                f"{where}: property_type=5 (Land) cannot claim depreciation "
                "(land is not depreciable under IRC §167)."
            )


def total_rental_gross_income(r: SCorpReturn) -> int:
    """Form 8825 line 20a (sum of printed line 2c across all properties).

    Shared with `attestations._has_scorp_large_balance_sheet` so the Schedule B
    line 11 / Schedule L $250,000 total-receipts check and the Form 8825 line
    20a total cannot disagree.
    """
    if r.rental_real_estate is None:
        return 0
    return sum(
        irs_round(p.gross_rents) + irs_round(p.other_income)
        for p in r.rental_real_estate.properties
    )


def _compute_property(slot: str, prop: Form8825Property) -> tuple[dict, int, int]:
    """Compute one Form 8825 property column.

    Returns (output_keys, total_income_line_2c, total_expenses_line_18).
    """
    prefix = f"f8825_prop_{slot}_"
    gross_rents = irs_round(prop.gross_rents)
    other_income = irs_round(prop.other_income)
    total_income = gross_rents + other_income

    expenses = {
        f"{prefix}{attr}": irs_round(getattr(prop, attr))
        for attr in _EXPENSE_ATTRS
    }
    total_expenses = sum(expenses.values())
    net_income = total_income - total_expenses

    out: dict = {
        f"{prefix}address": prop.address,
        f"{prefix}property_type": str(prop.property_type),
        f"{prefix}fair_rental_days": prop.fair_rental_days,
        f"{prefix}personal_use_days": prop.personal_use_days,
        f"{prefix}gross_rents": gross_rents,
        f"{prefix}other_income": other_income,
        f"{prefix}total_income": total_income,
        **expenses,
        f"{prefix}total_expenses": total_expenses,
        f"{prefix}net_income": net_income,
    }
    if prop.other_info_code is not None:
        out[f"{prefix}other_info_code"] = prop.other_info_code.upper()
    # Page 2 properties (E-H) have fillable letter-label cells in both Line 1
    # and the Lines 2-19 column header; emit the slot letter so both print.
    if slot in ("e", "f", "g", "h"):
        out[f"{prefix}label"] = slot.upper()
        out[f"{prefix}col_header"] = slot.upper()
    return out, total_income, total_expenses


def compute(r: SCorpReturn, year: int = years.FORM_8825_MIN_YEAR) -> dict:
    """Compute Form 8825 lines for an S corporation return.

    Returns an empty dict when `r.rental_real_estate` is None.
    """
    data = r.rental_real_estate
    if data is None:
        return {}
    validate_form_8825(data, year)

    out: dict = {}
    total_income = 0
    total_expenses = 0
    for slot, prop in zip(PROPERTY_SLOTS, data.properties):
        prop_out, prop_inc, prop_exp = _compute_property(slot, prop)
        out.update(prop_out)
        total_income += prop_inc
        total_expenses += prop_exp

    line_21 = irs_round(data.net_gain_loss_4797)
    line_22a = irs_round(data.passthrough_net_rental)
    line_23 = total_income - total_expenses + line_21 + line_22a

    out.update({
        "f8825_total_rental_income": total_income,
        "f8825_total_rental_expenses": total_expenses,
        "f8825_net_gain_loss_4797": line_21,
        "f8825_passthrough_net_rental": line_22a,
        "f8825_net_rental_real_estate": line_23,
    })
    return out
