"""
Re-embed chunks that are already stored, without re-parsing or re-chunking.

Use it after changing WHAT gets embedded (for example adding the document name) or switching
embedding models. Safe to re-run; each batch is committed on its own.

    python -m api.scripts.reembed --dry-run              # how much would this cost?
    python -m api.scripts.reembed                        # every workspace
    python -m api.scripts.reembed --workspace <id>
    python -m api.scripts.reembed --workspace <id> --no-document-name   # evaluation baseline only
"""

import argparse
import uuid

from sqlalchemy import select, update

import api.models  # noqa: F401  (registers all models)
from api.chunking import get_token_counter
from api.core.database import SessionLocal
from api.embeddings import build_embedding_text, document_label
from api.embeddings.openai_client import get_embedder
from api.models.chunk import Chunk
from api.models.document import Document
from api.models.document_version import DocumentVersion

PAGE = 500  # chunks loaded and embedded per round


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--workspace", type=uuid.UUID, help="only this workspace")
    parser.add_argument("--dry-run", action="store_true", help="count tokens, change nothing")
    parser.add_argument(
        "--no-document-name",
        action="store_true",
        help="embed section path + text only, as before document names were added. For the "
        "evaluation baseline workspace; requires --workspace. New uploads still embed the name.",
    )
    args = parser.parse_args()
    if args.no_document_name and not args.workspace:
        parser.error("--no-document-name changes retrieval quality; it needs --workspace")

    embedder = get_embedder()
    count_tokens = get_token_counter()
    total_chunks = total_tokens = 0

    with SessionLocal() as db:
        query = (
            select(Chunk.id, Chunk.heading_path, Chunk.content, Document.filename)
            .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Chunk.embedding.is_not(None))
            .order_by(Chunk.id)
        )
        if args.workspace:
            query = query.where(Chunk.workspace_id == args.workspace)

        offset = 0
        while True:
            rows = db.execute(query.limit(PAGE).offset(offset)).all()
            if not rows:
                break
            offset += PAGE
            texts = [
                build_embedding_text(
                    r.heading_path, r.content, None if args.no_document_name else document_label(r.filename)
                )
                for r in rows
            ]
            total_chunks += len(rows)

            if args.dry_run:
                total_tokens += sum(count_tokens(t) for t in texts)
                continue

            for batch in embedder.iter_embeddings(texts):
                db.execute(
                    update(Chunk),
                    [
                        {"id": rows[batch.offset + i].id, "embedding": vector, "embedding_model": embedder.model}
                        for i, vector in enumerate(batch.vectors)
                    ],
                )
                total_tokens += batch.tokens
                db.commit()
            print(f"  {total_chunks} chunks re-embedded", flush=True)

    verb = "would embed" if args.dry_run else "re-embedded"
    print(f"Done: {verb} {total_chunks} chunks (~{total_tokens:,} tokens) with {embedder.model}.")


if __name__ == "__main__":
    main()