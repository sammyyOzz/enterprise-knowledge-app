# Evaluation

Numbers for retrieval and answer quality, so every change (hybrid search, reranking, chunk sizes,
prompts) is measured instead of guessed.

## What is here

| Path | Purpose |
|---|---|
| `demo_docs/` | 9 sample documents for a fictional company (PDF, DOCX, Markdown, TXT, CSV). Includes 2025 and 2026 leave policies for the comparison demo. |
| `generate_demo_docs.py` | Regenerates `demo_docs/` (deterministic). It is the source of truth for the facts. |
| `questions.json` | Tuning set: 48 gold questions. 36 answerable single-document lookups (a third are deliberately worded unlike the text), 5 needing two documents, 7 the documents cannot answer. |
| `questions_heldout.json` | Held-out set: 40 questions written blind to the system (24 single-document, 8 multi-document, 8 unanswerable). Report on it; never tune on it. |
| `questions_web.json` | Web set: 30 questions about 40 pages of the public GitLab Handbook (finance), for the web connector (24 answerable, 6 unanswerable). |
| `retrieval_variants.py` | Compares retrieval variants (with and without the document name, plain and weighted hybrid) on either set. |
| `csv_chunking_variants.py` | Compares how many CSV rows go into one chunk, in memory (no re-upload). |
| `upload_demo_docs.py` | Uploads the pack through the real API and waits until it is indexed. |
| `reports/` | Output of every evaluation run (JSON). Commit the baseline. |

## Results

All numbers below come from workspaces that hold only the 9 demo documents, at temperature 0:
`Evaluation` (the app's current embeddings) and `Evaluation (baseline)` (the same pack embedded
the original way, without document names). There are two question sets:

- **Tuning set** (`questions.json`, 48 questions): settings were chosen on it.
- **Held-out set** (`questions_heldout.json`, 40 questions): written by a separate agent that saw
  only the documents and the dataset format, never the system's code, prompts or results. It was
  never used to choose a setting.

- **Baseline** (where the project started): vector search over section path + chunk text, a 0.3
  similarity cutoff, one retrieval pass.
- **Current configuration:** vector search with the document name also embedded in each chunk, a
  0.2 cutoff, a follow-up retrieval hop, and CSV files chunked 5 rows at a time (was 20).

| | Baseline | Current |
|---|---|---|
| Tuning: correct (41 answerable) | 0.90 (37/41) | **0.95** (39/41) |
| Held-out: correct (32 answerable) | 0.91 (29/32) | **0.97** (31/32) |
| Faithful (both sets) | 1.00 | 1.00 |
| Unanswerable declined | 7/7, 8/8 | 7/7, 8/8 |
| Wrongly refused | 1/41, 1/32 | 0, 0 |
| Retrieval MRR (tuning / held-out) | 0.92 / 0.89 | 0.98 / 0.91 |
| Mean latency (tuning) | 1.4 s | 2.6 s |
| Prompt tokens per question (tuning) | ~0.6k | ~1.4k |

Reports: baseline answers ([tuning](reports/20261210-141103-tuning-baseline-answers.json),
[held-out](reports/20261210-141043-heldout-baseline-answers.json)) and retrieval
([tuning](reports/20261210-140858-tuning-baseline-retrieval.json),
[held-out](reports/20261210-140853-heldout-baseline-retrieval.json)); current answers
([tuning](reports/20261210-152408-tuning-csv5-oldprompt-answers.json),
[held-out](reports/20261211-100040-heldout-csv5-rejudged-answers.json)) and retrieval
([tuning](reports/20261210-151705-tuning-csv5-retrieval.json),
[held-out](reports/20261210-151702-heldout-csv5-retrieval.json)). The held-out answers report is
the saved run re-graded for h24 only, after its reference answer was corrected (held-out v2, see
step 15 below); the baseline's h24 answer is correct under both versions.

