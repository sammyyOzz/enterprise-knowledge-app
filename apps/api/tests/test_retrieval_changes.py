import uuid

import pytest

from api.embeddings import build_embedding_text, document_label
from api.evaluation.dataset import Expectation, Question
from api.evaluation.metrics import aggregate, score_question, threshold_sweep
from api.rag.prompts import describe_source
from api.retrieval.fusion import bm25_idf, keyword_terms, rrf_fuse
from api.retrieval.types import RetrievedChunk


# --------------------------- document label in embedded text --------------------------- #
def test_document_label_makes_filenames_readable():
    assert document_label("leave-policy-2026.docx") == "leave policy 2026"
    assert document_label("IT_Security  Policy.md") == "IT Security Policy"
    assert document_label("README") == "README"


def test_embedding_text_includes_document_and_section():
    text = build_embedding_text("2. Annual leave > 2.1 Entitlement", "22 days", "leave policy 2026")
    assert text == "leave policy 2026 > 2. Annual leave > 2.1 Entitlement\n\n22 days"
    # the 2025 and 2026 versions of an otherwise identical passage now embed differently
    assert text != build_embedding_text("2. Annual leave > 2.1 Entitlement", "22 days", "leave policy 2025")


def test_embedding_text_without_label_is_unchanged_behaviour():
    assert build_embedding_text("A > B", "text") == "A > B\n\ntext"
    assert build_embedding_text(None, "text") == "text"
    assert build_embedding_text(None, "text", "doc") == "doc\n\ntext"


# ------------------------------------ fusion ------------------------------------ #
def test_keyword_terms():
    assert keyword_terms("Do I need a receipt for a $20 lunch?") == ["do", "need", "receipt", "for", "20", "lunch"]
    assert keyword_terms("What is Form EX-14 for?")[:4] == ["what", "is", "form", "ex-14"]
    assert keyword_terms("a b I") == []  # single letters are noise
    assert keyword_terms("leave leave LEAVE") == ["leave"]
    assert len(keyword_terms(" ".join(f"word{i}" for i in range(100)))) == 20


def test_rare_words_weigh_more_than_common_ones():
    assert bm25_idf(60, 1) > bm25_idf(60, 20) > bm25_idf(60, 59) >= 0


def test_rrf_rewards_agreement_between_rankers():
    fused = rrf_fuse([["a", "b", "c"], ["c", "b", "d"]])
    order = [item for item, _ in fused]
    assert set(order[:2]) == {"b", "c"}  # found by both rankers, so they beat "a" and "d"
    assert set(order[2:]) == {"a", "d"}
    # the exact scores: 1/(60+rank), summed over rankers
    scores = dict(fused)
    assert scores["b"] == pytest.approx(2 / 62)
    assert scores["c"] == pytest.approx(1 / 63 + 1 / 61)
    # an item found by only one ranker still appears
    assert rrf_fuse([["x"], []]) == [("x", pytest.approx(1 / 61))]


def test_rrf_with_empty_rankings():
    assert rrf_fuse([[], []]) == []


def test_weighted_rrf_lets_the_favoured_list_win():
    # "a" is first in the vector list only; "x" tops the keyword list but is 12th by meaning.
    vector = ["a", *[f"v{i}" for i in range(10)], "x"]
    keyword = ["x", "y", "z"]
    assert rrf_fuse([vector, keyword])[0][0] == "x"  # plain RRF: agreement beats a lone top hit
    assert rrf_fuse([vector, keyword], k=20, weights=[3.0, 1.0])[0][0] == "a"


def test_weighted_rrf_scores():
    fused = dict(rrf_fuse([["a"], ["a", "b"]], k=10, weights=[2.0, 1.0]))
    assert fused["a"] == pytest.approx(2 / 11 + 1 / 11)
    assert fused["b"] == pytest.approx(1 / 12)


def test_rrf_weights_must_match_rankings():
    with pytest.raises(ValueError):
        rrf_fuse([["a"], ["b"]], weights=[1.0])


# -------------------------------- source description -------------------------------- #
def chunk(**kw):
    base = dict(chunk_id=uuid.uuid4(), document_id=uuid.uuid4(), version_id=uuid.uuid4(), version_number=1,
                filename="leave-policy-2026.docx", page_number=None, heading_path="2. Annual leave", content="22 days", score=0.5)
    return RetrievedChunk(**{**base, **kw})


def test_describe_source_carries_file_section_and_page():
    assert describe_source(chunk()) == "File: leave-policy-2026.docx | Section: 2. Annual leave\n22 days"
    assert describe_source(chunk(page_number=3, heading_path=None)).startswith("File: leave-policy-2026.docx | Page: 3\n")


# ------------------------ metrics: multi-document and cutoff rules ------------------------ #
def q(expected, qid="x", category="factual", answerable=True):
    return Question(qid, category, "?", answerable, "ref", [Expectation(d, p) for d, p in expected])


def test_multi_document_questions_are_excluded_where_a_hit_is_impossible():
    single = score_question(q([("a", ["x"])], "s"), [chunk(filename="a", content="x")], 1)
    multi = score_question(
        q([("a", ["x"]), ("b", ["y"])], "m", "multi_doc"),
        [chunk(filename="a", content="x"), chunk(filename="b", content="y")],
        1,
    )
    summary = aggregate([single, multi])
    assert summary["overall"]["hit@1"] == 1.0  # only the single-document question counts at k=1
    assert summary["overall"]["hit@3"] == 1.0
    assert summary["by_category"]["multi_doc"]["hit@1"] is None
    assert summary["by_category"]["multi_doc"]["hit@3"] == 1.0
    assert summary["by_category"]["multi_doc"]["coverage@1"] == 0.5


def test_recommended_cutoff_keeps_the_answer_rate_up():
    answerable = [0.9] * 18 + [0.40, 0.20]            # 20 questions; two have weak matches
    unanswerable = [0.45, 0.50, 0.30, 0.35]
    sweep = threshold_sweep(answerable, unanswerable, min_answer_rate=0.95)
    rec = sweep["recommended"]
    assert rec["threshold"] == 0.4 and rec["answer_rate"] == 0.95   # highest cutoff that still answers 19 of 20
    higher = next(r for r in sweep["rows"] if r["threshold"] == 0.425)
    assert higher["answer_rate"] == 0.9                              # one cutoff step higher loses another answer
    assert "youden_best" in sweep and sweep["target_answer_rate"] == 0.95


def test_recommended_cutoff_when_target_is_unreachable():
    sweep = threshold_sweep([0.5, None, None, 0.6], [0.2])  # half the answers are never found
    assert sweep["recommended"]["answer_rate"] == 0.5
    assert sweep["recommended"]["threshold"] == 0.5