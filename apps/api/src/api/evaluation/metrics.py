"""
Retrieval metrics. Pure functions: no database, no network.

Definitions (computed over ANSWERABLE questions only):
  hit@k       share of questions where EVERY expected passage appears in the top k results
  coverage@k  average share of expected passages found in the top k (differs from hit@k only
              for multi-document questions)
  MRR         mean of 1 / rank of the first relevant result (0 if none was retrieved)
"""

import re
import unicodedata
from dataclasses import dataclass, field
from statistics import mean
from typing import Protocol

from api.evaluation.dataset import Expectation, Question

KS = (1, 3, 5, 10)


class RetrievedLike(Protocol):
    filename: str
    content: str
    score: float
    heading_path: str | None


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


_EMPHASIS = re.compile(r"[*`]")


def chunk_matches(filename: str, content: str, expectation: Expectation) -> bool:
    """Phrases are copied from the page text, so Markdown emphasis (**bold**, `code`) is ignored."""
    if filename != expectation.document:
        return False
    haystack = normalize(_EMPHASIS.sub("", content))
    return any(normalize(_EMPHASIS.sub("", phrase)) in haystack for phrase in expectation.contains)


@dataclass
class QuestionScore:
    id: str
    category: str
    answerable: bool
    n_expected: int
    first_rank: int | None
    hit_at: dict[int, bool]
    coverage_at: dict[int, float]
    top_score: float | None  # similarity of the rank-1 result
    best_relevant_score: float | None  # best similarity among relevant results
    latency_ms: float
    results: list[dict] = field(default_factory=list)

    def to_record(self) -> dict:
        return {
            "id": self.id,
            "category": self.category,
            "answerable": self.answerable,
            "n_expected": self.n_expected,
            "first_rank": self.first_rank,
            "hit": {str(k): v for k, v in self.hit_at.items()},
            "coverage": {str(k): round(v, 4) for k, v in self.coverage_at.items()},
            "top_score": None if self.top_score is None else round(self.top_score, 4),
            "best_relevant_score": None if self.best_relevant_score is None else round(self.best_relevant_score, 4),
            "latency_ms": round(self.latency_ms, 1),
            "results": self.results,
        }


def score_question(
    question: Question,
    retrieved: list[RetrievedLike],
    latency_ms: float,
    ks: tuple[int, ...] = KS,
) -> QuestionScore:
    # earliest rank at which each expectation is satisfied
    expectation_ranks: list[int | None] = [None] * len(question.expected)
    best_relevant: float | None = None
    results = []

    for rank, chunk in enumerate(retrieved, start=1):
        relevant = False
        for index, expectation in enumerate(question.expected):
            if chunk_matches(chunk.filename, chunk.content, expectation):
                relevant = True
                if expectation_ranks[index] is None:
                    expectation_ranks[index] = rank
        if relevant and (best_relevant is None or chunk.score > best_relevant):
            best_relevant = chunk.score
        results.append(
            {
                "rank": rank,
                "document": chunk.filename,
                "heading": chunk.heading_path,
                "score": round(chunk.score, 4),
                "relevant": relevant,
            }
        )

    found = [r for r in expectation_ranks if r is not None]
    n_expected = len(question.expected)
    return QuestionScore(
        id=question.id,
        category=question.category,
        answerable=question.answerable,
        n_expected=n_expected,
        first_rank=min(found) if found else None,
        hit_at={k: bool(n_expected) and all(r is not None and r <= k for r in expectation_ranks) for k in ks},
        coverage_at={
            k: (sum(1 for r in expectation_ranks if r is not None and r <= k) / n_expected) if n_expected else 0.0
            for k in ks
        },
        top_score=retrieved[0].score if retrieved else None,
        best_relevant_score=best_relevant,
        latency_ms=latency_ms,
        results=results,
    )


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * p / 100
    low, high = int(position), min(int(position) + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _block(items: list[QuestionScore], ks: tuple[int, ...]) -> dict:
    out: dict = {"n": len(items)}
    if items:
        for k in ks:
            # hit@k is only defined for questions with at most k expected passages: a question
            # that needs two documents cannot be fully answered from the top 1 result.
            eligible = [s for s in items if s.n_expected <= k]
            out[f"hit@{k}"] = round(mean(1.0 if s.hit_at[k] else 0.0 for s in eligible), 4) if eligible else None
            out[f"coverage@{k}"] = round(mean(s.coverage_at[k] for s in items), 4)
        out["mrr"] = round(mean((1 / s.first_rank) if s.first_rank else 0.0 for s in items), 4)
    return out


def aggregate(scores: list[QuestionScore], ks: tuple[int, ...] = KS) -> dict:
    answerable = [s for s in scores if s.answerable]
    unanswerable = [s for s in scores if not s.answerable]
    tops = [s.top_score for s in unanswerable if s.top_score is not None]
    latencies = [s.latency_ms for s in scores]
    return {
        "overall": _block(answerable, ks),
        "by_category": {
            category: _block([s for s in answerable if s.category == category], ks)
            for category in sorted({s.category for s in answerable})
        },
        "latency_ms": {
            "mean": round(mean(latencies), 1) if latencies else 0.0,
            "p50": round(percentile(latencies, 50), 1),
            "p95": round(percentile(latencies, 95), 1),
        },
        "unanswerable": {
            "n": len(unanswerable),
            "mean_top_score": round(mean(tops), 4) if tops else None,
            "max_top_score": round(max(tops), 4) if tops else None,
        },
    }


def threshold_sweep(
    answerable_best: list[float | None],
    unanswerable_top: list[float | None],
    thresholds: list[float] | None = None,
    min_answer_rate: float = 0.95,
) -> dict:
    """
    For each candidate similarity cutoff: how many answerable questions would still get their
    relevant passage ("answer rate") and how many unanswerable ones would still get something
    past the filter ("false accept rate").

    Recommended cutoff: the HIGHEST one that still answers at least `min_answer_rate` of the
    answerable questions. A cutoff that wrongly blocks a real answer is worse than one that lets
    an irrelevant passage through, because the model can still decline when the passages don't
    answer the question, but it can never answer from a passage it was never shown.
    `youden_best` is the cutoff that best separates the two groups regardless of that asymmetry.
    """
    thresholds = thresholds or [round(0.10 + 0.025 * i, 3) for i in range(25)]  # 0.10 .. 0.70

    def share(values: list[float | None], t: float) -> float:
        return sum(1 for v in values if v is not None and v >= t) / len(values) if values else 0.0

    rows = []
    for t in thresholds:
        answer_rate, false_accept = share(answerable_best, t), share(unanswerable_top, t)
        rows.append(
            {
                "threshold": t,
                "answer_rate": round(answer_rate, 4),
                "false_accept_rate": round(false_accept, 4),
                "j": round(answer_rate - false_accept, 4),
            }
        )

    reachable = [r for r in rows if r["answer_rate"] >= min_answer_rate]
    if reachable:
        recommended = reachable[-1]
    else:  # the target can't be met: take the highest cutoff that loses the fewest answers
        best_rate = max(r["answer_rate"] for r in rows)
        recommended = [r for r in rows if r["answer_rate"] == best_rate][-1]

    best_j = max(r["j"] for r in rows)
    tied = [r for r in rows if abs(r["j"] - best_j) < 1e-9]
    return {
        "rows": rows,
        "recommended": recommended,
        "target_answer_rate": min_answer_rate,
        "youden_best": tied[len(tied) // 2],
    }