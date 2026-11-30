from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import AuthContext
from app.db.models import ProtocolAddiction, ProtocolDocument, ProtocolFile, ProtocolPrompt
from scripts.seed_protocol_builder import seed_protocol_builder


async def _count(db: AsyncSession, model) -> int:
    return int(await db.scalar(select(func.count()).select_from(model)) or 0)


async def _counts(db: AsyncSession) -> dict[str, int]:
    return {
        model.__name__: await _count(db, model)
        for model in (ProtocolAddiction, ProtocolPrompt, ProtocolFile, ProtocolDocument)
    }


async def test_seed_creates_alcohol_example_and_prompts(
    db: AsyncSession, auth: AuthContext
) -> None:
    assert await seed_protocol_builder(db, "org-one") is True

    addictions = (await db.execute(select(ProtocolAddiction))).scalars().all()
    assert len(addictions) == 1
    alcohol = addictions[0]
    assert alcohol.name == "Alcohol"
    assert alcohol.is_example is True
    assert alcohol.org_id == auth.org_id
    assert alcohol.created_by == auth.user.id

    documents = (
        (
            await db.execute(
                select(ProtocolDocument).where(ProtocolDocument.addiction_id == alcohol.id)
            )
        )
        .scalars()
        .all()
    )
    assert sorted(d.kind for d in documents) == ["framework", "resource_plan"]
    for document in documents:
        assert document.version == 1
        assert document.status == "approved"
        assert document.content_markdown.strip()
        assert document.approved_by == auth.user.id
        assert document.approved_at is not None

    files = (await db.execute(select(ProtocolFile))).scalars().all()
    assert sorted(f.role for f in files) == [
        "causes",
        "conditions",
        "example_framework",
        "example_resource_plan",
    ]
    assert all(f.content_text.strip() and f.org_id == auth.org_id for f in files)

    prompts = (await db.execute(select(ProtocolPrompt))).scalars().all()
    assert sorted((p.kind, p.version) for p in prompts) == [("framework", 1), ("resource_plan", 1)]
    for prompt in prompts:
        assert "{{addiction}}" in prompt.text
        assert prompt.created_by == auth.user.id


async def test_seed_is_idempotent(db: AsyncSession, auth: AuthContext) -> None:
    assert await seed_protocol_builder(db, "org-one") is True
    before = await _counts(db)

    assert await seed_protocol_builder(db, "org-one") is False
    assert await _counts(db) == before


async def test_seed_skips_unknown_org(db: AsyncSession, auth: AuthContext) -> None:
    assert await seed_protocol_builder(db, "no-such-org") is False
    assert set((await _counts(db)).values()) == {0}
