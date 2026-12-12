import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.enums.enums import SourceStatus

SourceKind = Literal["web", "google_drive", "notion", "confluence"]


class ConnectorOut(BaseModel):
    kind: SourceKind
    label: str
    description: str
    available: bool
    unavailable_reason: str | None = None
    notes: str | None = None


class SourceCreate(BaseModel):
    workspace_id: uuid.UUID
    kind: SourceKind
    url: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(None, max_length=300)
    crawl: bool = False  # web only: follow links under the page's folder
    max_pages: int | None = Field(None, ge=1, le=1000)  # web crawl only; capped by the server
    sync_interval_hours: int | None = Field(None, ge=1, le=24 * 30)


class SourceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=300)
    sync_interval_hours: int | None = Field(None, ge=1, le=24 * 30)


class SourceOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    kind: SourceKind
    name: str
    url: str
    crawl: bool = False
    max_pages: int | None = None
    sync_interval_hours: int | None = None
    status: SourceStatus
    last_synced_at: datetime | None = None
    last_error: str | None = None
    last_report: dict | None = None
    document_count: int
    created_at: datetime
