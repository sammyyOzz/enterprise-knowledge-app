"""
Compare how many CSV rows go into one chunk, on one question set. Everything runs in memory:
the demo pack is parsed and chunked here, embedded once per variant (about 60-90 chunks), and
searched by exact cosine similarity, so no workspace is touched.

    uv run --package api python apps/api/eval/csv_chunking_variants.py [--questions ...] [--rows 20 10 5 3 1]

Choose the value on the tuning set (questions.json), then confirm it once on the held-out set.
Results go to eval/reports/<stamp>-<label>-csv-chunking.json.
"""

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from api.chunking import chunk_document, get_token_counter
from api.embeddings import build_embedding_text, document_label
from api.embeddings.openai_client import get_embedder
from api.evaluation.dataset import load_dataset
from api.evaluation.metrics import aggregate, score_question
from api.parsers import parse_document
from api.parsers.csv_parser import CsvParser

EVAL_DIR = Path(__file__).resolve().parent
K = 10


class _Chunk:
    """The fields score_question needs, for chunks that never touched the database."""

    def __init__(self, filename: str, content: str, heading: str | None, score: float) -> None:
        self.filename, self.content, self.heading_path, self.score = filename, content, heading, score


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def corpus(rows_per_section: int, count_tokens) -> list[tuple[str, object]]:
    chunks = []
    for path in sorted((EVAL_DIR / "demo_docs").iterdir()):
        data = path.read_bytes()
        parsed = (CsvParser(rows_per_section).parse(data) if path.suffix == ".csv"
                  else parse_document(path.name, data))
        # Same chunk sizes as ingestion (CHUNK_MAX_TOKENS / CHUNK_OVERLAP_TOKENS defaults).
        for chunk in chunk_document(parsed, count_tokens=count_tokens, max_tokens=600, overlap_tokens=80):
            chunks.append((path.name, chunk))
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--questions", default=str(EVAL_DIR / "questions.json"))
    parser.add_argument("--label", default="tuning")
    parser.add_argument("--rows", type=int, nargs="+", default=[20, 10, 5, 3, 1])
    args = parser.parse_args()

    dataset = load_dataset(args.questions)
    embedder = get_embedder()
    count_tokens = get_token_counter()
    queries = [embedder.embed_query(q.question) for q in dataset.questions]

    summaries = {}
    print(f"\n{dataset.name} v{dataset.version}\n")
    print(f"{'rows/chunk':12}chunks  hit@1  hit@5  MRR    csv hit@1  multi_doc hit@5")
    for rows in args.rows:
        chunks = corpus(rows, count_tokens)
        texts = [build_embedding_text(c.heading_path, c.content, document_label(name)) for name, c in chunks]
        vectors = [v for batch in embedder.iter_embeddings(texts) for v in batch.vectors]
        scores = []
        for question, query in zip(dataset.questions, queries):
            ranked = sorted(((cosine(query, v), name, c) for (name, c), v in zip(chunks, vectors)),
                            key=lambda t: -t[0])[:K]
            retrieved = [_Chunk(name, c.content, c.heading_path, score) for score, name, c in ranked]
            scores.append(score_question(question, retrieved, 0.0))
        summary = aggregate(scores)
        summaries[str(rows)] = {"chunks": len(chunks), **summary}
        o, cat = summary["overall"], summary["by_category"]
        print(f"{rows:<12}{len(chunks):<8}{o['hit@1']:.2f}   {o['hit@5']:.2f}   {o['mrr']:.2f}   "
              f"{cat['csv']['hit@1']:.2f}       {cat['multi_doc']['hit@5']:.2f}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = EVAL_DIR / "reports" / f"{stamp}-{args.label}-csv-chunking.json"
    out.write_text(json.dumps({
        "meta": {"kind": "csv-chunking", "label": args.label, "dataset": f"{dataset.name} v{dataset.version}",
                 "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "k": K,
                 "embedding_model": embedder.model},
        "summary": summaries,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"\nReport written to {out}")


if __name__ == "__main__":
    main()
