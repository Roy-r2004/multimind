"""Part-by-part document generation and corrections for the Protocol Builder.

A document is produced as 15 parts (intro, 13 categories, closing). Each part is one
model call that receives the full context, is checked for the item IDs it must
contain, retried once if it was cut off or missed IDs, and committed on its own — so
a worker restart resumes from the parts already ``done`` instead of starting over.

Jobs claim their row with a conditional UPDATE (``queued`` → ``generating`` /
``applying``), so a duplicate delivery of the same job is a no-op.

ARQ cancels a job (``asyncio.CancelledError``) both when it reaches the worker's job
timeout and when the worker shuts down (e.g. a redeploy). A timed-out run is marked
``failed`` so the user can retry it; a run cancelled earlier is a shutdown and keeps its
running status, so the next worker's startup re-queue resumes it.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.db.models import (
    ProtocolAddiction,
    ProtocolCorrection,
    ProtocolDocument,
    ProtocolFile,
    ProtocolPrompt,
    ProtocolRule,
)
from app.llm.catalog import model_id_to_slug
from app.llm.providers import LLMResponse, get_provider_registry
from app.protocols.completeness import (
    extract_framework_ids,
    extract_register_ids,
    max_added_index,
    missing,
    sort_ids,
)
from app.protocols.constants import (
    BASE_CATEGORIES,
    CORRECTION_APPLIED,
    CORRECTION_APPLYING,
    CORRECTION_FAILED,
    CORRECTION_QUEUED,
    DOC_APPROVED,
    DOC_FAILED,
    DOC_GENERATING,
    DOC_INCOMPLETE,
    DOC_QUEUED,
    DOC_READY,
    DOC_REVISING,
    DOC_SUPERSEDED,
    FILE_ROLE_CAUSES,
    FILE_ROLE_CONDITIONS,
    FILE_ROLE_EXAMPLE_FRAMEWORK,
    FILE_ROLE_EXAMPLE_RESOURCE_PLAN,
    FILE_ROLE_EXTRA,
    KIND_FRAMEWORK,
    PART_DONE,
    PART_INCOMPLETE,
    PART_PENDING,
    RULE_DECISION_PENDING,
    RULE_SCOPE_ADDICTION,
    RULE_SCOPE_GLOBAL,
    PartSpec,
    category_base_ids,
    category_of_base_id,
    parts_for,
)
from app.protocols.prompts import build_system_context, part_instruction, render_template

logger = get_logger(__name__)

CompleteFn = Callable[..., Awaitable[LLMResponse]]

MAX_TOKENS = 32000
CALL_TIMEOUT_SECONDS = 900

JOB_TIMEOUT_ERROR = "The run was stopped because it took too long. Retry to continue."
# ARQ's timeout clock starts just before the job does; a cancel this close to it is the timeout.
JOB_TIMEOUT_MARGIN_SECONDS = 60


def _reached_job_timeout(started: float) -> bool:
    limit = get_settings().protocol_worker_job_timeout_seconds
    return time.monotonic() - started >= limit - JOB_TIMEOUT_MARGIN_SECONDS


def _default_complete() -> CompleteFn:
    return get_provider_registry().get_provider("openrouter").complete


# --------------------------------------------------------------------------- context


@dataclass
class GenerationContext:
    addiction: ProtocolAddiction
    system: str
    framework_items: dict[int, dict[str, str]] | None  # resource plan only


async def _file_text(db: AsyncSession, org_id: str, role: str) -> ProtocolFile:
    file = await db.scalar(
        select(ProtocolFile)
        .where(ProtocolFile.org_id == org_id, ProtocolFile.role == role)
        .order_by(ProtocolFile.created_at.desc())
        .limit(1)
    )
    if file is None:
        raise RuntimeError(f"The fixed document '{role}' is missing for this organization")
    return file


async def approved_framework_for(db: AsyncSession, addiction_id: str) -> ProtocolDocument | None:
    return await db.scalar(
        select(ProtocolDocument)
        .where(
            ProtocolDocument.addiction_id == addiction_id,
            ProtocolDocument.kind == KIND_FRAMEWORK,
            ProtocolDocument.status == "approved",
        )
        .order_by(ProtocolDocument.version.desc())
        .limit(1)
    )


def framework_items_by_category(framework: ProtocolDocument) -> dict[int, dict[str, str]]:
    """Item ID → label of an approved framework, grouped by category.

    Uses the stored category parts when present; for a document without parts
    (e.g. one imported whole), rows are attributed by position: an added (A) item
    belongs to the category of the original item listed before it.
    """
    items: dict[int, dict[str, str]] = {number: {} for number, *_rest in BASE_CATEGORIES}
    category_parts = [
        part
        for part in (framework.parts_json or [])
        if str(part.get("key", "")).startswith("cat") and str(part.get("key"))[3:].isdigit()
    ]
    if category_parts:
        for part in category_parts:
            number = int(str(part["key"])[3:])
            if number in items:
                items[number].update(extract_framework_ids(part.get("markdown") or ""))
        return items
    current: int | None = None
    for item_id, label in extract_framework_ids(framework.content_markdown or "").items():
        base_category = category_of_base_id(item_id)
        if base_category is not None:
            current = base_category
        target = base_category or current
        if target is not None:
            items[target][item_id] = label
    return items


async def _load_context(db: AsyncSession, doc: ProtocolDocument) -> GenerationContext:
    addiction = await db.get(ProtocolAddiction, doc.addiction_id)
    if addiction is None:
        raise RuntimeError("The addiction of this document no longer exists")

    prompt_query = select(ProtocolPrompt).where(
        ProtocolPrompt.org_id == doc.org_id, ProtocolPrompt.kind == doc.kind
    )
    if doc.prompt_version is not None:
        prompt = await db.scalar(prompt_query.where(ProtocolPrompt.version == doc.prompt_version))
    else:
        prompt = await db.scalar(prompt_query.order_by(ProtocolPrompt.version.desc()).limit(1))
        if prompt is not None:
            doc.prompt_version = prompt.version
    if prompt is None:
        raise RuntimeError(f"Prompt version {doc.prompt_version} for {doc.kind} was not found")

    causes = await _file_text(db, doc.org_id, FILE_ROLE_CAUSES)
    conditions = await _file_text(db, doc.org_id, FILE_ROLE_CONDITIONS)
    example_role = (
        FILE_ROLE_EXAMPLE_FRAMEWORK if doc.kind == KIND_FRAMEWORK else FILE_ROLE_EXAMPLE_RESOURCE_PLAN
    )
    example = await _file_text(db, doc.org_id, example_role)

    approved_framework_text: str | None = None
    framework_items: dict[int, dict[str, str]] | None = None
    if doc.kind != KIND_FRAMEWORK:
        framework = await approved_framework_for(db, doc.addiction_id)
        if framework is None:
            raise RuntimeError("The resource plan needs an approved framework")
        approved_framework_text = framework.content_markdown
        framework_items = framework_items_by_category(framework)

    rules = (
        await db.scalars(
            select(ProtocolRule)
            .where(
                ProtocolRule.org_id == doc.org_id,
                ProtocolRule.is_active.is_(True),
                or_(
                    ProtocolRule.scope == RULE_SCOPE_GLOBAL,
                    (ProtocolRule.scope == RULE_SCOPE_ADDICTION)
                    & (ProtocolRule.addiction_id == doc.addiction_id),
                ),
            )
            # Global rules first, then this addiction's; oldest first within each.
            .order_by(
                case((ProtocolRule.scope == RULE_SCOPE_GLOBAL, 0), else_=1),
                ProtocolRule.created_at,
                ProtocolRule.id,
            )
        )
    ).all()

    extra_files: list[tuple[str, str]] = []
    if addiction.notes and addiction.notes.strip():
        extra_files.append((f"Notes about {addiction.name}", addiction.notes))
    extras = (
        await db.scalars(
            select(ProtocolFile)
            .where(
                ProtocolFile.org_id == doc.org_id,
                ProtocolFile.role == FILE_ROLE_EXTRA,
                ProtocolFile.addiction_id == doc.addiction_id,
            )
            .order_by(ProtocolFile.created_at, ProtocolFile.id)
        )
    ).all()
    extra_files.extend((file.title, file.content_text) for file in extras)

    system = build_system_context(
        rendered_prompt=render_template(prompt.text, addiction.name),
        causes=causes.content_text,
        conditions=conditions.content_text,
        example=example.content_text,
        example_label=example.title,
        approved_framework=approved_framework_text,
        rules=[rule.text for rule in rules],
        extra_files=extra_files,
        addiction=addiction.name,
    )
    return GenerationContext(addiction=addiction, system=system, framework_items=framework_items)


# --------------------------------------------------------------------------- parts


def _blank_part(spec: PartSpec) -> dict[str, Any]:
    return {
        "key": spec.key,
        "title": spec.title,
        "markdown": "",
        "status": PART_PENDING,
        "missing_ids": [],
        "ids_found": [],
    }


def _initial_parts(doc: ProtocolDocument) -> list[dict[str, Any]]:
    """The 15 parts of ``doc``'s kind, keeping whatever was already stored per key."""
    stored = {str(part.get("key")): part for part in (doc.parts_json or []) if isinstance(part, dict)}
    parts: list[dict[str, Any]] = []
    for spec in parts_for(doc.kind):
        part = _blank_part(spec)
        if spec.key in stored:
            part.update(copy.deepcopy(stored[spec.key]))
            part["title"] = spec.title
        parts.append(part)
    return parts


