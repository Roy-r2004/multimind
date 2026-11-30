"""Completeness checks: which item IDs (1–125, A1, A2, …) a generated section contains.

Framework rows start ``| <ID> — <Label>`` with a label of Unchanged / Modified /
Added / Removed (anything after the label, e.g. "for AUD", is ignored). Resource-plan
register rows start ``| <ID>. ``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

FRAMEWORK_LABELS = ("Unchanged", "Modified", "Added", "Removed")

_FRAMEWORK_ROW = re.compile(
    r"^\|\s*(A?\d{1,3})\s*[—–-]\s*(Unchanged|Modified|Added|Removed)\b",
    re.MULTILINE | re.IGNORECASE,
)
_REGISTER_ROW = re.compile(r"^\|\s*(A?\d{1,3})\.\s", re.MULTILINE | re.IGNORECASE)


def normalize_id(raw: str) -> str:
    raw = raw.strip()
    if raw[:1] in ("A", "a"):
        return f"A{int(raw[1:])}"
    return str(int(raw))


def extract_framework_ids(markdown: str) -> dict[str, str]:
    """Item ID → label (title case) for every framework row in ``markdown``."""
    return {
        normalize_id(match.group(1)): match.group(2).title()
        for match in _FRAMEWORK_ROW.finditer(markdown or "")
    }


def extract_register_ids(markdown: str) -> set[str]:
    """Item IDs of every resource-plan register row in ``markdown``."""
    return {normalize_id(match.group(1)) for match in _REGISTER_ROW.finditer(markdown or "")}


def id_sort_key(item_id: str) -> tuple[int, int]:
    """Numeric order for base items, then added (A) items in numeric order."""
    if item_id[:1] == "A":
        return (1, int(item_id[1:]))
    return (0, int(item_id))


def sort_ids(ids: Iterable[str]) -> list[str]:
    return sorted(set(ids), key=id_sort_key)


def missing(expected: Iterable[str], found: Iterable[str]) -> list[str]:
    return sort_ids(set(expected) - set(found))


def max_added_index(ids: Iterable[str]) -> int:
    """Highest N among ``A<N>`` IDs (0 when there are none)."""
    return max((int(item_id[1:]) for item_id in ids if item_id[:1] == "A"), default=0)
