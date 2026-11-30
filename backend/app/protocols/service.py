"""Protocol Builder service: pure functions taking ``(db, auth, ...)``.

Rules enforced here (the router only maps HTTP to these calls):

- Per addiction, one job at a time: no generate / retry / correction / approve while
  any of its documents is queued|generating|revising or any correction queued|applying.
  The addiction row is locked (``FOR UPDATE`` on PostgreSQL) for those checks so a
  double click cannot start two jobs.
- The "current" document of a kind is its newest version that is neither superseded
  nor a failed correction draft (a failed draft is discarded; its parent stays current).
  An approved version stays approved while a newer draft of it is reviewed, until a
  newer version is approved.
- Nothing runs for a resource plan without an approved framework.
- The example addiction (Alcohol) is never generated, corrected, approved or deleted.

Lists and summaries (polled while a run is going) read every version's light columns
only; full text is loaded for the current documents the workspace shows.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from sqlalchemy import delete, func, inspect, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from starlette.datastructures import Headers

from app.core.config import get_settings
from app.core.dependencies import AuthContext
from app.core.exceptions import (
    ConflictError,
    InvalidAttachmentError,
    NotFoundError,
    UnprocessableError,
    UnsupportedAttachmentTypeError,
)
from app.core.logging import get_logger
from app.db.models import (
    ProtocolAddiction,
    ProtocolCorrection,
    ProtocolDocument,
    ProtocolFile,
    ProtocolPrompt,
    ProtocolRule,
    User,
)
from app.protocols import worker as protocol_worker
from app.protocols.constants import (
    ACTIVE_CORRECTION_STATUSES,
    ACTIVE_DOC_STATUSES,
    CORRECTION_APPLIED,
    CORRECTION_FAILED,
    CORRECTION_QUEUED,
    DOC_APPROVED,
    DOC_FAILED,
    DOC_INCOMPLETE,
    DOC_QUEUED,
    DOC_READY,
    DOC_SUPERSEDED,
    FILE_ROLE_EXTRA,
    FIXED_FILE_ROLES,
    KIND_FRAMEWORK,
    KIND_RESOURCE_PLAN,
    KINDS,
    RULE_DECISION_PENDING,
    RULE_SCOPE_ADDICTION,
    RULE_SCOPE_GLOBAL,
    document_label,
    parts_for,
)
from app.protocols.docx_export import markdown_to_docx
from app.protocols.generation import approved_framework_for
from app.schemas.protocol_builder import (
    AddictionDetail,
    AddictionSummary,
    CorrectionOut,
    DocState,
    DocumentOut,
    DocumentVersion,
    FileMeta,
    FileOut,
    PartOut,
    PromptOut,
    PromptsOut,
    RuleOut,
)
from app.services.attachment_types import DOCX_CONTENT_TYPE
from app.services.chat_attachment_storage import cleanup_path, stream_upload_to_temp_file
from app.services.chat_attachment_text import extract_attachment_text_from_path
from app.services.library_service import library_service

logger = get_logger(__name__)

ALLOWED_UPLOAD_EXTENSIONS = (".txt", ".md", ".docx")
CORRECTABLE_STATUSES = (DOC_READY, DOC_INCOMPLETE, DOC_APPROVED)
RULE_ALREADY_DECIDED = "This correction's rule was already decided."
_FILENAME_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


# --------------------------------------------------------------------------- lookups


async def _user_names(db: AsyncSession, user_ids: Iterable[str | None]) -> dict[str, str]:
    ids = {user_id for user_id in user_ids if user_id}
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
    return {str(user_id): name for user_id, name in rows.all()}


async def _get_addiction(
    db: AsyncSession, auth: AuthContext, addiction_id: str, *, lock: bool = False
) -> ProtocolAddiction:
    query = select(ProtocolAddiction).where(
        ProtocolAddiction.id == addiction_id, ProtocolAddiction.org_id == auth.org_id
    )
    if lock:
        query = query.with_for_update()
    addiction = await db.scalar(query)
    if addiction is None:
        raise NotFoundError("Addiction", addiction_id)
    return addiction


async def _get_document(db: AsyncSession, auth: AuthContext, document_id: str) -> ProtocolDocument:
    doc = await db.scalar(
        select(ProtocolDocument).where(
            ProtocolDocument.id == document_id, ProtocolDocument.org_id == auth.org_id
        )
    )
    if doc is None:
        raise NotFoundError("Document", document_id)
    return doc


async def _documents_of(db: AsyncSession, addiction_ids: Iterable[str]) -> list[ProtocolDocument]:
    """Every version of these addictions' documents, newest first, without their text.

    ``content_markdown`` and ``parts_json`` are deferred: read them only on documents
    passed through ``_with_text`` (or loaded with ``_get_document``).
    """
    ids = list(addiction_ids)
    if not ids:
        return []
    return list(
        (
            await db.scalars(
                select(ProtocolDocument)
                .where(ProtocolDocument.addiction_id.in_(ids))
                .options(defer(ProtocolDocument.content_markdown), defer(ProtocolDocument.parts_json))
                .order_by(ProtocolDocument.version.desc())
            )
        ).all()
    )


async def _with_text(db: AsyncSession, document_ids: list[str]) -> dict[str, ProtocolDocument]:
    """Load the full rows (text and parts) of these documents, by id."""
    if not document_ids:
        return {}
    docs = await db.scalars(select(ProtocolDocument).where(ProtocolDocument.id.in_(document_ids)))
    return {doc.id: doc for doc in docs.all()}


def _parts_missing_count(parts_json: Any) -> int:
    return sum(len(part.get("missing_ids") or []) for part in (parts_json or []) if isinstance(part, dict))


async def _missing_counts(db: AsyncSession, docs: Iterable[ProtocolDocument]) -> dict[str, int]:
    """Missing item count per document, reading ``parts_json`` only where it isn't loaded."""
    counts: dict[str, int] = {}
    unloaded: list[str] = []
    for doc in docs:
        if "parts_json" in inspect(doc).unloaded:
            unloaded.append(doc.id)
        else:
            counts[doc.id] = _parts_missing_count(doc.parts_json)
    if unloaded:
        rows = await db.execute(
            select(ProtocolDocument.id, ProtocolDocument.parts_json).where(ProtocolDocument.id.in_(unloaded))
        )
        counts.update({doc_id: _parts_missing_count(parts) for doc_id, parts in rows.all()})
    return counts


