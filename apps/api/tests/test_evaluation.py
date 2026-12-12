import json
import math
import re
from argparse import Namespace
from collections import Counter
from pathlib import Path

import pytest

from api.chunking import approx_token_count, chunk_document
from api.evaluation.dataset import Expectation, Question, load_dataset
from api.evaluation.judge import JudgeParseError, aggregate_answers, build_judge_messages, parse_judgement
from api.evaluation.metrics import (
    aggregate,
    chunk_matches,
    normalize,
    percentile,
    score_question,
    threshold_sweep,
)
from api.parsers import parse_document
from api.retrieval.types import RetrievedChunk
import uuid

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"


def chunk(filename, content, score=0.5, heading=None):
    return RetrievedChunk(
        chunk_id=uuid.uuid4(), document_id=uuid.uuid4(), version_id=uuid.uuid4(), version_number=1,
        filename=filename, page_number=None, heading_path=heading, content=content, score=score,
    )


def question(expected, answerable=True, qid="q", category="factual"):
    return Question(qid, category, "?", answerable, "ref", [Expectation(d, c) for d, c in expected])


# ------------------------------- metrics ------------------------------- #
def test_normalize_ignores_case_spacing_and_curly_quotes():
    assert normalize("  Workers\u2019  Day\n") == "workers' day"


def test_chunk_matches_needs_right_document_and_any_phrase():
    e = Expectation("a.pdf", ["alpha beta", "gamma"])
    assert chunk_matches("a.pdf", "xx ALPHA   beta yy", e)
    assert chunk_matches("a.pdf", "gamma only", e)
    assert not chunk_matches("b.pdf", "alpha beta", e)  # right text, wrong document
    assert not chunk_matches("a.pdf", "nothing here", e)


def test_score_question_rank_and_cutoffs():
    q = question([("a.pdf", ["answer"])])
    retrieved = [chunk("a.pdf", "noise", 0.9), chunk("b.pdf", "answer", 0.8), chunk("a.pdf", "the answer", 0.7)]
    s = score_question(q, retrieved, latency_ms=12)
    assert s.first_rank == 3
    assert (s.hit_at[1], s.hit_at[3], s.hit_at[5]) == (False, True, True)
    assert s.best_relevant_score == 0.7 and s.top_score == 0.9


def test_multi_document_hit_requires_all_expectations():
    q = question([("a.pdf", ["fact a"]), ("b.pdf", ["fact b"])])
    s = score_question(q, [chunk("a.pdf", "fact a", 0.9), chunk("x.pdf", "n", 0.8), chunk("b.pdf", "fact b", 0.7)], 1)
    assert s.hit_at[1] is False and s.coverage_at[1] == 0.5
    assert s.hit_at[3] is True and s.coverage_at[3] == 1.0
    assert s.first_rank == 1


def test_no_relevant_chunk():
    s = score_question(question([("a.pdf", ["x"])]), [chunk("b.pdf", "y")], 1)
    assert s.first_rank is None and s.best_relevant_score is None and not any(s.hit_at.values())


def test_aggregate_overall_mrr_categories_and_unanswerable():
    scores = [
        score_question(question([("a", ["x"])], qid="1", category="factual"), [chunk("a", "x")], 10),
        score_question(question([("a", ["x"])], qid="2", category="csv"), [chunk("z", "n"), chunk("a", "x")], 30),
        score_question(question([], answerable=False, qid="3", category="unanswerable"), [chunk("a", "n", 0.31)], 20),
    ]
    summary = aggregate(scores)
    assert summary["overall"]["n"] == 2 and summary["overall"]["hit@1"] == 0.5 and summary["overall"]["hit@3"] == 1.0
    assert summary["overall"]["mrr"] == 0.75  # (1 + 1/2) / 2
    assert set(summary["by_category"]) == {"factual", "csv"}
    assert summary["unanswerable"]["max_top_score"] == 0.31
    assert summary["latency_ms"]["p50"] == 20


def test_percentile():
    assert percentile([], 50) == 0.0
    assert percentile([10, 20, 30, 40], 50) == 25
    assert math.isclose(percentile([1, 2, 3, 4, 5], 95), 4.8)


