"""
Evaluation CLI. Run from the repo root on the host (it needs your .env values; see eval/README.md):

    python -m api.evaluation.run retrieval --workspace <id> --label baseline
    python -m api.evaluation.run answers   --workspace <id> --label baseline
    python -m api.evaluation.run ragas     eval/reports/<answers-report>.json
    python -m api.evaluation.run rejudge   eval/reports/<answers-report>.json --questions <file>
    python -m api.evaluation.run compare   eval/reports/<before>.json eval/reports/<after>.json

Every run writes a JSON report to eval/reports/, so changes (hybrid search, reranking, new chunk
sizes) can be compared with numbers instead of impressions.
"""

import argparse
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from api.evaluation.dataset import Dataset, load_dataset
from api.evaluation.judge import (
    JudgeParseError,
    aggregate_answers,
    build_decline_messages,
    build_judge_messages,
    declined,
    parse_decline,
    parse_judgement,
)
from api.evaluation.metrics import KS, aggregate, score_question, threshold_sweep

EVAL_DIR = Path(__file__).resolve().parents[3] / "eval"
DEFAULT_QUESTIONS = EVAL_DIR / "questions.json"
DEFAULT_REPORTS = EVAL_DIR / "reports"


# --------------------------------------------------------------------------- #
# Retrievers. Add new retrieval strategies here (e.g. "hybrid", "hybrid+rerank") and
# select them with --mode, so each one gets scored against the same questions.
# --------------------------------------------------------------------------- #
def _vector_retriever(db, workspace_id, query, k):
    from api.retrieval.search import retrieve

    return retrieve(db, workspace_id, query, k=k, min_score=-1.0)  # no cutoff: we measure raw ranking


def _hybrid_retriever(db, workspace_id, query, k):
    from api.retrieval.hybrid import retrieve_hybrid

    return retrieve_hybrid(db, workspace_id, query, k=k, min_score=-1.0)


RETRIEVERS: dict[str, Callable] = {"vector": _vector_retriever, "hybrid": _hybrid_retriever}


