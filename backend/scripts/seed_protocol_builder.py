"""Seed the Protocol Builder for an organization.

Creates, once per org: Chafic's two prompt templates (version 1), the fixed
documents (causes, conditions), the alcohol example files, and the "Alcohol"
example addiction with its framework and resource plan already approved.

The content lives in ``app/protocols/seed/`` (regenerate the document files with
``scripts/protocol_docx_to_md.py``).

Usage (from ``backend/``)::

    python -m scripts.seed_protocol_builder

Seeds every org slug in ``PROTOCOL_BUILDER_ORG_SLUGS``. Idempotent: an org that
already has any Protocol Builder prompt is left untouched.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.protocols as protocols_package
from app.core.config import get_settings
from app.db.models import (
    OrgMembership,
    OrgRole,
    Organization,
    ProtocolAddiction,
    ProtocolDocument,
    ProtocolFile,
    ProtocolPrompt,
)
from app.db.session import AsyncSessionLocal

SEED_DIR = Path(protocols_package.__file__).resolve().parent / "seed"

EXAMPLE_ADDICTION_NAME = "Alcohol"

# kind -> seed file
PROMPT_FILES: dict[str, str] = {
    "framework": "prompt_framework.md",
    "resource_plan": "prompt_resource_plan.md",
}

# role -> (title, seed file)
REFERENCE_FILES: dict[str, tuple[str, str]] = {
    "causes": ("Pathways into Addiction", "causes.md"),
    "conditions": ("An actionable rehabilitation framework", "conditions.md"),
    "example_framework": (
        "Alcohol example — Framework (AUD baseline revision)",
        "alcohol_framework.md",
    ),
    "example_resource_plan": ("Alcohol example — Resource plan", "alcohol_resource_plan.md"),
}

# document kind -> seed file of the approved alcohol version
EXAMPLE_DOCUMENTS: dict[str, str] = {
    "framework": "alcohol_framework.md",
    "resource_plan": "alcohol_resource_plan.md",
}


def _read_seed(name: str) -> str:
    text = (SEED_DIR / name).read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"Protocol Builder seed file is empty: {SEED_DIR / name}")
    return text


async def _first_owner_id(db: AsyncSession, org_id: str) -> str | None:
    # Filter the role in Python: production stores org_memberships.role as VARCHAR,
    # and comparing it to the Enum in SQL makes asyncpg cast to a missing "orgrole" type.
    memberships = await db.scalars(
        select(OrgMembership)
        .where(OrgMembership.org_id == org_id)
        .order_by(OrgMembership.created_at, OrgMembership.id)
    )
    return next((m.user_id for m in memberships if m.role == OrgRole.OWNER), None)


async def seed_protocol_builder(db: AsyncSession, org_slug: str) -> bool:
    """Seed one org. Returns ``False`` (no changes) when the org is missing,
    has no owner, or already has Protocol Builder prompts.

    Flushes but does not commit; the caller owns the transaction.
    """
    slug = org_slug.strip().lower()
    org = await db.scalar(select(Organization).where(func.lower(Organization.slug) == slug))
    if org is None:
        return False
    existing = await db.scalar(
        select(func.count()).select_from(ProtocolPrompt).where(ProtocolPrompt.org_id == org.id)
    )
    if existing:
        return False
    owner_id = await _first_owner_id(db, org.id)
    if owner_id is None:
        return False

    for kind, filename in PROMPT_FILES.items():
        db.add(
            ProtocolPrompt(
                org_id=org.id,
                kind=kind,
                version=1,
                text=_read_seed(filename),
                created_by=owner_id,
            )
        )

    for role, (title, filename) in REFERENCE_FILES.items():
        db.add(
            ProtocolFile(
                org_id=org.id,
                role=role,
                addiction_id=None,
                title=title,
                content_text=_read_seed(filename),
                created_by=owner_id,
            )
        )

    alcohol = ProtocolAddiction(
        org_id=org.id,
        name=EXAMPLE_ADDICTION_NAME,
        notes="Example for all others: approved framework and resource plan, never regenerated.",
        is_example=True,
        position=0,
        created_by=owner_id,
    )
    db.add(alcohol)
    await db.flush()

    approved_at = datetime.now(UTC)
    for kind, filename in EXAMPLE_DOCUMENTS.items():
        db.add(
            ProtocolDocument(
                org_id=org.id,
                addiction_id=alcohol.id,
                kind=kind,
                version=1,
                status="approved",
                prompt_version=None,
                model_id="",
                content_markdown=_read_seed(filename),
                parts_json=[],
                progress_done=0,
                progress_total=0,
                created_by=owner_id,
                approved_by=owner_id,
                approved_at=approved_at,
            )
        )
    await db.flush()
    return True


async def seed_configured_orgs() -> dict[str, bool]:
    slugs = [s.strip() for s in get_settings().protocol_builder_org_slugs.split(",") if s.strip()]
    results: dict[str, bool] = {}
    for slug in slugs:
        async with AsyncSessionLocal() as db:
            results[slug] = await seed_protocol_builder(db, slug)
            await db.commit()
        state = "seeded" if results[slug] else "skipped (missing org, no owner, or already seeded)"
        print(f"[protocol-builder seed] {slug}: {state}")
    return results


def main() -> None:
    try:
        asyncio.run(seed_configured_orgs())
    except Exception as exc:  # noqa: BLE001 — CLI entrypoint
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