def test_threshold_sweep_recommends_a_cutoff_between_the_two_groups():
    answerable = [0.55, 0.50, 0.45, 0.60, None]  # one question never found its passage
    unanswerable = [0.20, 0.25, 0.30]
    sweep = threshold_sweep(answerable, unanswerable)
    rec = sweep["recommended"]
    assert 0.30 < rec["threshold"] <= 0.45
    assert rec["false_accept_rate"] == 0.0 and rec["answer_rate"] == 0.8
    low = next(r for r in sweep["rows"] if r["threshold"] == 0.1)
    assert low["false_accept_rate"] == 1.0  # nothing is refused at a very low cutoff


# ------------------------------- dataset ------------------------------- #
def write_dataset(tmp_path, questions):
    path = tmp_path / "q.json"
    path.write_text(json.dumps({"name": "t", "version": 1, "questions": questions}))
    return path


def test_dataset_validation(tmp_path):
    good = {"id": "a", "category": "c", "question": "?", "answerable": True, "expected": [{"document": "d", "contains": ["x"]}]}
    assert len(load_dataset(write_dataset(tmp_path, [good])).questions) == 1
    with pytest.raises(ValueError, match="Duplicate"):
        load_dataset(write_dataset(tmp_path, [good, good]))
    with pytest.raises(ValueError, match="needs expectations"):
        load_dataset(write_dataset(tmp_path, [{**good, "expected": []}]))
    with pytest.raises(ValueError, match="no expectations"):
        load_dataset(write_dataset(tmp_path, [{**good, "id": "b", "answerable": False}]))


# --------------------------------- judge --------------------------------- #
def test_parse_judgement_tolerates_wrapping_text():
    j = parse_judgement('Sure!\n```json\n{"correct": true, "faithful": false, "reason": "adds a date"}\n```')
    assert (j.correct, j.faithful, j.reason) == (True, False, "adds a date")


def test_parse_judgement_rejects_garbage():
    for bad in ("no json here", '{"correct": true}', "{not json}"):
        with pytest.raises(JudgeParseError):
            parse_judgement(bad)


def test_judge_messages_include_everything_needed():
    messages = build_judge_messages("Q?", "REF", "ANS", [(2, "source two")])
    body = messages[1].content
    assert all(part in body for part in ("Q?", "REF", "ANS", "[2] source two"))


def test_aggregate_answers():
    ok = {"answerable": True, "refused": False, "citations": [1], "latency_ms": 100,
          "judgement": {"correct": True, "faithful": True}, "prompt_tokens": 10, "completion_tokens": 5}
    wrong = {**ok, "judgement": {"correct": False, "faithful": True}}
    refused = {**ok, "refused": True, "citations": [], "judgement": {"correct": False, "faithful": True}}
    good_refusal = {"answerable": False, "refused": True, "citations": [], "latency_ms": 50, "prompt_tokens": None, "completion_tokens": None}
    bad_refusal = {**good_refusal, "refused": False}
    s = aggregate_answers([ok, wrong, refused, good_refusal, bad_refusal])
    assert s["answerable"]["correct"] == round(1 / 3, 4)
    assert s["answerable"]["wrongly_refused"] == round(1 / 3, 4)
    assert s["unanswerable"]["correctly_refused"] == 0.5
    assert s["tokens"]["prompt"] == 30


def test_unanswerable_uses_the_judges_decline_verdict_over_the_app_flag():
    base = {"answerable": False, "citations": [1], "latency_ms": 10, "prompt_tokens": 1, "completion_tokens": 1}
    cited_not_found = {**base, "refused": False, "judgement": {"declined": True, "faithful": True, "reason": ""}}
    invented = {**base, "refused": False, "judgement": {"declined": False, "faithful": False, "reason": ""}}
    canned = {**base, "refused": True, "citations": []}  # nothing retrieved: no judge call
    s = aggregate_answers([cited_not_found, invented, canned])
    assert s["unanswerable"]["correctly_refused"] == round(2 / 3, 4)
    assert s["unanswerable"]["flagged_by_app"] == round(1 / 3, 4)


