"""
Web extraction eval: which HTML -> text conversion gives the best retrieval?

A web page is mostly navigation, sidebars and footers. Embedded with every page, that text
makes pages look alike; stripped too hard, real content goes with it. This compares:

  raw        every visible word on the page (what a naive scraper indexes)
  recall     trafilatura main-content extraction, keeping borderline blocks
  balanced   trafilatura's default
  precision  trafilatura, dropping borderline blocks

Everything after the conversion is production code (Markdown parser, chunker, the embedding
text with the document label, the same embedding model and top-k), but search runs in memory
over one snapshot of the pages, so every variant sees identical HTML.

    # 1. snapshot pages once (plain HTTP, polite delay; nothing is embedded)
    python -m api.evaluation.web_extraction snapshot https://handbook.gitlab.com/handbook/finance/ --max-pages 40 --out <dir>
    # 2. plain-text dumps to write questions from
    python -m api.evaluation.web_extraction texts <dir>
    # 3. compare (costs embeddings only: about $0.02 for 40 long pages x 4 variants)
    python -m api.evaluation.web_extraction compare <dir> --questions eval/questions_web.json
"""

import argparse
import json
import math
import re
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import httpx
import trafilatura

from api.chunking import chunk_document, get_token_counter
from api.core.config import app_config
from api.embeddings import build_embedding_text, document_label
from api.embeddings.openai_client import get_embedder
from api.parsers.markdown_parser import MarkdownParser
from api.sources.base import markdown_document
from api.sources.net import HTML_TYPES, FetchError, fetch
from api.sources.web import WebConnector, decode_html, extract_links, html_to_markdown, in_scope, normalize_url

EVAL_DIR = Path(__file__).resolve().parents[3] / "eval"
VARIANTS = ("raw", "recall", "balanced", "precision")


# --------------------------------------------------------------------------- #
# Snapshot
# --------------------------------------------------------------------------- #
def snapshot(start: str, max_pages: int, out: Path, delay: float) -> None:
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=30)
    robots = WebConnector(client, renderer=None)._robots(start)
    start = normalize_url(start)
    queue, queued, pages = deque([start]), {start}, []
    while queue and len(pages) < max_pages:
        url = queue.popleft()
        if robots and not robots.can_fetch("*", url):
            continue
        if pages:
            time.sleep(delay)
        try:
            fetched = fetch(client, url, allow_private=False, max_bytes=5 * 1024 * 1024)
        except FetchError as exc:
            print(f"skip {url}: {exc}")
            continue
        if fetched.content_type not in HTML_TYPES:
            continue
        html = decode_html(fetched)
        final = normalize_url(fetched.url)
        if any(p["url"] == final for p in pages):
            continue
        pages.append({"url": final, "html": html})
        print(f"{len(pages):3d} {final}")
        for link in extract_links(html, final):
            if link not in queued and in_scope(link, start):
                queued.add(link)
                queue.append(link)
    meta = {"start": start, "fetched_at": datetime.now(timezone.utc).isoformat(), "pages": len(pages)}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    with (out / "pages.jsonl").open("w") as f:
        for page in pages:
            f.write(json.dumps(page) + "\n")


def load_pages(directory: Path) -> list[dict]:
    with (directory / "pages.jsonl").open() as f:
        return [json.loads(line) for line in f]


# --------------------------------------------------------------------------- #
# Conversions
# --------------------------------------------------------------------------- #
def convert(html: str, url: str, variant: str) -> tuple[str, str]:
    """(title, markdown) for one page under one variant."""
    if variant == "raw":
        title, _ = html_to_markdown(html, url)
        return title, trafilatura.html2txt(html) or ""
    return html_to_markdown(html, url, extraction=variant)


def write_texts(directory: Path) -> None:
    """
    One text file per page to write questions from. Uses the raw variant (every visible word),
    so questions aren't limited to what any one extraction setting keeps.
    """
    out = directory / "texts"
    out.mkdir(exist_ok=True)
    for i, page in enumerate(load_pages(directory)):
        title, body = convert(page["html"], page["url"], "raw")
        (out / f"{i:02d}.md").write_text(f"URL: {page['url']}\nTITLE: {title}\n\n{body}\n")
    print(f"wrote {out}")


