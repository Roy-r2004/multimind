"""Protocol Builder API schemas (``/api/v1/protocol-builder``)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ProtocolKind = Literal["framework", "resource_plan"]


# --------------------------------------------------------------------------- responses


class AccessOut(BaseModel):
    allowed: bool


class DocState(BaseModel):
    document_id: str
    kind: str
    version: int
    status: str
    progress_done: int
    progress_total: int
    missing_count: int
    cost_usd: float
    updated_at: datetime
    approved_at: datetime | None = None


class AddictionSummary(BaseModel):
    id: str
    name: str
    notes: str | None = None
    is_example: bool
    position: int
    created_at: datetime
    framework: DocState | None = None
    resource_plan: DocState | None = None
    # The newest approved framework, which the resource plan is built on. It can be older
    # than ``framework`` while a newer draft (e.g. a correction of it) waits for review.
    approved_framework: DocState | None = None


class PartOut(BaseModel):
    key: str
    title: str
    status: str
    missing_ids: list[str] = []
    markdown: str = ""


class DocumentOut(BaseModel):
    id: str
    addiction_id: str
    kind: str
    version: int
    status: str
    prompt_version: int | None = None
    model_id: str
    content_markdown: str
    parts: list[PartOut] = []
    progress_done: int
    progress_total: int
    error: str | None = None
    cost_usd: float
    parent_document_id: str | None = None
    created_at: datetime
    approved_at: datetime | None = None
    approved_by_name: str | None = None


class DocumentVersion(BaseModel):
    document_id: str
    version: int
    status: str
    created_at: datetime
    approved_at: datetime | None = None


class CorrectionOut(BaseModel):
    id: str
    document_id: str
    text: str
    source: str
    status: str
    result_document_id: str | None = None
    rule_suggestion: str | None = None
    rule_decision: str
    error: str | None = None
    created_at: datetime
    created_by_name: str | None = None


class FileMeta(BaseModel):
    id: str
    role: str
    title: str
    size_chars: int
    addiction_id: str | None = None
    created_at: datetime


class FileOut(FileMeta):
    content_text: str


class AddictionDetail(AddictionSummary):
    documents: list[DocumentOut] = []
    corrections: list[CorrectionOut] = []
    extra_files: list[FileMeta] = []


class PromptOut(BaseModel):
    kind: str
    version: int
    text: str
    created_at: datetime
    created_by_name: str | None = None


class PromptsOut(BaseModel):
    framework: PromptOut
    resource_plan: PromptOut


class RuleOut(BaseModel):
    id: str
    text: str
    scope: str
    addiction_id: str | None = None
    addiction_name: str | None = None
    source_correction_id: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    created_by_name: str | None = None


# --------------------------------------------------------------------------- requests
# Blank text is rejected by the service (422 with a readable message the UI shows
# verbatim), not by validators here, whose messages read "Value error, …".


class CreateAddictionIn(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class UpdateAddictionIn(BaseModel):
    notes: str | None = None


class GenerateIn(BaseModel):
    model_id: str | None = Field(default=None, max_length=128)


class UpdatePromptIn(BaseModel):
    text: str | None = None


class CreateCorrectionIn(BaseModel):
    text: str | None = None
    source: Literal["text", "voice"] = "text"


class RuleDecisionIn(BaseModel):
    decision: Literal["global", "addiction", "dismissed"]
    text: str | None = None


class UpdateRuleIn(BaseModel):
    text: str | None = None
    is_active: bool | None = None