def _expected_ids(kind: str, spec: PartSpec, ctx: GenerationContext) -> list[str]:
    if spec.category is None:
        return []
    if kind == KIND_FRAMEWORK:
        return category_base_ids(spec.category)
    items = (ctx.framework_items or {}).get(spec.category, {})
    return sort_ids(item_id for item_id, label in items.items() if label != "Removed")


def _found_ids(kind: str, markdown: str) -> list[str]:
    if kind == KIND_FRAMEWORK:
        return sort_ids(extract_framework_ids(markdown))
    return sort_ids(extract_register_ids(markdown))


def _next_added_index(parts: list[dict[str, Any]]) -> int:
    return 1 + max_added_index(item_id for part in parts for item_id in part.get("ids_found") or [])


def _assemble(parts: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        (part.get("markdown") or "").strip() for part in parts if (part.get("markdown") or "").strip()
    )


async def _call(
    complete: CompleteFn, *, system: str, user: str, model_id: str
) -> LLMResponse:
    return await complete(
        system=system,
        user=user,
        model=model_id_to_slug(model_id),
        max_tokens=MAX_TOKENS,
        timeout=CALL_TIMEOUT_SECONDS,
        preserve_whitespace=True,
    )


async def _produce_part(
    complete: CompleteFn,
    *,
    doc: ProtocolDocument,
    ctx: GenerationContext,
    spec: PartSpec,
    instruction: str,
    expected: list[str],
) -> tuple[dict[str, Any], float]:
    """One call plus at most one retry; never accepts cut-off output as done.

    The better answer is kept: fewer missing IDs, then not cut off; a tie keeps the first.
    If the retry call itself fails, the first answer (and its cost) is kept as incomplete.
    """
    cost = 0.0
    best: tuple[str, list[str], list[str], bool] | None = None  # text, found, missing, cut off
    user = instruction
    for attempt in range(2):
        try:
            response = await _call(complete, system=ctx.system, user=user, model_id=doc.model_id)
        except Exception:
            if best is None:
                raise
            logger.warning(
                "protocol_part_retry_failed", document_id=doc.id, part=spec.key, exc_info=True
            )
            break
        cost += float(response.cost_usd or 0.0)
        text = (response.text or "").strip()
        found = _found_ids(doc.kind, text)
        missed = missing(expected, found)
        cut_off = response.finish_reason == "length"
        if best is None or (len(missed), cut_off) < (len(best[2]), best[3]):
            best = (text, found, missed, cut_off)
        if not cut_off and not missed:
            break
        if attempt == 0:
            omitted = ", ".join(missed) if missed else "the end of the section"
            user = (
                f"{instruction}\n\nYour previous answer was cut off or omitted: {omitted}. "
                "Produce the complete section again, more concisely."
            )
            logger.info(
                "protocol_part_retry",
                document_id=doc.id,
                part=spec.key,
                cut_off=cut_off,
                missing=len(missed),
            )
    assert best is not None
    text, found, missed, cut_off = best
    status = PART_DONE if not missed and not cut_off else PART_INCOMPLETE
    return (
        {
            "key": spec.key,
            "title": spec.title,
            "markdown": text,
            "status": status,
            "missing_ids": missed,
            "ids_found": found,
        },
        cost,
    )