def test_parse_decline():
    from api.evaluation.judge import parse_decline

    v = parse_decline('Sure: {"declined": true, "faithful": true, "reason": "says not found"}')
    assert v.declined and v.faithful and v.reason == "says not found"
    with pytest.raises(JudgeParseError):
        parse_decline('{"correct": true}')


def test_compare_command_runs(tmp_path, capsys):
    from api.evaluation.run import cmd_compare

    def report(label, hit1):
        return {"meta": {"kind": "retrieval", "label": label},
                "summary": {"overall": {"hit@1": hit1, "hit@3": 0.9, "hit@5": 0.95, "hit@10": 1.0, "mrr": 0.8},
                            "latency_ms": {"p50": 100, "p95": 200, "mean": 110},
                            "by_category": {"csv": {"hit@5": 0.9}}}}
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(report("before", 0.6)))
    b.write_text(json.dumps(report("after", 0.7)))
    cmd_compare(Namespace(before=str(a), after=str(b)))
    out = capsys.readouterr().out
    assert "hit@1" in out and "+0.100" in out and "better" in out


# -------------------- the shipped dataset matches the shipped documents -------------------- #
def load_chunks():
    """Parse and chunk every demo document exactly as the ingestion worker would."""
    chunks = {}
    for path in sorted((EVAL_DIR / "demo_docs").iterdir()):
        parsed = parse_document(path.name, path.read_bytes())
        chunks[path.name] = chunk_document(parsed, count_tokens=approx_token_count, max_tokens=600, overlap_tokens=80)
    return chunks


DATASETS = ["questions.json", "questions_heldout.json"]


@pytest.mark.parametrize("filename", DATASETS)
def test_every_gold_phrase_sits_inside_a_single_chunk_of_its_document(filename):
    dataset = load_dataset(EVAL_DIR / filename)
    chunks = load_chunks()
    problems = []
    for q in dataset.questions:
        for expectation in q.expected:
            doc_chunks = chunks.get(expectation.document)
            if doc_chunks is None:
                problems.append(f"{q.id}: unknown document {expectation.document}")
            elif not any(chunk_matches(expectation.document, c.content, expectation) for c in doc_chunks):
                problems.append(f"{q.id}: no chunk of {expectation.document} contains {expectation.contains}")
    assert not problems, "\n".join(problems)


def test_unanswerable_topics_really_are_absent_from_every_document():
    absent = {
        "u01": ["sabbatical"], "u02": ["company car", "car allowance"], "u03": ["cafeteria"],
        "u04": ["stock option", "vesting"], "u05": ["dress code"], "u06": ["dog", "pet"], "u07": ["childcare"],
    }
    corpus = normalize(" ".join(c.content for cs in load_chunks().values() for c in cs))
    dataset = load_dataset(EVAL_DIR / "questions.json")
    assert {q.id for q in dataset.questions if not q.answerable} == set(absent)
    for qid, terms in absent.items():
        for term in terms:
            assert not re.search(rf"\b{re.escape(term)}\b", corpus), f"{qid}: '{term}' appears in the documents"


def test_heldout_unanswerable_terms_are_absent_from_every_document():
    raw = json.loads((EVAL_DIR / "questions_heldout.json").read_text(encoding="utf-8"))
    corpus = normalize(" ".join(c.content for cs in load_chunks().values() for c in cs))
    unanswerable = [q for q in raw["questions"] if not q["answerable"]]
    assert unanswerable and all(q.get("absent_terms") for q in unanswerable)
    for q in unanswerable:
        for term in q["absent_terms"]:
            assert not re.search(rf"\b{re.escape(normalize(term))}\b", corpus), f"{q['id']}: '{term}' appears"


def test_heldout_set_is_disjoint_and_shaped():
    tuned = {normalize(q.question) for q in load_dataset(EVAL_DIR / "questions.json").questions}
    heldout = load_dataset(EVAL_DIR / "questions_heldout.json")
    assert not tuned & {normalize(q.question) for q in heldout.questions}
    counts = Counter(q.category for q in heldout.questions)
    assert len(heldout.questions) == 40 and counts["multi_doc"] == 8 and counts["unanswerable"] == 8