def _is_discarded_draft(doc: ProtocolDocument) -> bool:
    return doc.status == DOC_FAILED and doc.parent_document_id is not None


def _current_by_kind(docs: Iterable[ProtocolDocument]) -> dict[tuple[str, str], ProtocolDocument]:
    """(addiction_id, kind) → current document (``docs`` newest version first)."""
    current: dict[tuple[str, str], ProtocolDocument] = {}
    for doc in sorted(docs, key=lambda d: d.version, reverse=True):
        key = (doc.addiction_id, doc.kind)
        if key in current or doc.status == DOC_SUPERSEDED or _is_discarded_draft(doc):
            continue
        current[key] = doc
    return current


def _approved_frameworks(docs: Iterable[ProtocolDocument]) -> dict[str, ProtocolDocument]:
    """addiction_id → its newest approved framework (what ``approved_framework_for`` returns)."""
    approved: dict[str, ProtocolDocument] = {}
    for doc in sorted(docs, key=lambda d: d.version, reverse=True):
        if doc.kind == KIND_FRAMEWORK and doc.status == DOC_APPROVED:
            approved.setdefault(doc.addiction_id, doc)
    return approved


async def _current_document(
    db: AsyncSession, addiction_id: str, kind: str
) -> ProtocolDocument | None:
    docs = [d for d in await _documents_of(db, [addiction_id]) if d.kind == kind]
    return _current_by_kind(docs).get((addiction_id, kind))


async def _ensure_idle(db: AsyncSession, addiction: ProtocolAddiction) -> None:
    running_doc = await db.scalar(
        select(ProtocolDocument.id)
        .where(
            ProtocolDocument.addiction_id == addiction.id,
            ProtocolDocument.status.in_(ACTIVE_DOC_STATUSES),
        )
        .limit(1)
    )
    running_correction = await db.scalar(
        select(ProtocolCorrection.id)
        .join(ProtocolDocument, ProtocolDocument.id == ProtocolCorrection.document_id)
        .where(
            ProtocolDocument.addiction_id == addiction.id,
            ProtocolCorrection.status.in_(ACTIVE_CORRECTION_STATUSES),
        )
        .limit(1)
    )
    if running_doc is not None or running_correction is not None:
        raise ConflictError(
            f"A draft is already being written for {addiction.name}. Wait for it to finish."
        )


def _ensure_not_example(addiction: ProtocolAddiction, action: str) -> None:
    if addiction.is_example:
        raise ConflictError(f"{addiction.name} is the fixed example and cannot be {action}.")


async def _ensure_framework_approved(db: AsyncSession, addiction: ProtocolAddiction, kind: str) -> None:
    """A resource-plan run is built on the approved framework, so it needs one."""
    if kind == KIND_RESOURCE_PLAN and await approved_framework_for(db, addiction.id) is None:
        raise ConflictError("Approve the framework before generating the resource plan.")


# --------------------------------------------------------------------------- serializers


