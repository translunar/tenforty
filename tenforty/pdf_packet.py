"""Assemble emitted form PDFs into combined per-filing packets.

A return run emits many loose form PDFs, keyed by form name in the
``emitted`` dict the orchestrator returns. For filing and review those forms
belong together as packets — one combined PDF per logical filing, ordered the
way the IRS / FTB expect (attachment sequence).

This module is pure file assembly: it consumes the ``emitted`` form-key → Path
mapping and concatenates member PDFs with pypdf. It performs no tax compute.

Four packets are defined:
- ``federal_individual`` — Form 1040 + its schedules/forms (attachment order).
- ``federal_corporate`` — Form 1120-S + one Schedule K-1 per shareholder + one
  §199A Statement A per shareholder + the Other Deductions statement
  (when itemized). An 1120-S is a separate filing from the
  1040, so it is never folded into the individual packet.
- ``california_corporate`` — CA Form 100S + one Schedule K-1 (100S) per
  shareholder (FTB order: 100S first, each K-1 behind it).
- ``california`` — Form 540 + Schedule CA (540) + Schedule D (540) when the
  return requires it (emitted only when CA capital gains differ from federal)
  + FTB 3532 on a head-of-household return.

Two design choices keep this robust as forms/shareholders are added:
- **Key-family membership.** A member is either an exact emitted-key
  (``sch_d``) or a family (``1120s_k1`` matching ``1120s_k1_<int>`` keys,
  sorted *numerically* by suffix so ``_10`` follows ``_2``).
- **Partition invariant.** Every emitted key must be claimed by exactly one
  packet or be the explicit standalone exception (Form 4868, an extension
  request — a separate filing, not part of any return). ``classify_key``
  backs a test that fails loudly when a new form is left unplaced, rather than
  letting it silently vanish from every packet.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pypdf
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from tenforty.models import SourceDocument


@dataclass(frozen=True)
class PacketMember:
    """One ordered slot in a packet.

    ``key`` is an exact emitted-key by default. When ``family`` is True it is
    a prefix matching ``<key>_<int>`` emitted-keys, contributed in ascending
    numeric order of the integer suffix.

    When ``copies`` is True the slot holds a form emitted once per activity:
    it matches the exact ``key`` (the lone copy of a return with one) and
    every ``<key>_<slug>_<int>`` key (one per activity, named by its recon
    key: ``f4562_rental_0``, ``f4562_sch_c_1``), contributed in ``(slug,
    int)`` order -- rentals before businesses, each numerically.
    """

    key: str
    family: bool = False
    copies: bool = False


@dataclass(frozen=True)
class Packet:
    """A logical filing assembled from member forms, in declaration order."""

    name: str
    filename_template: str  # e.g. "f1040_{year}_complete.pdf"
    members: tuple[PacketMember, ...] = field(default_factory=tuple)


# Federal individual — members in IRS attachment-sequence order:
#   1040 (main), Sch 1 (01) followed by its line 8z statement (when two or
#   more Form 1099-G types), Sch 2 (02), Sch A (07), Sch B (08), Sch C (09,
#   one per business), Sch D (12), Form 8949 (12A), Sch E (13), Sch SE (17),
#   Form 8995 (55), Form 8959 (71), Form 8962 (73),
#   Form 4562 (179, one copy per activity that needs one), Form 3115 (315)
#   followed by its Schedule E statement, Form 8582 (858).
# Checked against the numbers the forms print:
# tests/test_amendment_packet_order.py.
FEDERAL_INDIVIDUAL = Packet(
    name="federal_individual",
    filename_template="f1040_{year}_complete.pdf",
    members=(
        PacketMember("1040"),
        PacketMember("sch_1"),
        PacketMember("sch_1_8z_stmt"),
        PacketMember("sch_2"),
        PacketMember("sch_a"),
        PacketMember("sch_b"),
        PacketMember("sch_c", family=True),
        PacketMember("sch_d"),
        PacketMember("f8949"),
        PacketMember("sch_e"),
        PacketMember("sch_se"),
        PacketMember("f8995"),
        PacketMember("8959"),
        PacketMember("8962"),
        PacketMember("f4562", copies=True),
        PacketMember("f3115"),
        PacketMember("f3115_asset_stmt"),
        PacketMember("f8582"),
    ),
)

# Federal corporate — the 1120-S main form followed by every shareholder's
# Schedule K-1, followed by every shareholder's §199A Statement A (filed
# together as the corporate return).
FEDERAL_CORPORATE = Packet(
    name="federal_corporate",
    filename_template="f1120s_{year}_complete.pdf",
    members=(
        PacketMember("1120s"),
        PacketMember("1120s_k1", family=True),
        PacketMember("1120s_k1_qbi_stmt", family=True),
        PacketMember("1120s_other_deductions_stmt"),
    ),
)

# California — Form 540 followed by its supporting schedules (FTB order).
# Schedule D (540) is emitted only when required, so it is often absent.
CALIFORNIA = Packet(
    name="california",
    filename_template="f540_{year}_complete.pdf",
    members=(
        PacketMember("f540"),
        PacketMember("sch_ca"),
        PacketMember("sch_ca_line_21_stmt"),
        PacketMember("sch_ca_line_27_stmt"),
        PacketMember("sch_d_540"),
        # FTB 3532, head-of-household returns only. The 540 booklet's
        # assembly graphic groups "Supporting California Schedules" after
        # the 540 without ordering them (2025 booklet p. 23), so last-in-group
        # is a decision, not a source fact (FTB 3532 spec §6.5).
        PacketMember("ftb3532"),
        # The federal Schedule A of a filer who itemizes for California only.
        PacketMember("sch_a_for_ca"),
    ),
)

# California corporate — Form 100S followed by every shareholder's
# Schedule K-1 (100S). Valid for every CA S-corp year (years.CA_SCORP_YEARS);
# the year enters only through the filename template.
CALIFORNIA_CORPORATE = Packet(
    name="california_corporate",
    filename_template="f100s_{year}_complete.pdf",
    members=(
        PacketMember("f100s"),
        PacketMember("f100s_k1", family=True),
        PacketMember("f100s_other_deductions_stmt"),
    ),
)

PACKETS: tuple[Packet, ...] = (
    FEDERAL_INDIVIDUAL, FEDERAL_CORPORATE, CALIFORNIA, CALIFORNIA_CORPORATE)

# Emitted keys that belong to no packet — separate filings or non-return
# artifacts. Form 4868 (extension request) is filed on its own, so it stays a
# standalone loose PDF rather than being folded into the 1040 packet.
# The Form 3115 duplicate copy (form + statement) is likewise its own filing:
# it is signed and sent to the IRS separately from the return that carries
# the original.
# The depreciation audit workbook (an xlsx, tenforty/audit/) is review matter
# for the filer: it is kept beside the forms and is never a packet member.
STANDALONE_KEYS: frozenset[str] = frozenset(
    {"4868", "f3115_duplicate_copy", "depreciation_audit"})

# Source documents (the taxpayer's real issued PDFs — W-2 Copy B today)
# splice in immediately after the main form's pages, mirroring the
# "Attach Form(s) W-2 here" staple point on 1040 page 1. Within the block,
# kinds appear in this fixed order; within a kind, declaration order.
SOURCE_DOCUMENT_KIND_ORDER: tuple[str, ...] = ("w2",)


def _source_docs_for(
    packet: Packet, source_documents: Sequence[SourceDocument]
) -> list[SourceDocument]:
    """Documents routed to ``packet``, kind-ordered then declaration-ordered."""
    routed = [d for d in source_documents if packet.name in d.packets]
    return sorted(
        routed, key=lambda d: SOURCE_DOCUMENT_KIND_ORDER.index(d.kind))


def _family_pattern(prefix: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(prefix)}_(\d+)$")


def _copies_pattern(prefix: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(prefix)}_([a-z_]+)_(\d+)$")


def _slot_position(member: PacketMember, key: str) -> tuple[str, int] | None:
    """Where ``key`` sorts within ``member``'s slot, or None when the member
    does not claim it. An exact key sorts first."""
    if key == member.key and not member.family:
        return ("", -1)
    if member.family:
        m = _family_pattern(member.key).match(key)
        return ("", int(m.group(1))) if m else None
    if member.copies:
        m = _copies_pattern(member.key).match(key)
        return (m.group(1), int(m.group(2))) if m else None
    return None


def ordered_members(emitted: dict[str, Path], packet: Packet) -> list[Path]:
    """Return the paths in ``emitted`` belonging to ``packet``, in packet order.

    Exact members contribute their path when present; family members
    contribute every matching ``<prefix>_<int>`` path, numerically sorted by
    the integer suffix; per-activity copies contribute every matching path
    in ``(slug, int)`` order. Absent members are skipped.
    """
    paths: list[Path] = []
    for member in packet.members:
        matches = [
            (position, path) for key, path in emitted.items()
            if (position := _slot_position(member, key)) is not None]
        paths.extend(
            path for _, path in sorted(matches, key=lambda match: match[0]))
    return paths


def classify_key(key: str) -> str | None:
    """Return which packet claims ``key``.

    Returns the packet name, ``"standalone"`` for a standalone-exception key
    (`STANDALONE_KEYS`: Form 4868, the Form 3115 duplicate copy, the
    depreciation audit workbook), or ``None`` when no packet or exception claims it — a
    partition gap that the invariant test surfaces.
    """
    if key in STANDALONE_KEYS:
        return "standalone"
    for packet in PACKETS:
        for member in packet.members:
            if _slot_position(member, key) is not None:
                return packet.name
    return None


def _optional_content_state(ocp) -> tuple[list, list]:
    """(ON, OFF) lists of a source's /OCProperties default configuration, with
    /BaseState applied: under /BaseState /OFF every group not listed /ON is
    off. (/Unchanged is not valid in the default configuration; it reads as
    the /ON default.)"""
    default = ocp.get("/D", DictionaryObject())
    groups = list(ocp.get("/OCGs", ArrayObject()))
    on = list(default.get("/ON", ArrayObject()))
    off = list(default.get("/OFF", ArrayObject()))
    if default.get("/BaseState") == "/OFF":
        listed_on = {ref.idnum for ref in on}
        off = [ref for ref in groups if ref.idnum not in listed_on]
    return on, off


def assemble_packet(paths: list[Path], output_path: Path) -> Path:
    """Concatenate ``paths`` (in order) into a single PDF at ``output_path``.

    Optional content survives the merge. ``PdfWriter.append`` copies pages
    (and the optional-content groups their content references) but not the
    catalog's /OCProperties, and a viewer or printer with no /OCProperties
    shows every layer -- including ones a template ships hidden (the 2021
    FTB 3532's "Keep this form for your records - DO NOT MAIL TO FTB"
    banner, layer "CalFile turn on"). Each source's /OCProperties is cloned
    into the writer after its pages, which maps its groups onto the copies
    the pages already use, and the packet's /OCProperties is the union: every
    group, each in its source's default ON/OFF state. A source using /AS
    (usage-driven auto state) or /Configs (alternate configurations) refuses:
    the merged default configuration cannot carry them, and dropping them
    silently could change what prints. /Intent and /ListMode are dropped;
    they do not affect what a viewer or printer shows."""
    writer = pypdf.PdfWriter()
    groups, on, off, order, rb_groups, locked = [], [], [], [], [], []
    for path in paths:
        reader = pypdf.PdfReader(str(path))
        writer.append(reader)
        root = reader.trailer["/Root"]
        if "/OCProperties" not in root:
            continue
        # Same reader object as the append: clone() resolves through the
        # writer's per-reader translation table, so already-copied groups are
        # reused, not duplicated.
        ocp = root.raw_get("/OCProperties").clone(writer).get_object()
        default = ocp.get("/D", DictionaryObject())
        for feature, holder in (("/AS", default), ("/Configs", ocp)):
            if feature in holder:
                raise NotImplementedError(
                    f"{path}: its optional-content properties use {feature} "
                    "(" + ("usage-driven auto state" if feature == "/AS"
                           else "alternate configurations")
                    + "), which packet assembly cannot merge; assembling "
                    "without it could change which layers print. Assemble "
                    "this packet by hand.")
        groups.extend(ocp.get("/OCGs", ArrayObject()))
        source_on, source_off = _optional_content_state(ocp)
        on.extend(source_on)
        off.extend(source_off)
        order.extend(default.get("/Order", ArrayObject()))
        rb_groups.extend(default.get("/RBGroups", ArrayObject()))
        locked.extend(default.get("/Locked", ArrayObject()))
    if groups:
        default = DictionaryObject({
            NameObject("/BaseState"): NameObject("/ON"),
            NameObject("/ON"): ArrayObject(on),
            NameObject("/OFF"): ArrayObject(off),
            NameObject("/Order"): ArrayObject(order),
            NameObject("/RBGroups"): ArrayObject(rb_groups),
        })
        if locked:
            default[NameObject("/Locked")] = ArrayObject(locked)
        writer.root_object[NameObject("/OCProperties")] = DictionaryObject({
            NameObject("/OCGs"): ArrayObject(groups),
            NameObject("/D"): default,
        })
    with open(output_path, "wb") as f:
        writer.write(f)
    writer.close()
    return output_path


def assemble_all(
    emitted: dict[str, Path],
    output_dir: Path,
    year: int,
    source_documents: Sequence[SourceDocument] = (),
) -> dict[str, Path]:
    """Assemble every packet that has at least one member present in ``emitted``.

    ``source_documents`` are spliced in immediately after the packet's main
    form (its first declared member) when that form is present, else at the
    front. Documents never create a packet on their own — a packet with no
    emitted members is skipped even if documents route to it.

    Returns ``{packet_name: combined_pdf_path}``. Packets with no present
    members are skipped (e.g. ``federal_corporate`` for a return with no
    S-corp).
    """
    combined: dict[str, Path] = {}
    for packet in PACKETS:
        paths = ordered_members(emitted, packet)
        if not paths:
            continue
        docs = _source_docs_for(packet, source_documents)
        if docs:
            insert_at = 1 if packet.members[0].key in emitted else 0
            paths = (paths[:insert_at]
                     + [d.path for d in docs]
                     + paths[insert_at:])
        output_path = output_dir / packet.filename_template.format(year=year)
        assemble_packet(paths, output_path)
        combined[packet.name] = output_path
    return combined
