"""Protocol Builder prompt rendering, context assembly and part instructions."""

from __future__ import annotations

from app.protocols.constants import framework_parts, resource_plan_parts
from app.protocols.prompts import build_system_context, part_instruction, render_template

CAUSES_HEADER = "=== ATTACHED DOCUMENT: Causes (Pathways into Addiction) ==="
CONDITIONS_HEADER = (
    "=== ATTACHED DOCUMENT: Conditions (An actionable rehabilitation framework — the original list) ==="
)


def test_render_replaces_all_placeholders():
    template = "Adapt the list to {{addiction}}. Every item must fit {{addiction}} patients."
    assert render_template(template, "Opioids") == (
        "Adapt the list to Opioids. Every item must fit Opioids patients."
    )


def test_render_tolerates_spaces_in_placeholder():
    template = "For {{ addiction }} and {{addiction  }} and {{  addiction}}; keep {{other}} and {x}."
    assert render_template(template, "Gambling") == (
        "For Gambling and Gambling and Gambling; keep {{other}} and {x}."
    )


def test_render_keeps_backslashes_in_addiction_name_literal():
    assert render_template("{{addiction}}", r"A\1 B") == r"A\1 B"


def _context(**overrides) -> str:
    kwargs = dict(
        rendered_prompt="PROMPT TEXT FOR OPIOIDS",
        causes="CAUSES BODY",
        conditions="CONDITIONS BODY",
        example="EXAMPLE BODY",
        example_label="Alcohol use disorder framework",
        approved_framework=None,
        rules=[],
        extra_files=[],
        addiction="Opioids",
    )
    kwargs.update(overrides)
    return build_system_context(**kwargs)


def test_context_sections_in_order_and_optional_ones_omitted():
    full = _context(
        approved_framework="APPROVED FRAMEWORK BODY",
        rules=["Always cite the item number.", "Use British spelling."],
        extra_files=[("Notes about Opioids", "NOTES BODY"), ("Clinic memo", "MEMO BODY")],
    )
    headers = [
        CAUSES_HEADER,
        CONDITIONS_HEADER,
        "=== APPROVED Opioids FRAMEWORK (use its exact problem list, names and numbering) ===",
        "=== EXAMPLE OF THE EXPECTED OUTPUT: Alcohol use disorder framework — follow its structure, "
        "labels and level of detail; do not copy alcohol-specific content ===",
        "=== RULES FROM CHAFIC (always apply) ===",
        "=== EXTRA FILE: Notes about Opioids ===",
        "=== EXTRA FILE: Clinic memo ===",
    ]
    positions = [full.index(header) for header in headers]
    assert positions == sorted(positions)
    assert full.index("PROMPT TEXT FOR OPIOIDS") < positions[0]
    assert "1. Always cite the item number." in full
    assert "2. Use British spelling." in full
    for body in ("CAUSES BODY", "CONDITIONS BODY", "APPROVED FRAMEWORK BODY", "EXAMPLE BODY", "MEMO BODY"):
        assert body in full

    minimal = _context()
    assert "APPROVED" not in minimal
    assert "RULES FROM CHAFIC" not in minimal
    assert "EXTRA FILE" not in minimal
    assert minimal.index(CAUSES_HEADER) < minimal.index(CONDITIONS_HEADER) < minimal.index(
        "=== EXAMPLE OF THE EXPECTED OUTPUT:"
    )


def test_part_instruction_lists_expected_ids_and_next_added_index():
    cat02 = next(p for p in framework_parts() if p.key == "cat02")
    expected = [str(i) for i in range(13, 20)]
    text = part_instruction(
        "framework", cat02, expected_ids=expected, next_added_index=3, addiction="Opioids"
    )
    for item_id in expected:
        assert item_id in text
    assert "13, 14, 15, 16, 17, 18, 19" in text
    assert "A3" in text
    assert "| <ID> — <Label>" in text
    assert cat02.title in text
    assert "Opioids" in text

    coverage = next(p for p in resource_plan_parts() if p.key == "coverage02")
    plan_text = part_instruction(
        "resource_plan", coverage, expected_ids=["13", "14", "A3"], next_added_index=1, addiction="Opioids"
    )
    assert "13, 14, A3" in plan_text
    assert "| <ID>. " in plan_text

    intro = framework_parts()[0]
    intro_text = part_instruction("framework", intro, expected_ids=[], next_added_index=1, addiction="Opioids")
    assert "only" in intro_text.lower()
