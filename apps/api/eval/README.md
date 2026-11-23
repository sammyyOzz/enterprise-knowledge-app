# Evaluation

Numbers for retrieval and answer quality, so every change (hybrid search, reranking, chunk sizes,
prompts) is measured instead of guessed.

## What is here

| Path | Purpose |
|---|---|
| `demo_docs/` | 9 sample documents for a fictional company (PDF, DOCX, Markdown, TXT, CSV). Includes 2025 and 2026 leave policies for the comparison demo. |
| `generate_demo_docs.py` | Regenerates `demo_docs/` (deterministic). It is the source of truth for the facts. |
| `questions.json` | 48 gold questions: 36 answerable single-document lookups (a third are deliberately worded unlike the text), 5 needing two documents, 7 the documents cannot answer. |
| `upload_demo_docs.py` | Uploads the pack through the real API and waits until it is indexed. |
| `reports/` | Output of every evaluation run (JSON). Commit the baseline. |

## Workflow

Run from the repo root, on your machine (not in a container). The evaluation code uses your `.env`
values, with the database pointed at the published port:

```bash
set -a; source .env; set +a
export DATABASE_URL=postgresql+psycopg://knowledge_user:knowledge_pass@localhost:5432/knowledge_db
```

1. **Load the pack** (the stack must be running):
   ```bash
   uv run --package api python apps/api/eval/upload_demo_docs.py --email admin@example.com --password '<seed password>'
   ```
   It prints your workspace ID.

2. **Baseline retrieval** (one embedding call per question, costs almost nothing):
   ```bash
   uv run --package api python -m api.evaluation.run retrieval --workspace <id> --label baseline
   ```

3. **Set the refusal cutoff.** The report ends with a sweep of similarity cutoffs and a
   recommended `RETRIEVAL_MIN_SCORE`: the value that keeps most answerable questions while
   rejecting the unanswerable ones. Put it in your config.

4. **Answer quality** (calls the LLM for each question plus a judge call; a few cents):
   ```bash
   uv run --package api python -m api.evaluation.run answers --workspace <id> --label baseline
   ```

5. **After any change**, run both again with a new `--label` and compare:
   ```bash
   uv run --package api python -m api.evaluation.run compare eval/reports/<before>.json eval/reports/<after>.json
   ```

New retrieval strategies are added to the `RETRIEVERS` dict in `src/api/evaluation/run.py` and
selected with `--mode`, so each is scored on the same questions.

## Reading the numbers

- **hit@k**: share of questions whose expected passage is in the top k results. **hit@1** and
  **MRR** matter most: they measure whether the *best* chunk comes first, which is what the
  answer model sees. hit@10 saturates on a corpus this small.
- **correct / faithful** (answers): correct = matches the reference answer; faithful = every
  claim is supported by the cited passages. Faithful below correct means the model is adding
  unsupported detail.
- **wrongly refused / correctly refused**: the trade-off the cutoff controls.

## Caveats, honestly

- The corpus is small (about 60 chunks), so it is an easy test. It catches regressions and
  separates methods on hit@1/MRR, but absolute numbers will look better than on a real
  document set. Add distractor documents, or your own non-confidential ones, to make it harder.
- The LLM judge is imperfect and favours its own model family. Read the "To review" list the
  command prints rather than trusting the percentages alone, and use `--judge-model` to grade
  with a different model than the one answering.
- Single runs vary a little (the model is not deterministic). Look for changes bigger than a
  question or two.
- Questions are matched by phrases that must appear in a chunk of the expected document. If you
  change the parsers or chunking, `pytest apps/api/tests/test_evaluation.py` tells you whether
  every gold phrase still lands inside one chunk.

## RAGAS as a second opinion

`answers` grades with our own judge prompt. To check it against an established framework, score the
same saved report with RAGAS (faithfulness, answer relevancy, context precision, context recall):

```bash
uv add --package api --dev "ragas==0.4.3" "langchain-community<0.4"   # dev only: not in the Docker image
uv run --package api python -m api.evaluation.run answers --workspace <id> --label baseline   # saves the passages RAGAS needs
uv run --package api python -m api.evaluation.run ragas eval/reports/<...>-baseline-answers.json --judge-model <model>
```

- It scores a **saved** report, so you can re-score with another judge without re-running the pipeline.
- It prints how often RAGAS and our judge agree on "is this answer faithful?" and lists the
  disagreements. Read those: each one is a case where one judge is wrong.
- Refusals are not scored for faithfulness (a refusal makes no claims, so the score is arbitrary).
  Our refusal metrics cover them.
- Use a judge model that did **not** write the answers, to limit self-preference bias.
- The judge settings default to `max_tokens=4096`. If your model rejects that parameter (some
  reasoning models want `max_completion_tokens`), the report says so; pass
  `--judge-setting max_tokens=none --judge-setting max_completion_tokens=4096`.
- Cost: roughly a dozen small judge calls per answerable question (faithfulness 2, answer
  relevancy 3 plus embeddings, context precision 1 per passage, recall 1).
- ragas 0.4 changed its API twice in two years, so it is pinned. `tests/test_ragas_scorer.py`
  checks that the metrics still accept the inputs we pass.

## Experiments: changing retrieval, measured

Always change one thing at a time, and run the retrieval report for each so the numbers can be compared.

```bash
# 0. baseline BEFORE changing anything (also run `answers` and `ragas` on it)
python -m api.evaluation.run retrieval --workspace <id> --label baseline

# A. put the document name into what gets embedded, then re-embed what is already stored
python -m api.scripts.reembed --dry-run          # token count first
python -m api.scripts.reembed
python -m api.evaluation.run retrieval --workspace <id> --label contextual

# B. add keyword search next to the vectors (no re-embedding or migration needed)
python -m api.evaluation.run retrieval --workspace <id> --label contextual-hybrid --mode hybrid

python -m api.evaluation.run compare eval/reports/<baseline>.json eval/reports/<contextual-hybrid>.json
```

`reembed` runs inside the `api` container (`docker compose exec api python -m api.scripts.reembed`) or on
your machine with the same environment as the evaluation commands. When a change wins, set
`RETRIEVAL_MODE=hybrid` for the app. New uploads already embed with the document name.

Metric definitions changed in dataset v2: hit@k now counts only questions that can be fully
answered within k results (a question needing two documents cannot be a hit at k=1), so re-run your
baseline instead of comparing with older reports. The refusal-cutoff recommendation is also
different: it is the highest cutoff that still answers 95% of answerable questions.