def test_dataset_shape():
    dataset = load_dataset(EVAL_DIR / "questions.json")
    counts = Counter(q.category for q in dataset.questions)
    assert len(dataset.questions) == 48 and counts["multi_doc"] == 5 and counts["unanswerable"] == 7


# ------------- sanity check: a crude keyword retriever, to prove the harness end to end ------------- #
def tokens(text):
    return re.findall(r"[a-z0-9$%.-]+", normalize(text))


def keyword_retriever(chunks_by_doc):
    flat = [(name, c) for name, cs in chunks_by_doc.items() for c in cs]
    docs = [Counter(tokens(f"{c.heading_path or ''} {c.content}")) for _, c in flat]
    df = Counter(t for d in docs for t in d)
    n = len(flat)

    def retrieve(query, k=10):
        q = tokens(query)
        scored = []
        for (name, c), d in zip(flat, docs):
            score = sum(d[t] * math.log(1 + n / df[t]) for t in q if t in d) / (len(d) ** 0.5 or 1)
            scored.append((score, name, c))
        scored.sort(key=lambda x: -x[0])
        top = scored[0][0] or 1
        return [chunk(name, c.content, score / top, c.heading_path) for score, name, c in scored[:k]]

    return retrieve


def test_harness_end_to_end_with_a_crude_keyword_retriever(capsys):
    dataset = load_dataset(EVAL_DIR / "questions.json")
    retrieve = keyword_retriever(load_chunks())
    scores = [score_question(q, retrieve(q.question), 1.0) for q in dataset.questions]
    summary = aggregate(scores)
    overall = summary["overall"]
    print(f"\nkeyword baseline: hit@1={overall['hit@1']} hit@5={overall['hit@5']} hit@10={overall['hit@10']} mrr={overall['mrr']}")
    for category, block in summary["by_category"].items():
        print(f"  {category:11} hit@5={block['hit@5']}")
    # A trivial keyword matcher should already find most passages; this guards the dataset and metrics.
    assert overall["hit@10"] >= 0.8
    assert 0 < overall["mrr"] <= 1

def test_stale_references_finds_only_graded_answers_whose_reference_changed():
    from api.evaluation.dataset import Dataset
    from api.evaluation.run import stale_references

    def q(id_, ref, answerable=True):
        return Question(id=id_, category="fact", question=id_, answerable=answerable, reference_answer=ref)

    def rec(id_, ref, refused=False, answerable=True):
        return {"id": id_, "reference_answer": ref, "refused": refused, "answerable": answerable}

    dataset = Dataset("d", 2, [q("a", "new"), q("b", "same"), q("c", "new"), q("d", "", answerable=False)])
    records = [rec("a", "old"), rec("b", "same"), rec("c", "old", refused=True), rec("d", "x", answerable=False), rec("gone", "old")]
    assert stale_references(records, dataset) == ["a"]


def test_cited_contexts_recovers_the_sources_the_answer_cited():
    from api.evaluation.run import cited_contexts

    record = {
        "contexts": ["File: a.md | Section: Intro\nx", "File: b.pdf | Page: 2\ny", "File: c.csv\nrow 1", "File: c.csv\nrow 6"],
        "citations": [{"document": "b.pdf", "page": 2, "heading": None}, {"document": "c.csv", "page": None, "heading": None}],
    }
    assert [i for i, _ in cited_contexts(record)] == [2, 3, 4]
    record["citations"] = []
    assert [i for i, _ in cited_contexts(record)] == [1, 2, 3, 4]


def test_phrases_match_chunks_that_put_them_in_markdown_emphasis():
    from api.evaluation.dataset import Expectation
    from api.evaluation.metrics import chunk_matches

    expectation = Expectation("travel.md", ["Receipts are required for all lodging"])
    assert chunk_matches("travel.md", "**Receipts are required** for all `lodging`.", expectation)
    assert not chunk_matches("other.md", "Receipts are required for all lodging", expectation)
