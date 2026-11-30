"""Who may see and use the Protocol Builder.

Allowed: the user's current org slug is in ``protocol_builder_org_slugs`` AND the
user is owner/admin there or their email is in ``protocol_builder_member_emails``.
Everyone else gets 404 from every endpoint, so the feature stays invisible.
"""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import AuthContext, get_auth_context
from app.core.exceptions import NotFoundError
from app.db.models import OrgRole, Organization
from app.db.session import get_db


def _csv_set(value: str | None) -> set[str]:
    return {part.strip().lower() for part in (value or "").split(",") if part.strip()}


async def can_use_protocol_builder(db: AsyncSession, auth: AuthContext) -> bool:
    settings = get_settings()
    slug = await db.scalar(select(Organization.slug).where(Organization.id == auth.org_id))
    if slug is None or slug.strip().lower() not in _csv_set(settings.protocol_builder_org_slugs):
        return False
    if auth.role in (OrgRole.OWNER, OrgRole.ADMIN):
        return True
    email = (auth.user.email or "").strip().lower()
    return email in _csv_set(settings.protocol_builder_member_emails)


async def require_protocol_builder_access(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if not await can_use_protocol_builder(db, auth):
        raise NotFoundError("Page")
    return auth
