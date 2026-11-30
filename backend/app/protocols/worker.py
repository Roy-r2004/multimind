"""Dedicated ARQ worker for Protocol Builder generation and corrections.

Consumes ONLY ``settings.protocol_worker_queue_name`` (default ``"protocols"``).
Jobs take a primitive id, open their own session and call the generation engine.

Restarts (e.g. a Coolify redeploy) cancel running jobs. Nothing is lost: each part
is committed as it finishes, and ``startup`` re-queues every document or correction
that was still queued or running, resetting running ones to ``queued`` first so the
engine's claim (``queued`` → running) lets exactly one job resume each of them.

``max_tries=1``: ARQ never re-runs a job by itself (that would re-issue paid calls);
resumption happens only through the startup re-queue above.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.db.models import ProtocolCorrection, ProtocolDocument
from app.db.session import AsyncSessionLocal
from app.protocols.constants import (
    ACTIVE_CORRECTION_STATUSES,
    CORRECTION_APPLYING,
    CORRECTION_QUEUED,
    DOC_FAILED,
    DOC_GENERATING,
    DOC_QUEUED,
    DOC_REVISING,
)
from app.protocols.generation import apply_correction, run_document_generation

logger = get_logger(__name__)

PROTOCOL_WORKER_NAME = "protocols"
GENERATE_JOB = "generate_protocol_document_job"
CORRECTION_JOB = "apply_protocol_correction_job"


def protocol_redis_settings() -> RedisSettings:
    parsed = urlparse(get_settings().redis_url)
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=int((parsed.path or "/0").lstrip("/") or "0"),
        password=parsed.password,
    )


async def enqueue_protocol_job(job_name: str, entity_id: str) -> None:
    settings = get_settings()
    redis = await create_pool(protocol_redis_settings())
    try:
        await redis.enqueue_job(
            job_name,
            entity_id,
            _queue_name=settings.protocol_worker_queue_name,
            _job_id=f"{job_name}:{entity_id}:{uuid4().hex[:12]}",
        )
    finally:
        await redis.close()


async def generate_protocol_document_job(ctx: dict[str, Any], document_id: str) -> dict:
    del ctx
    async with AsyncSessionLocal() as db:
        doc = await run_document_generation(db, document_id)
        return {"document_id": doc.id, "status": doc.status}


async def apply_protocol_correction_job(ctx: dict[str, Any], correction_id: str) -> dict:
    del ctx
    async with AsyncSessionLocal() as db:
        correction = await apply_correction(db, correction_id)
        return {
            "correction_id": correction.id,
            "status": correction.status,
            "result_document_id": correction.result_document_id,
        }


async def requeue_stale_protocol_work(db: AsyncSession) -> int:
    """Re-enqueue documents and corrections left queued or running by a previous process.

    Running rows go back to ``queued`` so the job can claim them again. A ``revising``
    draft is resumed through its correction; one whose correction is no longer active
    cannot be resumed and is marked failed.
    """
    documents = (
        await db.scalars(
            select(ProtocolDocument).where(
                ProtocolDocument.status.in_((DOC_QUEUED, DOC_GENERATING, DOC_REVISING))
            )
        )
    ).all()
    corrections = (
        await db.scalars(
            select(ProtocolCorrection).where(ProtocolCorrection.status.in_(ACTIVE_CORRECTION_STATUSES))
        )
    ).all()
    revision_owners = {c.result_document_id for c in corrections if c.result_document_id}

    jobs: list[tuple[str, str]] = []
    for doc in documents:
        if doc.status == DOC_REVISING:
            if doc.id not in revision_owners:
                doc.status = DOC_FAILED
                doc.error = "The revision was interrupted; send the correction again."
            continue
        if doc.status == DOC_GENERATING:
            doc.status = DOC_QUEUED
        jobs.append((GENERATE_JOB, doc.id))
    for correction in corrections:
        if correction.status == CORRECTION_APPLYING:
            correction.status = CORRECTION_QUEUED
        jobs.append((CORRECTION_JOB, correction.id))
    await db.commit()

    for job_name, entity_id in jobs:
        await enqueue_protocol_job(job_name, entity_id)
    if jobs:
        logger.info("protocol_work_requeued", count=len(jobs))
    return len(jobs)


async def startup(ctx: dict) -> None:
    setup_logging()
    logger.info("protocol_worker_starting", worker=PROTOCOL_WORKER_NAME)
    print("protocol-worker: starting Protocol Builder worker", flush=True)

    redis = ctx.get("redis")
    if redis is None:
        raise RuntimeError("Protocol worker Redis connection is missing")
    await redis.ping()

    async with AsyncSessionLocal() as db:
        requeued = await requeue_stale_protocol_work(db)

    logger.info(
        "protocol_worker_ready",
        queue=get_settings().protocol_worker_queue_name,
        concurrency=get_settings().protocol_worker_concurrency,
        requeued=requeued,
    )
    print(f"protocol-worker: ready (re-queued {requeued})", flush=True)


async def shutdown(ctx: dict) -> None:
    del ctx
    logger.info("protocol_worker_stopping", worker=PROTOCOL_WORKER_NAME)
    print("protocol-worker: shutdown complete", flush=True)


class WorkerSettings:
    functions = [
        func(generate_protocol_document_job, max_tries=1),
        func(apply_protocol_correction_job, max_tries=1),
    ]
    queue_name = get_settings().protocol_worker_queue_name
    redis_settings = protocol_redis_settings()
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = get_settings().protocol_worker_concurrency
    job_timeout = get_settings().protocol_worker_job_timeout_seconds
    keep_result = get_settings().protocol_worker_keep_result_seconds
    health_check_interval = 30
    max_tries = 1