def doc_state(doc: ProtocolDocument | None, missing_counts: Mapping[str, int]) -> DocState | None:
    if doc is None:
        return None
    return DocState(
        document_id=doc.id,
        kind=doc.kind,
        version=doc.version,
        status=doc.status,
        progress_done=doc.progress_done or 0,
        progress_total=doc.progress_total or 0,
        missing_count=missing_counts.get(doc.id, 0),
        cost_usd=float(doc.cost_usd or 0.0),
        updated_at=doc.updated_at,
        approved_at=doc.approved_at,
    )


def document_out(doc: ProtocolDocument, names: dict[str, str]) -> DocumentOut:
    parts = [
        PartOut(
            key=str(part.get("key", "")),
            title=str(part.get("title", "")),
            status=str(part.get("status", "")),
            missing_ids=[str(i) for i in part.get("missing_ids") or []],
            markdown=str(part.get("markdown") or ""),
        )
        for part in (doc.parts_json or [])
        if isinstance(part, dict)
    ]
    return DocumentOut(
        id=doc.id,
        addiction_id=doc.addiction_id,
        kind=doc.kind,
        version=doc.version,
        status=doc.status,
        prompt_version=doc.prompt_version,
        model_id=doc.model_id or "",
        content_markdown=doc.content_markdown or "",
        parts=parts,
        progress_done=doc.progress_done or 0,
        progress_total=doc.progress_total or 0,
        error=doc.error,
        cost_usd=float(doc.cost_usd or 0.0),
        parent_document_id=doc.parent_document_id,
        created_at=doc.created_at,
        approved_at=doc.approved_at,
        approved_by_name=names.get(doc.approved_by or ""),
    )


def correction_out(correction: ProtocolCorrection, names: dict[str, str]) -> CorrectionOut:
    return CorrectionOut(
        id=correction.id,
        document_id=correction.document_id,
        text=correction.text,
        source=correction.source,
        status=correction.status,
        result_document_id=correction.result_document_id,
        rule_suggestion=correction.rule_suggestion,
        rule_decision=correction.rule_decision,
        error=correction.error,
        created_at=correction.created_at,
        created_by_name=names.get(correction.created_by or ""),
    )


async def _summaries(
    db: AsyncSession, addictions: list[ProtocolAddiction], docs: list[ProtocolDocument]
) -> list[dict[str, Any]]:
    """Summary fields of each addiction from ``docs`` (light, as ``_documents_of`` loads them)."""
    current = _current_by_kind(docs)
    approved = _approved_frameworks(docs)
    missing = await _missing_counts(db, [*current.values(), *approved.values()])
    return [
        {
            "id": addiction.id,
            "name": addiction.name,
            "notes": addiction.notes,
            "is_example": addiction.is_example,
            "position": addiction.position,
            "created_at": addiction.created_at,
            "framework": doc_state(current.get((addiction.id, KIND_FRAMEWORK)), missing),
            "resource_plan": doc_state(current.get((addiction.id, KIND_RESOURCE_PLAN)), missing),
            "approved_framework": doc_state(approved.get(addiction.id), missing),
        }
        for addiction in addictions
    ]


def _file_meta_query():
    return select(
        ProtocolFile.id,
        ProtocolFile.role,
        ProtocolFile.title,
        func.length(ProtocolFile.content_text),
        ProtocolFile.addiction_id,
        ProtocolFile.created_at,
    )


def _file_meta(row: Any) -> FileMeta:
    file_id, role, title, size, addiction_id, created_at = row
    return FileMeta(
        id=file_id,
        role=role,
        title=title,
        size_chars=int(size or 0),
        addiction_id=addiction_id,
        created_at=created_at,
    )


def _file_out(file: ProtocolFile) -> FileOut:
    return FileOut(
        id=file.id,
        role=file.role,
        title=file.title,
        size_chars=len(file.content_text or ""),
        addiction_id=file.addiction_id,
        created_at=file.created_at,
        content_text=file.content_text or "",
    )


# --------------------------------------------------------------------------- addictions


async def list_addictions(db: AsyncSession, auth: AuthContext) -> list[AddictionSummary]:
    addictions = (
        await db.scalars(
            select(ProtocolAddiction)
            .where(ProtocolAddiction.org_id == auth.org_id)
            .order_by(
                ProtocolAddiction.is_example.desc(),
                ProtocolAddiction.position,
                ProtocolAddiction.created_at,
                ProtocolAddiction.name,
            )
        )
    ).all()
    docs = await _documents_of(db, [a.id for a in addictions])
    return [AddictionSummary(**fields) for fields in await _summaries(db, list(addictions), docs)]