The current configuration gains 2 questions on the tuning set (q30, q34) and 2 on the held-out
set (h14, h31), and stops wrongly refusing. The held-out score is as good as the tuning score, so
the configuration was not simply fitted to its own test. Held-out retrieval MRR is flat
(0.92 → 0.91 with the CSV change); the answer gain there comes from the follow-up hop and
smaller CSV chunks putting the right rows in front of the model. The cost is about 1 s and
more than twice the prompt tokens per question, mostly from the follow-up check. Latency was measured with
several eval runs in parallel; compare it between columns, not with production.

### What each choice is worth (clean workspace, both sets)

**Retrieval** ([tuning](reports/20261210-132024-tuning-variants.json),
[held-out](reports/20261210-132054-heldout-variants.json); reproduce with
`retrieval_variants.py`):

| Variant | Tuning MRR | Held-out MRR | Verdict |
|---|---|---|---|
| Vector, section path + text (baseline) | 0.92 | 0.89 | baseline |
| **Vector, document name embedded** | **0.96** | **0.92** | **kept**: better on both sets |
| Hybrid (vector + keyword), plain RRF | 0.90 | 0.87 | rejected |
| Hybrid, weighted RRF (vector ×3, k=20) | 0.94 | 0.89 | rejected: beats plain RRF, not vector. It does rank exact codes better (held-out keyword hit@1 1.00 vs 0.75), so it stays available for corpora full of codes and names. |

**Answers** (correct, answerable questions; every row below the baseline embeds the document name):

| Configuration | Tuning | Held-out | Verdict |
|---|---|---|---|
| Baseline: no document name, vector, cutoff 0.3 | 0.90 | 0.91 | baseline ([t](reports/20261210-141103-tuning-baseline-answers.json), [h](reports/20261210-141043-heldout-baseline-answers.json)) |
| Document name embedded, vector, cutoff 0.3 | 0.90 | 0.88 | within one question of baseline: the retrieval gain barely shows in answers ([t](reports/20261210-132332-tuning-vector-030-answers.json), [h](reports/20261210-132637-heldout-vector-030-answers.json)) |
| Hybrid, cutoff 0.3 | 0.90 | 0.91 | ([t](reports/20261210-132336-tuning-hybrid-030-answers.json), [h](reports/20261210-132636-heldout-hybrid-030-answers.json)) |
| **Vector, cutoff 0.2** | **0.93** | **0.94** | **kept**: no wrong refusals on either set ([t](reports/20261210-132338-tuning-vector-020-answers.json), [h](reports/20261210-132638-heldout-vector-020-answers.json)) |
| Hybrid, cutoff 0.2 | 0.90 | 0.94 | ([t](reports/20261210-132339-tuning-hybrid-020-answers.json), [h](reports/20261210-132636-heldout-hybrid-020-answers.json)) |
| **Vector, cutoff 0.2, follow-up hop** | **0.95** | **0.94** | **kept**: fixes q34, neutral on held-out, +0.9 s ([t](reports/20261210-132425-tuning-vector-020-followup-answers.json), [h](reports/20261210-132719-heldout-vector-020-followup-answers.json)) |
| Hybrid, cutoff 0.2, follow-up hop | 0.93 | 0.94 | ([t](reports/20261210-132431-tuning-hybrid-020-followup-answers.json), [h](reports/20261210-132719-heldout-hybrid-020-followup-answers.json)) |
| Previous row (vector) plus a prompt rule to keep conditions and figures | 0.95 | 0.94 | **removed**: identical results without it |
| **Vector, cutoff 0.2, follow-up hop, CSV 5 rows per chunk** | **0.95** | **0.97** | **kept**: fixes h31 ([t](reports/20261210-152408-tuning-csv5-oldprompt-answers.json), [h](reports/20261211-100040-heldout-csv5-rejudged-answers.json)) |
| Previous row plus a fixed refusal sentence | 0.93 | 0.94 | **rejected**: h21 and q38 regress ([t](reports/20261210-152010-tuning-csv5-refusal-answers.json), [h](reports/20261210-151942-heldout-csv5-refusal-answers.json)) |
| Same, with the sentence required only as a format, not as a rule | 0.95 | 0.94 | **rejected**: h21 still regresses ([t](reports/20261210-152833-tuning-csv5-refusal-format-answers.json), [h](reports/20261210-152807-heldout-csv5-refusal-format-answers.json)) |

