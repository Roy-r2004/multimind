"""Protocol Builder constants: kinds, statuses, file roles and the part layout."""

from __future__ import annotations

from dataclasses import dataclass

KIND_FRAMEWORK = "framework"
KIND_RESOURCE_PLAN = "resource_plan"
KINDS = (KIND_FRAMEWORK, KIND_RESOURCE_PLAN)

# ProtocolDocument.status
DOC_QUEUED = "queued"
DOC_GENERATING = "generating"
DOC_REVISING = "revising"
DOC_READY = "ready"
DOC_INCOMPLETE = "incomplete"
DOC_FAILED = "failed"
DOC_APPROVED = "approved"
DOC_SUPERSEDED = "superseded"
ACTIVE_DOC_STATUSES = (DOC_QUEUED, DOC_GENERATING, DOC_REVISING)

# parts_json[*].status
PART_PENDING = "pending"
PART_DONE = "done"
PART_INCOMPLETE = "incomplete"

# ProtocolCorrection.status / rule_decision
CORRECTION_QUEUED = "queued"
CORRECTION_APPLYING = "applying"
CORRECTION_APPLIED = "applied"
CORRECTION_FAILED = "failed"
ACTIVE_CORRECTION_STATUSES = (CORRECTION_QUEUED, CORRECTION_APPLYING)
RULE_DECISION_PENDING = "pending"
RULE_DECISIONS = ("global", "addiction", "dismissed")

# ProtocolRule.scope
RULE_SCOPE_GLOBAL = "global"
RULE_SCOPE_ADDICTION = "addiction"

# ProtocolFile.role
FILE_ROLE_CAUSES = "causes"
FILE_ROLE_CONDITIONS = "conditions"
FILE_ROLE_EXAMPLE_FRAMEWORK = "example_framework"
FILE_ROLE_EXAMPLE_RESOURCE_PLAN = "example_resource_plan"
FILE_ROLE_EXTRA = "extra"
FIXED_FILE_ROLES = (
    FILE_ROLE_CAUSES,
    FILE_ROLE_CONDITIONS,
    FILE_ROLE_EXAMPLE_FRAMEWORK,
    FILE_ROLE_EXAMPLE_RESOURCE_PLAN,
)

# The 13 categories of the original 125-item list: (number, title, first_id, last_id).
BASE_CATEGORIES: list[tuple[int, str, int, int]] = [
    (1, "The addiction itself and its immediate maintaining mechanisms", 1, 12),
    (2, "Immediate safety, overdose, and protection from harm", 13, 19),
    (3, "Physical health and addiction-related medical complications", 20, 36),
    (4, "Sexual, reproductive, and life-stage needs", 37, 42),
    (5, "Co-occurring mental-health conditions", 43, 57),
    (6, "Cognitive, neurodevelopmental, disability, and accessibility needs", 58, 65),
    (7, "Emotional, cognitive, and coping patterns", 66, 77),
    (8, "Relationships, family, and social belonging", 78, 86),
    (9, "Housing, finances, legal issues, and basic stability", 87, 95),
    (10, "Education, employment, roles, and daily functioning", 96, 103),
    (11, "Environmental, commercial, cultural, and technological exposure", 104, 111),
    (12, "Meaning, identity, autonomy, and quality of life", 112, 116),
    (13, "Treatment participation, care coordination, and sustainable discharge", 117, 125),
]


@dataclass(frozen=True)
class PartSpec:
    key: str
    title: str
    category: int | None


def category_title(number: int) -> str:
    return next(title for n, title, _first, _last in BASE_CATEGORIES if n == number)


def category_base_ids(number: int) -> list[str]:
    _n, _title, first, last = next(c for c in BASE_CATEGORIES if c[0] == number)
    return [str(i) for i in range(first, last + 1)]


def category_of_base_id(item_id: str) -> int | None:
    if not item_id.isdigit():
        return None
    value = int(item_id)
    for number, _title, first, last in BASE_CATEGORIES:
        if first <= value <= last:
            return number
    return None


def framework_parts() -> list[PartSpec]:
    return [
        PartSpec("intro", "Introduction", None),
        *[
            PartSpec(f"cat{number:02d}", f"Category {number}: {title}", number)
            for number, title, _first, _last in BASE_CATEGORIES
        ],
        PartSpec("closing", "Removed items, summary and closing sections", None),
    ]


def resource_plan_parts() -> list[PartSpec]:
    return [
        PartSpec("scope_inventory", "Scope and resource inventory", None),
        *[
            PartSpec(f"coverage{number:02d}", f"Coverage — Category {number}: {title}", number)
            for number, title, _first, _last in BASE_CATEGORIES
        ],
        PartSpec("closing", "Classification summary and closing sections", None),
    ]


def parts_for(kind: str) -> list[PartSpec]:
    if kind == KIND_FRAMEWORK:
        return framework_parts()
    if kind == KIND_RESOURCE_PLAN:
        return resource_plan_parts()
    raise ValueError(f"Unknown protocol document kind: {kind}")


def document_label(kind: str) -> str:
    return "Framework" if kind == KIND_FRAMEWORK else "Resource plan"
