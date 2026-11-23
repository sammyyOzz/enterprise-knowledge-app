"""The retrieval strategy the app uses, chosen by RETRIEVAL_MODE ("vector" or "hybrid")."""

import uuid

from sqlalchemy.orm import Session

from api.core.config import app_config
from api.retrieval.types import RetrievedChunk


def retrieve(
    db: Session,
    workspace_id: uuid.UUID,
    query: str,
    *,
    k: int,
    min_score: float,
) -> list[RetrievedChunk]:
    mode = app_config.RETRIEVAL_MODE.strip().lower()
    if mode == "hybrid":
        from api.retrieval.hybrid import retrieve_hybrid

        return retrieve_hybrid(db, workspace_id, query, k=k, min_score=min_score)
    if mode == "vector":
        from api.retrieval.search import retrieve as retrieve_vector

        return retrieve_vector(db, workspace_id, query, k=k, min_score=min_score)
    raise ValueError(f"Unknown RETRIEVAL_MODE '{app_config.RETRIEVAL_MODE}'. Use 'vector' or 'hybrid'.")