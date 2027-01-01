"""PDF field mapping for IRS Form 8582 (Passive Activity Loss Limitations).

Read by eye from a render of each blank with every field filled with its own
name (2021, 2024, 2025). 2022 and 2023 have 2021's field names and positions,
except that 2023's line 3 sits a row lower, under one more row of words.
The fields are numbered alike every year. 2024 leaves out the leading zeros,
and 2025 names the tables "Part4" instead of "PartIV".

Parts VII to IX divide a loss that is not allowed. tenforty refuses such a
return, so they are never filled and are not mapped.
"""

from tenforty.mappings.registry import PdfFormMapping

_P1 = "topmostSubform[0].Page1[0]"
_P2 = "topmostSubform[0].Page2[0]"


def _list_cells(key: str, table: str, page: int, first: int,
                columns: tuple[str | None, ...], digits: int) -> dict[str, str]:
    """A list of five activities, its cells numbered along each row. A column
    of None is not mapped."""
    return {
        f"{key}_{row}_{column}": (
            f"{table}.Row{row}[0]"
            f".f{page}_{first + len(columns) * (row - 1) + n:0{digits}}[0]")
        for row in range(1, 6)
        for n, column in enumerate(columns) if column}


# Parts IV and V. Column (c), prior-year loss, is unmapped: a return with one
# is refused. So are the shaded totals of columns (d) and (e).
_GROUP_COLUMNS = ("name", "income", "loss", None, "overall_gain",
                  "overall_loss")

_PAGE_1_LINES = (
    "taxpayer_name",
    "taxpayer_ssn",
    "f8582_line_1a_activities_with_income",
    "f8582_line_1b_activities_with_loss",
    "f8582_line_1c_prior_year_unallowed_loss",
    "f8582_line_1d_combine",
    "f8582_other_income",                       # 2a
    "f8582_other_loss",                         # 2b
    "f8582_other_prior_year_unallowed_loss",    # 2c
    "f8582_other_combine",                      # 2d
    "f8582_overall_gain_or_loss",               # 3
    "f8582_loss_for_allowance",                 # 4
    "f8582_allowance_income_ceiling",           # 5
    "f8582_modified_agi",                       # 6
    "f8582_income_below_ceiling",               # 7
    "f8582_allowance_limit",                    # 8
    "f8582_special_allowance_printed",          # 9
    "f8582_total_income",                       # 10
    "f8582_line_11_allowed_loss",
)


def _fields(tables: tuple[str, str, str], digits: int = 2) -> dict:
    """One year's mapping. ``tables`` names the lists of Parts IV, V and VI."""
    part_iv, part_v, part_vi = (
        f"{page}.Table_{name}[0]"
        for page, name in zip((_P1, _P2, _P2), tables))
    return {
        "scalars": {
            **{key: f"{_P1}.f1_{n:0{digits}}[0]"
               for n, key in enumerate(_PAGE_1_LINES, 1)},
            **_list_cells("rental", part_iv, 1, 20, _GROUP_COLUMNS, digits),
            "rental_total_income": f"{part_iv}.Row6[0].f1_50[0]",
            "rental_total_loss": f"{part_iv}.Row6[0].f1_51[0]",
            "rental_total_prior_loss": f"{part_iv}.Row6[0].f1_52[0]",
            **_list_cells("other", part_v, 2, 1, _GROUP_COLUMNS, digits),
            "other_total_income": f"{part_v}.Total[0].f2_31[0]",
            "other_total_loss": f"{part_v}.Total[0].f2_32[0]",
            "other_total_prior_loss": f"{part_v}.Total[0].f2_33[0]",
            **_list_cells("allowance", part_vi, 2, 36, (
                "name", "reported_on", "loss", "ratio", "share", "remaining"),
                digits),
            "allowance_total_loss": f"{_P2}.f2_66[0]",
            "allowance_total_share": f"{_P2}.f2_68[0]",
            "allowance_total_remaining": f"{_P2}.f2_69[0]",
        },
        "repeaters": {},
    }


_ROMAN = ("PartIV", "PartV", "PartVI")
_FIELDS_2021 = _fields(_ROMAN)


class PdfF8582(PdfFormMapping[dict]):
    _FORM_NAME = "Form 8582"

    _MAPPINGS: dict[int, dict] = {
        2021: _FIELDS_2021,
        2022: _FIELDS_2021,
        2023: _FIELDS_2021,
        2024: _fields(_ROMAN, digits=1),
        2025: _fields(("Part4", "Part5", "Part6")),
    }
