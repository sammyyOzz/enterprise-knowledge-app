# Enterprise Knowledge App

[![CI](https://github.com/sammyyOzz/enterprise-knowledge-app/actions/workflows/ci.yml/badge.svg)](https://github.com/sammyyOzz/enterprise-knowledge-app/actions/workflows/ci.yml)

Ask questions about your company's documents and get answers that cite the passage they came
from, or a plain "the documents don't say" when they don't. Upload PDFs, Word files, Markdown,
text and CSVs, or connect web pages and whole site sections, Google Drive, Notion and Confluence,
which are kept in sync. Each answer links to its sources.

The focus of the project is **measuring whether the answers can be trusted**, not just producing
them. Every retrieval and prompt change was scored on a gold question set and confirmed on a
held-out set written blind to the system. Changes that did not hold up were reverted, and the
record of what was tried is kept in [the evaluation write-up](apps/api/eval/README.md).

## Results

Measured on a 9-document demo corpus, at temperature 0, graded by an LLM judge (gpt-4.1):

| | Baseline | Current |
|---|---|---|
| Correct answers, tuning set (41 answerable) | 0.90 | **0.95** |
| Correct answers, held-out set (32 answerable) | 0.91 | **0.97** |
| Answers fully supported by the cited sources | 1.00 | 1.00 |
| Unanswerable questions declined (15) | 15/15 | 15/15 |
| Answerable questions wrongly refused | 2 | 0 |

- **The held-out set** was written by a separate agent that saw only the documents, never the
  code, prompts or results, and it was never used to choose a setting.
- **The judge was checked twice:** against RAGAS, and by re-grading every answer with a model
  from another family (gemini-2.5-flash). They agree on 71 of 73 correctness verdicts; in both
  disagreements gpt-4.1 was the stricter judge.
- **What did not work is recorded too**, e.g. hybrid search beat vector search only while the
  evaluation workspace held unrelated documents; on a clean corpus it lost, so it was reverted.

On a real website (40 pages of the public GitLab Handbook, synced through the web connector, 30
questions written by a separate agent): 21 of 24 answerable questions correct, every answer
supported by its sources, and 6 of 6 unanswerable questions declined
([details](apps/api/eval/README.md#web-sources-a-real-site)).

The full write-up: [apps/api/eval/README.md](apps/api/eval/README.md), with the step-by-step
history, every report, known failures and caveats.

## How it works

```
 Next.js client ──► FastAPI ──► Postgres + pgvector  (documents, versions, chunks, chats, sources)
                       │
                       ├──► MinIO (original files)
                       └──► Redis ──► Celery worker: sync sources ► parse ► chunk ► embed
                                      │      └──► renderer (headless Chrome, isolated network)
                                      Celery beat: scheduled syncs, fail stuck jobs, purge old sessions
```

**Ingestion.** An upload is validated, hashed and de-duplicated: identical content is not stored
twice, and a changed file becomes a new version of the same document. A Celery worker parses it
(PDF, DOCX, Markdown, text, CSV), splits it into heading-aware chunks (CSV files 5 rows at a
time), and embeds each chunk together with its document name and section path. The client shows
live progress. A failed version can be retried, and a scheduled task marks jobs whose worker
died as failed, so nothing stays "processing" forever.

**Connected sources.** A source is a web page or site section, a Google Drive folder or file, a
Notion page or database, or a Confluence space or page tree. A sync reads every item and passes it
through the same upload path, so an unchanged page costs nothing and a changed one becomes a new
version. Web pages are reduced to their main content with headings and tables kept (the setting
was chosen by measuring retrieval, see the eval write-up); pages built by JavaScript are loaded
in a Puppeteer service. Google Docs, Sheets and Slides are exported as DOCX, CSV and PDF. Syncs
can repeat daily or weekly, items that fail are listed with the reason, and citations link back to
the original page.

Fetching user-supplied URLs is a classic way to make a server read its own internal services
(SSRF), so every URL and redirect must resolve to a public address, the headless browser checks
every request a page makes, and it runs on a Docker network with no route to the database or
storage. Credentials for Notion and Confluence stay in server settings and are only ever sent to
their own hosts.

**Answering** (streamed to the client over server-sent events):
1. A follow-up question is rewritten into a standalone one using the conversation.
2. Vector search finds the closest chunks; anything below a similarity floor is dropped.
3. A follow-up check asks whether the results name something still to look up (for example a
   job title whose phone extension is in another document) and runs up to two extra searches.
4. The model answers only from the numbered sources and cites them; if they don't answer the
   question, it says so. Sources are marked as untrusted text, and the model is told never to
   follow instructions inside them; each source is escaped so it cannot break out of its tag.

**Stack:** FastAPI, SQLAlchemy, Alembic, Postgres with pgvector, Celery and Redis, MinIO,
Next.js and React, OpenAI (gpt-4.1, text-embedding-3-small), trafilatura, Puppeteer, Docker Compose.

## Run locally

Requires Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp env.example .env   # add an OpenAI key, and set the Postgres and MinIO credentials
make run              # builds and starts every service
```

In a second terminal, once the services are up:

```bash
make migrate-to-head                                   # create the database schema
docker compose exec api python -m api.scripts.seed     # development admin user and workspaces
```

Sign in at http://localhost:3000 as `admin@example.com`, with the password from
`SEED_ADMIN_PASSWORD` (default `password`, for local use only). The API docs are at
http://localhost:8000/docs. Stop everything with `make stop`.

Web sources work out of the box. Google Drive folders, Notion and Confluence need credentials in
`.env`; see the "Connected sources" block in `env.example`. Without them, only single Google Docs,
Sheets and Slides shared as "anyone with the link" can be added.

The app itself only calls OpenAI (plus the sites and services you connect). The settings also expect `GROQ_API_KEY` and `GOOGLE_API_KEY`
to be set; `GOOGLE_API_KEY` is used only by the Gemini judge in the evaluation.

To run it on a server with HTTPS, see [deploy/README.md](deploy/README.md). There, sign-up is
open, with daily limits on questions, uploads and syncs per account and for all accounts
together, to keep the OpenAI bill bounded.

## Tests and evaluation

```bash
make test   # 170+ unit tests; offline: no services or real API keys (a .env from env.example is enough)
```

CI runs these, plus the client's lint, type check and production build, on every push and pull
request. Evaluation runs call the models and cost money, so they are run by hand; see
[the evaluation README](apps/api/eval/README.md#workflow) for the commands.

## Repository layout

| Path | What is there |
|---|---|
| `apps/api/src/api/` | FastAPI app: `routers/`, `services/`, `sources/` (connectors), `parsers/`, `chunking/`, `retrieval/`, `rag/`, `tasks/` (Celery) |
| `apps/api/src/api/evaluation/` | Evaluation CLI: retrieval metrics, LLM judge, RAGAS, re-grading |
| `apps/api/eval/` | Demo documents, question sets, every evaluation report, and the write-up |
| `apps/api/tests/` | Unit tests |
| `apps/client/` | Next.js client: upload and track documents, connect sources, chat with citations |
| `apps/renderer/` | Puppeteer service that renders JavaScript-built pages for the web connector |

## License

[Apache 2.0](LICENSE). The repository started from the starter template of the
[End-to-End AI Engineering Bootcamp](https://maven.com/swirl-ai/end-to-end-ai-engineering).
