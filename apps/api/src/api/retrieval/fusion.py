"""Pure helpers for hybrid retrieval (no database, no config): unit-tested on their own."""

import math
import re
from collections.abc import Hashable, Sequence

RRF_K = 60  # standard constant: dampens the gap between rank 1 and rank 2
CANDIDATES = 30  # how many results the vector method contributes to the fusion

# Hybrid tuning. Plain RRF (equal weights, k=60, 30 keyword candidates) lets chunks that merely
# share common words ("2026", "policy") with the question outrank the best semantic match.
# Favouring the vector list, a smaller k (so rank 1 counts for more) and a shorter keyword list
# keep keyword search as a tie-breaker. These values came from a sweep on a workspace that also
# held unrelated documents; on the clean demo pack, weighted hybrid beats plain RRF but not plain
# vector search, so the app defaults to vector (eval/README.md, eval/retrieval_variants.py).
HYBRID_RRF_K = 20
HYBRID_VECTOR_WEIGHT = 3.0
HYBRID_KEYWORD_WEIGHT = 1.0
KEYWORD_CANDIDATES = 10
MAX_TERMS = 20
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.$%-]*")


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested without a database)
# --------------------------------------------------------------------------- #
def keyword_terms(query: str, limit: int = MAX_TERMS) -> list[str]:
    """Distinct lowercase words from the question. Stop words are dropped later by Postgres."""
    terms: list[str] = []
    for raw in _WORD.findall(query):
        term = raw.strip(".-_$%").lower()
        if len(term) >= 2 and term not in terms:
            terms.append(term)
    return terms[:limit]


def bm25_idf(total_chunks: int, matching_chunks: int) -> float:
    return math.log(1 + (total_chunks - matching_chunks + 0.5) / (matching_chunks + 0.5))


def rrf_fuse(
    rankings: Sequence[Sequence[Hashable]],
    k: int = RRF_K,
    weights: Sequence[float] | None = None,
) -> list[tuple[Hashable, float]]:
    """
    Weighted Reciprocal Rank Fusion: list i gives an item weights[i] / (k + rank); items are
    ranked by the sum. Equal weights (the default) is plain RRF.
    """
    if weights is None:
        weights = [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise ValueError("rrf_fuse needs one weight per ranking")
    scores: dict[Hashable, float] = {}
    for ranking, weight in zip(rankings, weights):
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + weight / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])