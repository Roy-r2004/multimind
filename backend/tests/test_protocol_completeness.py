"""Protocol Builder completeness checks: item IDs and labels found in generated markdown."""

from __future__ import annotations

from pathlib import Path

from app.protocols.completeness import extract_framework_ids, extract_register_ids, missing
from app.protocols.constants import BASE_CATEGORIES, framework_parts, resource_plan_parts

SEED_DIR = Path(__file__).resolve().parents[1] / "app" / "protocols" / "seed"


def test_extracts_ids_and_labels_from_alcohol_framework():
    markdown = (SEED_DIR / "alcohol_framework.md").read_text(encoding="utf-8")
    found = extract_framework_ids(markdown)
    for number in range(1, 126):
        assert str(number) in found, f"base item {number} not found"
    for number in range(1, 11):
        assert f"A{number}" in found, f"added item A{number} not found"
    assert set(found.values()) <= {"Unchanged", "Modified", "Added", "Removed"}
    assert found["A1"] == "Added"


def test_label_variants_dash_and_case():
    markdown = "\n".join(
        [
            "| 1 — Unchanged | Condition | Why |",
            "| 2 – modified for opioids | Condition | Why |",
            "|3-ADDED| Condition | Why |",
            "|  a4 —  Removed (no withdrawal) | Condition | Why |",
            "| 5 — Kept | not a known label |",
            "Text mentioning | 6 — Unchanged mid-line is not a row",
            "| Item | Label |",
        ]
    )
    assert extract_framework_ids(markdown) == {
        "1": "Unchanged",
        "2": "Modified",
        "3": "Added",
        "A4": "Removed",
    }


def test_extracts_register_ids_from_alcohol_plan():
    markdown = (SEED_DIR / "alcohol_resource_plan.md").read_text(encoding="utf-8")
    found = extract_register_ids(markdown)
    assert "1" in found
    assert "A10" in found


def test_register_ids_require_dot_and_space():
    markdown = "| 1. Drinking | x |\n| A2. Added | y |\n| 3 | no dot |\n|4.5 | decimal |\n| 07. Padded | z |"
    assert extract_register_ids(markdown) == {"1", "A2", "7"}


def test_missing_sorted_numeric_then_A():
    expected = ["A10", "2", "A2", "10", "1", "100", "A1"]
    assert missing(expected, ["1"]) == ["2", "10", "100", "A1", "A2", "A10"]
    assert missing(["1", "2"], {"1", "2", "3"}) == []


def test_framework_parts_cover_1_to_125_without_gaps():
    parts = framework_parts()
    assert [p.key for p in parts] == ["intro", *[f"cat{n:02d}" for n in range(1, 14)], "closing"]
    assert [p.key for p in resource_plan_parts()] == [
        "scope_inventory",
        *[f"coverage{n:02d}" for n in range(1, 14)],
        "closing",
    ]
    assert [p.category for p in parts[1:-1]] == list(range(1, 14))
    assert parts[0].category is None and parts[-1].category is None

    covered: list[int] = []
    for number, _title, first, last in BASE_CATEGORIES:
        assert first <= last
        covered.extend(range(first, last + 1))
    assert covered == list(range(1, 126))
    assert [c[0] for c in BASE_CATEGORIES] == list(range(1, 14))