def _fmt(value, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _write_report(report: dict, out_dir: Path, label: str, kind: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{stamp}-{label}-{kind}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _meta(args, dataset: Dataset, kind: str) -> dict:
    from api.core.config import app_config
    from api.embeddings.openai_client import get_embedder

    return {
        "kind": kind,
        "label": args.label,
        "mode": args.mode,
        "dataset": f"{dataset.name} v{dataset.version}",
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "embedding_model": get_embedder().model,
        "chunk_max_tokens": app_config.CHUNK_MAX_TOKENS,
        "chunk_overlap_tokens": app_config.CHUNK_OVERLAP_TOKENS,
        "llm_model": app_config.LLM_MODEL,
    }


# --------------------------------------------------------------------------- #
# retrieval
# --------------------------------------------------------------------------- #
def cmd_retrieval(args) -> int:
    from api.core.database import SessionLocal

    dataset = load_dataset(args.questions)
    retriever = RETRIEVERS[args.mode]
    workspace_id = uuid.UUID(args.workspace)

    scores = []
    with SessionLocal() as db:
        for number, question in enumerate(dataset.questions, start=1):
            started = time.perf_counter()
            retrieved = retriever(db, workspace_id, question.question, args.k)
            latency = (time.perf_counter() - started) * 1000
            db.rollback()
            scores.append(score_question(question, retrieved, latency))
            print(f"\r{number}/{len(dataset.questions)} questions", end="", flush=True)
    print()

    summary = aggregate(scores)
    sweep = threshold_sweep(
        [s.best_relevant_score for s in scores if s.answerable],
        [s.top_score for s in scores if not s.answerable],
    )
    report = {
        "meta": {**_meta(args, dataset, "retrieval"), "k": args.k},
        "summary": summary,
        "threshold_sweep": sweep,
        "questions": [s.to_record() for s in scores],
    }
    path = _write_report(report, Path(args.out_dir), args.label, "retrieval")
    _print_retrieval(report, scores)
    print(f"\nReport written to {path}")
    return 0


def _print_retrieval(report: dict, scores) -> None:
    meta, summary = report["meta"], report["summary"]
    overall = summary["overall"]
    print(f"\nRetrieval: {meta['label']}  (mode={meta['mode']}, k={meta['k']}, {meta['embedding_model']})")
    print(f"{overall['n']} answerable and {summary['unanswerable']['n']} unanswerable questions\n")

    header = "".join(f"hit@{k:<4}" for k in KS) + "MRR"
    print(f"{'':14}{header}")
    print(f"{'overall':14}" + "".join(f"{_fmt(overall.get(f'hit@{k}')):<8}" for k in KS) + _fmt(overall.get("mrr")))
    for category, block in summary["by_category"].items():
        print(
            f"{category:14}"
            + "".join(f"{_fmt(block.get(f'hit@{k}')):<8}" for k in KS)
            + f"{_fmt(block.get('mrr')):<7}(n={block['n']})"
        )
    lat = summary["latency_ms"]
    print(f"\nlatency per query: mean {lat['mean']:.0f} ms, p50 {lat['p50']:.0f} ms, p95 {lat['p95']:.0f} ms")

    sweep = report["threshold_sweep"]
    print("\nRefusal cutoff (similarity threshold)")
    print(f"{'cutoff':>8}{'answered':>10}{'false accepts':>15}")
    for row in sweep["rows"]:
        if row["threshold"] in {0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5} or row is sweep["recommended"]:
            mark = "  <- recommended" if row is sweep["recommended"] else ""
            print(f"{row['threshold']:>8.3f}{row['answer_rate']:>10.2f}{row['false_accept_rate']:>15.2f}{mark}")
    rec, best = sweep["recommended"], sweep["youden_best"]
    print(
        f"Highest cutoff that still answers {sweep['target_answer_rate']:.0%} of questions: {rec['threshold']} "
        f"(answers {rec['answer_rate']:.0%}, lets {rec['false_accept_rate']:.0%} of unanswerable questions through)."
    )
    if best["threshold"] != rec["threshold"]:
        print(f"Best separation of the two groups would be {best['threshold']}, but it would block "
              f"{1 - best['answer_rate']:.0%} of answerable questions. The model also refuses on its own, so check the answers command.")

    misses = [s for s in scores if s.answerable and not s.hit_at[report["meta"]["k"] if report["meta"]["k"] in KS else KS[-1]]]
    if misses:
        print(f"\nMisses within top {report['meta']['k']}:")
        for s in misses:
            top = ", ".join(f"{r['document']} ({r['score']:.2f})" for r in s.results[:3])
            print(f"  {s.id} [{s.category}] top results: {top}")


# --------------------------------------------------------------------------- #
# answers (end to end + LLM judge)
# --------------------------------------------------------------------------- #
GEMINI_PREFIX = "gemini:"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _gemini_judge(model: str, temperature: float | None):
    """
    A judge from another model family, so the answering model (OpenAI) is not graded only by its
    own family. Uses Gemini's OpenAI-compatible endpoint and GOOGLE_API_KEY. Thinking is turned
    off, matching gpt-4.1, which does not reason either, and keeping the calls cheap.
    """
    import openai

    from api.core.config import app_config
    from api.llm.openai_provider import OpenAIProvider

    client = openai.OpenAI(api_key=app_config.GOOGLE_API_KEY, base_url=GEMINI_BASE_URL)
    return OpenAIProvider(client, model=model, reasoning_effort="none", temperature=temperature)


def _parse_temperature(value: str) -> float | None:
    if value.strip().lower() in ("off", "none", "default"):
        return None
    try:
        return float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a number, or 'off' to send none") from None


def _eval_llm(model: str | None, temperature: float | None, *, model_flag: str = "--judge-model"):
    """
    The configured LLM, optionally with another model, at the evaluation's temperature. A fixed
    temperature (0 by default) makes runs repeatable enough to compare small changes such as a
    prompt edit; the app itself sends none.
    """
    from api.llm.factory import get_llm
    from api.llm.openai_provider import OpenAIProvider

    if model and model.startswith(GEMINI_PREFIX):
        return _gemini_judge(model.removeprefix(GEMINI_PREFIX), temperature)
    llm = get_llm()
    if not isinstance(llm, OpenAIProvider):
        if model and model_flag == "--judge-model":
            raise SystemExit("--judge-model is only supported with the OpenAI provider")
        if model:
            print(f"Note: {model_flag} is not supported for provider '{llm.name}'; using {llm.model}.")
        if temperature is not None:
            print(f"Note: --temperature is not supported for provider '{llm.name}'; using its default.")
        return llm
    return OpenAIProvider(
        llm.client,
        model=model or llm.model,
        reasoning_effort=None if model else llm.reasoning_effort,
        temperature=temperature,
    )


def cmd_answers(args) -> int:
    from api.core.config import app_config
    from api.core.database import SessionLocal
    from api.rag import Final, run_rag
    from api.rag.prompts import describe_source

    dataset = load_dataset(args.questions)
    questions = dataset.questions[: args.limit] if args.limit else dataset.questions
    retriever = RETRIEVERS[args.mode]
    workspace_id = uuid.UUID(args.workspace)
    min_score = app_config.RETRIEVAL_MIN_SCORE if args.min_score is None else args.min_score
    top_k = args.top_k or app_config.RETRIEVAL_TOP_K
    follow_up = app_config.RETRIEVAL_FOLLOW_UP if args.follow_up is None else args.follow_up
    llm, judge = _eval_llm(None, args.temperature), _eval_llm(args.judge_model, args.temperature)
    follow_up_model = app_config.LLM_FOLLOW_UP_MODEL if args.follow_up_model is None else args.follow_up_model
    follow_up_llm = _eval_llm(follow_up_model or None, args.temperature, model_flag="--follow-up-model")

    records = []
    with SessionLocal() as db:
        for number, question in enumerate(questions, start=1):

            def retrieve_fn(query, _db=db):
                try:
                    return [c for c in retriever(_db, workspace_id, query, top_k) if c.score >= min_score]
                finally:
                    _db.rollback()

            started = time.perf_counter()
            final = None
            for event in run_rag(
                question.question, [], retrieve=retrieve_fn, llm=llm,
                max_output_tokens=app_config.LLM_MAX_OUTPUT_TOKENS, follow_up=follow_up,
                follow_up_llm=follow_up_llm,
            ):
                if isinstance(event, Final):
                    final = event
            latency = (time.perf_counter() - started) * 1000

            record = {
                "id": question.id,
                "category": question.category,
                "answerable": question.answerable,
                "question": question.question,
                "reference_answer": question.reference_answer,
                "answer": final.answer,
                "refused": final.refused,
                "citations": [{"document": c.filename, "page": c.page_number, "heading": c.heading_path} for c in final.citations],
                "retrieved": len(final.sources),
                "follow_up_queries": final.follow_up_queries,
                "contexts": [describe_source(source) for source in final.sources],  # as the model saw them
                "latency_ms": round(latency, 1),
                "prompt_tokens": final.usage.prompt_tokens,
                "completion_tokens": final.usage.completion_tokens,
                "follow_up_prompt_tokens": final.follow_up_usage.prompt_tokens,
                "follow_up_completion_tokens": final.follow_up_usage.completion_tokens,
                "judgement": None,
            }

            if question.answerable and not final.refused:
                cited = {c.index for c in final.citations}
                sources = [(i, describe_source(s)) for i, s in enumerate(final.sources, start=1) if i in cited] or [
                    (i, describe_source(s)) for i, s in enumerate(final.sources, start=1)
                ]
                try:
                    reply = judge.complete(
                        build_judge_messages(question.question, question.reference_answer, final.answer, sources),
                        max_tokens=1000,
                    )
                    verdict = parse_judgement(reply.text)
                    record["judgement"] = {"correct": verdict.correct, "faithful": verdict.faithful, "reason": verdict.reason}
                except (JudgeParseError, Exception) as exc:  # noqa: BLE001  keep going; the question is reported unjudged
                    record["judge_error"] = str(exc)[:200]
            elif question.answerable:
                record["judgement"] = {"correct": False, "faithful": True, "reason": "The assistant declined to answer."}
            elif final.sources:
                # Unanswerable and the model was called: judge whether it declined, whatever its wording.
                sources = [(i, describe_source(s)) for i, s in enumerate(final.sources, start=1)]
                try:
                    reply = judge.complete(build_decline_messages(question.question, final.answer, sources), max_tokens=1000)
                    verdict = parse_decline(reply.text)
                    record["judgement"] = {"declined": verdict.declined, "faithful": verdict.faithful, "reason": verdict.reason}
                except (JudgeParseError, Exception) as exc:  # noqa: BLE001  falls back to the app's refusal flag
                    record["judge_error"] = str(exc)[:200]

            records.append(record)
            print(f"\r{number}/{len(questions)} questions", end="", flush=True)
    print()

    report = {
        "meta": {**_meta(args, dataset, "answers"), "top_k": top_k, "min_score": min_score,
                 "judge_model": args.judge_model or app_config.LLM_MODEL, "temperature": args.temperature,
                 "follow_up": follow_up, "follow_up_model": follow_up_llm.model if follow_up else None},
        "summary": aggregate_answers(records),
        "questions": records,
    }
    path = _write_report(report, Path(args.out_dir), args.label, "answers")
    _print_answers(report)
    print(f"\nReport written to {path}")
    return 0


def _print_answers(report: dict) -> None:
    s, meta = report["summary"], report["meta"]
    a, u = s["answerable"], s["unanswerable"]
    print(f"\nAnswers: {meta['label']}  (model={meta['llm_model']}, judge={meta['judge_model']}, min_score={meta['min_score']}, "
          f"temperature={meta.get('temperature', 'unset')})")
    print(f"answerable ({a['n']}): correct {_fmt(a['correct'])}, faithful {_fmt(a['faithful'])}, "
          f"cites a source {_fmt(a['cited_a_source'])}, wrongly refused {_fmt(a['wrongly_refused'])}")
    print(f"unanswerable ({u['n']}): correctly refused {_fmt(u['correctly_refused'])} "
          f"(flagged as refused by the app: {_fmt(u.get('flagged_by_app'))})")
    print(f"latency: mean {s['latency_ms']['mean']:.0f} ms   tokens: {s['tokens']['prompt']:,} prompt, {s['tokens']['completion']:,} completion")
    if s["tokens"].get("follow_up_prompt"):
        print(f"follow-up check ({meta.get('follow_up_model')}): {s['tokens']['follow_up_prompt']:,} prompt, "
              f"{s['tokens']['follow_up_completion']:,} completion tokens")

    failures = [
        r for r in report["questions"]
        if (r["answerable"] and (not r.get("judgement") or not r["judgement"]["correct"] or not r["judgement"]["faithful"]))
        or (not r["answerable"] and (not declined(r) or not (r.get("judgement") or {}).get("faithful", True)))
    ]
    if failures:
        print("\nTo review:")
        for r in failures:
            why = (r.get("judgement") or {}).get("reason") or r.get("judge_error") or ("should have refused" if not r["answerable"] else "")
            print(f"  {r['id']} [{r['category']}] {r['question']}\n      -> {r['answer'][:140]!r}  ({why})")


# --------------------------------------------------------------------------- #
# ragas (second opinion on a saved answers report)
# --------------------------------------------------------------------------- #
def _parse_settings(pairs: list[str] | None) -> dict:
    from api.evaluation.ragas_scorer import DEFAULT_JUDGE_SETTINGS

    settings = dict(DEFAULT_JUDGE_SETTINGS)
    for pair in pairs or []:
        key, _, value = pair.partition("=")
        if value.lower() == "none":
            settings.pop(key, None)  # e.g. --judge-setting max_tokens=none
        else:
            try:
                settings[key] = json.loads(value)
            except json.JSONDecodeError:
                settings[key] = value
    return settings


def cmd_ragas(args) -> int:
    from importlib.metadata import version

    from api.evaluation.ragas_scorer import (
        ALL_METRICS,
        aggregate_ragas,
        build_judge,
        build_metrics,
        faithfulness_agreement,
        score_records,
    )

    source = json.loads(Path(args.report).read_text(encoding="utf-8"))
    if source["meta"]["kind"] != "answers":
        raise SystemExit("Pass an `answers` report (a file named ...-answers.json)")
    records = source["questions"]
    if any(r["answerable"] and "contexts" not in r for r in records):
        raise SystemExit("This report predates saved passages. Re-run the `answers` command, then score the new report.")

    settings = _parse_settings(args.judge_setting)
    llm, embeddings = build_judge(args.judge_model, settings)
    metrics = build_metrics(llm, embeddings)
    print(f"Scoring {sum(1 for r in records if r['answerable'])} answerable questions with RAGAS {version('ragas')} ...")
    rows = score_records(records, metrics, args.concurrency)

    summary = aggregate_ragas(rows)
    agreement = faithfulness_agreement(records, rows)
    from api.core.config import app_config

    report = {
        "meta": {
            "kind": "ragas",
            "label": args.label,
            "source_report": Path(args.report).name,
            "judge_model": args.judge_model or app_config.LLM_MODEL,
            "judge_settings": settings,
            "ragas_version": version("ragas"),
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "summary": summary,
        "agreement_with_our_judge": agreement,
        "questions": rows,
    }
    path = _write_report(report, Path(args.out_dir), args.label, "ragas")
    _print_ragas(report, rows, records)
    print(f"\nReport written to {path}")
    return 0


def _print_ragas(report: dict, rows: list[dict], records: list[dict]) -> None:
    meta = report["meta"]
    print(f"\nRAGAS {meta['ragas_version']} (judge={meta['judge_model']}) on {meta['source_report']}\n")
    print(f"{'metric':36}{'mean':>7}{'scored':>8}{'failed':>8}")
    for name in ("faithfulness", "answer_relevancy", "context_precision_with_reference", "context_recall"):
        block = report["summary"][name]
        print(f"{name:36}{_fmt(block['mean']):>7}{block['n']:>8}{block['failed']:>8}")

    errors = [(r["id"], name, msg) for r in rows for name, msg in r["errors"].items()]
    if errors:
        print(f"\n{len(errors)} judge call(s) failed. First error: {errors[0][2]}")
        print("If every call fails with a parameter error, adjust the judge settings, e.g. "
              "--judge-setting max_tokens=none --judge-setting max_completion_tokens=4096")

    agreement = report["agreement_with_our_judge"]
    if agreement["compared"]:
        print(f"\nFaithfulness: our judge and RAGAS agree on {agreement['agree']}/{agreement['compared']} "
              f"answers ({agreement['agreement']:.0%}, RAGAS cutoff {agreement['cutoff']})")
        for d in agreement["disagreements"]:
            print(f"  {d['id']}: our judge faithful={d['our_judge_faithful']}, RAGAS={d['ragas_faithfulness']}\n"
                  f"      {d['question']}\n      -> {d['answer'][:140]!r}")

    scored = [(r["scores"].get("faithfulness"), r) for r in rows if "faithfulness" in r["scores"]]
    low = sorted(scored, key=lambda x: x[0])[:3]
    if low and low[0][0] < 1.0:
        print("\nLowest faithfulness (read these answers yourself):")
        by_id = {r["id"]: r for r in records}
        for score, row in low:
            print(f"  {row['id']} ({score:.2f}): {by_id[row['id']]['question']}")


# --------------------------------------------------------------------------- #
# compare
# --------------------------------------------------------------------------- #
def cmd_compare(args) -> int:
    before, after = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.before, args.after))
    kind = before["meta"]["kind"]
    if kind != after["meta"]["kind"]:
        raise SystemExit("Both reports must be of the same kind (retrieval or answers)")
    print(f"{kind}: {before['meta']['label']}  ->  {after['meta']['label']}\n")

    def row(name: str, a, b, lower_is_better: bool = False) -> None:
        if a is None or b is None:
            return
        delta = b - a
        better = delta < 0 if lower_is_better else delta > 0
        sign = "" if abs(delta) < 1e-9 else ("better" if better else "worse")
        print(f"{name:26}{a:>9.3f}{b:>9.3f}{delta:>+9.3f}  {sign}")

    print(f"{'':26}{'before':>9}{'after':>9}{'change':>9}")
    if kind == "retrieval":
        ov_a, ov_b = before["summary"]["overall"], after["summary"]["overall"]
        for k in KS:
            row(f"hit@{k}", ov_a.get(f"hit@{k}"), ov_b.get(f"hit@{k}"))
        row("MRR", ov_a.get("mrr"), ov_b.get("mrr"))
        row("latency p50 (ms)", before["summary"]["latency_ms"]["p50"], after["summary"]["latency_ms"]["p50"], True)
        print("\nhit@5 by category")
        for category, block in before["summary"]["by_category"].items():
            other = after["summary"]["by_category"].get(category)
            if other:
                row(category, block.get("hit@5"), other.get("hit@5"))
    elif kind == "ragas":
        for name, block in before["summary"].items():
            other = after["summary"].get(name)
            if other:
                row(name, block["mean"], other["mean"])
    else:
        a, b = before["summary"], after["summary"]
        row("correct", a["answerable"]["correct"], b["answerable"]["correct"])
        row("faithful", a["answerable"]["faithful"], b["answerable"]["faithful"])
        row("wrongly refused", a["answerable"]["wrongly_refused"], b["answerable"]["wrongly_refused"], True)
        row("correctly refused", a["unanswerable"]["correctly_refused"], b["unanswerable"]["correctly_refused"])
        row("latency mean (ms)", a["latency_ms"]["mean"], b["latency_ms"]["mean"], True)
    return 0


# --------------------------------------------------------------------------- #
# rejudge: re-grade saved answers after a reference answer is corrected
# --------------------------------------------------------------------------- #
def stale_references(records: list[dict], dataset: Dataset) -> list[str]:
    """IDs of graded answers whose reference answer has changed in the question file since the run."""
    current = {q.id: q.reference_answer for q in dataset.questions}
    return [
        r["id"] for r in records
        if r["answerable"] and not r["refused"] and r["id"] in current and r["reference_answer"] != current[r["id"]]
    ]


def cited_contexts(record: dict) -> list[tuple[int, str]]:
    """
    The sources the answer cited, numbered as the model saw them: what the judge was given during
    the run. Reports store citations by file, page and section rather than by number, so they are
    matched back to the stored contexts. Several chunks of one CSV share a header, so all of them
    are included then. Falls back to every context, as the run does when nothing was cited.
    """
    contexts = list(enumerate(record["contexts"], start=1))
    headers = set()
    for c in record["citations"]:
        parts = [f"File: {c['document']}"]
        if c.get("page"):
            parts.append(f"Page: {c['page']}")
        if c.get("heading"):
            parts.append(f"Section: {c['heading']}")
        headers.add(" | ".join(parts))
    cited = [(i, text) for i, text in contexts if text.split("\n", 1)[0] in headers]
    return cited or contexts


def _complete_with_retry(llm, messages, *, max_tokens: int, waits=(10, 20, 40, 60)):
    """A judge call that waits and retries when the provider is busy (rate limits on free tiers)."""
    from api.llm.base import LLMUnavailable

    for wait in (*waits, None):
        try:
            return llm.complete(messages, max_tokens=max_tokens)
        except LLMUnavailable:
            if wait is None:
                raise
            time.sleep(wait)


def _verdict_keys(judgement: dict | None) -> dict:
    return {k: judgement[k] for k in ("correct", "faithful", "declined") if judgement and k in judgement}


def cmd_rejudge(args) -> int:
    """
    Re-grade a saved answers report without re-running the pipeline: the answers are unchanged,
    only the grading is. Two uses:
      - a reference answer was corrected: only those questions are re-graded (the default);
      - --all with another --judge-model: every answer is re-graded and agreement with the
        original judge is reported, to check the judge itself.
    """
    from api.core.config import app_config

    source = Path(args.report)
    report = json.loads(source.read_text(encoding="utf-8"))
    if report["meta"].get("kind") != "answers":
        raise SystemExit("rejudge needs an ...-answers.json report")
    dataset = load_dataset(args.questions)
    records = report["questions"]
    if args.all:
        ids = [r["id"] for r in records if (r["answerable"] and not r["refused"]) or (not r["answerable"] and r["contexts"])]
    else:
        ids = args.ids.split(",") if args.ids else stale_references(records, dataset)
    if not ids:
        print("No reference answers changed since this run; nothing to re-grade.")
        return 0

    by_id = {q.id: q for q in dataset.questions}
    original_judge = report["meta"].get("judge_model") or app_config.LLM_MODEL
    judge_model = args.judge_model or original_judge
    judge = _eval_llm(judge_model, report["meta"].get("temperature", 0.0))
    usage = {"prompt": 0, "completion": 0}
    changes: list[dict] = []
    for number, record in enumerate(r for r in records if r["id"] in ids):
        question = by_id[record["id"]]
        record["reference_answer"] = question.reference_answer
        before = _verdict_keys(record["judgement"])
        try:
            if question.answerable:
                messages = build_judge_messages(question.question, question.reference_answer, record["answer"],
                                                cited_contexts(record))
                reply = _complete_with_retry(judge, messages, max_tokens=1000)
                verdict = parse_judgement(reply.text)
                record["judgement"] = {"correct": verdict.correct, "faithful": verdict.faithful, "reason": verdict.reason}
            else:
                sources = list(enumerate(record["contexts"], start=1))
                reply = _complete_with_retry(
                    judge, build_decline_messages(question.question, record["answer"], sources), max_tokens=1000
                )
                verdict = parse_decline(reply.text)
                record["judgement"] = {"declined": verdict.declined, "faithful": verdict.faithful, "reason": verdict.reason}
            record.pop("judge_error", None)
            usage["prompt"] += reply.usage.prompt_tokens
            usage["completion"] += reply.usage.completion_tokens
        except (JudgeParseError, Exception) as exc:  # noqa: BLE001  keep going; reported unjudged
            record["judgement"] = None
            record["judge_error"] = str(exc)[:200]
        after = _verdict_keys(record["judgement"])
        for key in before:
            if key in after and before[key] != after[key]:
                changes.append({"id": record["id"], "verdict": key, "before": before[key], "after": after[key],
                                "reason": record["judgement"]["reason"]})
        print(f"\r{number + 1}/{len(ids)} re-graded", end="", flush=True)
    print()

    compared = {key: sum(1 for r in records if r["id"] in ids and key in _verdict_keys(r["judgement"]))
                for key in ("correct", "faithful", "declined")}
    unjudged = [r["id"] for r in records if r["id"] in ids and r.get("judge_error")]
    agreement = {key: f"{n - sum(1 for c in changes if c['verdict'] == key)}/{n}" for key, n in compared.items() if n}
    report["meta"] = {
        **report["meta"], "label": args.label or f"{report['meta']['label']}-rejudged",
        "dataset": f"{dataset.name} v{dataset.version}", "judge_model": judge_model,
        "rejudged": {"from": source.name, "ids": ids, "original_judge": original_judge,
                     "judge_tokens": usage, "agreement": agreement, "changes": changes, "unjudged": unjudged,
                     "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")},
    }
    report["summary"] = aggregate_answers(records)
    path = _write_report(report, Path(args.out_dir), report["meta"]["label"], "answers")
    _print_answers(report)
    print(f"\nJudge {judge_model} vs {original_judge}: agreement {agreement}; "
          f"judge tokens {usage['prompt']:,} prompt, {usage['completion']:,} completion")
    if unjudged:
        print(f"WARNING: {len(unjudged)} answers could not be re-graded: {', '.join(unjudged)}")
    for c in changes:
        print(f"  {c['id']} {c['verdict']}: {c['before']} -> {c['after']}  ({c['reason']})")
    print(f"\nReport written to {path}")
    return 0


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m api.evaluation.run", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--workspace", required=True, help="workspace ID that holds the demo documents")
        p.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
        p.add_argument("--mode", default="vector", choices=sorted(RETRIEVERS))
        p.add_argument("--label", default="baseline", help="name for this run, used in the report file name")
        p.add_argument("--out-dir", default=str(DEFAULT_REPORTS))

    r = sub.add_parser("retrieval", help="score retrieval only (cheap: one embedding call per question)")
    common(r)
    r.add_argument("--k", type=int, default=10)
    r.set_defaults(func=cmd_retrieval)

    a = sub.add_parser("answers", help="run the full pipeline and grade answers with an LLM judge")
    common(a)
    a.add_argument("--limit", type=int, help="only the first N questions")
    a.add_argument("--top-k", type=int, help="chunks passed to the model (default: RETRIEVAL_TOP_K)")
    a.add_argument("--min-score", type=float, help="refusal cutoff (default: RETRIEVAL_MIN_SCORE)")
    a.add_argument("--judge-model", help="use a different model as judge (an OpenAI model, or 'gemini:<model>')")
    a.add_argument("--follow-up", action=argparse.BooleanOptionalAction, default=None,
                   help="second retrieval hop for facts the first results point to (default: RETRIEVAL_FOLLOW_UP)")
    a.add_argument("--follow-up-model", help="model for the follow-up check ('' = LLM_MODEL; default: LLM_FOLLOW_UP_MODEL)")
    a.add_argument("--temperature", type=_parse_temperature, default=0.0,
                   help="temperature for the answering model and the judge (default 0, for repeatable runs); "
                        "'off' sends none, which reasoning models require")
    a.set_defaults(func=cmd_answers)

    g = sub.add_parser("ragas", help="score a saved answers report with RAGAS (second opinion on answer quality)")
    g.add_argument("report", help="path to an ...-answers.json report")
    g.add_argument("--label", default="ragas")
    g.add_argument("--out-dir", default=str(DEFAULT_REPORTS))
    g.add_argument("--judge-model", help="judge model (default: LLM_MODEL). Prefer one that did NOT write the answers.")
    g.add_argument("--judge-setting", action="append", metavar="NAME=VALUE",
                   help="extra parameter for judge calls; repeatable; NAME=none removes a default (default: max_tokens=4096)")
    g.add_argument("--concurrency", type=int, default=4, help="parallel judge calls")
    g.set_defaults(func=cmd_ragas)

    j = sub.add_parser("rejudge", help="re-grade a saved answers report (corrected references, or another judge with --all)")
    j.add_argument("report", help="path to an ...-answers.json report")
    j.add_argument("--questions", default=str(DEFAULT_QUESTIONS), help="question file with the corrected references")
    j.add_argument("--ids", help="comma-separated question IDs (default: those whose reference answer changed)")
    j.add_argument("--all", action="store_true", help="re-grade every judged answer and report agreement with the original judge")
    j.add_argument("--judge-model", help="judge for the re-grading (default: the report's judge); "
                                         "'gemini:<model>' uses Gemini via GOOGLE_API_KEY")
    j.add_argument("--label", help="report label (default: <original label>-rejudged)")
    j.add_argument("--out-dir", default=str(DEFAULT_REPORTS))
    j.set_defaults(func=cmd_rejudge)

    c = sub.add_parser("compare",help="show the change between two reports of the same kind")
    c.add_argument("before")
    c.add_argument("after")
    c.set_defaults(func=cmd_compare)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())