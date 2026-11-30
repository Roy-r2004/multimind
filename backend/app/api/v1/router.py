"""API v1 route modules."""

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    admin_insights,
    auth,
    brain,
    chats,
    content_labels,
    costs,
    debates,
    health,
    lessons,
    library,
    maps,
    model_sets,
    models,
    playbooks,
    projects,
    prompt_builder,
    protocol_builder,
    saved_documents,
    saved_prompts,
    saved_verdicts,
    scraping,
    share,
    templates,
    transcriptions,
    verdicts,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(admin_insights.router, prefix="/admin", tags=["admin"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(models.router, prefix="/models", tags=["models"])
api_router.include_router(projects.router, prefix="/projects", tags=["projects"])
api_router.include_router(chats.router, prefix="/chats", tags=["chats"])
api_router.include_router(verdicts.router, prefix="/verdicts", tags=["verdicts"])
api_router.include_router(saved_verdicts.router, prefix="/saved-verdicts", tags=["saved-verdicts"])
api_router.include_router(content_labels.router, prefix="/content-labels", tags=["content-labels"])
api_router.include_router(saved_documents.router, prefix="/saved-documents", tags=["saved-documents"])
api_router.include_router(saved_prompts.router, prefix="/saved-prompts", tags=["saved-prompts"])
api_router.include_router(library.router, prefix="/library", tags=["library"])
api_router.include_router(share.router, prefix="/share", tags=["share"])
api_router.include_router(model_sets.router, prefix="/model-sets", tags=["model-sets"])
api_router.include_router(templates.router, prefix="/templates", tags=["templates"])
api_router.include_router(prompt_builder.router, prefix="/prompt-builder", tags=["prompt-builder"])
api_router.include_router(protocol_builder.router, prefix="/protocol-builder", tags=["protocol-builder"])
api_router.include_router(costs.router, prefix="/costs", tags=["costs"])
api_router.include_router(lessons.router, prefix="/lessons", tags=["lessons"])
api_router.include_router(debates.router, tags=["debates"])
api_router.include_router(brain.router, prefix="/brain", tags=["brain"])
api_router.include_router(playbooks.router, prefix="/playbooks", tags=["playbooks"])
api_router.include_router(scraping.router, prefix="/scraping", tags=["scraping"])
api_router.include_router(maps.router, prefix="/maps", tags=["maps"])
api_router.include_router(transcriptions.router, prefix="/transcriptions", tags=["transcriptions"])