async def _run_pending_parts(
    db: AsyncSession,
    doc: ProtocolDocument,
    parts: list[dict[str, Any]],
    ctx: GenerationContext,
    complete: CompleteFn,
    *,
    correction_text: str | None = None,
) -> None:
    """Generation runs every part not yet ``done``; a correction only its located
    (``pending``) parts, so unrelated incomplete parts are never rewritten with it."""
    specs = {spec.key: spec for spec in parts_for(doc.kind)}
    for index, part in enumerate(parts):
        if correction_text is None and part.get("status") == PART_DONE:
            continue
        if correction_text is not None and part.get("status") != PART_PENDING:
            continue
        spec = specs[part["key"]]
        expected = _expected_ids(doc.kind, spec, ctx)
        if correction_text is None:
            # The part is written afresh; a retry may regenerate one that sits before parts
            # that already added items, so count every other part's added items.
            next_added = _next_added_index(parts[:index] + parts[index + 1 :])
        else:
            # A revision keeps the part's own added items, so new ones come after them too.
            next_added = _next_added_index(parts)
        instruction = part_instruction(
            doc.kind,
            spec,
            expected_ids=expected,
            next_added_index=next_added,
            addiction=ctx.addiction.name,
        )
        if correction_text is not None:
            instruction = (
                f"Revise this section applying Chafic's correction: «{correction_text}». "
                "Change only what the correction requires. Current section:\n"
                f"{part.get('markdown') or ''}\n\n"
                f"Requirements for the revised section:\n{instruction}"
            )
        new_part, cost = await _produce_part(
            complete, doc=doc, ctx=ctx, spec=spec, instruction=instruction, expected=expected
        )
        parts[index] = new_part
        doc.parts_json = copy.deepcopy(parts)
        doc.cost_usd = float(doc.cost_usd or 0.0) + cost
        doc.progress_done = int(doc.progress_done or 0) + 1
        await db.commit()


