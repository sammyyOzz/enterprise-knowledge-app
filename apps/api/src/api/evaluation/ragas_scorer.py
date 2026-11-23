"""
Scores a saved `answers` report with RAGAS (0.4 "collections" metrics) as a second opinion next
to our own judge. ragas is imported lazily, so the rest of the evaluation package works without it.

Which metrics run on which question (and why):
  unanswerable question                -> none (there is no reference answer to compare with)
  answerable, assistant answered       -> faithfulness, answer_relevancy, context_precision, context_recall
  answerable, assistant REFUSED        -> context_precision, context_recall only. A refusal makes no
                                          claims, so faithfulness on it is arbitrary (the judge flips
                                          a coin); refusals are scored by our own refusal metrics.
"""

import asyncio
import inspect
from collections.abc import Sequence
from statistics import mean

GENERATOR_METRICS = ("faithfulness", "answer_relevancy")
RETRIEVER_METRICS = ("context_precision_with_reference", "context_recall")
ALL_METRICS = GENERATOR_METRICS + RETRIEVER_METRICS

DEFAULT_JUDGE_SETTINGS: dict = {"max_tokens": 4096}


def plan_metrics(record: dict) -> list[str]:
    if not record["answerable"]:
        return []
    if record["refused"]:
        return list(RETRIEVER_METRICS)
    return list(ALL_METRICS)


def _sample(record: dict) -> dict:
    return {
        "user_input": record["question"],
        "response": record["answer"],
        "retrieved_contexts": record.get("contexts") or [],
        "reference": record["reference_answer"],
    }


async def _score_one(record: dict, metrics: dict, limit: asyncio.Semaphore) -> dict:
    sample = _sample(record)
    row: dict = {"id": record["id"], "scores": {}, "errors": {}}

    for name in plan_metrics(record):
        if not sample["retrieved_contexts"] and name in RETRIEVER_METRICS:
            row["scores"][name] = 0.0  # nothing was retrieved: precision and recall are 0 by definition
            continue
        metric = metrics[name]
        # Each metric wants different inputs; pass exactly the fields its ascore() accepts.
        wanted = inspect.signature(metric.ascore).parameters
        kwargs = {field: sample[field] for field in wanted if field in sample}
        async with limit:
            try:
                result = await metric.ascore(**kwargs)
                row["scores"][name] = float(result.value)
            except Exception as exc:  # noqa: BLE001  one failed judge call must not sink the run
                row["errors"][name] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return row


def score_records(records: Sequence[dict], metrics: dict, max_concurrency: int = 4) -> list[dict]:
    async def run() -> list[dict]:
        limit = asyncio.Semaphore(max_concurrency)  # cap parallel judge calls
        return await asyncio.gather(*(_score_one(r, metrics, limit) for r in records))

    return asyncio.run(run())


def aggregate_ragas(rows: Sequence[dict]) -> dict:
    summary = {}
    for name in ALL_METRICS:
        values = [r["scores"][name] for r in rows if name in r["scores"]]
        summary[name] = {
            "mean": round(mean(values), 4) if values else None,
            "n": len(values),
            "failed": sum(1 for r in rows if name in r["errors"]),
        }
    return summary


def faithfulness_agreement(records: Sequence[dict], rows: Sequence[dict], cutoff: float = 0.5) -> dict:
    """How often our judge and RAGAS agree on 'is this answer faithful?' (RAGAS score >= cutoff = yes)."""
    by_id = {r["id"]: r for r in rows}
    compared = agree = 0
    disagreements = []
    for record in records:
        judgement = record.get("judgement")
        row = by_id.get(record["id"])
        if not judgement or not row or "faithfulness" not in row["scores"]:
            continue
        ours = bool(judgement["faithful"])
        ragas_score = row["scores"]["faithfulness"]
        compared += 1
        if ours == (ragas_score >= cutoff):
            agree += 1
        else:
            disagreements.append(
                {
                    "id": record["id"],
                    "question": record["question"],
                    "answer": record["answer"],
                    "our_judge_faithful": ours,
                    "ragas_faithfulness": round(ragas_score, 3),
                }
            )
    return {
        "compared": compared,
        "agree": agree,
        "agreement": round(agree / compared, 4) if compared else None,
        "cutoff": cutoff,
        "disagreements": disagreements,
    }


# --------------------------------------------------------------------------- #
# Building the judge and metrics (needs `ragas`; kept out of module import time)
# --------------------------------------------------------------------------- #
def build_judge(model: str | None, settings: dict | None = None):
    from openai import AsyncOpenAI
    from ragas.embeddings.base import embedding_factory
    from ragas.llms import llm_factory

    from api.core.config import app_config

    client = AsyncOpenAI(api_key=app_config.OPENAI_API_KEY, max_retries=5)
    # Extra settings go straight to the model call. llm_factory() needs the client object.
    llm = llm_factory(model or app_config.LLM_MODEL, client=client, **(settings or DEFAULT_JUDGE_SETTINGS))
    embeddings = embedding_factory("openai", model=app_config.EMBEDDING_MODEL, client=client)
    return llm, embeddings


def build_metrics(llm, embeddings) -> dict:
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecisionWithReference,
        ContextRecall,
        Faithfulness,
    )

    metrics = [
        Faithfulness(llm=llm),
        AnswerRelevancy(llm=llm, embeddings=embeddings),
        ContextPrecisionWithReference(llm=llm),
        ContextRecall(llm=llm),
    ]
    return {metric.name: metric for metric in metrics}