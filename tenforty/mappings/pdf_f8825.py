"""PDF field mapping for IRS Form 8825 (Rev. December 2025).

Flat 1:1 compute-key -> AcroForm field path, REVISION-keyed for tax years
2025+ (IRS Form 8825 instructions require Rev. November 2018 for tax years
beginning in 2018-2024; earlier years fail closed via
`years.FORM_8825_MIN_YEAR`).

Every path below is certified directly from `pdfs/federal/revision_keyed/f8825.pdf`
(321 fields, 221 widgets across pages 1-2; probe PDF committed at
`pdfs/federal/revision_keyed/f8825.probe.pdf`).

IRS template quirk (verified by probe): on Page 1 `Table_Lines2-17[0].Line14[0]`
(Depreciation), column A is named `f1_99[0]` (NOT `f1_79[0]`), while columns
B-D are `f1_80[0]`..`f1_82[0]`. (`Line19[0].f1_99[0]` is a separate field under
a different parent.) Page 2 `Line14[0]` has normal sequential names `f2_85..f2_88`.
"""

from tenforty.mappings.registry import PdfFormMapping

_P1 = "topmostSubform[0].Page1[0]."
_P2 = "topmostSubform[0].Page2[0]."

# Page 1 Line 1 table (properties A-D): RowA..RowD, Col_a..Col_e.
_P1_LINE1_ROWS: tuple[tuple[str, str, int], ...] = (
    ("a", "RowA", 3),
    ("b", "RowB", 8),
    ("c", "RowC", 13),
    ("d", "RowD", 18),
)

# Page 2 Line 1 table (properties E-H): Row1..Row4 with leading letter box + Col_a..Col_e.
_P2_LINE1_ROWS: tuple[tuple[str, str, int], ...] = (
    ("e", "Row1", 1),
    ("f", "Row2", 7),
    ("g", "Row3", 13),
    ("h", "Row4", 19),
)

# Page 1 Lines 2a-19 (properties A-D): (key_suffix, table_row, (col_a, col_b, col_c, col_d)).
# Note Line14 column A is f1_99[0] in the IRS Rev. Dec 2025 template.
_P1_AMOUNT_ROWS: tuple[tuple[str, str, tuple[str, str, str, str]], ...] = (
    ("gross_rents",              "Line2a", ("f1_23[0]", "f1_24[0]", "f1_25[0]", "f1_26[0]")),
    ("other_income",             "Line2b", ("f1_27[0]", "f1_28[0]", "f1_29[0]", "f1_30[0]")),
    ("total_income",             "Line2c", ("f1_31[0]", "f1_32[0]", "f1_33[0]", "f1_34[0]")),
    ("advertising",              "Line3",  ("f1_35[0]", "f1_36[0]", "f1_37[0]", "f1_38[0]")),
    ("auto_and_travel",          "Line4",  ("f1_39[0]", "f1_40[0]", "f1_41[0]", "f1_42[0]")),
    ("cleaning_and_maintenance", "Line5",  ("f1_43[0]", "f1_44[0]", "f1_45[0]", "f1_46[0]")),
    ("commissions",              "Line6",  ("f1_47[0]", "f1_48[0]", "f1_49[0]", "f1_50[0]")),
    ("insurance",                "Line7",  ("f1_51[0]", "f1_52[0]", "f1_53[0]", "f1_54[0]")),
    ("interest",                 "Line8",  ("f1_55[0]", "f1_56[0]", "f1_57[0]", "f1_58[0]")),
    ("legal_and_professional",   "Line9",  ("f1_59[0]", "f1_60[0]", "f1_61[0]", "f1_62[0]")),
    ("taxes",                    "Line10", ("f1_63[0]", "f1_64[0]", "f1_65[0]", "f1_66[0]")),
    ("repairs",                  "Line11", ("f1_67[0]", "f1_68[0]", "f1_69[0]", "f1_70[0]")),
    ("utilities",                "Line12", ("f1_71[0]", "f1_72[0]", "f1_73[0]", "f1_74[0]")),
    ("wages_and_salaries",       "Line13", ("f1_75[0]", "f1_76[0]", "f1_77[0]", "f1_78[0]")),
    ("depreciation",             "Line14", ("f1_99[0]", "f1_80[0]", "f1_81[0]", "f1_82[0]")),
    ("other_expenses",           "Line17", ("f1_91[0]", "f1_92[0]", "f1_93[0]", "f1_94[0]")),
    ("total_expenses",           "Line18", ("f1_95[0]", "f1_96[0]", "f1_97[0]", "f1_98[0]")),
    ("net_income",               "Line19", ("f1_99[0]", "f1_100[0]", "f1_101[0]", "f1_102[0]")),
)

# Page 2 Lines 2a-19 (properties E-H): sequential 4-column stride starting at f2_29.
_P2_AMOUNT_ROWS: tuple[tuple[str, str, int], ...] = (
    ("gross_rents",              "Line2a", 29),
    ("other_income",             "Line2b", 33),
    ("total_income",             "Line2c", 37),
    ("advertising",              "Line3",  41),
    ("auto_and_travel",          "Line4",  45),
    ("cleaning_and_maintenance", "Line5",  49),
    ("commissions",              "Line6",  53),
    ("insurance",                "Line7",  57),
    ("interest",                 "Line8",  61),
    ("legal_and_professional",   "Line9",  65),
    ("taxes",                    "Line10", 69),
    ("repairs",                  "Line11", 73),
    ("utilities",                "Line12", 77),
    ("wages_and_salaries",       "Line13", 81),
    ("depreciation",             "Line14", 85),
    ("other_expenses",           "Line17", 97),
    ("total_expenses",           "Line18", 101),
    ("net_income",               "Line19", 105),
)


