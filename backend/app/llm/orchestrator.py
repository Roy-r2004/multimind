"""Multi-model turn orchestrator — parallel answers and verdict."""

import asyncio
import re
import string
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

from sqlalchemy import String, cast, exists, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import RetryError

from app.core.logging import get_logger
from app.db.models import (
    CostRecord,
    ModelAnswer,
    ModelAnswerStatus,
    Strategy,
    Turn,
    TurnStatus,
    UsageKind,
    Verdict,
)
from app.llm.catalog import estimate_tokens, get_model
from app.llm.prompt_engine import get_prompt_engine
from app.llm.providers import council_fallback_reason, get_provider_registry
from app.llm.pricing import get_pricing_service
from app.services.document_context import (
    SAFETY_MARGIN_TOKENS,
    DocumentContextOverflow,
    DocumentSource,
    PreparedModelContext,
    cap_answer_texts,
    clear_section_progress,
    completed_section_indexes,
    context_exceeds_budget,
    is_context_overflow_error,
    load_section_progress,
    lookup_context_window,
    lookup_context_window_for_slug,
    lookup_model_output_limit,
    output_reserve,
    prepare_model_context,
    render_section_findings,
    save_section_progress,
    strip_baked_attachment_block,
    strip_document_cursors,
)

logger = get_logger(__name__)

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
ACTIVE_TURN_STATUSES = (TurnStatus.PENDING, TurnStatus.RUNNING)
DELETION_POLL_INTERVAL_SECONDS = 0.5
MODEL_ANSWER_FAILED_CODE = "MODEL_ANSWER_FAILED"
MODEL_ANSWER_FAILED_MESSAGE = "A model failed to respond."
TURN_FAILED_CODE = "TURN_FAILED"
TURN_FAILED_MESSAGE = "Turn failed."
VERDICT_MAX_ATTEMPTS = 2
VERDICT_MAX_TOKENS = 50_000
COUNCIL_MAX_TOKENS = 50_000
# Long Council and Verdict replies can approach the 50k output ceiling. The
# default 120s provider timeout is too short for those generations.
COUNCIL_VERDICT_LLM_TIMEOUT_SECONDS = 900.0
SECTION_READ_MAX_TOKENS = 800
VERDICT_DEFAULT_REASON = "Synthesized from model responses."
ULTIMATE_MODEL_SET_ID = "set-7edaefc8"
ULTIMATE_COUNCIL_FALLBACKS = {
    "openai/gpt-6-astra-pro": ["openai/gpt-6-astra", "openai/gpt-5.1"],
    "google/gemini-3.7-flash": ["google/gemini-3.6-flash"],
}


class TurnNoLongerWritable(Exception):
    """Raised internally when a turn was deleted or no longer accepts writes."""