Every configuration declined all unanswerable questions, and faithfulness stayed at 0.97–1.00.
Held-out scores in this table use the v1 reference for h24, except the kept CSV row; the
correction changes no other row, because every other run named the department.

**CSV rows per chunk** ([tuning](reports/20261210-151255-tuning-csv-chunking.json),
[held-out](reports/20261210-151330-heldout-csv-chunking.json); reproduce with
`csv_chunking_variants.py`). Chosen on the tuning set; the held-out set was only checked at the
old and the chosen size:

| Rows per chunk | Chunks | Tuning MRR | Tuning CSV MRR | Held-out MRR |
|---|---|---|---|---|
| 20 (old) | 61 | 0.96 | 0.85 | 0.92 |
| 10 | 63 | 0.96 | 0.87 | |
| **5** | **66** | **0.98** | **1.00** | **0.91** |
| 3 | 69 | 0.98 | 1.00 | |
| 1 | 86 | 0.98 | 1.00 | |

5 is the largest size that reaches the best score, so it adds the fewest chunks.

### How we got here

The project did not reach this configuration in a straight line. Steps 1–10 were measured in a
workspace that, it turned out, also held about ten unrelated uploads, on the tuning set only.
Those reports were discarded (they contained text from private documents), so those steps have
no links; the right-hand column is what the clean re-measurement showed.

| # | What we tried | What it seemed to show then | On the clean re-measurement |
|---|---|---|---|
| 1 | Baseline: vector search, cutoff 0.3 | hit@1 0.75, correct 0.88 | Re-measured: correct 0.90 tuning, 0.91 held-out |
| 2 | Embed the document name with each chunk | hit@1 0.75 → 0.83 | **Held up** for retrieval (MRR 0.92 → 0.96, held-out 0.89 → 0.92); in answers it is within one question |
| 3 | Hybrid search (vector + keyword), plain RRF; cutoff raised to 0.325 | correct 0.85 → 0.78, 12% of answerable questions refused. Diagnosed: keyword matches on common words outranked the best vector hit | **Held up**: plain RRF is the worst retrieval variant |
| 4 | Weighted RRF, chosen from a 61-setting sweep | best retrieval so far (MRR 0.93); made the default | **Did not hold up**: loses to plain vector search on both sets. Default reverted to vector |
| 5 | Cutoff 0.3 → 0.2 | correct 0.85 → 0.93, no wrong refusals | **Held up** on both sets |
| 6 | Evaluate at temperature 0 | the same prompt had scored 0.95 then 0.93; at temperature 0, repeat runs matched exactly | Method change, used for every run since |
| 7 | Prompt rule: keep the conditions and figures a source attaches to an answer | +1 question; a stronger variant made things worse and was reverted | **Did not hold up**: no change on either set. Removed |
| 8 | Dataset v3: q23's reference answer trimmed to what the question asks | correct +1 question | A fix to the test, not the model |
| 9 | Follow-up retrieval hop | fixed q34 (a fact found only by searching for a title named in the first results) | **Held up** on tuning; neutral on held-out, where its searches hit the CSV chunking problem (see Known failures) |
| 10 | Run the follow-up check on gpt-4.1-mini | searched on 22/48 questions instead of 2, slower overall, lost a question | Rejected; not re-run |
| 11 | Write a held-out set, blind to the system | hybrid did worse than vector on it; the refusal check miscounted; the eval workspace held unrelated documents | Led to steps 12–13 |
| 12 | Clean `Evaluation` workspace, judged refusals, re-measure everything | | The tables above |
| 13 | `Evaluation (baseline)` workspace, re-embedded without document names (`reembed --no-document-name`) | | The baseline column above |
| 14 | CSV chunks of 5 rows instead of 20 (sweep on tuning) | tuning CSV MRR 0.85 → 1.00 | **Held up**: fixes h31 on held-out; tuning answers unchanged |
| 15 | Held-out v2: h24's reference no longer requires the department, which the question does not ask for | the step-14 answer ("Payroll Specialist in the Nairobi office") was marked wrong only for that | Re-graded from the saved report (`rejudge`, one judge call) instead of a new run. A fix to the test, as in step 8 |
| 16 | Make every "not in the documents" answer start with a fixed sentence, so the app's refusal flag is exact | | **Rejected**: the model began a correct "No" (h21, Boxing Day in Nairobi) with the refusal sentence, and on tuning dropped half of q38. The flag only affects a UI label, which already behaves well |
| 17 | Strip numbers copied from the sources out of follow-up queries, unless the question contains them | in the hybrid run, q34 searched for "Finance Director extension 4100", the Finance Helpdesk's number | Done in code, not the prompt, so nothing else moves: replayed over all 25 follow-up queries in the saved reports, it changes only that one, and with 5-row CSV chunks the right row ranks first either way. A safeguard, not a score change |
| 18 | Re-grade the current answers with a judge from another family (gemini-2.5-flash) | | Agrees on 71/73 correctness, all faithfulness and all refusal verdicts. The two disagreements (q15, q37) are gpt-4.1 being stricter, so no sign of self-preference. See Judge reliability |