def _build_mapping() -> dict[str, str]:
    m: dict[str, str] = {
        "f8825_entity_name": _P1 + "f1_1[0]",
        "f8825_entity_ein":  _P1 + "f1_2[0]",
        # Page 1 entity-level summary lines 20a, 20b, 21, 22a, 23.
        "f8825_total_rental_income":    _P1 + "f1_103[0]",  # Line 20a
        "f8825_total_rental_expenses":  _P1 + "f1_104[0]",  # Line 20b
        "f8825_net_gain_loss_4797":     _P1 + "f1_105[0]",  # Line 21
        "f8825_passthrough_net_rental": _P1 + "f1_106[0]",  # Line 22a
        "f8825_net_rental_real_estate": _P1 + "f1_113[0]",  # Line 23 -> Sch K L2
    }

    for slot, row, base in _P1_LINE1_ROWS:
        pfx = f"f8825_prop_{slot}_"
        t = f"{_P1}Table_Line1[0].{row}[0]."
        m[f"{pfx}address"]           = f"{t}Col_a[0].f1_{base}[0]"
        m[f"{pfx}property_type"]     = f"{t}Col_b[0].f1_{base + 1}[0]"
        m[f"{pfx}other_info_code"]   = f"{t}Col_c[0].f1_{base + 2}[0]"
        m[f"{pfx}fair_rental_days"]  = f"{t}Col_d[0].f1_{base + 3}[0]"
        m[f"{pfx}personal_use_days"] = f"{t}Col_e[0].f1_{base + 4}[0]"

    p1_slots = ("a", "b", "c", "d")
    for suffix, line_node, leaves in _P1_AMOUNT_ROWS:
        for slot, leaf in zip(p1_slots, leaves):
            m[f"f8825_prop_{slot}_{suffix}"] = (
                f"{_P1}Table_Lines2-17[0].{line_node}[0].{leaf}"
            )

    p2_slots = ("e", "f", "g", "h")
    for idx, (slot, row, base) in enumerate(_P2_LINE1_ROWS):
        pfx = f"f8825_prop_{slot}_"
        t = f"{_P2}Table_Line1[0].{row}[0]."
        m[f"{pfx}label"]             = f"{t}f2_{base}[0]"
        m[f"{pfx}address"]           = f"{t}Col_a[0].f2_{base + 1}[0]"
        m[f"{pfx}property_type"]     = f"{t}Col_b[0].f2_{base + 2}[0]"
        m[f"{pfx}other_info_code"]   = f"{t}Col_c[0].f2_{base + 3}[0]"
        m[f"{pfx}fair_rental_days"]  = f"{t}Col_d[0].f2_{base + 4}[0]"
        m[f"{pfx}personal_use_days"] = f"{t}Col_e[0].f2_{base + 5}[0]"
        m[f"{pfx}col_header"]        = (
            f"{_P2}Table_Lines2-17[0].HeaderRow[0].f2_{25 + idx}[0]"
        )

    for suffix, line_node, base in _P2_AMOUNT_ROWS:
        for idx, slot in enumerate(p2_slots):
            m[f"f8825_prop_{slot}_{suffix}"] = (
                f"{_P2}Table_Lines2-17[0].{line_node}[0].f2_{base + idx}[0]"
            )

    return m


_MAPPING_REV_2025_12: dict[str, str] = _build_mapping()

# Unused detail expense/other-income/scope-out lines stay blank when zero
# (matching Form 1120-S's pro convention); gross rents, totals, and net lines
# continue to print even if 0.
_BLANK_WHEN_ZERO_SUFFIXES: tuple[str, ...] = (
    "other_income",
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
_BLANK_WHEN_ZERO_REV_2025_12: frozenset[str] = frozenset({
    *(
        f"f8825_prop_{slot}_{suffix}"
        for slot in ("a", "b", "c", "d", "e", "f", "g", "h")
        for suffix in _BLANK_WHEN_ZERO_SUFFIXES
    ),
    "f8825_net_gain_loss_4797",
    "f8825_passthrough_net_rental",
})


class PdfF8825(PdfFormMapping[dict[str, str]]):
    """PDF field mapping for Form 8825 (Rev. December 2025). Flat 1:1,
    REVISION-keyed."""

    _FORM_NAME = "Form 8825"
    _MAPPINGS: dict[str, dict[str, str]] = {
        "rev-2025-12": _MAPPING_REV_2025_12,
    }

    @classmethod
    def get_mapping(cls, revision: str) -> dict[str, str]:
        if revision not in cls._MAPPINGS:
            raise ValueError(
                f"No {cls._FORM_NAME} PDF mapping for revision {revision!r}")
        return cls._MAPPINGS[revision]

    @classmethod
    def get_blank_when_zero(cls, revision: str) -> frozenset[str]:
        """PDF cell paths of optional detail lines that stay blank when 0."""
        mapping = cls.get_mapping(revision)
        return frozenset(
            mapping[k] for k in _BLANK_WHEN_ZERO_REV_2025_12 if k in mapping
        )


def get_mapping(revision: str) -> dict[str, str]:
    """Module-level accessor, mirroring PdfF3115."""
    return PdfF8825.get_mapping(revision)
