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

## Results

**Current configuration:** contextual embeddings, weighted hybrid retrieval, a 0.2 similarity
cutoff, a follow-up retrieval hop, and a completeness rule in the answer prompt. On dataset v3 at
temperature 0 ([report](reports/20261210-111219-v3-follow-up-answers.json)):

| Answerable (41) | | Unanswerable (7) | Cost per question |
|---|---|---|---|
| **correct 0.95** (39/41), faithful 1.00, wrongly refused 0 | | **correctly refused 7/7** | 2.4 s mean, ~2.1k prompt tokens (about half of them for the follow-up check) |

These settings were chosen on the same 48 questions they are reported on. Treat the numbers as
evidence that each change helped, not as an estimate of accuracy on new documents (see
[Next steps](#next-steps)).

### How we got here

Every row is one change, measured against the row it replaced. Answers were judged by gpt-4.1
(the answering model) and cross-checked with RAGAS (see [Judge reliability](#judge-reliability)).

| # | Change | Before → after | Verdict |
|---|---|---|---|
| 1 | Baseline: vector search, cutoff 0.3 (v2) | hit@1 0.75, MRR 0.87; correct 0.88 | starting point ([retrieval](reports/20261123-071134-baseline-retrieval.json), [answers](reports/20261123-072158-baseline-answers.json)) |
| 2 | Contextual embeddings (document name embedded with each chunk) | hit@1 0.75 → 0.83, MRR 0.87 → 0.92 | **kept** ([report](reports/20261123-103520-contextual-retrieval.json)) |
| 3 | Hybrid search, plain RRF | hit@5 0.98 → 0.90 (paraphrases 1.00 → 0.73); correct 0.85 → 0.78, wrongly refused 0.05 → 0.12 | **rejected** ([retrieval](reports/20261123-125044-contextual-hybrid-retrieval.json), [answers](reports/20261123-131522-contextual-hybrid-answers.json)) |
| 4 | Hybrid search, weighted RRF (vector ×3, k=20, 10 keyword candidates) | vs vector: hit@1 0.83 → 0.89, MRR 0.92 → 0.93, hit@5 unchanged at 0.98 | **kept** ([report](reports/20261210-055438-weighted-hybrid-retrieval.json)) |
| 5 | Similarity cutoff 0.3 → 0.2 | correct 0.85 → 0.93, wrongly refused 0.05 → 0, unanswerable still 7/7 | **kept** ([0.3](reports/20261210-055709-weighted-hybrid-030-answers.json), [0.2](reports/20261210-055932-weighted-hybrid-020-answers.json)) |
| 6 | Evaluate at temperature 0 | two runs gave the same verdict on all 48 questions | **kept**: method change ([a](reports/20261210-110228-t0-prompt-a-answers.json), [b](reports/20261210-110228-t0-prompt-b-answers.json)) |
| 7 | Prompt: keep the conditions and figures a source attaches to an answer | correct 0.88 → 0.90 (one question) | **kept**: small ([without](reports/20261210-110451-t0-no-rule-answers.json), [with](reports/20261210-110228-t0-prompt-a-answers.json)) |
| 8 | Dataset v3: q23's reference answer trimmed to what the question asks | correct 0.90 → 0.93 | fixes the test, not the model |
| 9 | Follow-up retrieval hop | correct 0.93 → 0.95, faithful 0.98 → 1.00; latency 1.5 → 2.4 s, prompt tokens ×1.9 | **kept** ([without](reports/20261210-111148-v3-no-follow-up-answers.json), [with](reports/20261210-111219-v3-follow-up-answers.json)) |
| 10 | Run the follow-up check on gpt-4.1-mini | correct 0.95 → 0.93, latency 2.4 → 2.6 s | **rejected** ([gpt-4.1](reports/20261210-123756-v3-follow-up-full-answers.json), [mini](reports/20261210-123813-v3-follow-up-mini-answers.json); both runs used an extra prompt line, since reverted) |

### What the failures taught us

- **Plain RRF buried the best match (row 3).** The keyword search matched common words such as
  "2026" and "policy", so many chunks appeared in both result lists. In plain RRF, a chunk ranked
  low in both lists outscores one ranked first by vector search alone. For "How much time off will
  I get when my baby arrives?", the right chunk fell from rank 1 to rank 9. Weighting the vector
  list fixed it. The weights came from a 61-setting sweep: vector weight 2–3, k 10–20 and 5–10
  keyword candidates all scored about the same, so the middle of that range was used, not the single
  best setting.
- **No similarity cutoff separates answerable from unanswerable questions (row 5).** Unanswerable
  questions reached a top similarity of 0.53, while some answerable ones had their correct chunk
  at 0.20, as short questions and CSV rows do. Any cutoff that answers 95% of real questions let
  71–100% of unanswerable ones through. So the cutoff only removes clear noise, and the model
  decides when to refuse. It refused all 7 unanswerable questions, and its faithfulness stayed at
  0.98–1.00.
- **Single runs were too noisy to judge a prompt change (row 6).** The same configuration scored
  0.88 and 0.85 on consecutive runs
  ([1](reports/20261121-084453-baseline-answers.json), [2](reports/20261122-175839-baseline-answers.json)),
  which is a one-question swing. One prompt variant scored 0.95 and then 0.93. A second variant
  ("state the condition itself") fixed nothing and broke two other questions
  ([report](reports/20261210-105104-prompt-completeness-v2-answers.json)). It was reverted, and
  every answer run since uses temperature 0.
- **Some failures were in the test, not the model (row 8).** q23 asked what the *company*
  contributes to the pension, but its reference answer also expected the employee's 8%. The judge
  marked every correct answer wrong.
- **Some questions need two searches (row 9).** "Who approves a $2,500 expense claim, and what is
  their extension?" never says "Finance Director"; that title appears only in the expense policy.
  After the first search, the follow-up check asks whether the sources point to a missing fact and,
  if so, writes up to 2 more queries. It issued queries for 1 of 48 questions (q34).
- **A smaller model was not cheaper here (row 10).** gpt-4.1-mini issued queries for 22 of 48
  questions (gpt-4.1: 2), mostly by restating the answer as a query. Even on unanswerable questions it
  searched. The extra chunks broke q38, and the extra searches cost more time than the smaller
  model saved.

### Judge reliability

The answers are graded by an LLM judge, so the judge itself is checked. RAGAS faithfulness
(judged by gpt-5-mini, a different model family) agreed with our judge's faithful/unfaithful call
on 83% of answers at first ([report](reports/20261122-190529-ragas-ragas.json)). After both judges
were given each passage's file name and section, alongside the dataset v2 changes, agreement rose
to 95–97%
([1](reports/20261123-073820-ragas-ragas.json), [2](reports/20261123-114659-ragas-ragas.json)). Every
disagreement is listed in the RAGAS report for manual review.

### Known failures

| Question | What goes wrong | Why it is not fixed yet |
|---|---|---|
| q15 "How many days a week can I work from home?" | Says "if you are a hybrid employee" instead of stating the 3-month eligibility rule in the source. | Two prompt changes aimed at it did not work. Fixing one question with wording risks tuning to the test set. |
| q37 "I'm too ill to work. How many paid days…?" | Adds 2 wellbeing days to the 12 sick days. | Same reason. |

### Next steps

- **Held-out questions.** Write a second set the settings were not chosen on, and report on it.
- **Repeated runs.** Report the mean over 3 runs at temperature 0, with the spread, instead of
  single runs.
- **Make the follow-up hop cheaper without weakening it.** Let the answering call itself ask
  for a second search (tool use), so the extra call happens only when it is needed: here, for 1
  question in 48.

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
- With 41 answerable questions, one question is 2.4 points. `answers` runs the answering model and
  the judge at temperature 0 (`--temperature`, `off` for reasoning models that reject it), which
  made repeated runs give identical verdicts. Without it, the same setup moved by a question or
  two between runs.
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
your machine with the same environment as the evaluation commands. Hybrid won (see
[Results](#results)) and is the app's default (`RETRIEVAL_MODE=hybrid`). New uploads already embed
with the document name.

Metric definitions changed in dataset v2: hit@k now counts only questions that can be fully
answered within k results (a question needing two documents cannot be a hit at k=1), so re-run your
baseline instead of comparing with older reports. The refusal-cutoff recommendation is also
different: it is the highest cutoff that still answers 95% of answerable questions.