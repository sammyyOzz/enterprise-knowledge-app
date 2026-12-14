import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import api.models  # noqa: F401  (registers all models)
from api.auth.deps import authorize_workspace, charge_quota, current_user, refund_quota
from api.core.database import get_db
from api.enums.enums import SourceStatus, WorkspaceRole
from api.models.document import Document
from api.models.source import Source
from api.models.user import User
from api.schemas.source import ConnectorOut, SourceCreate, SourceOut, SourceUpdate
from api.services.quotas import Action
from api.services.sources import create_source, request_sync
from api.sources import CONNECTOR_KINDS, SourceError, get_connector
from api.tasks.sources import enqueue_sync

router = APIRouter(prefix="/sources", tags=["sources"])


def _to_out(source: Source, document_count: int) -> SourceOut:
    return SourceOut(
        id=source.id,
        workspace_id=source.workspace_id,
        kind=source.kind,
        name=source.name,
        url=source.config.get("url", ""),
        crawl=bool(source.config.get("crawl")),
        max_pages=source.config.get("max_pages"),
        sync_interval_hours=source.sync_interval_hours,
        status=source.status,
        last_synced_at=source.last_synced_at,
        last_error=source.last_error,
        last_report=source.last_report,
        document_count=document_count,
        created_at=source.created_at,
    )


def _count(db: Session, source_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Document).where(Document.source_id == source_id)) or 0


def _load(db: Session, user: User, source_id: uuid.UUID, minimum: WorkspaceRole) -> Source:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")
    authorize_workspace(db, user, source.workspace_id, minimum)
    return source


def _enqueue(db: Session, source: Source, user: User) -> None:
    try:
        enqueue_sync(source.id)
    except Exception as exc:  # noqa: BLE001
        refund_quota(user, Action.SOURCE_SYNC)  # nothing will run
        source.status = SourceStatus.FAILED
        source.last_error = "The sync queue is unavailable. Try again shortly."
        db.commit()
        raise HTTPException(503, "Processing queue is unavailable") from exc


@router.get("/connectors", response_model=list[ConnectorOut])
def list_connectors(user: User = Depends(current_user)):
    """Which kinds of source this server can connect to (some need credentials in its settings)."""
    out = []
    for kind in CONNECTOR_KINDS:
        connector = get_connector(kind)
        try:
            out.append(
                ConnectorOut(
                    kind=kind,
                    label=connector.label,
                    description=connector.description,
                    available=connector.available(),
                    unavailable_reason=connector.unavailable_reason(),
                    notes=connector.notes(),
                )
            )
        finally:
            connector.close()
    return out


@router.get("", response_model=list[SourceOut])
def list_sources(
    workspace_id: uuid.UUID = Query(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    authorize_workspace(db, user, workspace_id)
    counts = dict(
        db.execute(
            select(Document.source_id, func.count())
            .where(Document.workspace_id == workspace_id, Document.source_id.is_not(None))
            .group_by(Document.source_id)
        ).all()
    )
    sources = db.scalars(
        select(Source).where(Source.workspace_id == workspace_id).order_by(Source.created_at.desc())
    ).all()
    return [_to_out(s, counts.get(s.id, 0)) for s in sources]


@router.post("", response_model=SourceOut, status_code=202)
def add_source(
    body: SourceCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    authorize_workspace(db, user, body.workspace_id, WorkspaceRole.EDITOR)
    charge_quota(user, Action.SOURCE_SYNC)  # adding a source runs its first sync
    try:
        source = create_source(
            db,
            workspace_id=body.workspace_id,
            kind=body.kind,
            settings={"url": body.url, "crawl": body.crawl, "max_pages": body.max_pages},
            name=body.name,
            sync_interval_hours=body.sync_interval_hours,
            created_by=user.id,
        )
    except SourceError as exc:
        refund_quota(user, Action.SOURCE_SYNC)
        raise HTTPException(422, str(exc))
    _enqueue(db, source, user)
    return _to_out(source, 0)


@router.post("/{source_id}/sync", response_model=SourceOut, status_code=202)
def sync_now(
    source_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    source = _load(db, user, source_id, WorkspaceRole.EDITOR)
    charge_quota(user, Action.SOURCE_SYNC)  # before request_sync, which marks the source queued
    if not request_sync(db, source):
        refund_quota(user, Action.SOURCE_SYNC)
        raise HTTPException(409, "A sync is already queued or running")
    _enqueue(db, source, user)
    return _to_out(source, _count(db, source.id))


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(
    source_id: uuid.UUID,
    body: SourceUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    source = _load(db, user, source_id, WorkspaceRole.EDITOR)
    if "name" in body.model_fields_set and body.name:
        source.name = body.name.strip()
    if "sync_interval_hours" in body.model_fields_set:
        source.sync_interval_hours = body.sync_interval_hours
    db.commit()
    return _to_out(source, _count(db, source.id))


@router.delete("/{source_id}", status_code=204)
def remove_source(
    source_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Stop syncing. The documents it brought in stay, as ordinary documents."""
    source = _load(db, user, source_id, WorkspaceRole.EDITOR)
    db.delete(source)
    db.commit()
    return Response(status_code=204)
