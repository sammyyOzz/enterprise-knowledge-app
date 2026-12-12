import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin
from api.enums.enums import SourceStatus, _enum


class Source(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    A place documents are synced from (a web page or site, a Drive folder, a Notion page,
    a Confluence space). Each item it holds becomes a Document linked back by external_id.
    """

    __tablename__ = "sources"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Re-sync automatically every N hours; NULL = only when someone presses "Sync".
    sync_interval_hours: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[SourceStatus] = mapped_column(
        _enum(SourceStatus), default=SourceStatus.QUEUED, nullable=False
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    # Counts and per-item problems from the latest sync (see services/sources.py SyncReport).
    last_report: Mapped[dict | None] = mapped_column(JSONB)

    documents: Mapped[list["Document"]] = relationship(back_populates="source")
