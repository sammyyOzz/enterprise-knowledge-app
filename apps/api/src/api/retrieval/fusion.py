"""Pure helpers for hybrid retrieval (no database, no config): unit-tested on their own."""

import math
import re
from collections.abc import Hashable, Sequence

RRF_K = 60  # standard constant: dampens the gap between rank 1 and rank 2
CANDIDATES = 30  # how many results each method contributes to the fusion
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


def rrf_fuse(rankings: Sequence[Sequence[Hashable]], k: int = RRF_K) -> list[tuple[Hashable, float]]:
    """Reciprocal Rank Fusion: each list gives an item 1/(k + rank); items are ranked by the sum."""
    scores: dict[Hashable, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])