"""Prompt rendering, the shared system context, and per-part instructions.

Every call sends the full documents (no retrieval, no chunking): the rendered prompt,
the two fixed documents, the approved framework (resource plan only), the alcohol
example, Chafic's active rules and the addiction's extra files. Each call then asks
for exactly one part of the document, so long outputs are produced and checked part
by part.
"""

from __future__ import annotations

import re

from app.protocols.constants import KIND_FRAMEWORK, PartSpec

_PLACEHOLDER = re.compile(r"\{\{\s*addiction\s*\}\}")


def render_template(template: str, addiction: str) -> str:
    """Replace every ``{{addiction}}`` (spaces inside the braces allowed)."""
    return _PLACEHOLDER.sub(lambda _match: addiction, template)


def _section(header: str, body: str) -> str:
    return f"{header}\n{(body or '').strip()}"


def build_system_context(
    *,
    rendered_prompt: str,
    causes: str,
    conditions: str,
    example: str,
    example_label: str,
    approved_framework: str | None,
    rules: list[str],
    extra_files: list[tuple[str, str]],
    addiction: str,
) -> str:
    sections = [
        rendered_prompt.strip(),
        _section("=== ATTACHED DOCUMENT: Causes (Pathways into Addiction) ===", causes),
        _section(
            "=== ATTACHED DOCUMENT: Conditions (An actionable rehabilitation framework — the original list) ===",
            conditions,
        ),
    ]
    if approved_framework is not None:
        sections.append(
            _section(
                f"=== APPROVED {addiction} FRAMEWORK (use its exact problem list, names and numbering) ===",
                approved_framework,
            )
        )
    sections.append(
        _section(
            f"=== EXAMPLE OF THE EXPECTED OUTPUT: {example_label} — follow its structure, labels and "
            "level of detail; do not copy alcohol-specific content ===",
            example,
        )
    )
    cleaned_rules = [rule.strip() for rule in rules if rule and rule.strip()]
    if cleaned_rules:
        numbered = "\n".join(f"{index}. {rule}" for index, rule in enumerate(cleaned_rules, start=1))
        sections.append(_section("=== RULES FROM CHAFIC (always apply) ===", numbered))
    for title, content in extra_files:
        sections.append(_section(f"=== EXTRA FILE: {title} ===", content))
    return "\n\n".join(sections)


def _id_list(ids: list[str]) -> str:
    return ", ".join(ids)


def _framework_instruction(
    part: PartSpec, *, expected_ids: list[str], next_added_index: int, addiction: str
) -> str:
    if part.key == "intro":
        return (
            f"Write ONLY the opening part of the {addiction} framework: the title and every section "
            "the example has before its first category (scope, inclusion rules and clinical "
            "boundaries; how changes are recorded). Do not write any category or its table — each "
            "category is requested separately. Output Markdown only, no preamble."
        )
    if part.category is None:
        return (
            f"Write ONLY the closing sections of the {addiction} framework — everything the example "
            "has after its last category (important combinations to assess together; removed items "
            "and removed baseline assumptions, each with its reason; broad standards versus necessary "
            "adaptation; sources and limitations; final verification and principal changes). Do not "
            "repeat any category table. Output Markdown only, no preamble."
        )
    return "\n".join(
        [
            f"Write ONLY {part.title} of the {addiction} framework: its heading, its table and any "
            "notes the example has under that category, in the same format, columns, labels and level "
            "of detail as the example.",
            "Each table row must start with \"| <ID> — <Label>\", for example \"| "
            f"{expected_ids[0] if expected_ids else '1'} — Unchanged |\" — where <Label> is Unchanged, "
            f"Modified, Added or Removed (you may continue it, e.g. \"Modified for {addiction}: …\").",
            f"Cover exactly these original items, one row each, none omitted: {_id_list(expected_ids)}.",
            "An item that does not apply stays in the table, labelled Removed, with the reason.",
            f"If {addiction} needs items that are not in the original list for this category, add them "
            f"as rows labelled Added and numbered from A{next_added_index} upward "
            f"(A{next_added_index}, A{next_added_index + 1}, …).",
            "Do not write other categories, the introduction or the closing sections. Output Markdown "
            "only, no preamble.",
        ]
    )


def _resource_plan_instruction(part: PartSpec, *, expected_ids: list[str], addiction: str) -> str:
    if part.key == "scope_inventory":
        return (
            f"Write ONLY the opening part of the {addiction} resource plan: the title and every "
            "section the example has before its problem-by-problem coverage register (scope and "
            "planning basis; the complete consolidated resource inventory with its coded resources — "
            "people, facilities, equipment, clinical/operational/technology/compliance resources and "
            "external capabilities — and the delivery, sharing and capacity requirements). Do not "
            "write the coverage register — each category is requested separately. Output Markdown "
            "only, no preamble."
        )
    if part.category is None:
        return (
            f"Write ONLY the closing sections of the {addiction} resource plan — everything the "
            "example has after the last category of the coverage register (coverage conclusion; "
            "consolidated add-on and modifier summary; prioritized next steps; sources and evidence "
            "boundaries). Do not repeat the inventory or the register. Output Markdown only, no preamble."
        )
    opener = (
        "Start with the coverage register's section heading and its reading notes, as in the example, "
        "then this category. "
        if part.category == 1
        else ""
    )
    if not expected_ids:
        scope = (
            "Every item of this category was removed in the approved framework: write only the "
            "category heading and one line saying so."
        )
    else:
        scope = (
            f"Cover exactly these items of the approved framework, one row each, none omitted: "
            f"{_id_list(expected_ids)}. Use the approved framework's item names and numbering."
        )
    return "\n".join(
        [
            f"Write ONLY the coverage register for {part.title.removeprefix('Coverage — ')} of the "
            f"{addiction} resource plan, in the same format, columns, classification and level of "
            f"detail as the example. {opener}".rstrip(),
            "Each register row must start with \"| <ID>. \" followed by the item name, for example \"| "
            f"{expected_ids[0] if expected_ids else '1'}. …\".",
            scope,
            "Use only resource codes defined in the resource inventory of this plan. Do not write other "
            "categories, the inventory or the closing sections. Output Markdown only, no preamble.",
        ]
    )


def part_instruction(
    kind: str,
    part: PartSpec,
    *,
    expected_ids: list[str],
    next_added_index: int,
    addiction: str,
) -> str:
    """The user message for one part: output only that part, covering ``expected_ids``."""
    if kind == KIND_FRAMEWORK:
        return _framework_instruction(
            part, expected_ids=expected_ids, next_added_index=next_added_index, addiction=addiction
        )
    return _resource_plan_instruction(part, expected_ids=expected_ids, addiction=addiction)