async def create_addiction(
    db: AsyncSession, auth: AuthContext, *, name: str | None, notes: str | None
) -> AddictionSummary:
    cleaned = (name or "").strip()
    if not cleaned:
        raise UnprocessableError("Give the addiction a name.")
    duplicate = await db.scalar(
        select(ProtocolAddiction.id).where(
            ProtocolAddiction.org_id == auth.org_id,
            func.lower(ProtocolAddiction.name) == cleaned.lower(),
        )
    )
    if duplicate is not None:
        raise ConflictError(f'An addiction named "{cleaned}" already exists.')
    last_position = await db.scalar(
        select(func.max(ProtocolAddiction.position)).where(ProtocolAddiction.org_id == auth.org_id)
    )
    addiction = ProtocolAddiction(
        org_id=auth.org_id,
        name=cleaned,
        notes=(notes or "").strip() or None,
        is_example=False,
        position=int(last_position or 0) + 1,
        created_by=auth.user.id,
    )
    db.add(addiction)
    await db.flush()
    await db.refresh(addiction)
    return AddictionSummary(**(await _summaries(db, [addiction], []))[0])


async def get_addiction_detail(
    db: AsyncSession, auth: AuthContext, addiction_id: str
) -> AddictionDetail:
    addiction = await _get_addiction(db, auth, addiction_id)
    docs = await _documents_of(db, [addiction.id])
    current = _current_by_kind(docs)
    current_ids = [current[(addiction.id, kind)].id for kind in KINDS if (addiction.id, kind) in current]
    full = await _with_text(db, current_ids)
    current_docs = [full[doc_id] for doc_id in current_ids]

    # Every correction on any version: an applied correction belongs to the superseded
    # draft while its result is the latest one, and the UI still needs it (rule card).
    all_ids = [doc.id for doc in docs]
    corrections: list[ProtocolCorrection] = []
    if all_ids:
        corrections = list(
            (
                await db.scalars(
                    select(ProtocolCorrection)
                    .where(
                        or_(
                            ProtocolCorrection.document_id.in_(all_ids),
                            ProtocolCorrection.result_document_id.in_(all_ids),
                        )
                    )
                    .order_by(ProtocolCorrection.created_at.desc(), ProtocolCorrection.id.desc())
                )
            ).all()
        )
    extra_rows = (
        await db.execute(
            _file_meta_query()
            .where(
                ProtocolFile.org_id == auth.org_id,
                ProtocolFile.addiction_id == addiction.id,
                ProtocolFile.role == FILE_ROLE_EXTRA,
            )
            .order_by(ProtocolFile.created_at, ProtocolFile.id)
        )
    ).all()
    names = await _user_names(
        db,
        [d.approved_by for d in current_docs] + [c.created_by for c in corrections],
    )
    return AddictionDetail(
        **(await _summaries(db, [addiction], docs))[0],
        documents=[document_out(doc, names) for doc in current_docs],
        corrections=[correction_out(c, names) for c in corrections],
        extra_files=[_file_meta(row) for row in extra_rows],
    )


async def update_addiction(
    db: AsyncSession, auth: AuthContext, addiction_id: str, *, notes: str | None
) -> AddictionSummary:
    addiction = await _get_addiction(db, auth, addiction_id)
    addiction.notes = (notes or "").strip() or None
    await db.flush()
    await db.refresh(addiction)
    docs = await _documents_of(db, [addiction.id])
    return AddictionSummary(**(await _summaries(db, [addiction], docs))[0])


async def delete_addiction(db: AsyncSession, auth: AuthContext, addiction_id: str) -> None:
    addiction = await _get_addiction(db, auth, addiction_id, lock=True)
    _ensure_not_example(addiction, "deleted")
    await _ensure_idle(db, addiction)
    doc_ids = select(ProtocolDocument.id).where(ProtocolDocument.addiction_id == addiction.id)
    await db.execute(delete(ProtocolCorrection).where(ProtocolCorrection.document_id.in_(doc_ids)))
    await db.execute(delete(ProtocolDocument).where(ProtocolDocument.addiction_id == addiction.id))
    await db.execute(delete(ProtocolFile).where(ProtocolFile.addiction_id == addiction.id))
    # Rules learned for this addiction only go with it; global rules learned here stay.
    await db.execute(
        delete(ProtocolRule).where(
            ProtocolRule.org_id == auth.org_id,
            ProtocolRule.scope == RULE_SCOPE_ADDICTION,
            ProtocolRule.addiction_id == addiction.id,
        )
    )
    await db.delete(addiction)
    await db.flush()


# --------------------------------------------------------------------------- files


