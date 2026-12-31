"""Cross-reference id allocation and pointer resolution (ADR-0001).

The writer owns the document-local xref namespace. Ids are assigned
deterministically by record order (so output is stable and diffable);
records may pin a preferred id via ``xref_id``. Pointers are resolved by
object identity. ``VOID`` is the deliberate null pointer. A pinned id must
match ``[A-Z0-9_]+`` and must not be ``VOID`` (§1.3); :func:`validate` reports
any other. Pointers are never checked separately: each is written from the id
of the record it targets.
"""

from __future__ import annotations

import re

from .model import (
    VOID,
    Document,
    Family,
    Individual,
    Multimedia,
    Record,
    Repository,
    SharedNote,
    Source,
    Submitter,
    VoidPointer,
)

__all__ = ["VOID", "VoidPointer", "XrefError", "XrefTable", "build_xref_table", "xref_id_error"]

_XREF_ID_RE = re.compile(r"[A-Z0-9_]+")
# Any id that still makes one `@…@` token, the form the reader accepts.
_WRITABLE_ID_RE = re.compile(r"[^@\s]+")

# Record class → xref id prefix. Extended as record types are added.
_PREFIXES: list[tuple[type, str]] = [
    (Individual, "I"),
    (Family, "F"),
    (Source, "S"),
    (Repository, "R"),
    (Multimedia, "O"),
    (SharedNote, "N"),
    (Submitter, "U"),
]


class XrefError(ValueError):
    """Raised on invalid, duplicate, or unresolvable cross-reference ids."""


def xref_id_error(xref_id: str) -> str | None:
    """Why ``xref_id`` may not identify a record, or ``None`` if it may."""
    if _XREF_ID_RE.fullmatch(xref_id) and xref_id != "VOID":
        return None
    wire = f"@{xref_id}@"
    return f"invalid cross-reference id {wire!r}: use only A-Z, 0-9 and _ (VOID is reserved)"


def _is_writable(xref_id: str) -> bool:
    return xref_id != "VOID" and _WRITABLE_ID_RE.fullmatch(xref_id) is not None


def _prefix_for(record: Record) -> str:
    for cls, prefix in _PREFIXES:
        if isinstance(record, cls):
            return prefix
    raise XrefError(f"no xref prefix is defined for {type(record).__name__}")


class XrefTable:
    """A built mapping from record object identity to its `@xref@` id."""

    def __init__(self) -> None:
        self._ids: dict[int, str] = {}
        self._keep: list[Record] = []  # hold refs so id() can't be reused
        self._used: set[str] = set()

    def _register(self, record: Record, xref: str) -> None:
        if xref in self._used:
            raise XrefError(f"duplicate cross-reference id {xref}")
        self._used.add(xref)
        self._ids[id(record)] = xref
        self._keep.append(record)

    def of(self, record: Record) -> str:
        try:
            return self._ids[id(record)]
        except KeyError:
            raise XrefError(
                f"{type(record).__name__} is referenced but was not added to the Document's records"
            ) from None

    def resolve(self, ref: Record | VoidPointer) -> str:
        """Resolve a pointer target to its id, or `@VOID@` for the null pointer."""
        if isinstance(ref, VoidPointer):
            return "@VOID@"
        return self.of(ref)


def build_xref_table(document: Document, *, pinned: bool = True) -> XrefTable:
    """Assign ids to every record, honoring overrides and skipping collisions.

    A pinned id outside ``[A-Z0-9_]+`` is kept, because rejecting it is
    validation's job and lenient output keeps it. An id that would corrupt the
    line, or read as the null pointer, raises :class:`XrefError`. With
    ``pinned=False`` overrides are ignored and every id is minted.
    """
    table = XrefTable()
    for record in document.records:
        if pinned and record.xref_id is not None:
            if not _is_writable(record.xref_id):
                raise XrefError(xref_id_error(record.xref_id))
            table._register(record, f"@{record.xref_id}@")

    counters: dict[str, int] = {}
    for record in document.records:
        if id(record) in table._ids:
            continue
        prefix = _prefix_for(record)
        seq = counters.get(prefix, 0)
        candidate = f"@{prefix}{seq + 1}@"
        while candidate in table._used:
            seq += 1
            candidate = f"@{prefix}{seq + 1}@"
        counters[prefix] = seq + 1
        table._register(record, candidate)
    return table
