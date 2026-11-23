import inspect
from types import SimpleNamespace

import pytest

from api.evaluation.ragas_scorer import (
    ALL_METRICS,
    aggregate_ragas,
    faithfulness_agreement,
    plan_metrics,
    score_records,
)


def record(id="q1", answerable=True, refused=False, contexts=("ctx a", "ctx b"), faithful=True):
    return {
        "id": id, "question": "Q?", "answer": "A.", "reference_answer": "R.", "answerable": answerable,
        "refused": refused, "contexts": list(contexts),
        "judgement": {"correct": True, "faithful": faithful, "reason": ""} if answerable and not refused else None,
    }


class FakeMetric:
    """Mimics a ragas collections metric: async ascore() with metric-specific parameters."""

    def __init__(self, name, value=0.8, fail=False):
        self.name, self.value, self.fail, self.calls = name, value, fail, []

    async def ascore(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("judge exploded")
        return SimpleNamespace(value=self.value)


class FaithfulnessLike(FakeMetric):
    async def ascore(self, user_input, response, retrieved_contexts):  # no `reference`, like the real one
        self.calls.append({"user_input": user_input, "response": response, "retrieved_contexts": retrieved_contexts})
        return SimpleNamespace(value=self.value)


class RecallLike(FakeMetric):
    async def ascore(self, user_input, retrieved_contexts, reference):  # no `response`
        self.calls.append({"user_input": user_input, "retrieved_contexts": retrieved_contexts, "reference": reference})
        return SimpleNamespace(value=self.value)


def metric_set(**overrides):
    metrics = {name: FakeMetric(name) for name in ALL_METRICS}
    metrics["faithfulness"] = FaithfulnessLike("faithfulness", 0.9)
    metrics["context_recall"] = RecallLike("context_recall", 0.7)
    metrics.update(overrides)
    return metrics


# ------------------------------ planning ------------------------------ #
def test_plan_metrics_rules():
    assert plan_metrics(record(answerable=False)) == []
    assert plan_metrics(record(refused=True)) == ["context_precision_with_reference", "context_recall"]
    assert plan_metrics(record()) == list(ALL_METRICS)


# ------------------------------ scoring ------------------------------ #
def test_each_metric_receives_only_the_fields_it_accepts():
    metrics = metric_set()
    (row,) = score_records([record()], metrics)
    assert set(row["scores"]) == set(ALL_METRICS) and not row["errors"]
    assert set(metrics["faithfulness"].calls[0]) == {"user_input", "response", "retrieved_contexts"}
    assert set(metrics["context_recall"].calls[0]) == {"user_input", "retrieved_contexts", "reference"}
    assert metrics["context_recall"].calls[0]["retrieved_contexts"] == ["ctx a", "ctx b"]


def test_refused_and_unanswerable_questions_skip_generator_metrics():
    metrics = metric_set()
    rows = score_records([record("a", refused=True), record("b", answerable=False)], metrics)
    assert set(rows[0]["scores"]) == {"context_precision_with_reference", "context_recall"}
    assert rows[1]["scores"] == {} and rows[1]["errors"] == {}
    assert metrics["faithfulness"].calls == []  # never asked to judge a refusal


def test_nothing_retrieved_scores_zero_without_calling_the_judge():
    metrics = metric_set()
    (row,) = score_records([record(refused=True, contexts=())], metrics)
    assert row["scores"] == {"context_precision_with_reference": 0.0, "context_recall": 0.0}
    assert metrics["context_recall"].calls == []


def test_a_failing_metric_is_recorded_not_fatal():
    metrics = metric_set(answer_relevancy=FakeMetric("answer_relevancy", fail=True))
    (row,) = score_records([record()], metrics)
    assert "answer_relevancy" not in row["scores"]
    assert "judge exploded" in row["errors"]["answer_relevancy"]
    assert len(row["scores"]) == 3


def test_concurrency_is_capped():
    state = {"now": 0, "peak": 0}

    class Slow(FakeMetric):
        async def ascore(self, **kwargs):
            import asyncio
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            await asyncio.sleep(0.01)
            state["now"] -= 1
            return SimpleNamespace(value=1.0)

    metrics = {name: Slow(name) for name in ALL_METRICS}
    score_records([record(str(i)) for i in range(10)], metrics, max_concurrency=2)
    assert state["peak"] <= 2


# ----------------------------- aggregation ----------------------------- #
def test_aggregate_ignores_failures_and_counts_them():
    rows = [
        {"id": "1", "scores": {"faithfulness": 1.0}, "errors": {}},
        {"id": "2", "scores": {"faithfulness": 0.5}, "errors": {}},
        {"id": "3", "scores": {}, "errors": {"faithfulness": "boom"}},
    ]
    summary = aggregate_ragas(rows)
    assert summary["faithfulness"] == {"mean": 0.75, "n": 2, "failed": 1}
    assert summary["context_recall"] == {"mean": None, "n": 0, "failed": 0}


def test_agreement_with_our_judge():
    records = [record("a", faithful=True), record("b", faithful=True), record("c", faithful=False), record("d", refused=True)]
    rows = [
        {"id": "a", "scores": {"faithfulness": 1.0}, "errors": {}},   # both say faithful
        {"id": "b", "scores": {"faithfulness": 0.2}, "errors": {}},   # we say faithful, RAGAS says no
        {"id": "c", "scores": {"faithfulness": 0.1}, "errors": {}},   # both say unfaithful
        {"id": "d", "scores": {}, "errors": {}},                      # refusal: not compared
    ]
    result = faithfulness_agreement(records, rows)
    assert (result["compared"], result["agree"]) == (3, 2)
    assert result["agreement"] == round(2 / 3, 4)
    assert [d["id"] for d in result["disagreements"]] == ["b"]


# --------- guards against RAGAS API drift (skipped if ragas isn't installed) --------- #
def test_real_ragas_metrics_only_need_fields_we_provide():
    pytest.importorskip("ragas")
    from openai import AsyncOpenAI
    from ragas.embeddings.base import embedding_factory
    from ragas.llms import llm_factory

    from api.evaluation.ragas_scorer import DEFAULT_JUDGE_SETTINGS, build_metrics

    # Same construction as build_judge(), with a dummy key: building the objects makes no network call.
    client = AsyncOpenAI(api_key="test-key")
    llm = llm_factory("gpt-4o-mini", client=client, **DEFAULT_JUDGE_SETTINGS)
    embeddings = embedding_factory("openai", model="text-embedding-3-small", client=client)

    metrics = build_metrics(llm, embeddings)
    assert set(metrics) == set(ALL_METRICS)  # the metric names we key everything on still exist
    provided = {"user_input", "response", "retrieved_contexts", "reference"}
    for name, metric in metrics.items():
        needed = set(inspect.signature(metric.ascore).parameters)
        assert needed <= provided, f"{name} needs {needed - provided}, which we don't pass"
        assert inspect.iscoroutinefunction(metric.ascore)