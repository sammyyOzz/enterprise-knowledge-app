"""
Hybrid retrieval: meaning (vectors) + exact words (Postgres full-text), merged with
Reciprocal Rank Fusion.

Why both: vectors find a passage that says the same thing in different words ("my baby arrives"
-> parental leave) but can miss a rare exact term ("receipt" in a question about a $20 lunch).
Keyword search is the opposite. Each is run on its own, then their ranked lists are merged.

Keyword ranking is BM25-style: a chunk's score is the sum, over the question's words that
appear in it, of how RARE each word is in this workspace. "ex-14" (in one chunk) therefore counts
far more than "leave" (in twenty). Postgres' built-in ts_rank has no such weighting, so we
compute it ourselves.

Final scores are cosine similarities (so `min_score` keeps its meaning); only the ORDER comes
from the fusion.
"""

import uuid

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from api.embeddings.openai_client import get_embedder
from api.models.chunk import Chunk
from api.retrieval.fusion import (
    CANDIDATES,
    HYBRID_KEYWORD_WEIGHT,
    HYBRID_RRF_K,
    HYBRID_VECTOR_WEIGHT,
    KEYWORD_CANDIDATES,
    bm25_idf,
    keyword_terms,
    rrf_fuse,
)
from api.retrieval.search import enable_iterative_scan, to_retrieved, visible_chunks
from api.retrieval.types import RetrievedChunk

# --------------------------------------------------------------------------- #
# Keyword channel
# --------------------------------------------------------------------------- #
def keyword_candidates(
    db: Session, workspace_id: uuid.UUID, query: str, limit: int = KEYWORD_CANDIDATES
) -> list[uuid.UUID]:
    """Chunk ids, best keyword match first. Empty if the question has no searchable words."""
    terms = keyword_terms(query)
    if not terms:
        return []

    def matches(term: str):
        return Chunk.search_vector.op("@@")(func.plainto_tsquery("english", term))

    conditions = [matches(t) for t in terms]

    # One pass over the visible chunks: how many are there, and how many contain each word?
    counts = db.execute(
        visible_chunks(workspace_id).with_only_columns(
            func.count(), *[func.count().filter(c) for c in conditions]
        )
    ).one()
    total, per_term = counts[0], counts[1:]
    weighted = [(c, bm25_idf(total, df)) for c, df in zip(conditions, per_term) if df > 0]
    if not weighted:
        return []

    score = sum(weight * case((condition, 1.0), else_=0.0) for condition, weight in weighted)
    stmt = (
        visible_chunks(workspace_id)
        .add_columns(score.label("keyword_score"))
        .where(or_(*[c for c, _ in weighted]))
        .order_by(score.desc(), Chunk.id)
        .limit(limit)
    )
    return [row.id for row in db.execute(stmt)]


# --------------------------------------------------------------------------- #
# Hybrid retrieval
# --------------------------------------------------------------------------- #
def retrieve_hybrid(
    db: Session,
    workspace_id: uuid.UUID,
    query: str,
    *,
    k: int,
    min_score: float,
) -> list[RetrievedChunk]:
    query_vector = get_embedder().embed_query(query)
    distance = Chunk.embedding.cosine_distance(query_vector).label("distance")
    enable_iterative_scan(db)

    vector_rows = db.execute(
        visible_chunks(workspace_id).add_columns(distance).order_by(distance).limit(CANDIDATES)
    ).all()
    keyword_ids = keyword_candidates(db, workspace_id, query)

    fused = rrf_fuse(
        [[row.id for row in vector_rows], keyword_ids],
        k=HYBRID_RRF_K,
        weights=[HYBRID_VECTOR_WEIGHT, HYBRID_KEYWORD_WEIGHT],
    )
    # Keep the whole fused list (at most CANDIDATES + KEYWORD_CANDIDATES ids): `min_score` is
    # applied before taking k, so a good chunk ranked just past k is not lost to a weak one above it.
    ranked_ids = [chunk_id for chunk_id, _ in fused]

    # Keyword-only hits have no similarity yet: fetch it so every result carries a cosine score.
    rows = {row.id: row for row in vector_rows}
    missing = [chunk_id for chunk_id in ranked_ids if chunk_id not in rows]
    if missing:
        for row in db.execute(visible_chunks(workspace_id).add_columns(distance).where(Chunk.id.in_(missing))):
            rows[row.id] = row

    results: list[RetrievedChunk] = []
    for chunk_id in ranked_ids:
        row = rows.get(chunk_id)
        if row is None:
            continue
        similarity = 1.0 - float(row.distance)
        if similarity < min_score:
            continue
        results.append(to_retrieved(row, similarity))
        if len(results) == k:
            break
    return results