async def upload_extra_file(
    db: AsyncSession, auth: AuthContext, addiction_id: str, *, upload: UploadFile
) -> FileMeta:
    addiction = await _get_addiction(db, auth, addiction_id)
    filename = upload.filename or ""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_UPLOAD_EXTENSIONS:
        raise UnsupportedAttachmentTypeError("Upload a .txt, .md or .docx file.")
    # Read in chunks to a temp file; stops (413) as soon as the size limit is passed.
    tmp_path, _size = await stream_upload_to_temp_file(
        upload, max_bytes=get_settings().library_file_max_bytes, extension=extension
    )
    try:
        text, _status = extract_attachment_text_from_path(tmp_path, extension)
    finally:
        cleanup_path(tmp_path)
    if not text or not text.strip():
        raise InvalidAttachmentError("The file contains no readable text.")
    file = ProtocolFile(
        org_id=auth.org_id,
        role=FILE_ROLE_EXTRA,
        addiction_id=addiction.id,
        title=(Path(filename).name or "Untitled")[:255],
        content_text=text,
        created_by=auth.user.id,
    )
    db.add(file)
    await db.flush()
    await db.refresh(file)
    return FileMeta(**_file_out(file).model_dump(exclude={"content_text"}))


async def delete_file(db: AsyncSession, auth: AuthContext, file_id: str) -> None:
    file = await db.scalar(
        select(ProtocolFile).where(ProtocolFile.id == file_id, ProtocolFile.org_id == auth.org_id)
    )
    if file is None:
        raise NotFoundError("File", file_id)
    if file.role != FILE_ROLE_EXTRA:
        raise ConflictError("Fixed documents and the example cannot be deleted.")
    await db.delete(file)
    await db.flush()


async def list_files(db: AsyncSession, auth: AuthContext) -> list[FileMeta]:
    rows = (
        await db.execute(
            _file_meta_query().where(
                ProtocolFile.org_id == auth.org_id, ProtocolFile.role.in_(FIXED_FILE_ROLES)
            )
        )
    ).all()
    metas = [_file_meta(row) for row in rows]
    return sorted(metas, key=lambda m: (FIXED_FILE_ROLES.index(m.role), m.created_at, m.title))


async def get_file(db: AsyncSession, auth: AuthContext, file_id: str) -> FileOut:
    file = await db.scalar(
        select(ProtocolFile).where(ProtocolFile.id == file_id, ProtocolFile.org_id == auth.org_id)
    )
    if file is None:
        raise NotFoundError("File", file_id)
    return _file_out(file)


# --------------------------------------------------------------------------- prompts


def _prompt_out(prompt: ProtocolPrompt, names: dict[str, str]) -> PromptOut:
    return PromptOut(
        kind=prompt.kind,
        version=prompt.version,
        text=prompt.text,
        created_at=prompt.created_at,
        created_by_name=names.get(prompt.created_by or ""),
    )


async def _latest_prompt(db: AsyncSession, org_id: str, kind: str) -> ProtocolPrompt | None:
    return await db.scalar(
        select(ProtocolPrompt)
        .where(ProtocolPrompt.org_id == org_id, ProtocolPrompt.kind == kind)
        .order_by(ProtocolPrompt.version.desc())
        .limit(1)
    )


async def get_prompts(db: AsyncSession, auth: AuthContext) -> PromptsOut:
    latest = {kind: await _latest_prompt(db, auth.org_id, kind) for kind in KINDS}
    names = await _user_names(db, [p.created_by for p in latest.values() if p is not None])
    outs: dict[str, PromptOut] = {}
    for kind, prompt in latest.items():
        if prompt is None:
            # Not seeded yet: an empty "version 0" the user can save as version 1.
            outs[kind] = PromptOut(kind=kind, version=0, text="", created_at=datetime.now(UTC))
        else:
            outs[kind] = _prompt_out(prompt, names)
    return PromptsOut(**outs)


async def update_prompt(
    db: AsyncSession, auth: AuthContext, kind: str, *, text: str | None
) -> PromptOut:
    if not (text or "").strip():
        raise UnprocessableError("The prompt cannot be empty.")
    latest = await _latest_prompt(db, auth.org_id, kind)
    prompt = ProtocolPrompt(
        org_id=auth.org_id,
        kind=kind,
        version=(latest.version if latest else 0) + 1,
        text=text,
        created_by=auth.user.id,
    )
    db.add(prompt)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("The prompt was just changed by someone else; reload and try again.") from exc
    await db.refresh(prompt)
    return _prompt_out(prompt, await _user_names(db, [prompt.created_by]))


async def list_prompt_versions(db: AsyncSession, auth: AuthContext, kind: str) -> list[PromptOut]:
    prompts = (
        await db.scalars(
            select(ProtocolPrompt)
            .where(ProtocolPrompt.org_id == auth.org_id, ProtocolPrompt.kind == kind)
            .order_by(ProtocolPrompt.version.desc())
        )
    ).all()
    names = await _user_names(db, [p.created_by for p in prompts])
    return [_prompt_out(p, names) for p in prompts]


# --------------------------------------------------------------------------- jobs