def _finish(doc: ProtocolDocument, parts: list[dict[str, Any]]) -> None:
    doc.parts_json = copy.deepcopy(parts)
    doc.content_markdown = _assemble(parts)
    doc.status = DOC_READY if all(part.get("status") == PART_DONE for part in parts) else DOC_INCOMPLETE


async def _claim(db: AsyncSession, model: type, row_id: str, *, from_status: str, to_status: str) -> bool:
    result = await db.execute(
        update(model)
        .where(model.id == row_id, model.status == from_status)
        .values(status=to_status, updated_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return (result.rowcount or 0) == 1


# --------------------------------------------------------------------------- generation


async def run_document_generation(
    db: AsyncSession, document_id: str, *, complete: CompleteFn | None = None
) -> ProtocolDocument:
    """Generate (or resume) every part of a ``queued`` document that is not yet ``done``."""
    started = time.monotonic()
    complete = complete or _default_complete()
    doc = await db.get(ProtocolDocument, document_id)
    if doc is None:
        raise NotFoundError("Protocol document", document_id)
    claimed = await _claim(
        db, ProtocolDocument, document_id, from_status=DOC_QUEUED, to_status=DOC_GENERATING
    )
    await db.refresh(doc)
    if not claimed:
        logger.info("protocol_generation_not_claimed", document_id=document_id, status=doc.status)
        return doc
    try:
        ctx = await _load_context(db, doc)
        parts = _initial_parts(doc)
        doc.parts_json = copy.deepcopy(parts)
        doc.progress_total = len(parts)
        doc.progress_done = sum(1 for part in parts if part.get("status") == PART_DONE)
        doc.error = None
        await db.commit()
        await _run_pending_parts(db, doc, parts, ctx, complete)
        _finish(doc, parts)
        await db.commit()
    except asyncio.CancelledError:
        if _reached_job_timeout(started):
            logger.warning("protocol_generation_timed_out", document_id=document_id)
            await _record_cancel(_fail_document(db, document_id, JOB_TIMEOUT_ERROR))
        raise
    except Exception as exc:  # noqa: BLE001 — any failure ends as a visible "failed" document
        logger.warning("protocol_generation_failed", document_id=document_id, exc_info=True)
        doc = await _fail_document(db, document_id, _error_text(exc))
    return doc


async def _fail_document(db: AsyncSession, document_id: str, error: str) -> ProtocolDocument:
    """Discard the unfinished part and mark the document failed; done parts stay for a retry."""
    await db.rollback()
    doc = await db.get(ProtocolDocument, document_id, populate_existing=True)
    assert doc is not None
    doc.status = DOC_FAILED
    doc.error = error
    await db.commit()
    return doc


async def _record_cancel(write: Awaitable[Any]) -> None:
    """Run ``write`` while a cancel is in flight; if the session can't do it, the row stays
    running and the next worker's startup re-queue picks it up instead."""
    try:
        await write
    except Exception:  # noqa: BLE001 — the CancelledError being handled must still propagate
        logger.warning("protocol_cancel_not_recorded", exc_info=True)


def _error_text(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    return text[:2000]


# --------------------------------------------------------------------------- corrections

_LOCATE_SYSTEM = """You route a reviewer's correction to the parts of a long document that must change.
The document's parts are listed below, each introduced by a line "=== PART <key>: <title> ===".
Answer with JSON only, exactly: {"part_keys": ["<key>", ...], "rule": "<rule>"}
- part_keys: the keys of every part whose content must change to apply the correction (no others).
- rule: the correction rewritten as one general rule, in plain words, that should also apply when the
  same kind of document is written for other addictions; use "" if the correction only concerns this
  document."""


def _parse_locate(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except ValueError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match is None:
            return {}
        try:
            data = json.loads(match.group(0))
        except ValueError:
            return {}
    return data if isinstance(data, dict) else {}


async def _locate(
    complete: CompleteFn, *, doc: ProtocolDocument, correction: ProtocolCorrection
) -> tuple[list[str], str | None, float]:
    parts = _initial_parts(doc)
    listing = "\n\n".join(
        f"=== PART {part['key']}: {part['title']} ===\n{(part.get('markdown') or '').strip()}"
        for part in parts
    )
    response = await complete(
        system=f"{_LOCATE_SYSTEM}\n\n{listing}",
        user=f"Correction from Chafic:\n{correction.text}",
        model=model_id_to_slug(doc.model_id),
        max_tokens=MAX_TOKENS,
        response_format={"type": "json_object"},
        timeout=CALL_TIMEOUT_SECONDS,
        preserve_whitespace=True,
    )
    data = _parse_locate(response.text)
    known = {part["key"] for part in parts}
    raw_keys = data.get("part_keys") if isinstance(data.get("part_keys"), list) else []
    keys = [key for key in dict.fromkeys(str(k) for k in raw_keys) if key in known]
    if not keys:
        keys = [spec.key for spec in parts_for(doc.kind) if spec.category is not None]
    rule = data.get("rule")
    rule_text = rule.strip() if isinstance(rule, str) and rule.strip() else None
    return keys, rule_text, float(response.cost_usd or 0.0)


async def _next_version(db: AsyncSession, addiction_id: str, kind: str) -> int:
    current = await db.scalar(
        select(func.max(ProtocolDocument.version)).where(
            ProtocolDocument.addiction_id == addiction_id, ProtocolDocument.kind == kind
        )
    )
    return int(current or 0) + 1


async def apply_correction(
    db: AsyncSession, correction_id: str, *, complete: CompleteFn | None = None
) -> ProtocolCorrection:
    """Apply one correction: revise the located parts into a new document version.

    The source is superseded by the new draft, except an approved source: it stays
    approved (a resource plan may be built on it) until a newer version is approved.
    """
    started = time.monotonic()
    complete = complete or _default_complete()
    correction = await db.get(ProtocolCorrection, correction_id)
    if correction is None:
        raise NotFoundError("Protocol correction", correction_id)
    claimed = await _claim(
        db,
        ProtocolCorrection,
        correction_id,
        from_status=CORRECTION_QUEUED,
        to_status=CORRECTION_APPLYING,
    )
    await db.refresh(correction)
    if not claimed:
        logger.info("protocol_correction_not_claimed", correction_id=correction_id, status=correction.status)
        return correction

    new_doc_id: str | None = None
    try:
        source = await db.get(ProtocolDocument, correction.document_id)
        if source is None:
            raise RuntimeError("The corrected document no longer exists")

        new_doc: ProtocolDocument | None = None
        if correction.result_document_id:
            # Resume after a restart: the revision draft already exists.
            new_doc = await db.get(ProtocolDocument, correction.result_document_id)
            if new_doc is not None and new_doc.status != DOC_REVISING:
                new_doc = None
        if new_doc is None:
            keys, rule_text, locate_cost = await _locate(complete, doc=source, correction=correction)
            parts = _initial_parts(source)
            for part in parts:
                if part["key"] in keys:
                    part["status"] = PART_PENDING
            new_doc = ProtocolDocument(
                org_id=source.org_id,
                addiction_id=source.addiction_id,
                kind=source.kind,
                version=await _next_version(db, source.addiction_id, source.kind),
                status=DOC_REVISING,
                prompt_version=source.prompt_version,
                model_id=source.model_id,
                content_markdown=source.content_markdown,
                parts_json=copy.deepcopy(parts),
                progress_done=0,
                progress_total=len(keys),
                cost_usd=locate_cost,
                parent_document_id=source.id,
                created_by=correction.created_by,
            )
            db.add(new_doc)
            await db.flush()
            correction.result_document_id = new_doc.id
            correction.rule_suggestion = rule_text
            await db.commit()
        new_doc_id = new_doc.id

        ctx = await _load_context(db, new_doc)
        parts = _initial_parts(new_doc)
        await _run_pending_parts(db, new_doc, parts, ctx, complete, correction_text=correction.text)
        _finish(new_doc, parts)
        if source.status != DOC_APPROVED:
            source.status = DOC_SUPERSEDED
        correction.status = CORRECTION_APPLIED
        correction.rule_decision = RULE_DECISION_PENDING
        correction.error = None
        await db.commit()
    except asyncio.CancelledError:
        if _reached_job_timeout(started):
            logger.warning("protocol_correction_timed_out", correction_id=correction_id)
            await _record_cancel(_fail_correction(db, correction_id, new_doc_id, JOB_TIMEOUT_ERROR))
        raise
    except Exception as exc:  # noqa: BLE001 — the previous document stays as it was
        logger.warning("protocol_correction_failed", correction_id=correction_id, exc_info=True)
        correction = await _fail_correction(db, correction_id, new_doc_id, _error_text(exc))
    return correction


async def _fail_correction(
    db: AsyncSession, correction_id: str, new_doc_id: str | None, error: str
) -> ProtocolCorrection:
    """Mark the correction and its unfinished draft failed; the source document is untouched."""
    await db.rollback()
    correction = await db.get(ProtocolCorrection, correction_id, populate_existing=True)
    assert correction is not None
    correction.status = CORRECTION_FAILED
    correction.error = error
    failed_id = new_doc_id or correction.result_document_id
    if failed_id:
        failed_doc = await db.get(ProtocolDocument, failed_id, populate_existing=True)
        if failed_doc is not None and failed_doc.status == DOC_REVISING:
            failed_doc.status = DOC_FAILED
            failed_doc.error = error
    await db.commit()
    return correction
