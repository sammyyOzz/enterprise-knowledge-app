"""
Compare retrieval variants on one question set, so every retrieval claim in README.md can be
reproduced with one command (one embedding call per question, plus one batch for the chunks):

    uv run --package api python apps/api/eval/retrieval_variants.py --workspace <id> \
        [--questions apps/api/eval/questions_heldout.json] [--label heldout]

Variants:
  vector, no doc name   chunks re-embedded in memory WITHOUT the document name (the original
                        baseline; the app now always embeds the name, so this is rebuilt here)
  vector                the app's vector search (document name embedded)
  hybrid, plain RRF     vector + keyword lists, equal weights, k=60, 30 keyword candidates
  hybrid, weighted RRF  the app's hybrid search (constants in api/retrieval/fusion.py)

Results go to eval/reports/<stamp>-<label>-variants.json.
"""

import argparse
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from api.core.database import SessionLocal
from api.embeddings import build_embedding_text
from api.embeddings.openai_client import get_embedder
from api.evaluation.dataset import load_dataset
from api.evaluation.metrics import aggregate, score_question
from api.models.chunk import Chunk
from api.retrieval.fusion import (
    CANDIDATES,
    HYBRID_KEYWORD_WEIGHT,
    HYBRID_RRF_K,
    HYBRID_VECTOR_WEIGHT,
    KEYWORD_CANDIDATES,
    rrf_fuse,
)
from api.retrieval.hybrid import keyword_candidates
from api.retrieval.search import enable_iterative_scan, to_retrieved, visible_chunks

EVAL_DIR = Path(__file__).resolve().parent
K = 10


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--questions", default=str(EVAL_DIR / "questions.json"))
    parser.add_argument("--label", default="tuning")
    args = parser.parse_args()

    workspace = uuid.UUID(args.workspace)
    dataset = load_dataset(args.questions)
    embedder = get_embedder()

    with SessionLocal() as db:
        rows = db.execute(visible_chunks(workspace)).all()
        plain_texts = [build_embedding_text(r.heading_path, r.content, None) for r in rows]
        plain_vectors = [v for batch in embedder.iter_embeddings(plain_texts) for v in batch.vectors]

        variants: dict[str, list] = {name: [] for name in
                                     ("vector, no doc name", "vector", "hybrid, plain RRF", "hybrid, weighted RRF")}
        for question in dataset.questions:
            query = embedder.embed_query(question.question)

            ranked = sorted(zip(rows, plain_vectors), key=lambda rv: -cosine(query, rv[1]))[:K]
            variants["vector, no doc name"].append([to_retrieved(r, cosine(query, v)) for r, v in ranked])

            distance = Chunk.embedding.cosine_distance(query).label("distance")
            enable_iterative_scan(db)
            vector_rows = db.execute(
                visible_chunks(workspace).add_columns(distance).order_by(distance).limit(CANDIDATES)
            ).all()
            by_id = {r.id: to_retrieved(r, 1 - float(r.distance)) for r in vector_rows}
            keyword_ids = keyword_candidates(db, workspace, question.question, limit=CANDIDATES)
            missing = [i for i in keyword_ids if i not in by_id]
            if missing:
                for r in db.execute(visible_chunks(workspace).add_columns(distance).where(Chunk.id.in_(missing))):
                    by_id[r.id] = to_retrieved(r, 1 - float(r.distance))
            db.rollback()

            vector_ids = [r.id for r in vector_rows]
            variants["vector"].append([by_id[i] for i in vector_ids[:K]])
            plain = rrf_fuse([vector_ids, keyword_ids])
            variants["hybrid, plain RRF"].append([by_id[i] for i, _ in plain[:K]])
            weighted = rrf_fuse(
                [vector_ids, keyword_ids[:KEYWORD_CANDIDATES]],
                k=HYBRID_RRF_K,
                weights=[HYBRID_VECTOR_WEIGHT, HYBRID_KEYWORD_WEIGHT],
            )
            variants["hybrid, weighted RRF"].append([by_id[i] for i, _ in weighted[:K]])

    summaries = {}
    print(f"\n{dataset.name} v{dataset.version}: {len(rows)} chunks\n")
    print(f"{'variant':24}hit@1  hit@3  hit@5  MRR    paraphrase hit@1  multi_doc hit@5")
    for name, results in variants.items():
        scores = [score_question(q, r, 0.0) for q, r in zip(dataset.questions, results)]
        summary = aggregate(scores)
        summaries[name] = summary
        o, cat = summary["overall"], summary["by_category"]
        print(f"{name:24}{o['hit@1']:.2f}   {o['hit@3']:.2f}   {o['hit@5']:.2f}   {o['mrr']:.2f}   "
              f"{cat['paraphrase']['hit@1']:.2f}              {cat['multi_doc']['hit@5']:.2f}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = EVAL_DIR / "reports" / f"{stamp}-{args.label}-variants.json"
    out.write_text(json.dumps({
        "meta": {"kind": "retrieval-variants", "label": args.label, "dataset": f"{dataset.name} v{dataset.version}",
                 "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "chunks": len(rows), "k": K,
                 "embedding_model": embedder.model},
        "summary": summaries,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"\nReport written to {out}")


if __name__ == "__main__":
    main()