### What we learned

- **Measure on a clean corpus.** The first rounds of experiments ran in a workspace that also held
  unrelated uploads. There, weighted hybrid search looked like a clear win over vector search;
  on the demo pack alone it loses on both question sets. Those reports were discarded, and the
  seed script now creates a dedicated `Evaluation` workspace.
- **Validate on questions you did not tune on.** The hybrid weights were chosen from a sweep on
  the tuning questions. The held-out set is what showed the choice did not generalise.
- **Plain RRF buries the best match.** Keyword search matches common words such as "2026" and
  "policy", so many chunks appear in both result lists. In plain RRF a chunk ranked low in both
  lists outscores one ranked first by vector search alone. Weighting the vector list helps, but
  on this corpus vector search alone is still better.
- **No similarity cutoff separates answerable from unanswerable questions.** Some answerable
  questions have their correct chunk at a similarity of 0.20 (short questions, CSV rows), while
  unanswerable ones score up to 0.53. The cutoff only removes clear noise; the model decides when to
  refuse, and it declined every unanswerable question at 0.2.
- **Score refusals by meaning, not by format.** The app flags an answer as a refusal when it cites
  nothing. A correct "the documents don't give the rate; mileage claims use Form EX-22 [1]" cites a
  source, so on the held-out set that check reported 7/8 for answers that were all correct
  refusals. The judge now decides whether an unanswerable question was declined; the app's flag
  is still reported as `flagged_by_app`.
- **Fix the test when the test is wrong, and say so.** q23 asked what the *company* contributes to
  the pension, but its reference answer also expected the employee's 8%; tuning v3 trimmed it.
  h24's reference expected a department the question never asked for; held-out v2 trimmed it.
  Both changes are recorded in the question files, and re-grading a saved report (`rejudge`)
  makes such a fix cost one judge call, not a new run.
- **Chunk structured data by what a question needs.** A 20-row CSV chunk blends many people or
  dates into one vector, so a question about one row scored it below prose. 5-row chunks put the
  right rows first for every CSV question on tuning and fixed h31 on held-out, for 5 more chunks.
- **Don't make the model's wording carry an app signal.** Requiring a fixed refusal sentence made
  the model use it in front of correct "No" answers. A side channel the model must remember
  costs accuracy; a judged metric (`correctly_refused`) measures refusals without that.
