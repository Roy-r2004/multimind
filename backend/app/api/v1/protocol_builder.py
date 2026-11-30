"""Protocol Builder API (``/api/v1/protocol-builder``).

Every endpoint except ``GET /access`` requires Protocol Builder access and answers
404 to everyone else, so the feature stays invisible outside the allowed org/users.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import AuthContext, get_auth_context
from app.db.session import get_db
from app.protocols import service
from app.protocols.access import can_use_protocol_builder, require_protocol_builder_access
from app.protocols.constants import KIND_FRAMEWORK, KIND_RESOURCE_PLAN
from app.schemas.protocol_builder import (
    AccessOut,
    AddictionDetail,
    AddictionSummary,
    CorrectionOut,
    CreateAddictionIn,
    CreateCorrectionIn,
    DocumentOut,
    DocumentVersion,
    FileMeta,
    FileOut,
    GenerateIn,
    PromptOut,
    PromptsOut,
    ProtocolKind,
    RuleDecisionIn,
    RuleOut,
    UpdateAddictionIn,
    UpdatePromptIn,
    UpdateRuleIn,
)

router = APIRouter()


@router.get("/access", response_model=AccessOut)
async def get_access(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
):
    return AccessOut(allowed=await can_use_protocol_builder(db, auth))


# --------------------------------------------------------------------------- addictions


@router.get("/addictions", response_model=list[AddictionSummary])
async def list_addictions(
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_addictions(db, auth)


@router.post("/addictions", response_model=AddictionSummary, status_code=status.HTTP_201_CREATED)
async def create_addiction(
    payload: CreateAddictionIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_addiction(db, auth, name=payload.name, notes=payload.notes)


@router.get("/addictions/{addiction_id}", response_model=AddictionDetail)
async def get_addiction(
    addiction_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_addiction_detail(db, auth, addiction_id)


@router.patch("/addictions/{addiction_id}", response_model=AddictionSummary)
async def update_addiction(
    addiction_id: str,
    payload: UpdateAddictionIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_addiction(db, auth, addiction_id, notes=payload.notes)


@router.delete("/addictions/{addiction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_addiction(
    addiction_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_addiction(db, auth, addiction_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/addictions/{addiction_id}/documents", response_model=list[DocumentVersion])
async def list_document_versions(
    addiction_id: str,
    kind: ProtocolKind = Query(...),
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_document_versions(db, auth, addiction_id, kind)


@router.post(
    "/addictions/{addiction_id}/framework/generate",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def generate_framework(
    addiction_id: str,
    payload: GenerateIn | None = Body(default=None),
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.start_generation(
        db, auth, addiction_id, KIND_FRAMEWORK, model_id=payload.model_id if payload else None
    )


@router.post(
    "/addictions/{addiction_id}/resource-plan/generate",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def generate_resource_plan(
    addiction_id: str,
    payload: GenerateIn | None = Body(default=None),
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.start_generation(
        db, auth, addiction_id, KIND_RESOURCE_PLAN, model_id=payload.model_id if payload else None
    )


# --------------------------------------------------------------------------- files


@router.post(
    "/addictions/{addiction_id}/files",
    response_model=FileMeta,
    status_code=status.HTTP_201_CREATED,
)
async def upload_addiction_file(
    addiction_id: str,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    content = await file.read()
    return await service.upload_extra_file(
        db, auth, addiction_id, filename=file.filename or "", content=content
    )


@router.get("/files", response_model=list[FileMeta])
async def list_files(
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_files(db, auth)


@router.get("/files/{file_id}", response_model=FileOut)
async def get_file(
    file_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_file(db, auth, file_id)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    file_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_file(db, auth, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- prompts


@router.get("/prompts", response_model=PromptsOut)
async def get_prompts(
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_prompts(db, auth)


@router.put("/prompts/{kind}", response_model=PromptOut)
async def update_prompt(
    kind: ProtocolKind,
    payload: UpdatePromptIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_prompt(db, auth, kind, text=payload.text)


@router.get("/prompts/{kind}/versions", response_model=list[PromptOut])
async def list_prompt_versions(
    kind: ProtocolKind,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_prompt_versions(db, auth, kind)


# --------------------------------------------------------------------------- documents


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_document(db, auth, document_id)


@router.post("/documents/{document_id}/retry", response_model=DocumentOut)
async def retry_document(
    document_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.retry_document(db, auth, document_id)


@router.post("/documents/{document_id}/approve", response_model=DocumentOut)
async def approve_document(
    document_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.approve_document(db, auth, document_id)


@router.post(
    "/documents/{document_id}/corrections",
    response_model=CorrectionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_correction(
    document_id: str,
    payload: CreateCorrectionIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_correction(
        db, auth, document_id, text=payload.text, source=payload.source
    )


# --------------------------------------------------------------------------- rules


@router.post("/corrections/{correction_id}/rule", response_model=CorrectionOut)
async def decide_rule(
    correction_id: str,
    payload: RuleDecisionIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.decide_rule(
        db, auth, correction_id, decision=payload.decision, text=payload.text
    )


@router.get("/rules", response_model=list[RuleOut])
async def list_rules(
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_rules(db, auth)


@router.patch("/rules/{rule_id}", response_model=RuleOut)
async def update_rule(
    rule_id: str,
    payload: UpdateRuleIn,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_rule(db, auth, rule_id, text=payload.text, is_active=payload.is_active)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: str,
    auth: AuthContext = Depends(require_protocol_builder_access),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_rule(db, auth, rule_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
