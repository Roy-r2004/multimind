"""Protocol Builder generation engine: part-by-part runs, completeness retry, resume,
prompt-version capture, plan coverage, and corrections."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import AuthContext
from app.db.models import (
    ProtocolAddiction,
    ProtocolCorrection,
    ProtocolDocument,
    ProtocolFile,
    ProtocolPrompt,
    ProtocolRule,
)
from app.llm.providers import LLMResponse
from app.protocols.constants import category_base_ids, framework_parts, resource_plan_parts
from app.protocols.generation import (
    JOB_TIMEOUT_ERROR,
    apply_correction,
    approved_framework_for,
    run_document_generation,
)

DEFAULT_MODEL_ID = "or:openai--gpt-6-astra-pro"

# --------------------------------------------------------------------------- helpers

_IDS_IN_INSTRUCTION = re.compile(r"none omitted: ((?:A?\d+(?:, )?)+)\.")


def expected_ids_in(user: str) -> list[str]:
    match = _IDS_IN_INSTRUCTION.search(user)
    return match.group(1).split(", ") if match else []


def is_framework_instruction(user: str) -> bool:
    return "| <ID> — <Label>" in user


def rows_for(ids: list[str], *, framework: bool, label: str = "Unchanged") -> str:
    if framework:
        return "\n".join(f"| {item_id} — {label} | Condition {item_id} | Why {item_id} |" for item_id in ids)
    return "\n".join(f"| {item_id}. Item {item_id} | Service | B: P01 |" for item_id in ids)


def response(text: str, *, finish_reason: str = "stop", cost: float = 0.01) -> LLMResponse:
    return LLMResponse(
        text=text, tokens_input=10, tokens_output=10, cost_usd=cost, finish_reason=finish_reason
    )


Hook = Callable[[dict[str, Any]], LLMResponse | None]


class FakeModel:
    """Stands in for ``LLMProvider.complete``: records calls, answers every part with
    rows for exactly the IDs its instruction asks for, unless a hook answers first."""

    def __init__(self, *hooks: Hook, locate: dict[str, Any] | None = None) -> None:
        self.hooks = list(hooks)
        self.locate = locate or {"part_keys": [], "rule": ""}
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> LLMResponse:
        self.calls.append(kwargs)
        for hook in self.hooks:
            answer = hook(kwargs)
            if answer is not None:
                return answer
        if kwargs.get("response_format") == {"type": "json_object"}:
            return response(json.dumps(self.locate))
        user = kwargs["user"]
        ids = expected_ids_in(user)
        if ids:
            return response(f"## Section\n\n{rows_for(ids, framework=is_framework_instruction(user))}")
        return response("## Section without items\n\nProse.")

    @property
    def part_calls(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if call.get("response_format") is None]


class HangingModel(FakeModel):
    """A FakeModel whose call hangs (until cancelled) when ``hang_on`` matches it."""

    def __init__(self, hang_on: Callable[[dict[str, Any]], bool], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.hang_on = hang_on
        self.hanging = asyncio.Event()

    async def __call__(self, **kwargs: Any) -> LLMResponse:
        if self.hang_on(kwargs):
            self.calls.append(kwargs)
            self.hanging.set()
            await asyncio.Event().wait()
        return await super().__call__(**kwargs)


async def cancel_when_hanging(job: Coroutine[Any, Any, Any], model: HangingModel) -> None:
    """Run ``job`` until ``model`` hangs, then cancel it as ARQ does (timeout or shutdown)."""
    task = asyncio.create_task(job)
    await model.hanging.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def seed_protocol_basics(
    db: AsyncSession,
    auth: AuthContext,
    *,
    framework_prompt: str = "FRAMEWORK PROMPT V1 for {{addiction}}",
    plan_prompt: str = "PLAN PROMPT V1 for {{ addiction }}",
) -> ProtocolAddiction:
    """Fixed files, both prompts at v1, and the Alcohol example. Returns the example."""
    example = ProtocolAddiction(
        org_id=auth.org_id, name="Alcohol", is_example=True, position=0, created_by=auth.user.id
    )
    db.add(example)
    await db.flush()
    for role, title, body in [
        ("causes", "Pathways into Addiction", "CAUSES BODY"),
        ("conditions", "An actionable rehabilitation framework", "CONDITIONS BODY"),
        ("example_framework", "AUD rehabilitation framework", "EXAMPLE FRAMEWORK BODY"),
        ("example_resource_plan", "AUD resource plan", "EXAMPLE PLAN BODY"),
    ]:
        db.add(
            ProtocolFile(
                org_id=auth.org_id,
                role=role,
                title=title,
                content_text=body,
                addiction_id=example.id if role.startswith("example") else None,
            )
        )
    db.add(ProtocolPrompt(org_id=auth.org_id, kind="framework", version=1, text=framework_prompt, created_by=auth.user.id))
    db.add(ProtocolPrompt(org_id=auth.org_id, kind="resource_plan", version=1, text=plan_prompt, created_by=auth.user.id))
    await db.commit()
    return example


async def make_addiction(
    db: AsyncSession, auth: AuthContext, name: str = "Opioids", *, notes: str | None = None
) -> ProtocolAddiction:
    addiction = ProtocolAddiction(
        org_id=auth.org_id, name=name, notes=notes, position=1, created_by=auth.user.id
    )
    db.add(addiction)
    await db.commit()
    return addiction


def done_parts(kind: str, *, framework_labels: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """All 15 parts ``done`` with rows for every base ID of each category."""
    framework = kind == "framework"
    specs = framework_parts() if framework else resource_plan_parts()
    parts = []
    for spec in specs:
        ids = category_base_ids(spec.category) if spec.category else []
        if framework and framework_labels:
            markdown = "\n".join(
                f"| {i} — {framework_labels.get(i, 'Unchanged')} | Condition {i} |" for i in ids
            )
        else:
            markdown = rows_for(ids, framework=framework) if ids else f"{spec.title} prose."
        parts.append(
            {
                "key": spec.key,
                "title": spec.title,
                "markdown": f"## {spec.title}\n\n{markdown}",
                "status": "done",
                "missing_ids": [],
                "ids_found": ids,
            }
        )
    return parts


async def make_document(
    db: AsyncSession,
    auth: AuthContext,
    addiction: ProtocolAddiction,
    *,
    kind: str = "framework",
    status: str = "queued",
    version: int = 1,
    prompt_version: int | None = 1,
    parts: list[dict[str, Any]] | None = None,
    content: str = "",
) -> ProtocolDocument:
    doc = ProtocolDocument(
        org_id=auth.org_id,
        addiction_id=addiction.id,
        kind=kind,
        version=version,
        status=status,
        prompt_version=prompt_version,
        model_id=DEFAULT_MODEL_ID,
        content_markdown=content,
        parts_json=parts or [],
        progress_done=0,
        progress_total=15,
        created_by=auth.user.id,
    )
    db.add(doc)
    await db.commit()
    return doc


# --------------------------------------------------------------------------- generation


async def test_generates_15_parts_and_assembles_ready_document(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)
    fake = FakeModel()

    result = await run_document_generation(db, doc.id, complete=fake)

    assert len(fake.calls) == 15
    for call in fake.calls:
        assert call["model"] == "openai/gpt-6-astra-pro"
        assert call["max_tokens"] == 32000
        assert call["timeout"] == 900
        assert call["preserve_whitespace"] is True
        assert "FRAMEWORK PROMPT V1 for Opioids" in call["system"]
        assert "CAUSES BODY" in call["system"] and "CONDITIONS BODY" in call["system"]
        assert "EXAMPLE FRAMEWORK BODY" in call["system"]
        assert "EXAMPLE PLAN BODY" not in call["system"]
    assert result.status == "ready"
    assert result.progress_done == 15 and result.progress_total == 15
    assert [p["key"] for p in result.parts_json] == [s.key for s in framework_parts()]
    assert all(p["status"] == "done" and p["missing_ids"] == [] for p in result.parts_json)
    assert result.parts_json[3]["ids_found"] == category_base_ids(3)
    assert result.cost_usd == pytest.approx(0.15)
    for number in (1, 64, 125):
        assert f"| {number} — Unchanged |" in result.content_markdown
    assert result.content_markdown.startswith("## Section without items")


async def test_truncated_part_is_retried_then_marked_incomplete(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def cut_off_category_3(call: dict[str, Any]) -> LLMResponse | None:
        if "Category 3:" in call["user"]:
            return response("## Category 3\n\n| 20 — Unch", finish_reason="length")
        return None

    fake = FakeModel(cut_off_category_3)
    result = await run_document_generation(db, doc.id, complete=fake)

    cat03_calls = [c for c in fake.part_calls if "Category 3:" in c["user"]]
    assert len(cat03_calls) == 2
    assert "Your previous answer was cut off or omitted: 20, 21" in cat03_calls[1]["user"]
    assert "Produce the complete section again, more concisely." in cat03_calls[1]["user"]
    assert result.status == "incomplete"
    cat03 = next(p for p in result.parts_json if p["key"] == "cat03")
    assert cat03["status"] == "incomplete"
    assert cat03["missing_ids"] == [str(i) for i in range(20, 37)]
    assert all(p["status"] == "done" for p in result.parts_json if p["key"] != "cat03")
    assert result.progress_done == 15


async def test_cut_off_answer_with_all_ids_is_still_incomplete(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def always_cut_off_intro(call: dict[str, Any]) -> LLMResponse | None:
        if "opening part" in call["user"]:
            return response("# Title\n\nScope and incl", finish_reason="length")
        return None

    result = await run_document_generation(db, doc.id, complete=FakeModel(always_cut_off_intro))

    intro = result.parts_json[0]
    assert intro["status"] == "incomplete" and intro["missing_ids"] == []
    assert result.status == "incomplete"


async def test_missing_ids_trigger_one_retry_that_succeeds(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def omit_item_50_first_time(call: dict[str, Any]) -> LLMResponse | None:
        user = call["user"]
        if "Category 5:" in user and "previous answer" not in user:
            ids = [i for i in category_base_ids(5) if i != "50"]
            return response(rows_for(ids, framework=True))
        return None

    fake = FakeModel(omit_item_50_first_time)
    result = await run_document_generation(db, doc.id, complete=fake)

    cat05_calls = [c for c in fake.part_calls if "Category 5:" in c["user"]]
    assert len(cat05_calls) == 2
    assert "Your previous answer was cut off or omitted: 50." in cat05_calls[1]["user"]
    assert len(fake.calls) == 16
    assert result.status == "ready"
    assert next(p for p in result.parts_json if p["key"] == "cat05")["status"] == "done"


async def test_added_items_numbering_continues_across_parts(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def add_two_items_in_category_1(call: dict[str, Any]) -> LLMResponse | None:
        if "Category 1:" in call["user"]:
            rows = rows_for(category_base_ids(1), framework=True)
            added = "| A1 — Added for Opioids | New 1 |\n| A2 — Added for Opioids | New 2 |"
            return response(f"{rows}\n{added}")
        return None

    fake = FakeModel(add_two_items_in_category_1)
    result = await run_document_generation(db, doc.id, complete=fake)

    cat01_call = next(c for c in fake.part_calls if "Category 1:" in c["user"])
    cat02_call = next(c for c in fake.part_calls if "Category 2:" in c["user"])
    assert "numbered from A1 upward" in cat01_call["user"]
    assert "numbered from A3 upward" in cat02_call["user"]
    assert result.parts_json[1]["ids_found"][-2:] == ["A1", "A2"]
    assert result.status == "ready"


async def test_run_uses_prompt_version_captured_at_start(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction, prompt_version=1)
    db.add(
        ProtocolPrompt(
            org_id=auth.org_id,
            kind="framework",
            version=2,
            text="FRAMEWORK PROMPT V2 for {{addiction}}",
            created_by=auth.user.id,
        )
    )
    await db.commit()

    fake = FakeModel()
    result = await run_document_generation(db, doc.id, complete=fake)

    assert result.prompt_version == 1
    assert all("FRAMEWORK PROMPT V1 for Opioids" in c["system"] for c in fake.calls)
    assert not any("V2" in c["system"] for c in fake.calls)


async def test_plan_coverage_expects_framework_ids_minus_removed(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    framework_parts_done = done_parts("framework", framework_labels={"5": "Removed", "14": "Removed"})
    framework_parts_done[1]["markdown"] += "\n| A1 — Added for Opioids | New |"
    await make_document(
        db,
        auth,
        addiction,
        status="approved",
        parts=framework_parts_done,
        content="APPROVED OPIOIDS FRAMEWORK BODY",
    )
    plan = await make_document(db, auth, addiction, kind="resource_plan")

    fake = FakeModel()
    result = await run_document_generation(db, plan.id, complete=fake)

    coverage01 = next(c for c in fake.part_calls if "Category 1:" in c["user"])
    coverage02 = next(c for c in fake.part_calls if "Category 2:" in c["user"])
    assert expected_ids_in(coverage01["user"]) == [
        "1", "2", "3", "4", "6", "7", "8", "9", "10", "11", "12", "A1",
    ]
    assert expected_ids_in(coverage02["user"]) == ["13", "15", "16", "17", "18", "19"]
    system = fake.calls[0]["system"]
    assert "PLAN PROMPT V1 for Opioids" in system
    assert "=== APPROVED Opioids FRAMEWORK" in system and "APPROVED OPIOIDS FRAMEWORK BODY" in system
    assert "EXAMPLE PLAN BODY" in system and "EXAMPLE FRAMEWORK BODY" not in system
    assert result.status == "ready"
    assert [p["key"] for p in result.parts_json] == [s.key for s in resource_plan_parts()]


async def test_plan_without_approved_framework_fails_visibly(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    plan = await make_document(db, auth, addiction, kind="resource_plan")

    fake = FakeModel()
    result = await run_document_generation(db, plan.id, complete=fake)

    assert fake.calls == []
    assert result.status == "failed"
    assert "approved framework" in (result.error or "")


async def test_rules_and_extra_files_reach_the_context(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth, notes="Focus on fentanyl exposure.")
    other = await make_addiction(db, auth, "Gambling")
    db.add_all(
        [
            ProtocolRule(org_id=auth.org_id, text="GLOBAL RULE", scope="global", addiction_id=other.id, created_by=auth.user.id),
            ProtocolRule(org_id=auth.org_id, text="OPIOID RULE", scope="addiction", addiction_id=addiction.id, created_by=auth.user.id),
            ProtocolRule(org_id=auth.org_id, text="GAMBLING RULE", scope="addiction", addiction_id=other.id, created_by=auth.user.id),
            ProtocolRule(org_id=auth.org_id, text="INACTIVE RULE", scope="global", is_active=False, created_by=auth.user.id),
            ProtocolFile(org_id=auth.org_id, role="extra", addiction_id=addiction.id, title="Opioid memo", content_text="MEMO BODY"),
            ProtocolFile(org_id=auth.org_id, role="extra", addiction_id=other.id, title="Casino memo", content_text="CASINO BODY"),
        ]
    )
    await db.commit()
    doc = await make_document(db, auth, addiction)

    fake = FakeModel()
    await run_document_generation(db, doc.id, complete=fake)

    system = fake.calls[0]["system"]
    assert "=== RULES FROM CHAFIC (always apply) ===" in system
    assert "1. GLOBAL RULE" in system and "2. OPIOID RULE" in system
    assert "GAMBLING RULE" not in system and "INACTIVE RULE" not in system
    assert "=== EXTRA FILE: Notes about Opioids ===\nFocus on fentanyl exposure." in system
    assert "=== EXTRA FILE: Opioid memo ===\nMEMO BODY" in system
    assert "CASINO BODY" not in system


async def test_generation_resumes_from_completed_parts(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    parts = done_parts("framework")
    for part in parts[5:]:
        part.update(markdown="", status="pending", ids_found=[])
    # As left by a worker that died mid-run and was re-queued at startup.
    doc = await make_document(db, auth, addiction, status="queued", parts=parts)
    kept_markdown = [p["markdown"] for p in parts[:5]]

    fake = FakeModel()
    result = await run_document_generation(db, doc.id, complete=fake)

    assert len(fake.calls) == 10
    assert not any("opening part" in c["user"] for c in fake.calls)
    assert not any(f"Category {n}:" in c["user"] for c in fake.calls for n in range(1, 5))
    assert [p["markdown"] for p in result.parts_json[:5]] == kept_markdown
    assert result.status == "ready"
    assert result.progress_done == 15


async def test_duplicate_job_for_running_document_does_nothing(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction, status="generating")

    fake = FakeModel()
    result = await run_document_generation(db, doc.id, complete=fake)

    assert fake.calls == []
    assert result.status == "generating"


async def test_retry_numbers_added_items_after_every_other_part(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    parts = done_parts("framework")
    parts[1]["markdown"] += "\n| A1 — Added for Opioids | New 1 |"
    parts[1]["ids_found"] = [*parts[1]["ids_found"], "A1"]
    parts[4]["markdown"] += "\n| A2 — Added for Opioids | New 2 |\n| A3 — Added for Opioids | New 3 |"
    parts[4]["ids_found"] = [*parts[4]["ids_found"], "A2", "A3"]
    parts[3].update(
        status="incomplete",
        missing_ids=["20"],
        ids_found=[i for i in category_base_ids(3) if i != "20"],
    )
    # Re-queued by "Retry missing parts": category 3 sits between parts that added items.
    doc = await make_document(db, auth, addiction, status="queued", parts=parts)

    fake = FakeModel()
    result = await run_document_generation(db, doc.id, complete=fake)

    assert len(fake.part_calls) == 1
    assert "Category 3:" in fake.part_calls[0]["user"]
    assert "numbered from A4 upward" in fake.part_calls[0]["user"]
    assert result.status == "ready"


_CATEGORY_5_WITHOUT_50 = rows_for([i for i in category_base_ids(5) if i != "50"], framework=True)


async def test_retry_tie_keeps_the_answer_that_was_not_cut_off(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def category_5_never_complete(call: dict[str, Any]) -> LLMResponse | None:
        if "Category 5:" not in call["user"]:
            return None
        if "previous answer" not in call["user"]:
            return response(f"FIRST ANSWER\n{_CATEGORY_5_WITHOUT_50}")
        return response(f"SECOND ANSWER\n{_CATEGORY_5_WITHOUT_50}", finish_reason="length")

    result = await run_document_generation(db, doc.id, complete=FakeModel(category_5_never_complete))

    cat05 = next(p for p in result.parts_json if p["key"] == "cat05")
    assert cat05["markdown"].startswith("FIRST ANSWER")
    assert cat05["status"] == "incomplete" and cat05["missing_ids"] == ["50"]
    assert result.status == "incomplete"


async def test_retry_call_failure_keeps_first_answer_and_its_cost(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)

    def category_5_retry_fails(call: dict[str, Any]) -> LLMResponse | None:
        if "Category 5:" not in call["user"]:
            return None
        if "previous answer" not in call["user"]:
            return response(f"FIRST ANSWER\n{_CATEGORY_5_WITHOUT_50}")
        raise RuntimeError("provider unavailable")

    result = await run_document_generation(db, doc.id, complete=FakeModel(category_5_retry_fails))

    assert result.status == "incomplete" and result.error is None
    cat05 = next(p for p in result.parts_json if p["key"] == "cat05")
    assert cat05["markdown"].startswith("FIRST ANSWER")
    assert cat05["status"] == "incomplete" and cat05["missing_ids"] == ["50"]
    assert all(p["status"] == "done" for p in result.parts_json if p["key"] != "cat05")
    assert result.cost_usd == pytest.approx(0.15)  # 15 answered calls, the failed retry is free


async def test_job_timeout_marks_document_failed_and_retry_resumes(
    db: AsyncSession, auth: AuthContext, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "protocol_worker_job_timeout_seconds", 0)
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)
    hanging = HangingModel(lambda call: "Category 5:" in call["user"])

    await cancel_when_hanging(run_document_generation(db, doc.id, complete=hanging), hanging)

    await db.refresh(doc)
    assert doc.status == "failed"
    assert doc.error == JOB_TIMEOUT_ERROR
    assert JOB_TIMEOUT_ERROR == "The run was stopped because it took too long. Retry to continue."
    assert [p["status"] for p in doc.parts_json[:5]] == ["done"] * 5
    assert all(p["status"] == "pending" for p in doc.parts_json[5:])

    doc.status = "queued"  # what "Retry" does
    await db.commit()
    fake = FakeModel()
    result = await run_document_generation(db, doc.id, complete=fake)

    assert len(fake.calls) == 10
    assert result.status == "ready"


async def test_worker_shutdown_leaves_document_running_for_startup_requeue(
    db: AsyncSession, auth: AuthContext
):
    # A cancel long before the job timeout is a shutdown (e.g. a redeploy), not a timeout:
    # the document keeps its running status so the next worker's startup resumes it.
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    doc = await make_document(db, auth, addiction)
    hanging = HangingModel(lambda call: "Category 5:" in call["user"])

    await cancel_when_hanging(run_document_generation(db, doc.id, complete=hanging), hanging)

    await db.refresh(doc)
    assert doc.status == "generating" and doc.error is None
    assert [p["status"] for p in doc.parts_json[:5]] == ["done"] * 5


# --------------------------------------------------------------------------- corrections


async def _ready_framework_with_correction(
    db: AsyncSession,
    auth: AuthContext,
    text: str = "Item 23 must mention liver tests.",
    *,
    status: str = "ready",
) -> tuple[ProtocolDocument, ProtocolCorrection]:
    await seed_protocol_basics(db, auth)
    addiction = await make_addiction(db, auth)
    parts = done_parts("framework")
    doc = await make_document(
        db, auth, addiction, status=status, parts=parts, content="\n\n".join(p["markdown"] for p in parts)
    )
    correction = ProtocolCorrection(
        org_id=auth.org_id, document_id=doc.id, text=text, source="voice", created_by=auth.user.id
    )
    db.add(correction)
    await db.commit()
    return doc, correction


async def test_correction_regenerates_only_located_parts_and_supersedes_previous(
    db: AsyncSession, auth: AuthContext
):
    doc, correction = await _ready_framework_with_correction(db, auth)
    original_parts = [dict(p) for p in doc.parts_json]

    def revised_category_3(call: dict[str, Any]) -> LLMResponse | None:
        if call["user"].startswith("Revise this section") and "Category 3:" in call["user"]:
            return response("## Revised category 3\n\n" + rows_for(category_base_ids(3), framework=True, label="Modified"))
        return None

    fake = FakeModel(
        revised_category_3,
        locate={"part_keys": ["cat03", "not-a-part"], "rule": "  Always name the lab tests.  "},
    )
    result = await apply_correction(db, correction.id, complete=fake)

    locate_calls = [c for c in fake.calls if c.get("response_format") == {"type": "json_object"}]
    assert len(locate_calls) == 1
    assert "Item 23 must mention liver tests." in locate_calls[0]["user"]
    assert "=== PART cat03:" in locate_calls[0]["system"]
    assert len(fake.part_calls) == 1
    revise_user = fake.part_calls[0]["user"]
    assert revise_user.startswith(
        "Revise this section applying Chafic's correction: «Item 23 must mention liver tests.». "
        "Change only what the correction requires. Current section:\n"
    )
    assert original_parts[3]["markdown"] in revise_user

    assert result.status == "applied"
    assert result.rule_suggestion == "Always name the lab tests."
    assert result.rule_decision == "pending"
    new_doc = await db.get(ProtocolDocument, result.result_document_id)
    assert new_doc.version == 2 and new_doc.parent_document_id == doc.id
    assert new_doc.status == "ready"
    assert new_doc.prompt_version == doc.prompt_version and new_doc.model_id == doc.model_id
    assert new_doc.parts_json[3]["markdown"].startswith("## Revised category 3")
    assert new_doc.parts_json[3]["status"] == "done"
    for index in [i for i in range(15) if i != 3]:
        assert new_doc.parts_json[index]["markdown"] == original_parts[index]["markdown"]
    assert "## Revised category 3" in new_doc.content_markdown
    await db.refresh(doc)
    assert doc.status == "superseded"


async def test_correction_with_no_located_parts_revises_every_category(db: AsyncSession, auth: AuthContext):
    _doc, correction = await _ready_framework_with_correction(db, auth, "Use plainer language.")
    fake = FakeModel(locate={"part_keys": [], "rule": ""})

    result = await apply_correction(db, correction.id, complete=fake)

    assert len(fake.part_calls) == 13
    assert not any(
        "Write ONLY the opening part" in c["user"] or "Write ONLY the closing sections" in c["user"]
        for c in fake.part_calls
    )
    assert result.status == "applied" and result.rule_suggestion is None


async def test_correction_failure_leaves_previous_document_untouched(db: AsyncSession, auth: AuthContext):
    doc, correction = await _ready_framework_with_correction(db, auth)
    before_parts = [dict(p) for p in doc.parts_json]
    before_markdown = doc.content_markdown

    def provider_down(call: dict[str, Any]) -> LLMResponse | None:
        if call["user"].startswith("Revise this section"):
            raise RuntimeError("provider unavailable")
        return None

    fake = FakeModel(provider_down, locate={"part_keys": ["cat03"], "rule": "x"})
    result = await apply_correction(db, correction.id, complete=fake)

    assert result.status == "failed"
    assert "provider unavailable" in (result.error or "")
    await db.refresh(doc)
    assert doc.status == "ready"
    assert doc.content_markdown == before_markdown
    assert doc.parts_json == before_parts
    drafts = (
        await db.scalars(select(ProtocolDocument).where(ProtocolDocument.parent_document_id == doc.id))
    ).all()
    assert [d.status for d in drafts] == ["failed"]


async def test_correcting_approved_framework_keeps_it_approved(db: AsyncSession, auth: AuthContext):
    doc, correction = await _ready_framework_with_correction(db, auth, status="approved")

    result = await apply_correction(
        db, correction.id, complete=FakeModel(locate={"part_keys": ["cat03"], "rule": ""})
    )

    assert result.status == "applied"
    await db.refresh(doc)
    assert doc.status == "approved"  # the resource plan keeps using it until a newer one is approved
    new_doc = await db.get(ProtocolDocument, result.result_document_id)
    assert new_doc.status == "ready" and new_doc.version == 2
    approved = await approved_framework_for(db, doc.addiction_id)
    assert approved is not None and approved.id == doc.id


async def test_correction_job_timeout_marks_correction_and_draft_failed(
    db: AsyncSession, auth: AuthContext, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_settings(), "protocol_worker_job_timeout_seconds", 0)
    doc, correction = await _ready_framework_with_correction(db, auth)
    hanging = HangingModel(
        lambda call: call["user"].startswith("Revise this section"),
        locate={"part_keys": ["cat03"], "rule": ""},
    )

    await cancel_when_hanging(apply_correction(db, correction.id, complete=hanging), hanging)

    await db.refresh(correction)
    await db.refresh(doc)
    assert correction.status == "failed" and correction.error == JOB_TIMEOUT_ERROR
    draft = await db.get(ProtocolDocument, correction.result_document_id)
    assert draft is not None and draft.status == "failed"
    assert doc.status == "ready"
