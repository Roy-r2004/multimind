"""Protocol Builder access rule: only listed org slugs, and there only owners/admins
or explicitly listed member emails."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import AuthContext
from app.db.models import OrgMembership, OrgRole, Organization, User
from app.protocols.access import can_use_protocol_builder
from tests.conftest import create_other_auth


@pytest.fixture(autouse=True)
def _default_access_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "protocol_builder_org_slugs", "acme")
    monkeypatch.setattr(settings, "protocol_builder_member_emails", "chafic@gmail.com")


async def _auth_in(
    db: AsyncSession,
    *,
    slug: str,
    email: str,
    role: OrgRole,
    org: Organization | None = None,
) -> AuthContext:
    if org is None:
        org = Organization(name=slug.title(), slug=slug)
        db.add(org)
    user = User(email=email, hashed_password="x", full_name=email.split("@")[0])
    db.add(user)
    await db.flush()
    db.add(OrgMembership(org_id=org.id, user_id=user.id, role=role))
    await db.flush()
    return AuthContext(user=user, org_id=org.id, role=role)


async def test_owner_of_acme_allowed(db: AsyncSession):
    auth = await _auth_in(db, slug="acme", email="owner@acme.test", role=OrgRole.OWNER)
    assert await can_use_protocol_builder(db, auth) is True


async def test_listed_member_email_allowed(db: AsyncSession):
    auth = await _auth_in(db, slug="acme", email="chafic@gmail.com", role=OrgRole.MEMBER)
    assert await can_use_protocol_builder(db, auth) is True


async def test_other_member_denied(db: AsyncSession):
    auth = await _auth_in(db, slug="acme", email="fred2@gmail.com", role=OrgRole.MEMBER)
    assert await can_use_protocol_builder(db, auth) is False


async def test_owner_of_other_org_denied(db: AsyncSession):
    auth = await create_other_auth(db)  # slug "org-two", role owner
    assert await can_use_protocol_builder(db, auth) is False


async def test_comma_separated_settings_trimmed_and_case_insensitive(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "protocol_builder_org_slugs", " Acme , other ")
    monkeypatch.setattr(settings, "protocol_builder_member_emails", "CHAFIC@gmail.com")

    member = await _auth_in(db, slug="acme", email="chafic@gmail.com", role=OrgRole.MEMBER)
    assert await can_use_protocol_builder(db, member) is True

    other_owner = await _auth_in(db, slug="other", email="boss@other.test", role=OrgRole.OWNER)
    assert await can_use_protocol_builder(db, other_owner) is True

    outsider = await _auth_in(db, slug="third", email="chafic2@gmail.com", role=OrgRole.ADMIN)
    assert await can_use_protocol_builder(db, outsider) is False