- **Make runs repeatable before comparing small changes.** Without a fixed temperature, the same
  configuration moved by one or two questions between runs. At temperature 0, repeated runs gave
  identical verdicts.
- **A cheaper model is not always cheaper.** Running the follow-up check on gpt-4.1-mini made it
  search on 22 of 48 questions instead of 2, mostly by restating the answer as a query. The extra
  chunks cost a question and more time than the smaller model saved (measured on the earlier
  workspace).

### Judge reliability

The answers are graded by an LLM judge (gpt-4.1), the same model family as the answering model,
so the judge is itself checked twice.

**A judge from another family.** The current configuration's answers were re-graded by
gemini-2.5-flash (thinking off, temperature 0), from the saved reports
([tuning](reports/20261212-004904-tuning-gemini-judge-answers.json),
[held-out](reports/20261212-005130-heldout-gemini-judge-answers.json); about $0.02):

| | Tuning | Held-out |
|---|---|---|
| Correct / incorrect, same verdict | 39/41 | 32/32 |
| Faithful / unfaithful, same verdict | 48/48 | 40/40 |
| Unanswerable declined, same verdict | 7/7 | 8/8 |

The two disagreements are q15 and q37, the two known tuning failures, and in both gpt-4.1 is
the stricter judge: Gemini accepts q15 without the 3-month eligibility rule the reference
requires, and accepts q37's 14-day total (sick plus wellbeing days), which is arguably
defensible. So the gpt-4.1 judge does not favour answers from its own family here, and the
headline scores are the conservative reading. The h30 failure is confirmed by both judges.

**RAGAS**, judged by gpt-5-mini (another OpenAI model, so a different method rather than a
different family). On the configuration before the CSV change it agrees with our judge on the
faithful/unfaithful call for 41/41 tuning answers
and 31/32 held-out answers ([tuning](reports/20261210-134858-tuning-ragas-ragas.json),
[held-out](reports/20261210-134628-heldout-ragas-ragas.json)). The one disagreement, h20, is a
RAGAS error: the answer derives "2% of salary" from "the company matches 50% of that additional
contribution" for a 4% extra contribution, and RAGAS treats the computed figure as unsupported. Every disagreement
is listed in the RAGAS report for manual review.

### Known failures

| Question | What goes wrong | Cause |
|---|---|---|
| h30 "Which team approves new software, and who is the manager of that team?" | Names the Security team but not Grace Wanjiru. | The follow-up hop searches for "Security team manager", but the security policy outranks Grace Wanjiru's directory row even in 5-row chunks. Fixing it needs a tuning question of the same kind first, so the fix is not chosen on held-out. |
| q15 "How many days a week can I work from home?" | Says "if you are a hybrid employee" instead of the 3-month eligibility rule. | Prompt changes aimed at it did not help; fixing one question with wording risks tuning to the test. |
| q37 "I'm too ill to work. How many paid days…?" | Adds 2 wellbeing days to the 12 sick days. | Same as q15. |

### Web sources: a real site

