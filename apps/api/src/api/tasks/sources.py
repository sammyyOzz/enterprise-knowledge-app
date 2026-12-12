"""Celery tasks that sync connected sources: one on demand, and a beat task for scheduled ones."""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update

import api.models  # noqa: F401  (registers all models)
from api.core.database import SessionLocal
from api.enums.enums import SourceStatus
from api.models.source import Source
from api.tasks.celery import celery_app

logger = logging.getLogger(__name__)


# A crawl of 100 pages with a polite delay and a headless browser can take a while.
@celery_app.task(name="sources.sync_source", soft_time_limit=1800, time_limit=1900)
def sync_source_task(source_id: str) -> dict | None:
    from api.services.sources import sync_source

    with SessionLocal() as db:
        report = sync_source(db, uuid.UUID(source_id))
    if report is None:
        logger.info("Source %s was not queued (already syncing or removed); skipping", source_id)
        return None
    logger.info(
        "Source %s synced: %d found, %d new, %d updated, %d unchanged, %d skipped, %d missing",
        source_id, report.found, report.new, report.updated, report.unchanged,
        len(report.skipped), report.missing,
    )
    return {"found": report.found, "new": report.new, "updated": report.updated}


def enqueue_sync(source_id: uuid.UUID) -> None:
    sync_source_task.apply_async(args=[str(source_id)])


@celery_app.task(name="sources.sync_due")
def sync_due_sources() -> dict:
    """Queue every source whose sync interval has passed."""
    now = datetime.now(timezone.utc)
    queued = 0
    with SessionLocal() as db:
        sources = db.scalars(
            select(Source).where(
                Source.sync_interval_hours.is_not(None),
                Source.status.in_([SourceStatus.IDLE, SourceStatus.FAILED]),
            )
        ).all()
        for source in sources:
            due = source.last_synced_at is None or source.last_synced_at <= now - timedelta(
                hours=source.sync_interval_hours
            )
            if not due:
                continue
            claimed = db.execute(
                update(Source)
                .where(Source.id == source.id, Source.status.in_([SourceStatus.IDLE, SourceStatus.FAILED]))
                .values(status=SourceStatus.QUEUED, updated_at=now)
            ).rowcount
            db.commit()
            if claimed:
                enqueue_sync(source.id)
                queued += 1
    return {"queued": queued}
