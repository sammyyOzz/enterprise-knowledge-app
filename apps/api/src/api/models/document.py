import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)

from api.core.database import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
  """A logical document. Each upload of changed content adds a DocumentVersion."""

  __tablename__ = "documents"
  __table_args__ = (
      # Same filename in the same workspace = a new version of the same document.
      UniqueConstraint("workspace_id", "filename", name="uq_documents_workspace_filename"),
      # A source item maps to exactly one document, so a re-sync updates it.
      UniqueConstraint("source_id", "external_id", name="uq_documents_source_external_id"),
  )

  workspace_id: Mapped[uuid.UUID] = mapped_column(
      ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
  )
  uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
      ForeignKey("users.id", ondelete="SET NULL")
  )
  filename: Mapped[str] = mapped_column(String(500), nullable=False)
  mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
  current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
  # Set for documents synced from a connected source; NULL for uploads. Removing the source
  # keeps its documents (they become ordinary documents).
  source_id: Mapped[uuid.UUID | None] = mapped_column(
      ForeignKey("sources.id", ondelete="SET NULL"), index=True
  )
  external_id: Mapped[str | None] = mapped_column(String(1000))  # id of the item at the source
  source_url: Mapped[str | None] = mapped_column(String(2000))  # where to open the original

  source: Mapped["Source | None"] = relationship(back_populates="documents")

  workspace: Mapped["Workspace"] = relationship(back_populates="documents")
  versions: Mapped[list["DocumentVersion"]] = relationship(
      back_populates="document",
      cascade="all, delete-orphan",
      order_by="DocumentVersion.version_number",
  )