async def _enqueue_document(db: AsyncSession, doc: ProtocolDocument) -> None:
    try:
        await protocol_worker.enqueue_protocol_job(protocol_worker.GENERATE_JOB, doc.id)
    except Exception:  # noqa: BLE001 — surface as a retryable failed document
        logger.error("protocol_enqueue_failed", document_id=doc.id, exc_info=True)
        doc.status = DOC_FAILED
        doc.error = "The job could not be queued (queue unavailable). Try again."
        await db.commit()


async def start_generation(
    db: AsyncSession, auth: AuthContext, addiction_id: str, kind: str, *, model_id: str | None
) -> DocumentOut:
    addiction = await _get_addiction(db, auth, addiction_id, lock=True)
    _ensure_not_example(addiction, "regenerated")
    await _ensure_idle(db, addiction)
    await _ensure_framework_approved(db, addiction, kind)
    prompt = await _latest_prompt(db, auth.org_id, kind)
    if prompt is None:
        raise ConflictError("The prompt for this document has not been set up yet.")
    last_version = await db.scalar(
        select(func.max(ProtocolDocument.version)).where(
            ProtocolDocument.addiction_id == addiction.id, ProtocolDocument.kind == kind
        )
    )
    doc = ProtocolDocument(
        org_id=auth.org_id,
        addiction_id=addiction.id,
        kind=kind,
        version=int(last_version or 0) + 1,
        status=DOC_QUEUED,
        prompt_version=prompt.version,
        model_id=(model_id or "").strip() or get_settings().protocol_builder_default_model,
        content_markdown="",
        parts_json=[],
        progress_done=0,
        progress_total=len(parts_for(kind)),
        cost_usd=0.0,
        created_by=auth.user.id,
    )
    db.add(doc)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError(f"A job is already running for {addiction.name}.") from exc
    await db.commit()
    await _enqueue_document(db, doc)
    await db.refresh(doc)
    return document_out(doc, {})


async def retry_document(db: AsyncSession, auth: AuthContext, document_id: str) -> DocumentOut:
    doc = await _get_document(db, auth, document_id)
    addiction = await _get_addiction(db, auth, doc.addiction_id, lock=True)
    _ensure_not_example(addiction, "regenerated")
    current = await _current_document(db, addiction.id, doc.kind)
    if current is None or current.id != doc.id:
        raise ConflictError("Only the latest version can be retried.")
    if doc.parent_document_id is not None:
        # A retry regenerates parts from the prompt alone, which would drop the correction.
        raise ConflictError("This draft came from a correction. Send the correction again to retry it.")
    if doc.status not in (DOC_INCOMPLETE, DOC_FAILED):
        raise ConflictError("Only an incomplete or failed document can be retried.")
    await _ensure_idle(db, addiction)
    await _ensure_framework_approved(db, addiction, doc.kind)
    doc.status = DOC_QUEUED
    doc.error = None
    await db.commit()
    await _enqueue_document(db, doc)
    await db.refresh(doc)
    return document_out(doc, await _user_names(db, [doc.approved_by]))


# --------------------------------------------------------------------------- documents


async def list_document_versions(
    db: AsyncSession, auth: AuthContext, addiction_id: str, kind: str
) -> list[DocumentVersion]:
    addiction = await _get_addiction(db, auth, addiction_id)
    docs = [d for d in await _documents_of(db, [addiction.id]) if d.kind == kind]
    return [
        DocumentVersion(
            document_id=d.id, version=d.version, status=d.status, created_at=d.created_at, approved_at=d.approved_at
        )
        for d in sorted(docs, key=lambda d: d.version, reverse=True)
    ]


async def get_document(db: AsyncSession, auth: AuthContext, document_id: str) -> DocumentOut:
    doc = await _get_document(db, auth, document_id)
    return document_out(doc, await _user_names(db, [doc.approved_by]))


def _document_title(addiction: ProtocolAddiction, doc: ProtocolDocument) -> str:
    return f"{addiction.name} — {document_label(doc.kind)} v{doc.version}"


def _document_markdown(doc: ProtocolDocument) -> str:
    """The assembled text (what the Library gets on approval); before a run has finished
    and assembled it, the parts written so far."""
    if (doc.content_markdown or "").strip():
        return doc.content_markdown
    return "\n\n".join(
        str(part.get("markdown") or "").strip()
        for part in (doc.parts_json or [])
        if isinstance(part, dict) and str(part.get("markdown") or "").strip()
    )


def _word_filename(addiction: ProtocolAddiction, doc: ProtocolDocument) -> str:
    name = " ".join(_FILENAME_UNSAFE.sub(" ", addiction.name).split()) or "Protocol"
    return f"{name} - {document_label(doc.kind)} v{doc.version}.docx"


