import uuid

from sqlalchemy import Select, select, text
from sqlalchemy.orm import Session

import api.models  # noqa: F401  (registers all models)
from api.embeddings.openai_client import get_embedder
from api.enums.enums import ProcessingStatus
from api.models.chunk import Chunk
from api.models.document import Document
from api.models.document_version import DocumentVersion
from api.retrieval.types import RetrievedChunk


def visible_chunks(workspace_id: uuid.UUID) -> Select:
    """
    Every chunk a search may return: this workspace only, READY versions only, and only the
    CURRENT version of each document. All retrieval strategies start from this one query, so the
    visibility rules (the future permission checks too) live in exactly one place.
    """
    return (
        select(
            Chunk.id,
            Chunk.content,
            Chunk.page_number,
            Chunk.heading_path,
            Document.id.label("document_id"),
            Document.filename,
            Document.source_url,
            DocumentVersion.id.label("version_id"),
            DocumentVersion.version_number,
        )
        .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            Chunk.workspace_id == workspace_id,
            DocumentVersion.status == ProcessingStatus.READY,
            DocumentVersion.version_number == Document.current_version,
            Chunk.embedding.is_not(None),
        )
    )


def to_retrieved(row, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.id,
        document_id=row.document_id,
        version_id=row.version_id,
        version_number=row.version_number,
        filename=row.filename,
        page_number=row.page_number,
        heading_path=row.heading_path,
        content=row.content,
        score=score,
        source_url=row.source_url,
    )


def enable_iterative_scan(db: Session) -> None:
    """
    pgvector 0.8+: keep scanning the HNSW index until enough rows pass the filters.
    Harmless if unsupported (older pgvector): we just skip it.
    """
    try:
        with db.begin_nested():
            db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    except Exception:  # noqa: BLE001
        pass


def retrieve(
    db: Session,
    workspace_id: uuid.UUID,
    query: str,
    *,
    k: int,
    min_score: float,
) -> list[RetrievedChunk]:
    """
    Vector search. Results below `min_score` are dropped: that is what lets the assistant say
    "I don't know" before the model is even called.
    """
    query_vector = get_embedder().embed_query(query)
    distance = Chunk.embedding.cosine_distance(query_vector).label("distance")
    enable_iterative_scan(db)

    stmt = visible_chunks(workspace_id).add_columns(distance).order_by(distance).limit(k)
    results = []
    for row in db.execute(stmt):
        score = 1.0 - float(row.distance)
        if score >= min_score:
            results.append(to_retrieved(row, score))
    return results