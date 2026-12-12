"""
Connected sources: create them, and sync them into documents.

A sync reads every item the source holds now and hands each one to the upload pipeline
(services/ingestion.py) as if it had been uploaded, linked by (source, external id). So:
  new item                         -> new document, version 1
  item whose content changed       -> new version of its document
  item unchanged                   -> nothing happens (content hash matches)
  item no longer at the source     -> counted as "missing" and left in place (see below)

Missing items are reported, not deleted: a page that fails to load for an hour shouldn't
wipe its document. Deleting what disappeared upstream is a deliberate later step.

One bad item (unsupported type, too large, a page that won't load) is recorded in the
report and skipped; only a source that can't be read at all fails the sync.
"""

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import api.models  # noqa: F401  (registers all models)
from api.core.config import app_config
from api.enums.enums import SourceStatus
from api.exceptions import (
    FilenameConflict,
    InvalidFileContent,
    QueueUnavailable,
    RetryNotAllowed,
    StorageUnavailable,
    UnsupportedFileType,
)
from api.models.document import Document
from api.models.source import Source
from api.services.ingestion import SourceLink, UploadOutcome, ingest_upload
from api.sources import SkippedItem, SourceError, get_connector
from api.sources.base import document_name

logger = logging.getLogger(__name__)

MAX_REPORTED_PROBLEMS = 50


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class SyncReport:
    found: int = 0  # items the source returned that we could read
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    retried: int = 0  # unchanged, but its earlier processing had failed
    missing: int = 0  # documents from earlier syncs that the source no longer returned
    truncated: bool = False  # stopped at SOURCE_MAX_ITEMS
    skipped: list[dict] = field(default_factory=list)  # {"title", "id", "reason"}

    def skip(self, external_id: str, title: str, reason: str) -> None:
        if len(self.skipped) < MAX_REPORTED_PROBLEMS:
            self.skipped.append({"id": external_id, "title": title, "reason": reason})


# --------------------------------------------------------------------------- #
# Creating
# --------------------------------------------------------------------------- #
def create_source(
    db: Session,
    *,
    workspace_id: UUID,
    kind: str,
    settings: dict,
    name: str | None,
    sync_interval_hours: int | None,
    created_by: UUID | None,
) -> Source:
    """Validate the settings (raises SourceError with a user-safe message) and save the source."""
    connector = get_connector(kind)
    try:
        if not connector.available():
            raise SourceError(connector.unavailable_reason() or f"{connector.label} isn't set up on this server")
        config = connector.normalize_config(settings)
    finally:
        connector.close()
    source = Source(
        workspace_id=workspace_id,
        created_by=created_by,
        kind=kind,
        name=(name or "").strip()[:300] or connector.default_name(config),
        config=config,
        sync_interval_hours=sync_interval_hours,
        status=SourceStatus.QUEUED,
    )
    db.add(source)
    db.commit()
    return source


def request_sync(db: Session, source: Source) -> bool:
    """Mark the source QUEUED unless a sync is already queued or running. Returns whether it was."""
    claimed = db.execute(
        update(Source)
        .where(Source.id == source.id, Source.status.in_([SourceStatus.IDLE, SourceStatus.FAILED]))
        .values(status=SourceStatus.QUEUED, updated_at=_now())
    ).rowcount
    db.commit()
    db.refresh(source)
    return bool(claimed)


# --------------------------------------------------------------------------- #
# Syncing
# --------------------------------------------------------------------------- #
def sync_source(db: Session, source_id: UUID, *, connector=None) -> SyncReport | None:
    """Run one sync. Returns None if the source wasn't QUEUED (another worker has it)."""
    claimed = db.execute(
        update(Source)
        .where(Source.id == source_id, Source.status == SourceStatus.QUEUED)
        .values(status=SourceStatus.SYNCING, last_error=None, updated_at=_now())
    ).rowcount
    db.commit()
    if not claimed:
        return None
    source = db.get(Source, source_id)
    db.refresh(source)
    connector = connector or get_connector(source.kind)
    report = SyncReport()
    seen: set[str] = set()

    try:
        for item in connector.items(source.config):
            if isinstance(item, SkippedItem):
                report.skip(item.external_id, item.title, item.reason)
                continue
            if report.found >= app_config.SOURCE_MAX_ITEMS:
                report.truncated = True
                break
            report.found += 1
            seen.add(item.external_id)
            _ingest_item(db, source, item, report)
            # Heartbeat, so the reaper can tell a long sync from a dead one.
            alive = db.execute(update(Source).where(Source.id == source.id).values(updated_at=_now())).rowcount
            db.commit()
            if not alive:
                logger.info("Source %s was removed during its sync; stopping", source_id)
                return report
    except (SourceError, QueueUnavailable, StorageUnavailable) as exc:
        _finish(db, source, report, error=str(exc))
        return report
    except Exception as exc:  # noqa: BLE001
        logger.exception("Sync of source %s failed", source_id)
        _finish(db, source, report, error="The sync failed unexpectedly. Please try again.")
        raise exc
    finally:
        connector.close()

    if not report.truncated:
        known = db.scalars(select(Document.external_id).where(Document.source_id == source.id)).all()
        report.missing = sum(1 for external_id in known if external_id not in seen)
    _finish(db, source, report)
    return report


def _ingest_item(db: Session, source: Source, item, report: SyncReport) -> None:
    if len(item.data) > app_config.MAX_UPLOAD_BYTES:  # connectors cap sizes; this is a backstop
        report.skip(item.external_id, item.title, "Larger than the upload limit")
        return
    try:
        result = ingest_upload(
            db,
            workspace_id=source.workspace_id,
            filename=document_name(item.title, item.extension),
            data=item.data,
            uploaded_by=source.created_by,
            source=SourceLink(source.id, item.external_id, item.url),
        )
    except (UnsupportedFileType, InvalidFileContent, FilenameConflict, RetryNotAllowed) as exc:
        report.skip(item.external_id, item.title, str(exc))
        return
    except IntegrityError:  # another sync or upload took the same name at the same moment
        report.skip(item.external_id, item.title, "Name clash with another document; it will be retried next sync")
        return
    if result.outcome == UploadOutcome.DUPLICATE:
        report.unchanged += 1
    elif result.outcome == UploadOutcome.REQUEUED:
        report.retried += 1
    elif result.version_number == 1:
        report.new += 1
    else:
        report.updated += 1


def _finish(db: Session, source: Source, report: SyncReport, error: str | None = None) -> None:
    db.rollback()
    source = db.get(Source, source.id)
    if source is None:  # removed while syncing
        return
    source.status = SourceStatus.FAILED if error else SourceStatus.IDLE
    source.last_error = error[:2000] if error else None
    source.last_synced_at = _now()
    source.last_report = asdict(report)
    db.commit()