async def export_document_docx(
    db: AsyncSession, auth: AuthContext, document_id: str
) -> tuple[bytes, str]:
    """Any version of a document as an A3 Word file, with its download filename."""
    doc = await _get_document(db, auth, document_id)
    addiction = await _get_addiction(db, auth, doc.addiction_id)
    title, markdown = _document_title(addiction, doc), _document_markdown(doc)
    data = await asyncio.to_thread(
        markdown_to_docx, markdown, title=title, landscape=doc.kind == KIND_RESOURCE_PLAN
    )
    return data, _word_filename(addiction, doc)


async def _save_word_copy(
    db: AsyncSession,
    auth: AuthContext,
    *,
    document_id: str,
    markdown: str,
    title: str,
    filename: str,
    label_names: list[str],
    landscape: bool,
) -> None:
    """File the approved document in the Library as .docx too. Best effort: the approval
    is already committed, so a failure here is logged and the Markdown copy stands."""
    try:
        data = await asyncio.to_thread(
            markdown_to_docx, markdown, title=title, landscape=landscape
        )
        upload = UploadFile(
            BytesIO(data), filename=filename, headers=Headers({"content-type": DOCX_CONTENT_TYPE})
        )
        await library_service.upload_file(
            db, auth, upload, title=f"{title} (Word)", label_names=label_names
        )
    except Exception:  # noqa: BLE001 — the Word copy must never undo an approval
        logger.warning("protocol_word_copy_failed", document_id=document_id, exc_info=True)
        await db.rollback()


async def approve_document(db: AsyncSession, auth: AuthContext, document_id: str) -> DocumentOut:
    doc = await _get_document(db, auth, document_id)
    addiction = await _get_addiction(db, auth, doc.addiction_id, lock=True)
    _ensure_not_example(addiction, "re-approved")
    current = await _current_document(db, addiction.id, doc.kind)
    if current is None or current.id != doc.id or doc.status != DOC_READY:
        raise ConflictError("Only the latest version, once ready, can be approved.")
    await _ensure_idle(db, addiction)

    others = [
        d
        for d in await _documents_of(db, [addiction.id])
        if d.id != doc.id
        and d.status != DOC_SUPERSEDED
        and (
            (d.kind == doc.kind and d.status == DOC_APPROVED)
            # A new framework invalidates the resource plan built on the previous one.
            or (doc.kind == KIND_FRAMEWORK and d.kind == KIND_RESOURCE_PLAN)
        )
    ]
    for other in others:
        other.status = DOC_SUPERSEDED
    doc.status = DOC_APPROVED
    doc.approved_by = auth.user.id
    doc.approved_at = datetime.now(UTC)
    await db.flush()

    # Read before the Library calls: a failed Word copy rolls back, expiring loaded rows.
    title = _document_title(addiction, doc)
    labels = ["Protocol Builder", addiction.name]
    markdown = _document_markdown(doc)
    word_copy = {
        "document_id": doc.id,
        "markdown": markdown,
        "title": title,
        "filename": _word_filename(addiction, doc),
        "label_names": labels,
        "landscape": doc.kind == KIND_RESOURCE_PLAN,
    }
    # Commits the approval together with the Library item.
    await library_service.create_document(
        db, auth, title=title, content_text=markdown, label_names=labels
    )
    await _save_word_copy(db, auth, **word_copy)
    await db.refresh(doc)
    return document_out(doc, await _user_names(db, [doc.approved_by]))


# --------------------------------------------------------------------------- corrections & rules


async def create_correction(
    db: AsyncSession, auth: AuthContext, document_id: str, *, text: str | None, source: str
) -> CorrectionOut:
    cleaned = (text or "").strip()
    if not cleaned:
        raise UnprocessableError("Write a correction before sending.")
    doc = await _get_document(db, auth, document_id)
    addiction = await _get_addiction(db, auth, doc.addiction_id, lock=True)
    _ensure_not_example(addiction, "corrected")
    current = await _current_document(db, addiction.id, doc.kind)
    if current is None or current.id != doc.id:
        raise ConflictError("Corrections apply to the latest version only.")
    await _ensure_idle(db, addiction)
    if doc.status not in CORRECTABLE_STATUSES:
        raise ConflictError("This document has no draft to correct yet; retry it first.")
    await _ensure_framework_approved(db, addiction, doc.kind)
    correction = ProtocolCorrection(
        org_id=auth.org_id,
        document_id=doc.id,
        text=cleaned,
        source=source,
        status=CORRECTION_QUEUED,
        rule_decision=RULE_DECISION_PENDING,
        created_by=auth.user.id,
    )
    db.add(correction)
    await db.flush()
    await db.commit()
    try:
        await protocol_worker.enqueue_protocol_job(protocol_worker.CORRECTION_JOB, correction.id)
    except Exception:  # noqa: BLE001 — surface as a failed correction the user can resend
        logger.error("protocol_enqueue_failed", correction_id=correction.id, exc_info=True)
        correction.status = CORRECTION_FAILED
        correction.error = "The correction could not be queued (queue unavailable). Send it again."
        await db.commit()
    await db.refresh(correction)
    return correction_out(correction, await _user_names(db, [correction.created_by]))