async def is_turn_deleted(db: AsyncSession, turn_id: str) -> bool:
    result = await db.execute(
        select(Turn.id)
        .where(Turn.id == turn_id, Turn.deleted_at.is_(None))
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none() is None


@dataclass
class TurnContext:
    turn_id: str
    chat_id: str
    org_id: str
    project_id: str | None
    user_message: str
    model_ids: list[str]
    verdict_model_id: str
    strategy: Strategy
    model_set_name: str
    model_set_id: str | None = None
    council_runtime_context: str | None = None
    referee_instructions: str | None = None
    referee_system_prompt: str | None = None
    template_instructions: str | None = None
    user_brain_context: str | None = None
    rolling_chat_memory: str | None = None
    recent_conversation_context: str | None = None
    playbook_context: str | None = None
    document_sources: list[Any] = field(default_factory=list)
    document_section_cursor: int = 0
    document_resume_points: list[tuple[int, int]] = field(default_factory=list)
    skip_answer_seed: bool = False


@dataclass
class OrchestratorResult:
    model_answers: list[ModelAnswer] = field(default_factory=list)
    verdict: Verdict | None = None
    cost_records: list[CostRecord] = field(default_factory=list)


@dataclass
class ModelCallResult:
    model_id: str
    model_name: str
    response: Any | None = None
    error: Exception | None = None
    document_cursor: str | None = None


def format_llm_error(exc: Exception) -> str:
    """Surface the underlying OpenRouter message instead of opaque RetryError text."""
    if isinstance(exc, RetryError) and exc.last_attempt.failed:
        inner = exc.last_attempt.exception()
        if inner is not None:
            return str(inner)
    return str(exc)


def _response_label(index: int) -> str:
    """Stable anonymous label for a Council answer's position (Response A, B, ...).

    Used only in the Verdict-facing prompt so the Verdict model cannot infer
    which provider produced which answer from its display name.
    """
    letters = string.ascii_uppercase
    if index < len(letters):
        return f"Response {letters[index]}"
    first, second = divmod(index - len(letters), len(letters))
    return f"Response {letters[first]}{letters[second]}"


def _restore_model_attribution(text: str, name_by_label: dict[str, str]) -> str:
    """Swap anonymous Response labels back to real model names in user-facing text.

    A single regex pass over the original text (not sequential str.replace calls)
    so a restored model name can never itself be re-scanned and mistaken for
    another label, and \b boundaries keep "Response A" from matching inside
    unrelated text such as "Response Answer" or "Response AA".
    """
    if not text or not name_by_label:
        return text
    pattern = re.compile(
        "|".join(
            rf"\b{re.escape(label)}\b"
            for label in sorted(name_by_label, key=len, reverse=True)
        )
    )
    return pattern.sub(lambda match: name_by_label[match.group(0)], text)


def _verdict_fields(provider: Any, raw_text: str) -> tuple[str, str, dict[str, Any] | None]:
    """Extract verdict fields while preserving its structured evaluation payload.

    Strict JSON is preferred, but a verdict that arrives wrapped in prose or
    truncated by the token cap still carries the answer the user asked for.
    Returning the raw text keeps the turn usable instead of discarding it.
    """
    parsed = provider.parse_json_object_lenient(raw_text)
    fallback = (raw_text or "").strip()
    if not isinstance(parsed, dict):
        return fallback, VERDICT_DEFAULT_REASON, None

    text = parsed.get("text")
    text = text.strip() if isinstance(text, str) else ""
    reason = parsed.get("reason")
    reason = reason.strip() if isinstance(reason, str) else ""

    if not text:
        # Recovered JSON without a usable verdict body (e.g. truncated before
        # "text"): prefer the raw response over an empty verdict card.
        text = fallback
    if not reason:
        reason = VERDICT_DEFAULT_REASON
    return text, reason, parsed


def _validated_answer_scores(
    parsed: dict[str, Any] | None,
    answer_rows: list[ModelAnswer],
    label_by_model_id: dict[str, str],
) -> list[dict[str, Any]]:
    """Map Verdict scores from anonymous Response labels back to persisted answer IDs.

    The Verdict prompt never sees real model names (see `_response_label`), so its
    `evaluations[].model_name` field actually carries the anonymous label it was shown.
    """
    if not parsed:
        return []
    evaluations = parsed.get("evaluations")
    if not isinstance(evaluations, list):
        return []

    completed_by_label: dict[str, ModelAnswer] = {}
    duplicate_labels: set[str] = set()
    for row in answer_rows:
        if row.status != ModelAnswerStatus.COMPLETED:
            continue
        label = label_by_model_id.get(row.model_id)
        if label is None:
            continue
        if label in completed_by_label:
            duplicate_labels.add(label)
        completed_by_label[label] = row
    identifier_counts: dict[str, int] = {}
    for item in evaluations:
        if isinstance(item, dict) and isinstance(item.get("model_name"), str):
            label = item["model_name"].strip()
            if label:
                identifier_counts[label] = identifier_counts.get(label, 0) + 1

    valid: list[dict[str, Any]] = []
    for item in evaluations:
        if not isinstance(item, dict):
            logger.warning("verdict_evaluation_malformed")
            continue
        raw_label = item.get("model_name")
        label = raw_label.strip() if isinstance(raw_label, str) else ""
        if not label:
            logger.warning("verdict_evaluation_missing_model_name")
            continue
        if identifier_counts.get(label, 0) != 1 or label in duplicate_labels:
            logger.warning("verdict_evaluation_duplicate_model_name", model_name=label)
            continue
        row = completed_by_label.get(label)
        if row is None:
            logger.warning("verdict_evaluation_unknown_or_ineligible_model", model_name=label)
            continue
        score = item.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
            logger.warning(
                "verdict_evaluation_invalid_score",
                model_name=label,
                score=score,
            )
            continue
        valid.append(
            {"answer_id": str(row.id), "model_id": row.model_id, "score": score}
        )
    return valid


def _answer_score_update_statement(
    turn_id: str,
    evaluation: dict[str, Any],
):
    """Build the score update with VARCHAR semantics for legacy status columns."""
    return (
        update(ModelAnswer)
        .where(
            ModelAnswer.id == evaluation["answer_id"],
            ModelAnswer.turn_id == turn_id,
            func.lower(cast(ModelAnswer.status, String))
            == ModelAnswerStatus.COMPLETED.value,
        )
        .values(confidence=evaluation["score"])
    )


class TurnOrchestrator:
    """Enterprise orchestration engine for multi-model turns."""

    def __init__(self) -> None:
        self._prompts = get_prompt_engine()
        self._providers = get_provider_registry()

    async def _ensure_not_deleted(self, db: AsyncSession, turn_id: str) -> None:
        if await is_turn_deleted(db, turn_id):
            raise TurnNoLongerWritable

    def _active_turn_exists(self, turn_id: str):
        return exists().where(
            Turn.id == turn_id,
            Turn.status.in_(ACTIVE_TURN_STATUSES),
        )

    async def _lock_active_turn_for_persistence(self, db: AsyncSession, turn_id: str) -> None:
        result = await db.execute(
            select(Turn.id)
            .where(
                Turn.id == turn_id,
                Turn.status.in_(ACTIVE_TURN_STATUSES),
            )
            .with_for_update()
        )
        if result.scalar_one_or_none() is None:
            raise TurnNoLongerWritable

    async def _fresh_deletion_check(self, turn_id: str) -> bool:
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as deletion_db:
            return await is_turn_deleted(deletion_db, turn_id)

    async def _await_provider_complete(
        self,
        turn_id: str,
        provider_call: Awaitable[Any],
    ) -> Any:
        provider_task = asyncio.create_task(provider_call)
        try:
            while True:
                done, _ = await asyncio.wait(
                    {provider_task},
                    timeout=DELETION_POLL_INTERVAL_SECONDS,
                )
                if provider_task in done:
                    return await provider_task
                if await self._fresh_deletion_check(turn_id):
                    provider_task.cancel()
                    await asyncio.gather(provider_task, return_exceptions=True)
                    raise TurnNoLongerWritable
        except asyncio.CancelledError:
            if not provider_task.done():
                provider_task.cancel()
                await asyncio.gather(provider_task, return_exceptions=True)
            raise

    async def _get_answer(
        self, db: AsyncSession, turn_id: str, model_id: str
    ) -> ModelAnswer | None:
        result = await db.execute(
            select(ModelAnswer).where(
                ModelAnswer.turn_id == turn_id,
                ModelAnswer.model_id == model_id,
            )
        )
        return result.scalar_one_or_none()

    async def _turn_deleted_after_rollback(
        self,
        db: AsyncSession,
        turn_id: str,
    ) -> bool:
        return await is_turn_deleted(db, turn_id)

    async def _persist_answer_scores(
        self,
        db: AsyncSession,
        turn_id: str,
        answer_scores: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist optional Referee scores without poisoning verdict persistence."""
        persisted: list[dict[str, Any]] = []
        for evaluation in answer_scores:
            try:
                async with db.begin_nested():
                    updated = await db.execute(
                        _answer_score_update_statement(turn_id, evaluation)
                    )
                    if updated.rowcount != 1:
                        raise RuntimeError("validated answer score did not update one row")
                persisted.append(evaluation)
            except (SQLAlchemyError, RuntimeError) as exc:
                logger.error(
                    "verdict_answer_score_persistence_failed",
                    turn_id=turn_id,
                    answer_id=evaluation["answer_id"],
                    score=evaluation["score"],
                    operation="update_model_answer_confidence",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
        return persisted

    def _sources(self, ctx: TurnContext) -> list[DocumentSource]:
        sources: list[DocumentSource] = []
        for item in ctx.document_sources:
            if isinstance(item, DocumentSource):
                sources.append(item)
                continue
            sources.append(
                DocumentSource(
                    filename=str(item.get("filename") or "file"),
                    text=item.get("text"),
                    status=str(item.get("status") or "ready"),
                )
            )
        return sources

    def _references_for_call(self, ctx: TurnContext) -> str | None:
        if ctx.document_sources:
            return strip_baked_attachment_block(ctx.council_runtime_context)
        return ctx.council_runtime_context

    async def _read_document_sections(
        self,
        ctx: TurnContext,
        *,
        provider: Any,
        model_id: str,
        model_slug: str,
        prepared: PreparedModelContext,
    ) -> list[dict]:
        findings = [
            finding
            for finding in load_section_progress(ctx.turn_id, model_id)
            if not finding.get("failed")
        ]
        done = completed_section_indexes(findings)
        for section in prepared.sections:
            indexes = section.get("section_indexes") or []
            if indexes and set(indexes).issubset(done):
                continue
            finding = await self._read_one_section(
                ctx,
                provider=provider,
                model_slug=model_slug,
                prepared=prepared,
                section=section,
            )
            findings.append(finding)
            if not finding.get("failed"):
                save_section_progress(ctx.turn_id, model_id, findings)
        return findings

    async def _read_one_section(
        self,
        ctx: TurnContext,
        *,
        provider: Any,
        model_slug: str,
        prepared: PreparedModelContext,
        section: dict,
        depth: int = 0,
    ) -> dict:
        system = (
            "You are reading one batch of an attached document for the user's request. "
            "Extract every fact that could matter. "
            "Quote distinctive names, numbers, and requirements from this batch only. "
            "If nothing in this batch matters, reply: No matching facts in this section.\n\n"
            f"File: {section['filename']}\n"
            f"Section: {section['label']}\n"
            f"{section['text']}"
        )

        async def _call() -> Any:
            return await self._await_provider_complete(
                ctx.turn_id,
                provider.complete(
                    system=system,
                    user=ctx.user_message,
                    model=model_slug,
                    max_tokens=min(
                        SECTION_READ_MAX_TOKENS,
                        prepared.reserved_output_tokens or SECTION_READ_MAX_TOKENS,
                    ),
                ),
            )

        try:
            response = await _call()
        except (asyncio.CancelledError, TurnNoLongerWritable):
            raise
        except Exception as exc:
            if (
                is_context_overflow_error(exc)
                and depth < 3
                and len(section.get("text") or "") > 1_000
            ):
                text = section["text"]
                midpoint = len(text) // 2
                halves = []
                for suffix, piece in (("a", text[:midpoint]), ("b", text[midpoint:])):
                    child = dict(section)
                    child["text"] = piece
                    child["label"] = f"{section['label']} {suffix}"
                    halves.append(
                        await self._read_one_section(
                            ctx,
                            provider=provider,
                            model_slug=model_slug,
                            prepared=prepared,
                            section=child,
                            depth=depth + 1,
                        )
                    )
                return {
                    "filename": section["filename"],
                    "label": section["label"],
                    "index": section.get("index"),
                    "section_indexes": section.get("section_indexes") or [],
                    "text": "\n".join(item.get("text") or "" for item in halves),
                    "failed": all(item.get("failed") for item in halves),
                }
            if depth == 0 and not is_context_overflow_error(exc):
                try:
                    response = await _call()
                except (asyncio.CancelledError, TurnNoLongerWritable):
                    raise
                except Exception as retry_exc:
                    exc = retry_exc
                    response = None
                else:
                    return self._section_finding(section, response.text or "", failed=False)
            else:
                response = None
            if response is None:
                logger.warning(
                    "document_section_read_failed",
                    turn_id=ctx.turn_id,
                    filename=section["filename"],
                    label=section["label"],
                    error_type=type(exc).__name__,
                )
                return self._section_finding(section, "This section could not be processed.", failed=True)
        return self._section_finding(section, response.text or "", failed=False)

    @staticmethod
    def _section_finding(section: dict, text: str, *, failed: bool) -> dict:
        return {
            "filename": section["filename"],
            "label": section["label"],
            "index": section.get("index"),
            "section_indexes": section.get("section_indexes") or [],
            "text": text,
            "failed": failed,
        }

    async def _reduce_findings(
        self,
        ctx: TurnContext,
        *,
        provider: Any,
        model_slug: str,
        prepared: PreparedModelContext,
        findings: list[dict],
    ) -> list[dict]:
        """Compress section notes until the final call can carry every successful one."""
        if len(findings) <= 1:
            return findings
        grouped: list[list[dict]] = []
        current: list[dict] = []
        current_chars = 0
        limit = 12_000
        for finding in findings:
            size = len(finding.get("text") or "")
            if current and current_chars + size > limit:
                grouped.append(current)
                current = []
                current_chars = 0
            current.append(finding)
            current_chars += size
        if current:
            grouped.append(current)
        if len(grouped) == len(findings):
            grouped = [findings[: max(1, len(findings) // 2)], findings[max(1, len(findings) // 2) :]]
            grouped = [group for group in grouped if group]
        reduced: list[dict] = []
        for group in grouped:
            if len(group) == 1:
                reduced.append(group[0])
                continue
            body = "\n\n".join(
                f"[{item.get('filename')} | {item.get('label')}]\n{item.get('text') or ''}"
                for item in group
            )
            system = (
                "Combine these section notes into one compact brief. "
                "Keep every distinctive name, number, requirement, and source file. "
                "Do not add facts that are not in the notes.\n\n"
                f"{body}"
            )
            try:
                response = await self._await_provider_complete(
                    ctx.turn_id,
                    provider.complete(
                        system=system,
                        user=ctx.user_message,
                        model=model_slug,
                        max_tokens=min(
                            SECTION_READ_MAX_TOKENS,
                            prepared.reserved_output_tokens or SECTION_READ_MAX_TOKENS,
                        ),
                    ),
                )
                indexes: list[int] = []
                for item in group:
                    indexes.extend(item.get("section_indexes") or [])
                reduced.append(
                    {
                        "filename": group[0].get("filename"),
                        "label": f"{group[0].get('label')} through {group[-1].get('label')}",
                        "index": group[0].get("index"),
                        "section_indexes": indexes,
                        "text": response.text or "",
                        "failed": False,
                    }
                )
            except (asyncio.CancelledError, TurnNoLongerWritable):
                raise
            except Exception:
                reduced.extend(group)
        return reduced or findings

    def _build_verdict_request(
        self,
        ctx: TurnContext,
        answer_context: list[dict[str, Any]],
    ) -> tuple[str, int]:
        is_referee = ctx.strategy == Strategy.REFEREE
        verdict_user = "Produce the verdict JSON now."
        shared = dict(
            strategy=ctx.strategy.value,
            user_message=ctx.user_message,
            strict_referee_behavior=ctx.referee_system_prompt if is_referee else None,
            referee_instructions=None if is_referee else ctx.referee_instructions,
            custom_instructions=None if is_referee else ctx.referee_instructions,
            template_instructions=None if is_referee else ctx.template_instructions,
            user_brain_context=ctx.user_brain_context,
            rolling_chat_memory=ctx.rolling_chat_memory,
            recent_conversation_context=ctx.recent_conversation_context,
            playbook_context=ctx.playbook_context,
        )
        empty_answers = [{**item, "text": ""} for item in answer_context]
        fixed = self._prompts.verdict_prompt(
            **shared,
            model_answers=empty_answers,
            supporting_context=None,
        )
        window, source = lookup_context_window(ctx.verdict_model_id)
        supported_output, _output_source = lookup_model_output_limit(
            get_model(ctx.verdict_model_id).provider_model
        )
        requested_output = min(VERDICT_MAX_TOKENS, supported_output)
        reserved = output_reserve(window, requested_output)
        if reserved is None:
            raise DocumentContextOverflow(
                f"The verdict prompt for {ctx.verdict_model_id} was not sent. "
                f"Its context window ({window} tokens, {source}) cannot reserve a reply."
            )
        remainder = (
            window
            - reserved
            - SAFETY_MARGIN_TOKENS
            - estimate_tokens(fixed)
            - estimate_tokens(verdict_user)
        )
        if remainder < 0:
            raise DocumentContextOverflow(
                f"The verdict prompt for {ctx.verdict_model_id} was not sent. "
                "System instructions already exceed the model context budget."
            )
        references = self._references_for_call(ctx)
        has_supporting = bool(self._sources(ctx)) or bool((references or "").strip())
        document_budget = max(remainder // 2, 0) if has_supporting else 0
        answer_budget = remainder - document_budget
        prepared = prepare_model_context(
            model_id=ctx.verdict_model_id,
            user_message=ctx.user_message,
            fixed_system=fixed,
            references=references,
            documents=self._sources(ctx),
            requested_output_tokens=requested_output,
            context_window=window,
            window_source=source,
            runtime_token_budget=document_budget,
            plan_complete_sections=False,
        )
        if prepared.overflow_message:
            raise DocumentContextOverflow(prepared.overflow_message)
        texts = cap_answer_texts(
            [str(item.get("text") or "") for item in answer_context],
            answer_budget,
        )
        fitted_answers = [
            {**item, "text": text} for item, text in zip(answer_context, texts, strict=False)
        ]
        system = self._prompts.verdict_prompt(
            **shared,
            model_answers=fitted_answers,
            supporting_context=prepared.runtime_context,
        )
        if context_exceeds_budget(system, verdict_user, window, reserved):
            omitted = cap_answer_texts(["" for _ in answer_context], 0)
            system = self._prompts.verdict_prompt(
                **shared,
                model_answers=[
                    {**item, "text": text}
                    for item, text in zip(answer_context, omitted, strict=False)
                ],
                supporting_context=prepared.runtime_context,
            )
        if context_exceeds_budget(system, verdict_user, window, reserved):
            raise DocumentContextOverflow(
                f"The assembled verdict prompt for {ctx.verdict_model_id} exceeds its "
                f"context budget ({window} tokens, {source}) and was not sent."
            )
        return system, reserved

    async def run(
        self,
        db: AsyncSession,
        ctx: TurnContext,
        on_event: EventCallback | None = None,
    ) -> OrchestratorResult:
        async def emit(event: str, data: dict[str, Any]) -> None:
            if on_event:
                await on_event(event, data)

        async def rollback_quietly() -> None:
            try:
                await db.rollback()
            except Exception:
                logger.warning("orchestrator_rollback_failed", turn_id=ctx.turn_id)

        result = OrchestratorResult()

        # Streaming calls arrive with a service-owned RUNNING claim. Direct unseeded calls
        # atomically claim their freshly-created pending turn here before provider work.
        if ctx.skip_answer_seed:
            active = await db.execute(
                select(Turn.id).where(
                    Turn.id == ctx.turn_id,
                    Turn.status == TurnStatus.RUNNING,
                )
            )
            if active.scalar_one_or_none() is None:
                await rollback_quietly()
                return result
        else:
            claimed = await db.execute(
                update(Turn)
                .where(
                    Turn.id == ctx.turn_id,
                    Turn.status == TurnStatus.PENDING,
                )
                .values(status=TurnStatus.RUNNING)
            )
            if claimed.rowcount != 1:
                await rollback_quietly()
                return result

        if ctx.skip_answer_seed:
            await db.execute(
                update(ModelAnswer)
                .where(
                    ModelAnswer.turn_id == ctx.turn_id,
                    ModelAnswer.model_id.in_(ctx.model_ids),
                    self._active_turn_exists(ctx.turn_id),
                )
                .values(status=ModelAnswerStatus.RUNNING)
            )
        else:
            await self._ensure_not_deleted(db, ctx.turn_id)
            for model_id in ctx.model_ids:
                db.add(
                    ModelAnswer(
                        turn_id=ctx.turn_id,
                        model_id=model_id,
                        status=ModelAnswerStatus.RUNNING,
                    )
                )
        await db.commit()

        # Phase 1: parallel model answers
        try:
            await self._ensure_not_deleted(db, ctx.turn_id)
        except TurnNoLongerWritable:
            await rollback_quietly()
            return result

        await emit("turn_started", {"turn_id": str(ctx.turn_id), "models": ctx.model_ids})
        for model_id in ctx.model_ids:
            await emit("model_answer_started", {"model_id": model_id})

        async def call_model(model_id: str) -> ModelCallResult:
            model = get_model(model_id)
            prompt_fields = dict(
                user_message=ctx.user_message,
                model_id=model.id,
                model_name=model.name,
                vendor=model.vendor,
                model_set_name=ctx.model_set_name,
                user_brain_context=ctx.user_brain_context,
                rolling_chat_memory=ctx.rolling_chat_memory,
                recent_conversation_context=ctx.recent_conversation_context,
                playbook_context=ctx.playbook_context,
            )

            try:
                provider = self._providers.get_provider(model.provider)
                fixed_system = self._prompts.model_answer_prompt(
                    **prompt_fields,
                    council_runtime_context=None,
                )
                progress = load_section_progress(ctx.turn_id, model_id)
                prepared = prepare_model_context(
                    model_id=model_id,
                    user_message=ctx.user_message,
                    fixed_system=fixed_system,
                    references=self._references_for_call(ctx),
                    documents=self._sources(ctx),
                    requested_output_tokens=min(
                        COUNCIL_MAX_TOKENS,
                        lookup_model_output_limit(model.provider_model)[0],
                    ),
                    plan_complete_sections=True,
                    completed_section_indexes=completed_section_indexes(progress),
                )
                if prepared.overflow_message:
                    raise DocumentContextOverflow(prepared.overflow_message)
                runtime = prepared.runtime_context
                findings: list[dict] = []
                if prepared.sections or progress:
                    findings = await self._read_document_sections(
                        ctx,
                        provider=provider,
                        model_id=model_id,
                        model_slug=model.provider_model,
                        prepared=prepared,
                    )
                    for _round in range(6):
                        runtime = render_section_findings(prepared, findings)
                        trial = self._prompts.model_answer_prompt(
                            **prompt_fields,
                            council_runtime_context=runtime,
                        )
                        omitted = "Section findings omitted" in (runtime or "")
                        too_big = context_exceeds_budget(
                            trial,
                            ctx.user_message,
                            prepared.window_tokens,
                            prepared.reserved_output_tokens,
                        )
                        if not omitted and not too_big:
                            break
                        if len(findings) <= 1 and not too_big:
                            break
                        findings = await self._reduce_findings(
                            ctx,
                            provider=provider,
                            model_slug=model.provider_model,
                            prepared=prepared,
                            findings=findings,
                        )
                    runtime = render_section_findings(prepared, findings)
                system = self._prompts.model_answer_prompt(
                    **prompt_fields,
                    council_runtime_context=runtime,
                )
                if context_exceeds_budget(
                    system,
                    ctx.user_message,
                    prepared.window_tokens,
                    prepared.reserved_output_tokens,
                ):
                    raise DocumentContextOverflow(
                        f"The assembled prompt for {model_id} exceeds its context budget "
                        f"({prepared.window_tokens} tokens, {prepared.window_source}) and was not sent."
                    )
                max_tokens = prepared.reserved_output_tokens
                fallback_chain = None
                if ctx.model_set_id == ULTIMATE_MODEL_SET_ID:
                    fallback_chain = ULTIMATE_COUNCIL_FALLBACKS.get(model.provider_model)
                if fallback_chain is None:
                    response = None
                    for pack_attempt in range(3):
                        try:
                            response = await self._await_provider_complete(
                                ctx.turn_id,
                                provider.complete(
                                    system=system,
                                    user=ctx.user_message,
                                    model=model.provider_model,
                                    max_tokens=max_tokens,
                                    timeout=COUNCIL_VERDICT_LLM_TIMEOUT_SECONDS,
                                ),
                            )
                            break
                        except (asyncio.CancelledError, TurnNoLongerWritable):
                            raise
                        except Exception as exc:
                            if not is_context_overflow_error(exc) or pack_attempt == 2 or not findings:
                                raise
                            findings = await self._reduce_findings(
                                ctx,
                                provider=provider,
                                model_slug=model.provider_model,
                                prepared=prepared,
                                findings=findings,
                            )
                            runtime = render_section_findings(prepared, findings)
                            system = self._prompts.model_answer_prompt(
                                **prompt_fields,
                                council_runtime_context=runtime,
                            )
                    if response is None:
                        raise DocumentContextOverflow(
                            f"The assembled prompt for {model_id} was not sent after repacking."
                        )
                else:
                    candidates = [model.provider_model, *fallback_chain]
                    for index, candidate in enumerate(candidates):
                        await self._ensure_not_deleted(db, ctx.turn_id)
                        log_fields = {
                            "turn_id": ctx.turn_id,
                            "model_set_id": ctx.model_set_id,
                            "requested_model": model.provider_model,
                            "attempted_model": candidate,
                            "fallback_index": index,
                            "fallback_used": index > 0,
                        }
                        candidate_window, candidate_window_source = (
                            lookup_context_window_for_slug(candidate)
                        )
                        candidate_output_limit, _candidate_output_source = (
                            lookup_model_output_limit(candidate)
                        )
                        candidate_max_tokens = output_reserve(
                            candidate_window,
                            min(COUNCIL_MAX_TOKENS, candidate_output_limit),
                        )
                        if candidate_max_tokens is None or context_exceeds_budget(
                            system,
                            ctx.user_message,
                            candidate_window,
                            candidate_max_tokens,
                        ):
                            logger.warning(
                                "council_fallback_skipped_context_budget",
                                **log_fields,
                                context_window=candidate_window,
                                context_window_source=candidate_window_source,
                                output_tokens=candidate_max_tokens,
                            )
                            if index == len(candidates) - 1:
                                raise DocumentContextOverflow(
                                    f"The assembled prompt for fallback model {candidate} exceeds its "
                                    f"context budget ({candidate_window} tokens, {candidate_window_source}) and was not sent."
                                )
                            continue
                        try:
                            response = await self._await_provider_complete(
                                ctx.turn_id,
                                provider.complete(
                                    system=system,
                                    user=ctx.user_message,
                                    model=candidate,
                                    max_tokens=candidate_max_tokens,
                                    timeout=COUNCIL_VERDICT_LLM_TIMEOUT_SECONDS,
                                    allow_provider_fallbacks=True,
                                ),
                            )
                        except (asyncio.CancelledError, TurnNoLongerWritable):
                            raise
                        except Exception as exc:
                            reason = council_fallback_reason(exc)
                            logger.warning(
                                "council_model_attempt_failed",
                                **log_fields,
                                failure_reason=reason or "non_fallback_error",
                                error_type=type(exc).__name__,
                            )
                            if reason is None or index == len(candidates) - 1:
                                raise
                            continue
                        raw = response.raw if isinstance(response.raw, dict) else {}
                        logger.info(
                            "council_model_completed", **log_fields,
                            actual_model=raw.get("model"),
                        )
                        break
                return ModelCallResult(
                    model_id=model_id,
                    model_name=model.name,
                    response=response,
                )
            except asyncio.CancelledError:
                raise
            except TurnNoLongerWritable:
                raise
            except Exception as exc:
                return ModelCallResult(model_id=model_id, model_name=model.name, error=exc)

        async def persist_model_result(call_result: ModelCallResult) -> None:
            if call_result.error is not None:
                message = format_llm_error(call_result.error)
                logger.warning(
                    "model_answer_failed", model_id=call_result.model_id, error=message
                )
                await self._lock_active_turn_for_persistence(db, ctx.turn_id)
                updated = await db.execute(
                    update(ModelAnswer)
                    .where(
                        ModelAnswer.turn_id == ctx.turn_id,
                        ModelAnswer.model_id == call_result.model_id,
                    )
                    .values(status=ModelAnswerStatus.FAILED, error_message=message)
                )
                if updated.rowcount != 1:
                    await rollback_quietly()
                    return
                await db.commit()
                await emit(
                    "model_answer_failed",
                    {
                        "model_id": call_result.model_id,
                        "code": MODEL_ANSWER_FAILED_CODE,
                        "error": MODEL_ANSWER_FAILED_MESSAGE,
                    },
                )
                return

            response = call_result.response
            if response is None:
                await rollback_quietly()
                return

            # Persist / emit only the OpenRouter-reported charge (never estimate).
            reported_cost = response.cost_usd
            stored_cost = float(reported_cost) if reported_cost is not None else 0.0
            await self._lock_active_turn_for_persistence(db, ctx.turn_id)
            answer_text = strip_document_cursors(response.text or "")
            updated = await db.execute(
                update(ModelAnswer)
                .where(
                    ModelAnswer.turn_id == ctx.turn_id,
                    ModelAnswer.model_id == call_result.model_id,
                )
                .values(
                    text=answer_text,
                    confidence=None,
                    tokens_input=response.tokens_input,
                    tokens_output=response.tokens_output,
                    cost_usd=stored_cost,
                    status=ModelAnswerStatus.COMPLETED,
                    error_message=None,
                )
            )
            if updated.rowcount != 1:
                await rollback_quietly()
                return

            cost = CostRecord(
                org_id=ctx.org_id,
                chat_id=ctx.chat_id,
                project_id=ctx.project_id,
                turn_id=ctx.turn_id,
                model_id=call_result.model_id,
                kind=UsageKind.ANSWER,
                tokens_input=response.tokens_input,
                tokens_output=response.tokens_output,
                cost_usd=stored_cost,
            )
            db.add(cost)
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
                if await self._turn_deleted_after_rollback(
                    db,
                    ctx.turn_id,
                ):
                    raise TurnNoLongerWritable
                raise
            result.cost_records.append(cost)
            await emit(
                "model_answer_completed",
                {
                    "model_id": call_result.model_id,
                    "model_name": call_result.model_name,
                    "text": answer_text,
                    "confidence": None,
                    "tokens_input": response.tokens_input,
                    "tokens_output": response.tokens_output,
                    "cost_usd": reported_cost,
                },
            )

        # Capability metadata is needed for output reservations even when the
        # current turn has no document attachments.
        await get_pricing_service().ensure_context_metadata()

        all_tasks = [asyncio.create_task(call_model(model_id)) for model_id in ctx.model_ids]

        async def cancel_outstanding() -> None:
            for task in all_tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*all_tasks, return_exceptions=True)

        try:
            # Await every selected Council member and persist results as they finish.
            for task in asyncio.as_completed(all_tasks):
                await persist_model_result(await task)
        except TurnNoLongerWritable:
            await cancel_outstanding()
            await rollback_quietly()
            return result
        except asyncio.CancelledError:
            await cancel_outstanding()
            raise

        try:
            try:
                await self._ensure_not_deleted(db, ctx.turn_id)
            except TurnNoLongerWritable:
                await rollback_quietly()
                await cancel_outstanding()
                return result

            fresh_answers = await db.execute(
                select(ModelAnswer).where(ModelAnswer.turn_id == ctx.turn_id)
            )
            answer_rows = {row.model_id: row for row in fresh_answers.scalars().all()}
            await db.commit()

            for model_id in ctx.model_ids:
                if answer_rows.get(model_id) is None:
                    await cancel_outstanding()
                    return result

            answer_context = []
            for model_id in ctx.model_ids:
                row = answer_rows[model_id]
                if row.status != ModelAnswerStatus.COMPLETED:
                    continue
                model = get_model(model_id)
                answer_context.append(
                    {
                        "model_id": model_id,
                        "model_name": model.name,
                        "text": row.text or "",
                        "failed": row.status != ModelAnswerStatus.COMPLETED,
                        "error_message": row.error_message,
                    }
                )

            failed_count = sum(
                answer_rows[model_id].status != ModelAnswerStatus.COMPLETED
                for model_id in ctx.model_ids
            )
            if not answer_context:
                try:
                    await self._lock_active_turn_for_persistence(db, ctx.turn_id)
                except TurnNoLongerWritable:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                failed_update = await db.execute(
                    update(Turn)
                    .where(Turn.id == ctx.turn_id)
                    .values(
                        status=TurnStatus.FAILED,
                        error_message="All models failed to respond",
                    )
                )
                if failed_update.rowcount != 1:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                await db.commit()
                await emit("turn_failed", {"code": TURN_FAILED_CODE, "error": TURN_FAILED_MESSAGE})
                return result

            # A one-member Council is a normal single-AI turn. Its persisted answer
            # is final, so do not invoke or account for a Referee. This deliberately
            # uses selected membership rather than the number of successful calls.
            if len(ctx.model_ids) == 1:
                final_status = TurnStatus.PARTIAL if failed_count else TurnStatus.COMPLETED
                try:
                    await self._lock_active_turn_for_persistence(db, ctx.turn_id)
                except TurnNoLongerWritable:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                turn_updated = await db.execute(
                    update(Turn)
                    .where(Turn.id == ctx.turn_id)
                    .values(status=final_status, error_message=None)
                )
                if turn_updated.rowcount != 1:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                await db.commit()
                try:
                    await self._ensure_not_deleted(db, ctx.turn_id)
                except TurnNoLongerWritable:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                clear_section_progress(ctx.turn_id)
                await emit(
                    "turn_completed",
                    {"turn_id": str(ctx.turn_id), "status": final_status.value},
                )
                return result

            # Phase 2: Verdict uses all completed selected Council answers.
            try:
                await self._ensure_not_deleted(db, ctx.turn_id)
            except TurnNoLongerWritable:
                await rollback_quietly()
                await cancel_outstanding()
                return result

            await emit("verdict_started", {"model_id": ctx.verdict_model_id})

            # Blind evaluation: the Verdict prompt gets positional "Response A/B/..."
            # labels instead of real model names, so it cannot infer or favor any
            # Council member (including itself) by identity. The mapping stays
            # local to this turn and is used only to restore real names afterward.
            label_by_model_id: dict[str, str] = {}
            name_by_label: dict[str, str] = {}
            for index, item in enumerate(answer_context):
                label = _response_label(index)
                label_by_model_id[item["model_id"]] = label
                name_by_label[label] = item["model_name"]
            anon_answer_context = [
                {**item, "model_name": label_by_model_id[item["model_id"]]}
                for item in answer_context
            ]

            verdict_model = get_model(ctx.verdict_model_id)
            provider = self._providers.get_provider(verdict_model.provider)
            try:
                verdict_system, verdict_max_tokens = self._build_verdict_request(
                    ctx, anon_answer_context
                )
            except DocumentContextOverflow as exc:
                verdict_system = None
                verdict_max_tokens = 0
                overflow_text = str(exc)
            else:
                overflow_text = None

            try:
                await self._ensure_not_deleted(db, ctx.turn_id)
                if overflow_text is not None:
                    verdict_response = type(
                        "BudgetVerdict",
                        (),
                        {
                            "text": overflow_text,
                            "tokens_input": 0,
                            "tokens_output": 0,
                            "cost_usd": 0,
                            "raw": {},
                        },
                    )()
                else:
                    # A transient provider error or a non-JSON response used to discard
                    # a finished council. Retry once, then keep the raw text.
                    verdict_response = None
                    last_error: Exception | None = None
                    for attempt in range(VERDICT_MAX_ATTEMPTS):
                        try:
                            verdict_response = await self._await_provider_complete(
                                ctx.turn_id,
                                provider.complete(
                                    system=verdict_system,
                                    user="Produce the verdict JSON now.",
                                    model=verdict_model.provider_model,
                                    max_tokens=verdict_max_tokens,
                                    timeout=COUNCIL_VERDICT_LLM_TIMEOUT_SECONDS,
                                ),
                            )
                            break
                        except (asyncio.CancelledError, TurnNoLongerWritable):
                            raise
                        except Exception as exc:  # noqa: BLE001 - retried below
                            last_error = exc
                            if attempt + 1 >= VERDICT_MAX_ATTEMPTS:
                                raise
                            logger.warning(
                                "verdict_attempt_failed",
                                attempt=attempt + 1,
                                error=format_llm_error(exc),
                            )
                            await self._ensure_not_deleted(db, ctx.turn_id)

                    if verdict_response is None:  # pragma: no cover - defensive
                        raise last_error or RuntimeError("Verdict model returned no response")

                await self._ensure_not_deleted(db, ctx.turn_id)
                verdict_text, verdict_reason, parsed_verdict = _verdict_fields(
                    provider, verdict_response.text
                )
                if not verdict_text:
                    raise ValueError("Verdict model returned an empty response")
                verdict_text = strip_document_cursors(verdict_text)
                verdict_text = _restore_model_attribution(verdict_text, name_by_label)
                verdict_reason = _restore_model_attribution(verdict_reason, name_by_label)

                answer_scores = _validated_answer_scores(
                    parsed_verdict,
                    list(answer_rows.values()),
                    label_by_model_id,
                )

                final_status = TurnStatus.PARTIAL if failed_count else TurnStatus.COMPLETED
                await self._lock_active_turn_for_persistence(db, ctx.turn_id)
                persisted_answer_scores = await self._persist_answer_scores(
                    db,
                    ctx.turn_id,
                    answer_scores,
                )
                reported_verdict_cost = verdict_response.cost_usd
                stored_verdict_cost = (
                    float(reported_verdict_cost) if reported_verdict_cost is not None else 0.0
                )
                verdict_row = Verdict(
                    turn_id=ctx.turn_id,
                    model_id=ctx.verdict_model_id,
                    strategy=ctx.strategy,
                    text=verdict_text,
                    reason=verdict_reason,
                    tokens_input=verdict_response.tokens_input,
                    tokens_output=verdict_response.tokens_output,
                    cost_usd=stored_verdict_cost,
                )
                db.add(verdict_row)
                result.verdict = verdict_row
                await db.flush()

                await self._ensure_not_deleted(db, ctx.turn_id)
                cost = CostRecord(
                    org_id=ctx.org_id,
                    chat_id=ctx.chat_id,
                    project_id=ctx.project_id,
                    turn_id=ctx.turn_id,
                    model_id=ctx.verdict_model_id,
                    kind=UsageKind.VERDICT,
                    tokens_input=verdict_response.tokens_input,
                    tokens_output=verdict_response.tokens_output,
                    cost_usd=stored_verdict_cost,
                )
                db.add(cost)
                result.cost_records.append(cost)
                await db.flush()

                turn_updated = await db.execute(
                    update(Turn)
                    .where(Turn.id == ctx.turn_id)
                    .values(status=final_status, error_message=None)
                )
                if turn_updated.rowcount != 1:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                await db.commit()
                await self._ensure_not_deleted(db, ctx.turn_id)

                await emit(
                    "verdict_completed",
                    {
                        "id": str(verdict_row.id),
                        "model_id": ctx.verdict_model_id,
                        "strategy": ctx.strategy.value,
                        "text": verdict_row.text,
                        "reason": verdict_row.reason,
                        "answer_scores": persisted_answer_scores,
                        "tokens_input": verdict_row.tokens_input,
                        "tokens_output": verdict_row.tokens_output,
                        "cost_usd": reported_verdict_cost,
                    },
                )
            except asyncio.CancelledError:
                raise
            except TurnNoLongerWritable:
                await rollback_quietly()
                await cancel_outstanding()
                return result
            except Exception as exc:
                message = format_llm_error(exc)
                logger.error(
                    "verdict_failed",
                    turn_id=ctx.turn_id,
                    operation="persist_verdict",
                    error_type=type(exc).__name__,
                    error=message,
                )
                # PostgreSQL leaves the transaction unusable after a statement
                # failure. Roll back before issuing deletion or status queries so
                # the original error is not masked by InFailedSQLTransactionError.
                await rollback_quietly()
                if await is_turn_deleted(db, ctx.turn_id):
                    await cancel_outstanding()
                    return result
                try:
                    await self._lock_active_turn_for_persistence(db, ctx.turn_id)
                except TurnNoLongerWritable:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                failed_update = await db.execute(
                    update(Turn)
                    .where(Turn.id == ctx.turn_id)
                    .values(
                        status=TurnStatus.FAILED,
                        error_message=f"Verdict generation failed: {message}",
                    )
                )
                if failed_update.rowcount != 1:
                    await rollback_quietly()
                    await cancel_outstanding()
                    return result
                await db.commit()
                await emit("turn_failed", {"code": TURN_FAILED_CODE, "error": TURN_FAILED_MESSAGE})
                return result

            if await is_turn_deleted(db, ctx.turn_id):
                await rollback_quietly()
                await cancel_outstanding()
                return result
            clear_section_progress(ctx.turn_id)
            await emit(
                "turn_completed",
                {
                    "turn_id": str(ctx.turn_id),
                    "status": (TurnStatus.PARTIAL if failed_count else TurnStatus.COMPLETED).value,
                },
            )
            return result
        except TurnNoLongerWritable:
            await cancel_outstanding()
            await rollback_quietly()
            return result
        except asyncio.CancelledError:
            await cancel_outstanding()
            raise


_orchestrator: TurnOrchestrator | None = None


def get_orchestrator() -> TurnOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = TurnOrchestrator()
    return _orchestrator
