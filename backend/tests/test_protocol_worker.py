"""Protocol worker: own queue, startup re-queue of interrupted work, enqueue format."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import AuthContext
from app.db.models import ProtocolCorrection, ProtocolDocument
from app.protocols import worker
from app.protocols.worker import WorkerSettings, requeue_stale_protocol_work
from tests.test_protocol_generation import make_addiction, make_document, seed_protocol_basics


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def record(job_name: str, entity_id: str) -> None:
        calls.append((job_name, entity_id))

    monkeypatch.setattr(worker, "enqueue_protocol_job", record)
    return calls


async def test_startup_requeues_stale_generating_documents(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    gambling = await make_addiction(db, auth, "Gambling")
    cocaine = await make_addiction(db, auth, "Cocaine")
    generating = await make_document(db, auth, opioids, status="generating")
    ready = await make_document(db, auth, gambling, status="ready")
    queued_doc = await make_document(db, auth, cocaine, status="queued")
    correction = ProtocolCorrection(
        org_id=auth.org_id, document_id=ready.id, text="Fix item 3", created_by=auth.user.id
    )
    applied = ProtocolCorrection(
        org_id=auth.org_id, document_id=ready.id, text="Old", status="applied", created_by=auth.user.id
    )
    db.add_all([correction, applied])
    await db.commit()

    count = await requeue_stale_protocol_work(db)

    assert count == 3
    assert sorted(enqueued) == sorted(
        [
            ("generate_protocol_document_job", generating.id),
            ("generate_protocol_document_job", queued_doc.id),
            ("apply_protocol_correction_job", correction.id),
        ]
    )
    assert not any(entity_id in (ready.id, applied.id) for _job, entity_id in enqueued)
    await db.refresh(generating)
    assert generating.status == "queued"  # so the re-delivered job can claim it


async def test_interrupted_correction_resumes_through_its_correction(
    db: AsyncSession, auth: AuthContext, enqueued: list[tuple[str, str]]
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    gambling = await make_addiction(db, auth, "Gambling")
    source = await make_document(db, auth, opioids, status="ready")
    draft = await make_document(db, auth, opioids, status="revising", version=2)
    applying = ProtocolCorrection(
        org_id=auth.org_id,
        document_id=source.id,
        text="Fix",
        status="applying",
        result_document_id=draft.id,
        created_by=auth.user.id,
    )
    orphan = await make_document(db, auth, gambling, status="revising")
    db.add(applying)
    await db.commit()

    await requeue_stale_protocol_work(db)

    assert enqueued == [("apply_protocol_correction_job", applying.id)]
    await db.refresh(applying)
    await db.refresh(draft)
    await db.refresh(orphan)
    assert applying.status == "queued"
    assert draft.status == "revising"
    assert orphan.status == "failed"


async def test_worker_startup_runs_requeue(monkeypatch: pytest.MonkeyPatch):
    seen: list[Any] = []

    class FakeRedis:
        async def ping(self) -> bool:
            return True

    class FakeSession:
        async def __aenter__(self):
            return "session"

        async def __aexit__(self, *exc: object) -> None:
            return None

    async def fake_requeue(db: Any) -> int:
        seen.append(db)
        return 0

    monkeypatch.setattr(worker, "AsyncSessionLocal", FakeSession)
    monkeypatch.setattr(worker, "requeue_stale_protocol_work", fake_requeue)

    await worker.startup({"redis": FakeRedis()})

    assert seen == ["session"]


def test_worker_settings_use_protocol_queue():
    assert WorkerSettings.queue_name == "protocols"
    assert {f.name for f in WorkerSettings.functions} == {
        "generate_protocol_document_job",
        "apply_protocol_correction_job",
    }
    assert all(f.max_tries == 1 for f in WorkerSettings.functions)
    assert WorkerSettings.max_tries == 1
    assert WorkerSettings.max_jobs == 2
    assert WorkerSettings.job_timeout == 14400
    assert WorkerSettings.keep_result == 3600
    assert WorkerSettings.on_startup is worker.startup


async def test_enqueue_uses_protocol_queue_and_unique_job_id(monkeypatch: pytest.MonkeyPatch):
    enqueued: list[tuple[tuple, dict]] = []
    closed: list[bool] = []

    class FakePool:
        async def enqueue_job(self, *args: Any, **kwargs: Any) -> None:
            enqueued.append((args, kwargs))

        async def close(self) -> None:
            closed.append(True)

    async def fake_create_pool(_settings: Any) -> FakePool:
        return FakePool()

    monkeypatch.setattr(worker, "create_pool", fake_create_pool)

    await worker.enqueue_protocol_job("generate_protocol_document_job", "doc-1")
    await worker.enqueue_protocol_job("generate_protocol_document_job", "doc-1")

    assert [args for args, _ in enqueued] == [("generate_protocol_document_job", "doc-1")] * 2
    assert all(kwargs["_queue_name"] == "protocols" for _, kwargs in enqueued)
    job_ids = [kwargs["_job_id"] for _, kwargs in enqueued]
    assert all(job_id.startswith("generate_protocol_document_job:doc-1:") for job_id in job_ids)
    assert job_ids[0] != job_ids[1]
    assert closed == [True, True]


async def test_generate_job_runs_engine_in_its_own_session(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[Any, str]] = []

    class FakeSession:
        async def __aenter__(self):
            return "own-session"

        async def __aexit__(self, *exc: object) -> None:
            return None

    async def fake_run(db: Any, document_id: str) -> ProtocolDocument:
        calls.append((db, document_id))
        return ProtocolDocument(id=document_id, status="ready")

    monkeypatch.setattr(worker, "AsyncSessionLocal", FakeSession)
    monkeypatch.setattr(worker, "run_document_generation", fake_run)

    result = await worker.generate_protocol_document_job({}, "doc-9")

    assert calls == [("own-session", "doc-9")]
    assert result == {"document_id": "doc-9", "status": "ready"}