async def decide_rule(
    db: AsyncSession, auth: AuthContext, correction_id: str, *, decision: str, text: str | None
) -> CorrectionOut:
    correction = await db.scalar(
        select(ProtocolCorrection).where(
            ProtocolCorrection.id == correction_id, ProtocolCorrection.org_id == auth.org_id
        )
    )
    if correction is None:
        raise NotFoundError("Correction", correction_id)
    if correction.status != CORRECTION_APPLIED:
        raise ConflictError("A rule can be saved once the correction has been applied.")
    if correction.rule_decision != RULE_DECISION_PENDING:
        raise ConflictError(RULE_ALREADY_DECIDED)
    rule_text = None
    if decision != "dismissed":
        rule_text = (text or "").strip() or (correction.rule_suggestion or "").strip()
        if not rule_text:
            raise UnprocessableError("Write the rule to save.")
    # Claim the decision: of two concurrent requests, only one moves it off "pending".
    claimed = await db.execute(
        update(ProtocolCorrection)
        .where(
            ProtocolCorrection.id == correction.id,
            ProtocolCorrection.rule_decision == RULE_DECISION_PENDING,
        )
        .values(rule_decision=decision)
        .execution_options(synchronize_session=False)
    )
    if (claimed.rowcount or 0) != 1:
        raise ConflictError(RULE_ALREADY_DECIDED)
    if rule_text is not None:
        doc = await db.get(ProtocolDocument, correction.document_id)
        db.add(
            ProtocolRule(
                org_id=auth.org_id,
                text=rule_text,
                scope=RULE_SCOPE_GLOBAL if decision == "global" else RULE_SCOPE_ADDICTION,
                addiction_id=doc.addiction_id if doc is not None else None,
                source_correction_id=correction.id,
                is_active=True,
                created_by=auth.user.id,
            )
        )
    await db.flush()
    await db.refresh(correction)
    return correction_out(correction, await _user_names(db, [correction.created_by]))


async def _rule_outs(db: AsyncSession, rules: list[ProtocolRule]) -> list[RuleOut]:
    addiction_ids = {r.addiction_id for r in rules if r.addiction_id}
    addiction_names: dict[str, str] = {}
    if addiction_ids:
        rows = await db.execute(
            select(ProtocolAddiction.id, ProtocolAddiction.name).where(ProtocolAddiction.id.in_(addiction_ids))
        )
        addiction_names = {str(i): n for i, n in rows.all()}
    names = await _user_names(db, [r.created_by for r in rules])
    return [
        RuleOut(
            id=r.id,
            text=r.text,
            scope=r.scope,
            addiction_id=r.addiction_id,
            addiction_name=addiction_names.get(r.addiction_id or ""),
            source_correction_id=r.source_correction_id,
            is_active=r.is_active,
            created_at=r.created_at,
            updated_at=r.updated_at,
            created_by_name=names.get(r.created_by or ""),
        )
        for r in rules
    ]


async def _get_rule(db: AsyncSession, auth: AuthContext, rule_id: str) -> ProtocolRule:
    rule = await db.scalar(
        select(ProtocolRule).where(ProtocolRule.id == rule_id, ProtocolRule.org_id == auth.org_id)
    )
    if rule is None:
        raise NotFoundError("Rule", rule_id)
    return rule


async def list_rules(db: AsyncSession, auth: AuthContext) -> list[RuleOut]:
    rules = list(
        (
            await db.scalars(
                select(ProtocolRule)
                .where(ProtocolRule.org_id == auth.org_id)
                .order_by(ProtocolRule.created_at.desc(), ProtocolRule.id.desc())
            )
        ).all()
    )
    return await _rule_outs(db, rules)


async def update_rule(
    db: AsyncSession, auth: AuthContext, rule_id: str, *, text: str | None, is_active: bool | None
) -> RuleOut:
    if text is not None and not text.strip():
        raise UnprocessableError("The rule cannot be empty.")
    rule = await _get_rule(db, auth, rule_id)
    if text is not None:
        rule.text = text.strip()
    if is_active is not None:
        rule.is_active = is_active
    await db.flush()
    await db.refresh(rule)
    return (await _rule_outs(db, [rule]))[0]


async def delete_rule(db: AsyncSession, auth: AuthContext, rule_id: str) -> None:
    rule = await _get_rule(db, auth, rule_id)
    await db.delete(rule)
    await db.flush()