The web connector was tested on 40 pages of the public
[GitLab Handbook](https://handbook.gitlab.com/handbook/finance/) finance section (CC BY-SA 4.0), crawled
through the real connector (Puppeteer renderer, robots.txt, 1 s between pages) into its own workspace.
A separate agent wrote [30 questions](questions_web.json) from the pages' full visible text, without
seeing the code, the extraction settings or any results: 24 answerable (from 20 pages; none about the
personal README pages) and 6 that the pages don't answer.

| | Result |
|---|---|
| Correct answers (24 answerable) | **0.88** (21/24) |
| Answers fully supported by the cited sources | 1.00 |
| Unanswerable questions declined (6) | 6/6 |
| Retrieval: answer passage at rank 1 / in top 5 / MRR | 0.71 / 0.92 / 0.78 |
| Prompt tokens per question (answer + follow-up check) | about 2,800 |

Reports: [answers](reports/20261212-090443-web-handbook-answers.json),
[retrieval](reports/20261212-091015-web-handbook-retrieval.json).
The answers report predates a cosmetic rename of the synced documents (e.g. "Yao Chew_s README.md"
became "Yao Chew's README.md"); the retrieval report and the question file use the new names.

**Which HTML-to-text conversion?** Before choosing, one snapshot of the same 40 pages was converted
four ways and searched in memory with the production parser, chunker, embedding text and top-k
(`python -m api.evaluation.web_extraction`, embeddings only, about $0.005;
[report](reports/20261212-094813-handbook-web-extraction.json)):

| Conversion | Chunks | Passage at rank 1 | In top 6 | MRR |
|---|---|---|---|---|
| raw: every visible word, flat text | 130 | 0.54 | 0.96 | 0.70 |
| **recall: main content, borderline blocks kept (chosen)** | 404 | **0.71** | 0.92 | **0.78** |
| balanced: trafilatura default | 404 | 0.71 | 0.92 | 0.78 |
| precision: main content, borderline blocks dropped | 145 | 0.58 | 1.00 | 0.76 |

- The difference here is **structure, not boilerplate.** This site's visible text has little
  navigation in it (raw 45.3k words, extracted 45.7k; its big menu is in the HTML but not the text),
  so the test can't show what stripping menus is worth. What it does show: the "precision" setting
  also throws away every heading, so pages become flat text in big chunks, like "raw". Flat, big
  chunks find the right page about as well but rank the answer first less often, and they lose the
  section path that citations show. "recall" was kept; it and "balanced" behave the same here.
- In-memory search matched the database exactly (the retrieval report gives the same 0.71 / 0.92 /
  0.78), so the comparison measures what production does, and pages loaded through the headless
  browser gave the same result as plain HTTP.
- 24 questions are a small sample (one question is 4 points); top-6 differences of 1–2 questions
  are noise.

**What went wrong:**

| Question | What goes wrong | Cause |
|---|---|---|
| w19 "Is it the mentor or the mentee who should drive the conversations?" | "The sources don't say." | The answer is one row of a 516-token table; that chunk ranks below the page's other sections. The model declined rather than guessed. |
| w20 "Which metrics does GitLab give quarterly guidance on?" | Lists 3 of the 4 metrics. | The list's chunk wasn't retrieved; the answer came from another page that names three of them. |
| w24 "Who should I assign a CUD request to?" | Names the right person; the judge wanted the "file a Finance issue" step too. | Arguably strict grading, since the question asks who. Left as graded. |

Both real misses are table or list passages ranking low, and in both the model stayed faithful
(a partial answer or a refusal, never an invented one).

### Next steps

- **h30-type questions** (find a role in one document, then the person in another): add 2–3 such
  questions to the tuning set, then try hybrid search for follow-up queries only, where exact
  titles matter.
- **Repeated runs.** Report the mean over 3 runs, with the spread, instead of single runs.
- **Big table chunks** (w19): split long Markdown tables into smaller row groups, as CSV files
  already are, and measure on the web set.
- **Make the follow-up hop cheaper.** Let the answering call itself ask for a second search (tool
  use), so the extra call happens only when needed: 1 to 2 questions in 40–48 here.

## Workflow

Run from the repo root, on your machine (not in a container). The evaluation code uses your `.env`
values, with the database pointed at the published port:

```bash
set -a; source .env; set +a
export DATABASE_URL=postgresql+psycopg://knowledge_user:knowledge_pass@localhost:5432/knowledge_db
```

1. **Load the pack** into the `Evaluation` workspace, which holds nothing else (the stack must be
   running; `docker compose exec api python -m api.scripts.seed` prints its ID):
   ```bash
   uv run --package api python apps/api/eval/upload_demo_docs.py --email admin@example.com --password '<seed password>' --workspace <evaluation workspace id>
   ```
   Don't evaluate in a workspace you also use for real uploads: other documents change the numbers.

2. **Baseline retrieval** (one embedding call per question, costs almost nothing):
   ```bash
   uv run --package api python -m api.evaluation.run retrieval --workspace <id> --label baseline
   ```

3. **Check the refusal cutoff.** The report ends with a sweep of similarity cutoffs. On this
   corpus no cutoff separates answerable from unanswerable questions (see [Results](#results)), so
   `RETRIEVAL_MIN_SCORE` is kept low and only removes clear noise; confirm with `answers`.

4. **Answer quality** (calls the LLM for each question plus a judge call; a few cents):
   ```bash
   uv run --package api python -m api.evaluation.run answers --workspace <id> --label baseline
   ```

5. **After any change**, run both again with a new `--label` and compare. Run the held-out set
   too (`--questions apps/api/eval/questions_heldout.json`) before keeping a change:
   ```bash
   uv run --package api python -m api.evaluation.run compare eval/reports/<before>.json eval/reports/<after>.json
   ```

6. **If a reference answer was wrong**, fix it in the question file (bump `version`, note why in
   `description`) and re-grade the saved report instead of running again. Only answers whose
   reference changed are re-judged, one judge call each:
   ```bash
   uv run --package api python -m api.evaluation.run rejudge eval/reports/<answers>.json --questions <file>
   ```

7. **Check the judge** by re-grading every answer in a saved report with a model from another
   family and reading the disagreements it lists (needs `GOOGLE_API_KEY`; retries when rate-limited):
   ```bash
   uv run --package api python -m api.evaluation.run rejudge eval/reports/<answers>.json --questions <file> --all --judge-model gemini:gemini-2.5-flash
   ```

8. **The web set** needs the handbook section synced into its own workspace first (Knowledge base >
   Connect source > Web page or site, `https://handbook.gitlab.com/handbook/finance/`, include linked
   pages, up to 40). Then run `retrieval` and `answers` with `--questions eval/questions_web.json`.
   To compare HTML-to-text conversions without re-syncing:
   ```bash
   uv run --package api python -m api.evaluation.web_extraction snapshot https://handbook.gitlab.com/handbook/finance/ --max-pages 40 --out <dir>
   uv run --package api python -m api.evaluation.web_extraction compare <dir>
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
- The LLM judge is imperfect, and judges can favour their own model family. Read the "To review"
  list the command prints rather than trusting the percentages alone, and cross-check with a
  judge from another family (`rejudge --all --judge-model gemini:<model>`, see
  [Judge reliability](#judge-reliability)). Judges also differ in strictness: on omitted
  conditions, gpt-4.1 is stricter than gemini-2.5-flash.
- With 41 answerable questions, one question is 2.4 points. `answers` runs the answering model and
  the judge at temperature 0 (`--temperature`, `off` for reasoning models that reject it), which
  made repeated runs give identical verdicts. Without it, the same setup moved by a question or
  two between runs.
- The web set depends on a live site. Pages change, so a later crawl may not contain every gold
  phrase; the snapshot used is listed in the extraction report (URLs and fetch time), but the HTML
  is not committed. Phrases ignore Markdown emphasis (`**`, backticks), since they were copied from
  page text.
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

# The original baseline after A: a second workspace with the same pack, embedded without names
python -m api.scripts.reembed --workspace <baseline workspace id> --no-document-name

python -m api.evaluation.run compare eval/reports/<baseline>.json eval/reports/<contextual-hybrid>.json
```

`reembed` runs inside the `api` container (`docker compose exec api python -m api.scripts.reembed`) or on
your machine with the same environment as the evaluation commands. Embedding the document name
won; hybrid did not (see [Results](#results)), so the app defaults to `RETRIEVAL_MODE=vector`. New
uploads already embed with the document name.

Metric definitions changed in dataset v2: hit@k now counts only questions that can be fully
answered within k results (a question needing two documents cannot be a hit at k=1), so re-run your
baseline instead of comparing with older reports. The refusal-cutoff recommendation is also
different: it is the highest cutoff that still answers 95% of answerable questions.