# --------------------------------------------------------------------------- #
# Compare
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    """Letters and digits only, so Markdown formatting doesn't affect phrase matching."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def build_index(pages: list[dict], variant: str, embedder, count_tokens) -> dict:
    parser = MarkdownParser()
    chunks, texts, page_text = [], [], {}
    for page in pages:
        title, body = convert(page["html"], page["url"], variant)
        page_text[page["url"]] = _norm(body)
        if not body.strip():
            continue
        parsed = parser.parse(markdown_document(title, body))
        label = document_label(title + ".md")
        for c in chunk_document(
            parsed,
            count_tokens=count_tokens,
            max_tokens=app_config.CHUNK_MAX_TOKENS,
            overlap_tokens=app_config.CHUNK_OVERLAP_TOKENS,
        ):
            chunks.append({"url": page["url"], "content": c.content, "tokens": c.token_count})
            texts.append(build_embedding_text(c.heading_path, c.content, label))
    tokens = 0
    for batch in embedder.iter_embeddings(texts):
        for i, vector in enumerate(batch.vectors):
            chunks[batch.offset + i]["vector"] = vector
        tokens += batch.tokens
    return {"chunks": chunks, "page_text": page_text, "embedding_tokens": tokens}


def score(index: dict, questions: list[dict], query_vectors: dict, k: int, min_score: float) -> dict:
    rows = []
    for q in questions:
        expected = q["expected"][0]
        phrases = [_norm(p) for p in expected["contains"]]
        ranked = sorted(
            ((_cosine(query_vectors[q["id"]], c["vector"]), c) for c in index["chunks"]),
            key=lambda pair: pair[0],
            reverse=True,
        )[:k]
        ranked = [(s, c) for s, c in ranked if s >= min_score]
        page_rank = next((i + 1 for i, (_, c) in enumerate(ranked) if c["url"] == expected["url"]), None)
        passage_rank = next(
            (i + 1 for i, (_, c) in enumerate(ranked)
             if c["url"] == expected["url"] and any(p in _norm(c["content"]) for p in phrases)),
            None,
        )
        rows.append({
            "id": q["id"],
            "kept": any(p in index["page_text"].get(expected["url"], "") for p in phrases),
            "page_rank": page_rank,
            "passage_rank": passage_rank,
            "other_pages_above": sum(1 for _, c in ranked[: (passage_rank or k + 1) - 1] if c["url"] != expected["url"]),
        })
    n = len(rows)
    return {
        "chunks": len(index["chunks"]),
        "chunk_tokens": sum(c["tokens"] for c in index["chunks"]),
        "embedding_tokens": index["embedding_tokens"],
        "answer_kept": sum(r["kept"] for r in rows) / n,
        "passage_hit@1": sum(r["passage_rank"] == 1 for r in rows) / n,
        f"passage_hit@{k}": sum(r["passage_rank"] is not None for r in rows) / n,
        "passage_mrr": sum(1 / r["passage_rank"] for r in rows if r["passage_rank"]) / n,
        f"page_hit@{k}": sum(r["page_rank"] is not None for r in rows) / n,
        "questions": rows,
    }


def compare(directory: Path, questions_path: Path, k: int, min_score: float, variants: list[str], label: str) -> Path:
    pages = load_pages(directory)
    questions = [q for q in json.loads(questions_path.read_text())["questions"] if q.get("answerable", True)]
    embedder, count_tokens = get_embedder(), get_token_counter()
    query_vectors = {q["id"]: embedder.embed_query(q["question"]) for q in questions}
    results = {}
    for variant in variants:
        result = score(build_index(pages, variant, embedder, count_tokens), questions, query_vectors, k, min_score)
        results[variant] = result
        summary = {key: (round(v, 3) if isinstance(v, float) else v) for key, v in result.items() if key != "questions"}
        print(variant, json.dumps(summary))
    meta = json.loads((directory / "meta.json").read_text())
    report = {
        "kind": "web-extraction",
        "label": label,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": {**meta, "urls": [p["url"] for p in pages]},
        "questions_file": str(questions_path.name),
        "embedding_model": embedder.model,
        "k": k,
        "min_score": min_score,
        "results": results,
    }
    out = EVAL_DIR / "reports" / f"{datetime.now():%Y%m%d-%H%M%S}-{label}-web-extraction.json"
    out.write_text(json.dumps(report, indent=2))
    print(f"report: {out}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("url")
    s.add_argument("--max-pages", type=int, default=40)
    s.add_argument("--delay", type=float, default=1.0)
    s.add_argument("--out", required=True)
    t = sub.add_parser("texts")
    t.add_argument("dir")
    c = sub.add_parser("compare")
    c.add_argument("dir")
    c.add_argument("--questions", default=str(EVAL_DIR / "questions_web.json"))
    c.add_argument("--k", type=int, default=app_config.RETRIEVAL_TOP_K)
    c.add_argument("--min-score", type=float, default=app_config.RETRIEVAL_MIN_SCORE)
    c.add_argument("--variants", default=",".join(VARIANTS))
    c.add_argument("--label", default="handbook")
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot(args.url, args.max_pages, Path(args.out), args.delay)
    elif args.command == "texts":
        write_texts(Path(args.dir))
    else:
        compare(Path(args.dir), Path(args.questions), args.k, args.min_score, args.variants.split(","), args.label)


if __name__ == "__main__":
    main()
