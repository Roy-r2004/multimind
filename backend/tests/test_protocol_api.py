"""Protocol Builder API: access, addictions, generation guards, approval, corrections,
rules, prompts, files and document versions."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.api.v1 import protocol_builder as protocol_api
from app.core.config import get_settings
from app.core.dependencies import AuthContext, get_auth_context
from app.core.exceptions import AttachmentTooLargeError
from app.db.models import (
    LibraryItem,
    LibraryItemLabel,
    LibraryLabel,
    OrgMembership,
    OrgRole,
    ProtocolCorrection,
    ProtocolDocument,
    ProtocolFile,
    ProtocolPrompt,
    ProtocolRule,
    User,
)
from app.db.session import get_db
from app.main import create_app
from app.protocols import service, worker
from tests.test_protocol_generation import done_parts, make_addiction, make_document, seed_protocol_basics

BASE = "/api/v1/protocol-builder"


@pytest.fixture(autouse=True)
def _protocol_access_for_org_one(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "protocol_builder_org_slugs", "org-one")
    monkeypatch.setattr(settings, "protocol_builder_member_emails", "chafic@gmail.com")
    # Approval also files a Word copy in the Library: keep it out of the repo.
    monkeypatch.setattr(settings, "library_file_dir", str(tmp_path / "library"))


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def record(job_name: str, entity_id: str) -> None:
        calls.append((job_name, entity_id))

    monkeypatch.setattr(worker, "enqueue_protocol_job", record)
    return calls


async def _client_for(db: AsyncSession, auth: AuthContext) -> AsyncClient:
    app = create_app()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth_context] = lambda: auth
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _member(db: AsyncSession, auth: AuthContext, email: str) -> AuthContext:
    user = User(email=email, hashed_password="x", full_name=email.split("@")[0])
    db.add(user)
    await db.flush()
    db.add(OrgMembership(org_id=auth.org_id, user_id=user.id, role=OrgRole.MEMBER))
    await db.flush()
    return AuthContext(user=user, org_id=auth.org_id, role=OrgRole.MEMBER)


async def _seed_example_documents(db: AsyncSession, auth: AuthContext, example) -> None:
    """As the real seeder leaves them: approved v1, no parts, no prompt version."""
    for kind in ("framework", "resource_plan"):
        db.add(
            ProtocolDocument(
                org_id=auth.org_id,
                addiction_id=example.id,
                kind=kind,
                version=1,
                status="approved",
                prompt_version=None,
                model_id="",
                content_markdown=f"# Alcohol {kind}\n\n| 1 — Unchanged | x |",
                parts_json=[],
                progress_done=0,
                progress_total=0,
                created_by=auth.user.id,
                approved_by=auth.user.id,
                approved_at=datetime.now(UTC),
            )
        )
    await db.commit()


# --------------------------------------------------------------------------- access


async def test_access_endpoint_reports_false_for_other_member_and_404_elsewhere(
    db: AsyncSession, auth: AuthContext
):
    await seed_protocol_basics(db, auth)
    fred = await _member(db, auth, "fred2@gmail.com")
    chafic = await _member(db, auth, "chafic@gmail.com")

    async with await _client_for(db, fred) as client:
        assert (await client.get(f"{BASE}/access")).json() == {"allowed": False}
        for path in ("/addictions", "/prompts", "/rules", "/files"):
            assert (await client.get(f"{BASE}{path}")).status_code == 404, path
        assert (await client.post(f"{BASE}/addictions", json={"name": "X"})).status_code == 404
    async with await _client_for(db, chafic) as client:
        assert (await client.get(f"{BASE}/access")).json() == {"allowed": True}
        assert (await client.get(f"{BASE}/addictions")).status_code == 200
    async with await _client_for(db, auth) as client:
        assert (await client.get(f"{BASE}/access")).json() == {"allowed": True}


# --------------------------------------------------------------------------- addictions


async def test_create_addiction_and_list_example_first(db: AsyncSession, auth: AuthContext):
    example = await seed_protocol_basics(db, auth)
    await _seed_example_documents(db, auth, example)

    async with await _client_for(db, auth) as client:
        created = await client.post(f"{BASE}/addictions", json={"name": "  Opioids ", "notes": "Fentanyl"})
        assert created.status_code == 201
        body = created.json()
        assert body["name"] == "Opioids" and body["notes"] == "Fentanyl"
        assert body["is_example"] is False
        assert body["framework"] is None and body["resource_plan"] is None
        await client.post(f"{BASE}/addictions", json={"name": "Gambling"})
        blank = await client.post(f"{BASE}/addictions", json={"name": "   "})
        assert blank.status_code == 422
        assert blank.json()["message"] == "Give the addiction a name."

        listed = (await client.get(f"{BASE}/addictions")).json()

    assert [a["name"] for a in listed] == ["Alcohol", "Opioids", "Gambling"]
    alcohol = listed[0]
    assert alcohol["is_example"] is True
    assert alcohol["framework"]["status"] == "approved"
    assert alcohol["framework"]["missing_count"] == 0
    assert alcohol["framework"]["progress_total"] == 0
    assert alcohol["resource_plan"]["status"] == "approved"
    assert set(alcohol["framework"]) == {
        "document_id", "kind", "version", "status", "progress_done", "progress_total",
        "missing_count", "cost_usd", "updated_at", "approved_at",
    }


async def test_seeded_example_documents_without_parts_serialize(db: AsyncSession, auth: AuthContext):
    example = await seed_protocol_basics(db, auth)
    await _seed_example_documents(db, auth, example)

    async with await _client_for(db, auth) as client:
        detail = await client.get(f"{BASE}/addictions/{example.id}")
        files = (await client.get(f"{BASE}/files")).json()

    assert detail.status_code == 200
    body = detail.json()
    assert [d["kind"] for d in body["documents"]] == ["framework", "resource_plan"]
    framework = body["documents"][0]
    assert framework["parts"] == [] and framework["prompt_version"] is None and framework["model_id"] == ""
    assert framework["approved_by_name"] == "One"
    assert body["corrections"] == [] and body["extra_files"] == []
    assert [f["role"] for f in files] == ["causes", "conditions", "example_framework", "example_resource_plan"]
    assert files[0]["size_chars"] == len("CAUSES BODY")


async def test_duplicate_addiction_name_is_409(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    async with await _client_for(db, auth) as client:
        assert (await client.post(f"{BASE}/addictions", json={"name": "Opioids"})).status_code == 201
        duplicate = await client.post(f"{BASE}/addictions", json={"name": " opioids "})
        assert duplicate.status_code == 409
        assert (await client.post(f"{BASE}/addictions", json={"name": "ALCOHOL"})).status_code == 409


async def test_example_cannot_be_generated_or_deleted(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    example = await seed_protocol_basics(db, auth)
    await _seed_example_documents(db, auth, example)
    other = await make_addiction(db, auth, "Gambling")

    async with await _client_for(db, auth) as client:
        assert (await client.post(f"{BASE}/addictions/{example.id}/framework/generate", json={})).status_code == 409
        assert (await client.post(f"{BASE}/addictions/{example.id}/resource-plan/generate", json={})).status_code == 409
        assert (await client.delete(f"{BASE}/addictions/{example.id}")).status_code == 409
        example_doc = (await client.get(f"{BASE}/addictions/{example.id}")).json()["documents"][0]
        correction = await client.post(
            f"{BASE}/documents/{example_doc['id']}/corrections", json={"text": "Change it", "source": "text"}
        )
        assert correction.status_code == 409

        assert (await client.delete(f"{BASE}/addictions/{other.id}")).status_code == 204
        assert (await client.get(f"{BASE}/addictions/{other.id}")).status_code == 404
    assert enqueued == []


# --------------------------------------------------------------------------- generation


async def test_generate_framework_queues_job_with_current_prompt_version(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    db.add(ProtocolPrompt(org_id=auth.org_id, kind="framework", version=2, text="V2 {{addiction}}", created_by=auth.user.id))
    await db.commit()
    opioids = await make_addiction(db, auth)
    gambling = await make_addiction(db, auth, "Gambling")

    async with await _client_for(db, auth) as client:
        # The UI's "Create and generate framework" sends an empty JSON body.
        response = await client.post(f"{BASE}/addictions/{opioids.id}/framework/generate", json={})
        other = await client.post(
            f"{BASE}/addictions/{gambling.id}/framework/generate", json={"model_id": "or:anthropic--claude-x"}
        )

    assert response.status_code == 201
    doc = response.json()
    assert doc["status"] == "queued" and doc["kind"] == "framework" and doc["version"] == 1
    assert doc["prompt_version"] == 2
    assert doc["progress_done"] == 0 and doc["progress_total"] == 15
    assert doc["model_id"] == "or:openai--gpt-6-astra-pro"
    assert other.json()["model_id"] == "or:anthropic--claude-x"
    assert enqueued == [
        ("generate_protocol_document_job", doc["id"]),
        ("generate_protocol_document_job", other.json()["id"]),
    ]


async def test_second_generate_while_running_is_409(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)

    async with await _client_for(db, auth) as client:
        first = await client.post(f"{BASE}/addictions/{opioids.id}/framework/generate", json={})
        second = await client.post(f"{BASE}/addictions/{opioids.id}/framework/generate", json={})
        plan = await client.post(f"{BASE}/addictions/{opioids.id}/resource-plan/generate", json={})

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["message"] == "A draft is already being written for Opioids. Wait for it to finish."
    assert plan.status_code == 409
    assert len(enqueued) == 1
    count = await db.scalar(select(func.count()).select_from(ProtocolDocument))
    assert count == 1


async def test_generate_while_correction_is_queued_is_409(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
    db.add(ProtocolCorrection(org_id=auth.org_id, document_id=doc.id, text="Fix", created_by=auth.user.id))
    await db.commit()

    async with await _client_for(db, auth) as client:
        assert (await client.post(f"{BASE}/addictions/{opioids.id}/framework/generate", json={})).status_code == 409
        assert (await client.post(f"{BASE}/documents/{doc.id}/approve")).status_code == 409
    assert enqueued == []


async def test_resource_plan_requires_approved_framework(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)

    async with await _client_for(db, auth) as client:
        locked = await client.post(f"{BASE}/addictions/{opioids.id}/resource-plan/generate", json={})
        assert locked.status_code == 409
        assert locked.json()["message"] == "Approve the framework before generating the resource plan."
        framework = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
        assert (await client.post(f"{BASE}/addictions/{opioids.id}/resource-plan/generate", json={})).status_code == 409
        assert (await client.post(f"{BASE}/documents/{framework.id}/approve")).status_code == 200
        plan = await client.post(f"{BASE}/addictions/{opioids.id}/resource-plan/generate", json={})

    assert plan.status_code == 201
    assert plan.json()["kind"] == "resource_plan" and plan.json()["prompt_version"] == 1
    assert enqueued == [("generate_protocol_document_job", plan.json()["id"])]


async def test_retry_requeues_incomplete_latest_document(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    parts = done_parts("framework")
    parts[3].update(status="incomplete", missing_ids=["20"])
    doc = await make_document(db, auth, opioids, status="incomplete", parts=parts)

    async with await _client_for(db, auth) as client:
        retried = await client.post(f"{BASE}/documents/{doc.id}/retry")
        again = await client.post(f"{BASE}/documents/{doc.id}/retry")

    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    assert [p["status"] for p in retried.json()["parts"]].count("done") == 14
    assert again.status_code == 409
    assert enqueued == [("generate_protocol_document_job", doc.id)]


async def test_enqueue_failure_leaves_a_retryable_failed_document(
    db: AsyncSession, auth: AuthContext, monkeypatch: pytest.MonkeyPatch
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)

    async def redis_down(job_name: str, entity_id: str) -> None:
        raise ConnectionError("redis down")

    monkeypatch.setattr(worker, "enqueue_protocol_job", redis_down)
    async with await _client_for(db, auth) as client:
        response = await client.post(f"{BASE}/addictions/{opioids.id}/framework/generate", json={})

    assert response.status_code == 201
    assert response.json()["status"] == "failed"
    assert "could not be queued" in response.json()["error"]


async def test_retry_refuses_draft_that_came_from_a_correction(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    # Retrying would regenerate the revised part without the correction, silently undoing it.
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    source = await make_document(db, auth, opioids, status="superseded", parts=done_parts("framework"))
    parts = done_parts("framework")
    parts[3].update(status="incomplete", missing_ids=["20"])
    draft = await make_document(db, auth, opioids, status="incomplete", version=2, parts=parts)
    draft.parent_document_id = source.id
    await db.commit()

    async with await _client_for(db, auth) as client:
        retried = await client.post(f"{BASE}/documents/{draft.id}/retry")

    assert retried.status_code == 409
    assert retried.json()["message"] == (
        "This draft came from a correction. Send the correction again to retry it."
    )
    assert enqueued == []
    await db.refresh(draft)
    assert draft.status == "incomplete"


async def test_resource_plan_correction_and_retry_require_approved_framework(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
    parts = done_parts("resource_plan")
    parts[2].update(status="incomplete", missing_ids=["13"])
    plan = await make_document(db, auth, opioids, kind="resource_plan", status="incomplete", parts=parts)

    async with await _client_for(db, auth) as client:
        correction = await client.post(
            f"{BASE}/documents/{plan.id}/corrections", json={"text": "Add a pharmacist", "source": "text"}
        )
        retried = await client.post(f"{BASE}/documents/{plan.id}/retry")

    for response in (correction, retried):
        assert response.status_code == 409
        assert response.json()["message"] == "Approve the framework before generating the resource plan."
    assert enqueued == []
    assert await db.scalar(select(func.count()).select_from(ProtocolCorrection)) == 0


async def test_summary_reports_approved_framework_while_a_newer_draft_is_reviewed(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    await make_addiction(db, auth, "Gambling")
    approved = await make_document(db, auth, opioids, status="approved", parts=done_parts("framework"))
    # As left by a correction of the approved framework: it stays approved, the draft is current.
    draft = await make_document(db, auth, opioids, status="ready", version=2, parts=done_parts("framework"))
    draft.parent_document_id = approved.id
    await db.commit()

    async with await _client_for(db, auth) as client:
        listed = (await client.get(f"{BASE}/addictions")).json()
        detail = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()
        plan = await client.post(f"{BASE}/addictions/{opioids.id}/resource-plan/generate", json={})
        plan_doc = await db.get(ProtocolDocument, plan.json()["id"])
        plan_doc.status = "ready"  # the plan run finished
        await db.commit()
        approve = await client.post(f"{BASE}/documents/{draft.id}/approve")
        after = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()

    by_name = {a["name"]: a for a in listed}
    assert by_name["Opioids"]["framework"]["document_id"] == draft.id
    assert by_name["Opioids"]["framework"]["status"] == "ready"
    assert by_name["Opioids"]["approved_framework"]["document_id"] == approved.id
    assert by_name["Opioids"]["approved_framework"]["status"] == "approved"
    assert by_name["Opioids"]["approved_framework"]["missing_count"] == 0
    assert by_name["Gambling"]["approved_framework"] is None
    assert [d["id"] for d in detail["documents"]] == [draft.id]
    assert detail["approved_framework"]["document_id"] == approved.id
    assert plan.status_code == 201  # built on the approved Draft 1

    assert approve.status_code == 200
    await db.refresh(approved)
    await db.refresh(plan_doc)
    assert approved.status == "superseded" and plan_doc.status == "superseded"
    assert after["approved_framework"]["document_id"] == draft.id
    assert after["resource_plan"] is None


# --------------------------------------------------------------------------- approval


async def test_approve_requires_ready_latest_and_saves_library_item(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    old_framework = await make_document(db, auth, opioids, status="approved", parts=done_parts("framework"))
    plan = await make_document(db, auth, opioids, kind="resource_plan", status="ready", parts=done_parts("resource_plan"))
    older_ready = await make_document(db, auth, opioids, status="ready", version=2, parts=done_parts("framework"))
    latest = await make_document(
        db, auth, opioids, status="incomplete", version=3, parts=done_parts("framework"), content="FRAMEWORK V3 BODY"
    )

    async with await _client_for(db, auth) as client:
        assert (await client.post(f"{BASE}/documents/{older_ready.id}/approve")).status_code == 409
        assert (await client.post(f"{BASE}/documents/{latest.id}/approve")).status_code == 409
        latest.status = "ready"
        await db.commit()
        approved = await client.post(f"{BASE}/documents/{latest.id}/approve")
        assert (await client.post(f"{BASE}/documents/{latest.id}/approve")).status_code == 409

    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved"
    assert body["approved_by_name"] == "One" and body["approved_at"]
    for doc in (old_framework, plan):
        await db.refresh(doc)
        assert doc.status == "superseded"
    item = await db.scalar(select(LibraryItem).where(LibraryItem.title == "Opioids — Framework v3"))
    assert item is not None
    assert item.user_id == auth.user.id and item.content_text == "FRAMEWORK V3 BODY"
    labels = (
        await db.scalars(
            select(LibraryLabel.name)
            .join(LibraryItemLabel, LibraryItemLabel.label_id == LibraryLabel.id)
            .where(LibraryItemLabel.item_id == item.id)
        )
    ).all()
    assert sorted(labels) == ["Opioids", "Protocol Builder"]


# --------------------------------------------------------------------------- corrections


async def test_blank_correction_is_rejected(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))

    async with await _client_for(db, auth) as client:
        for text in ("", "   \n\t ", None):
            response = await client.post(
                f"{BASE}/documents/{doc.id}/corrections", json={"text": text, "source": "voice"}
            )
            assert response.status_code == 422, text
            assert response.json()["message"] == "Write a correction before sending."
        missing_text = await client.post(f"{BASE}/documents/{doc.id}/corrections", json={"source": "text"})
        assert missing_text.status_code == 422

    assert enqueued == []
    assert await db.scalar(select(func.count()).select_from(ProtocolCorrection)) == 0


async def test_correction_on_superseded_document_is_409(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    old = await make_document(db, auth, opioids, status="superseded", parts=done_parts("framework"))
    current = await make_document(db, auth, opioids, status="ready", version=2, parts=done_parts("framework"))

    async with await _client_for(db, auth) as client:
        on_old = await client.post(f"{BASE}/documents/{old.id}/corrections", json={"text": "Fix 3", "source": "text"})
        on_current = await client.post(
            f"{BASE}/documents/{current.id}/corrections", json={"text": "  Fix item 3  ", "source": "voice"}
        )
        double = await client.post(f"{BASE}/documents/{current.id}/corrections", json={"text": "Again", "source": "text"})

    assert on_old.status_code == 409
    assert on_current.status_code == 201
    body = on_current.json()
    assert body["text"] == "Fix item 3" and body["source"] == "voice"
    assert body["status"] == "queued" and body["rule_decision"] == "pending"
    assert body["created_by_name"] == "One"
    assert double.status_code == 409
    assert enqueued == [("apply_protocol_correction_job", body["id"])]


async def test_failed_correction_draft_keeps_previous_document_current(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    source = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
    draft = await make_document(db, auth, opioids, status="failed", version=2)
    draft.parent_document_id = source.id
    failed = ProtocolCorrection(
        org_id=auth.org_id, document_id=source.id, text="Fix", status="failed",
        result_document_id=draft.id, error="provider down", created_by=auth.user.id,
    )
    db.add(failed)
    await db.commit()

    async with await _client_for(db, auth) as client:
        detail = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()
        retry_draft = await client.post(f"{BASE}/documents/{draft.id}/retry")
        resend = await client.post(f"{BASE}/documents/{source.id}/corrections", json={"text": "Fix", "source": "text"})

    assert [d["id"] for d in detail["documents"]] == [source.id]
    assert detail["framework"]["document_id"] == source.id
    assert [c["status"] for c in detail["corrections"]] == ["failed"]
    assert retry_draft.status_code == 409
    assert resend.status_code == 201


async def test_detail_lists_corrections_of_every_version_newest_first(
    db: AsyncSession, auth: AuthContext
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    gambling = await make_addiction(db, auth, "Gambling")
    v1 = await make_document(db, auth, opioids, status="superseded", parts=done_parts("framework"))
    v2 = await make_document(db, auth, opioids, status="superseded", version=2, parts=done_parts("framework"))
    v3 = await make_document(db, auth, opioids, status="ready", version=3, parts=done_parts("framework"))
    elsewhere = await make_document(db, auth, gambling, status="ready")
    first = ProtocolCorrection(
        org_id=auth.org_id, document_id=v1.id, text="First", status="applied",
        result_document_id=v2.id, rule_decision="dismissed", created_by=auth.user.id,
    )
    db.add(first)
    await db.commit()
    second = ProtocolCorrection(
        org_id=auth.org_id, document_id=v2.id, text="Second", status="applied",
        result_document_id=v3.id, rule_suggestion="Rule", created_by=auth.user.id,
    )
    other = ProtocolCorrection(
        org_id=auth.org_id, document_id=elsewhere.id, text="Other addiction", created_by=auth.user.id,
    )
    db.add_all([second, other])
    await db.commit()
    # Distinct timestamps regardless of the clock's resolution.
    first.created_at = datetime(2026, 11, 1, tzinfo=UTC)
    second.created_at = datetime(2026, 11, 2, tzinfo=UTC)
    await db.commit()

    async with await _client_for(db, auth) as client:
        detail = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()

    assert [c["text"] for c in detail["corrections"]] == ["Second", "First"]
    pending = detail["corrections"][0]
    assert pending["document_id"] == v2.id and pending["result_document_id"] == v3.id
    assert pending["status"] == "applied" and pending["rule_decision"] == "pending"
    assert [d["id"] for d in detail["documents"]] == [v3.id]


# --------------------------------------------------------------------------- rules


async def _applied_correction(
    db: AsyncSession, auth: AuthContext, doc: ProtocolDocument, suggestion: str | None
) -> ProtocolCorrection:
    correction = ProtocolCorrection(
        org_id=auth.org_id, document_id=doc.id, text="Fix", status="applied",
        rule_suggestion=suggestion, created_by=auth.user.id,
    )
    db.add(correction)
    await db.commit()
    return correction


async def test_rule_decision_creates_global_or_addiction_rule(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
    first = await _applied_correction(db, auth, doc, "Always name the lab tests.")
    second = await _applied_correction(db, auth, doc, "Suggested")
    third = await _applied_correction(db, auth, doc, "Ignored")
    no_suggestion = await _applied_correction(db, auth, doc, None)

    async with await _client_for(db, auth) as client:
        global_rule = await client.post(f"{BASE}/corrections/{first.id}/rule", json={"decision": "global"})
        local_rule = await client.post(
            f"{BASE}/corrections/{second.id}/rule", json={"decision": "addiction", "text": " Mention fentanyl. "}
        )
        dismissed = await client.post(f"{BASE}/corrections/{third.id}/rule", json={"decision": "dismissed"})
        again = await client.post(f"{BASE}/corrections/{first.id}/rule", json={"decision": "dismissed"})
        blank = await client.post(f"{BASE}/corrections/{no_suggestion.id}/rule", json={"decision": "global", "text": "  "})
        bad = await client.post(f"{BASE}/corrections/{no_suggestion.id}/rule", json={"decision": "maybe"})
        rules = (await client.get(f"{BASE}/rules")).json()

        assert global_rule.status_code == 200 and global_rule.json()["rule_decision"] == "global"
        assert local_rule.json()["rule_decision"] == "addiction"
        assert dismissed.json()["rule_decision"] == "dismissed"
        assert again.status_code == 409
        assert blank.status_code == 422
        assert bad.status_code == 422

        assert [(r["text"], r["scope"]) for r in sorted(rules, key=lambda r: r["scope"])] == [
            ("Mention fentanyl.", "addiction"),
            ("Always name the lab tests.", "global"),
        ]
        assert all(r["addiction_name"] == "Opioids" and r["is_active"] for r in rules)
        assert {r["source_correction_id"] for r in rules} == {first.id, second.id}
        assert all(r["created_by_name"] == "One" for r in rules)

        rule_id = rules[0]["id"]
        patched = await client.patch(f"{BASE}/rules/{rule_id}", json={"is_active": False, "text": "Edited"})
        assert patched.status_code == 200
        assert patched.json()["is_active"] is False and patched.json()["text"] == "Edited"
        assert (await client.patch(f"{BASE}/rules/{rule_id}", json={"text": " "})).status_code == 422
        assert (await client.delete(f"{BASE}/rules/{rule_id}")).status_code == 204

    assert await db.scalar(select(func.count()).select_from(ProtocolRule)) == 1


async def test_rule_decision_already_taken_by_a_concurrent_request_is_409(
    db: AsyncSession, auth: AuthContext
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"))
    correction = await _applied_correction(db, auth, doc, "Always name the lab tests.")
    # A concurrent request decided it after this session loaded it (still "pending" here).
    await db.execute(
        update(ProtocolCorrection)
        .where(ProtocolCorrection.id == correction.id)
        .values(rule_decision="dismissed")
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    assert correction.rule_decision == "pending"

    async with await _client_for(db, auth) as client:
        response = await client.post(f"{BASE}/corrections/{correction.id}/rule", json={"decision": "global"})

    assert response.status_code == 409
    assert response.json()["message"] == "This correction's rule was already decided."
    assert await db.scalar(select(func.count()).select_from(ProtocolRule)) == 0


# --------------------------------------------------------------------------- polling


async def test_polling_loads_text_only_for_current_documents(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    old = await make_document(
        db, auth, opioids, status="superseded", parts=done_parts("framework"), content="OLD BODY"
    )
    parts = done_parts("framework")
    parts[3].update(status="incomplete", missing_ids=["20", "21"])
    current = await make_document(
        db, auth, opioids, status="incomplete", version=2, parts=parts, content="CURRENT BODY"
    )
    old_id, current_id = old.id, current.id
    db.expunge_all()  # start like a fresh request: nothing loaded yet

    statements: list[tuple[str, str]] = []

    def record(_conn, _cursor, statement, params, _context, _executemany) -> None:
        statements.append((statement, str(params)))

    def text_reads(captured: list[tuple[str, str]], column: str) -> list[str]:
        return [params for statement, params in captured if f"protocol_documents.{column}" in statement]

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        listed = await service.list_addictions(db, auth)
        listed_statements = list(statements)
        statements.clear()
        detail = await service.get_addiction_detail(db, auth, opioids.id)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    # The card list never reads document text; parts are read for the current version only.
    assert text_reads(listed_statements, "content_markdown") == []
    assert all(current_id in p and old_id not in p for p in text_reads(listed_statements, "parts_json"))
    # The workspace reads full text for the current version only.
    assert text_reads(statements, "content_markdown")
    assert all(current_id in p and old_id not in p for p in text_reads(statements, "content_markdown"))
    assert all(current_id in p and old_id not in p for p in text_reads(statements, "parts_json"))

    summary = next(a for a in listed if a.id == opioids.id)
    assert summary.framework is not None
    assert summary.framework.document_id == current_id and summary.framework.missing_count == 2
    assert [d.content_markdown for d in detail.documents] == ["CURRENT BODY"]
    assert detail.framework is not None and detail.framework.missing_count == 2


# --------------------------------------------------------------------------- prompts


async def test_prompt_update_creates_new_version(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)

    async with await _client_for(db, auth) as client:
        updated = await client.put(f"{BASE}/prompts/framework", json={"text": "New text for {{addiction}}"})
        prompts = (await client.get(f"{BASE}/prompts")).json()
        versions = (await client.get(f"{BASE}/prompts/framework/versions")).json()
        blank = await client.put(f"{BASE}/prompts/resource_plan", json={"text": "   "})
        bad_kind = await client.put(f"{BASE}/prompts/other", json={"text": "x"})

    assert updated.status_code == 200
    assert updated.json()["version"] == 2 and updated.json()["created_by_name"] == "One"
    assert prompts["framework"]["version"] == 2
    assert prompts["framework"]["text"] == "New text for {{addiction}}"
    assert prompts["resource_plan"]["version"] == 1
    assert [v["version"] for v in versions] == [2, 1]
    assert blank.status_code == 422
    assert blank.json()["message"] == "The prompt cannot be empty."
    assert bad_kind.status_code == 422


# --------------------------------------------------------------------------- files


async def test_extra_file_upload_txt_and_docx(db: AsyncSession, auth: AuthContext):
    from docx import Document

    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    buffer = BytesIO()
    word = Document()
    word.add_paragraph("Opioid withdrawal protocol")
    word.save(buffer)

    async with await _client_for(db, auth) as client:
        txt = await client.post(
            f"{BASE}/addictions/{opioids.id}/files",
            files={"file": ("notes.txt", BytesIO("Naloxone kits on every floor".encode()), "text/plain")},
        )
        docx = await client.post(
            f"{BASE}/addictions/{opioids.id}/files",
            files={
                "file": (
                    "protocol.docx",
                    BytesIO(buffer.getvalue()),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        pdf = await client.post(
            f"{BASE}/addictions/{opioids.id}/files",
            files={"file": ("scan.pdf", BytesIO(b"%PDF-1.4"), "application/pdf")},
        )
        empty = await client.post(
            f"{BASE}/addictions/{opioids.id}/files",
            files={"file": ("blank.md", BytesIO(b"  \n"), "text/markdown")},
        )
        detail = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()
        docx_full = (await client.get(f"{BASE}/files/{docx.json()['id']}")).json()
        fixed = (await client.get(f"{BASE}/files")).json()
        delete_fixed = await client.delete(f"{BASE}/files/{fixed[0]['id']}")
        delete_extra = await client.delete(f"{BASE}/files/{txt.json()['id']}")
        after = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()

    assert txt.status_code == 201
    assert txt.json()["role"] == "extra" and txt.json()["title"] == "notes.txt"
    assert txt.json()["size_chars"] == len("Naloxone kits on every floor")
    assert txt.json()["addiction_id"] == opioids.id
    assert docx.status_code == 201
    assert "Opioid withdrawal protocol" in docx_full["content_text"]
    assert pdf.status_code == 415
    assert empty.status_code == 422
    assert sorted(f["title"] for f in detail["extra_files"]) == ["notes.txt", "protocol.docx"]
    assert all(f["role"] != "extra" for f in fixed)
    assert delete_fixed.status_code == 409
    assert delete_extra.status_code == 204
    assert [f["title"] for f in after["extra_files"]] == ["protocol.docx"]


async def test_upload_stops_reading_once_over_the_size_limit(
    db: AsyncSession, auth: AuthContext, monkeypatch: pytest.MonkeyPatch
):
    mib = 1024 * 1024
    monkeypatch.setattr(get_settings(), "library_file_max_bytes", mib + 1)
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    body = BytesIO(b"x" * (5 * mib))

    with pytest.raises(AttachmentTooLargeError):
        await protocol_api.upload_addiction_file(
            opioids.id, file=UploadFile(file=body, filename="huge.txt"), auth=auth, db=db
        )
    assert body.tell() <= 2 * mib  # read in chunks, stopped once past the limit

    async with await _client_for(db, auth) as client:
        too_big = await client.post(
            f"{BASE}/addictions/{opioids.id}/files",
            files={"file": ("big.txt", BytesIO(b"x" * (2 * mib)), "text/plain")},
        )

    assert too_big.status_code == 413
    assert await db.scalar(select(func.count()).select_from(ProtocolFile).where(ProtocolFile.role == "extra")) == 0


# --------------------------------------------------------------------------- versions


async def test_document_versions_listed_newest_first(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    v1 = await make_document(db, auth, opioids, status="superseded", parts=done_parts("framework"), content="V1 BODY")
    await make_document(db, auth, opioids, status="superseded", version=2)
    v3 = await make_document(db, auth, opioids, status="ready", version=3, parts=done_parts("framework"))
    await make_document(db, auth, opioids, kind="resource_plan", status="queued")

    async with await _client_for(db, auth) as client:
        versions = await client.get(f"{BASE}/addictions/{opioids.id}/documents", params={"kind": "framework"})
        old = await client.get(f"{BASE}/documents/{v1.id}")
        missing_kind = await client.get(f"{BASE}/addictions/{opioids.id}/documents")
        detail = (await client.get(f"{BASE}/addictions/{opioids.id}")).json()

    assert versions.status_code == 200
    assert [v["version"] for v in versions.json()] == [3, 2, 1]
    assert versions.json()[0]["document_id"] == v3.id
    assert set(versions.json()[0]) == {"document_id", "version", "status", "created_at", "approved_at"}
    assert old.status_code == 200
    assert old.json()["content_markdown"] == "V1 BODY" and old.json()["status"] == "superseded"
    assert len(old.json()["parts"]) == 15
    assert set(old.json()["parts"][0]) == {"key", "title", "status", "missing_ids", "markdown"}
    assert missing_kind.status_code == 422
    assert [d["version"] for d in detail["documents"]] == [3, 1]
    assert detail["resource_plan"]["status"] == "queued"


# --------------------------------------------------------------------------- setup


async def test_setup_seeds_an_empty_org_once_and_reports_why_not(db: AsyncSession, auth: AuthContext):
    chafic = await _member(db, auth, "chafic@gmail.com")
    async with await _client_for(db, chafic) as client:
        response = await client.post(f"{BASE}/setup")
        assert response.status_code == 403
    async with await _client_for(db, auth) as client:
        first = (await client.post(f"{BASE}/setup")).json()
        assert first == {"seeded": True, "reason": None}
        names = [a["name"] for a in (await client.get(f"{BASE}/addictions")).json()]
        assert names == ["Alcohol"]
        prompts = (await client.get(f"{BASE}/prompts")).json()
        assert prompts["framework"]["version"] == 1
        assert "{{addiction}}" in prompts["framework"]["text"]
        second = (await client.post(f"{BASE}/setup")).json()
        assert second == {"seeded": False, "reason": "already set up"}
