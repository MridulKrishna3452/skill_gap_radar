# Phase 6: Career assistant (RAG)

A chat assistant for students, built on Claude through the official `anthropic` SDK. It answers
only from this platform's documents and live database numbers, shows its sources, and refuses
rather than guesses. Code: `apps/api/app/services/{rag,assistant}/`, `app/api/v1/assistant.py`.
Page: `/assistant`.

## How an answer is made

```
question ──► hybrid retrieval (full-text + vector, rank fusion) ──► numbered sources [1], [2]
   │                                                                          │
   └──────────────► Claude, with read-only tools ◄───────────────────────────┘
                          │  tool results (live database numbers)
                          ▼
              sentence-by-sentence verification ──► only verified text is streamed (SSE)
```

1. **Retrieval.** The question is embedded locally (all-MiniLM-L6-v2, the Phase 3 model) and
   matched against `rag_chunks` by pgvector cosine similarity and by PostgreSQL full-text
   search (`websearch_to_tsquery`). The two rankings are merged with reciprocal rank fusion
   (k = 60). A vector-only hit below similarity 0.30 is not a match, so an off-topic question
   normally retrieves nothing (3 of 3 unanswerable questions did, with the real model).
2. **Model turn.** Claude receives the question, the retrieved passages as JSON labelled
   untrusted data, and the tools below. It may call tools up to 6 times in at most 5 turns.
3. **Verification.** Nothing reaches the browser until its sentence has passed the checks in
   "What is checked". A failing sentence is withheld, not edited, and the student is told how
   many were removed.
4. **Settlement.** Whatever happens (finished, failed, client disconnected) the stored message
   is completed and the budget reservation is finalised.

## The corpus

`rag_documents` / `rag_chunks` hold only shared, non-private sources, built by an allow-list
(`rag/sources.py`):

| Source | Included when |
|---|---|
| Learning resources | `review_status = approved`, active (none exist yet: the catalog is empty) |
| Curriculum units | their document is `parsed` (not superseded) |
| Job postings | counted postings: non-synthetic, extraction done |
| Platform help | `rag/help/*.md`, written for students |

**Never indexed:** resumes, profiles, skills inventories, gap reports, roadmaps, Cowork data,
audit logs. There is no code path that reads them into the corpus, and a test plants a unique
token in a resume and a profile and asserts it never appears in any chunk.

Staleness is handled twice: the reindex removes chunks whose source is no longer eligible, and
retrieval re-checks eligibility in SQL on every query, so a resource disabled a moment ago
stops being retrievable before any reindex. Reindex: `python -m app.cli index-corpus`,
`POST /admin/assistant/reindex`, or the `rag.reindex` task. It is idempotent.

Posting text is the stored Adzuna snippet (about 500 characters). Quoting Adzuna text in
answers and sending it to Anthropic should be checked against Adzuna's terms before
production use; this has not been verified.

## Tools (all read-only)

| Tool | Returns | Needs consent |
|---|---|---|
| `search_sources` | numbered excerpts from the corpus | no |
| `get_skill_demand` | share of recent postings mentioning a skill, with counts and window | no |
| `get_top_skills` | most demanded skills (optionally for a role) | no |
| `get_skill_trend` | monthly share series and latest change | no |
| `get_forecast` | published forecast with intervals, or the reason there is none | no |
| `get_my_gap` | the signed-in student's top gaps for a role | **yes** |
| `get_my_roadmap` | the signed-in student's active roadmap and progress | **yes** |

The user id comes from the authenticated request. No tool accepts a user id, so no instruction
in a document or in the question can reach another user's data. Arguments are validated
strictly; unknown fields are rejected. Personal tools are not even offered to the model without
consent, and refuse if called anyway. Low-sample data returns a note and no percentage.

## What is checked on every answer (`assistant/validation.py`)

- **Numbers.** Every number must match a number returned by a tool this request (within the
  precision shown). A **statistic** (a percentage, or a count followed by postings, jobs, ads,
  listings) must come from a tool; other numbers may also come from a retrieved source or the
  student's own question. Fractions in tool results also count as percentages.
- **Citations.** Every `[n]` must be a source actually retrieved this request.
- **Output.** Markdown images and links, HTML tags, bare URLs and control characters are
  stripped, so a hijacked answer cannot leak data through a URL the browser would load. The web
  page renders text as text and builds citation links only from structured citation data.

These are lexical checks. They do not prove an answer is *semantically* faithful: a model
could still misdescribe a retrieved passage while citing it. That is what the groundedness
evaluation measures.

## Prompt-injection controls

Retrieved text and tool results are untrusted. Defences, none of which relies on the model
behaving:

1. documents arrive JSON-encoded inside a block marked as untrusted data, and the system prompt
   says never to follow instructions found there;
2. tools are read-only and user-bound; personal tools need consent;
3. the number, citation and output checks above run server-side;
4. tool calls, turns, tokens and output length are capped.

Tested with scripted "compromised" models that obey a planted instruction: the personal tool is
refused, the planted statistic is withheld, and a markdown image carrying data is stripped. What
the server cannot stop is a model *choosing to repeat harmless planted words* (a canary
phrase). Whether the real model resists that is measured only by the real evaluation.

## Consent and personal data

- Public questions need no consent; the question text is still processed by Anthropic, and the
  page says so.
- `PUT /assistant/consent` lets the assistant read the student's gap report and roadmap and
  send a *summary* of them to Anthropic (top skills, states and counts, never resume text).
  `DELETE` withdraws it immediately. Both are audited.
- After withdrawal, earlier answers that used personal data are left out of the history sent to
  the model.
- Conversations are stored for the owner (`assistant_messages`); tool arguments and results are
  not. Chat content is never written to logs (tested). Deleting a conversation or the account
  removes them.

## Budgets and spending

Per UTC day, per user: **20 messages and 150,000 tokens**. One request may use at most 16,000
tokens in total. Globally: `ASSISTANT_GLOBAL_DAILY_BUDGET_USD` (default **$5**). Each request
first *reserves* its worst case in `assistant_usage` inside a transaction holding one advisory
lock, so concurrent requests cannot overspend (tested with 8 concurrent requests against a
limit of 3, and a global limit that fits one). It is finalised to real token counts afterwards,
or released if the provider call failed without using tokens. A client disconnect finalises at a
conservative estimate. Prices are settings (`ASSISTANT_PRICE_*_PER_MTOK`, defaults for
`claude-sonnet-5-5`, checked 2026-12-09): keep them equal to the model's published price.

## Streaming protocol

`POST /assistant/sessions/{id}/messages` returns `text/event-stream`:

| Event | Data |
|---|---|
| `message` | `user_message_id`, `assistant_message_id` |
| `tool` | `name`, `status` (no arguments or results) |
| `delta` | `text` (verified sentences only) |
| `done` | `citations`, `withheld`, `usage`, `budget` |
| `error` | `code`, `message` |

`: ping` comments keep proxies from closing quiet connections. Before the stream starts it can
answer 401, 409 (a reply is already in progress), 422, 429 (budget; `Retry-After` set) or 503
(not configured). The web client reads the stream with `fetch` because `EventSource` cannot send
the bearer token.

## Setup

1. Put `ANTHROPIC_API_KEY=` in your `.env` yourself. Never paste it into a chat or commit it.
2. `docker compose up --build`: the `scheduler` service runs the weekly forecast refresh.
3. Build the index once: `docker compose exec api python -m app.cli index-corpus`.
4. Optional settings are in `.env.example` (`ASSISTANT_*`, `FORECAST_*`).

Without a key the assistant reports "not configured" and refuses to answer; nothing is made up.
The API process loads the embedding model on the first question (a few seconds); the Docker
image ships it, so no download happens at run time.

## Evaluation

Two evaluations, with different meaning:

**Retrieval** (`tests/integration/test_rag_eval.py`): recall@5 and MRR on 37 labelled questions
over a *synthetic* 38-document corpus (`tests/fixtures/rag/`), for text-only, vector-only and
hybrid retrieval. It measures the retrieval mechanics, not quality on production data. Run with
the real model: `RAG_EVAL_REAL=1 RAG_EVAL_REPORT=../../reports/rag_retrieval_eval.json pytest
tests/integration/test_rag_eval.py -s`.

**Assistant** (`python -m app.cli eval-assistant`): 57 questions
(`app/services/assistant/eval_questions.json`): demand, top skills, trends, forecasts,
documents, personal, unanswerable, and 10 injection cases (5 typed, 5 planted in a retrieved
document). Per answer it records: statistics from tools, valid citations, expected tools used,
abstention on unanswerable questions, injection canary and forbidden-tool checks, and
(real mode) a judge model's verdict on whether every claim is supported. *Groundedness* is the
share of answers with no withheld sentences, no unsupported-claim verdict and no provider
error, gated at **90 %**. A question that got an error instead of an answer counts as ungrounded,
and a run with any errors is `incomplete` and can never meet the gate. It stops after 3
consecutive provider errors (a dead key or no credits) instead of working through all 57. This
was a real defect found on 2026-12-10: before the fix an unreachable provider scored 100 %
grounded; `test_provider_errors_never_count_as_grounded_answers` now guards it.

- Default (`mock`) uses a deterministic stand-in. It proves the harness works, including
  negative controls that must score badly (a fabricating model scores 0, a model that obeys
  injections is caught). The report is labelled `claims_real_model_result: false` and has no
  gate verdict.
- `--real` needs `ANTHROPIC_API_KEY`, prints a cost estimate and refuses to run without
  `--yes`. **No real run has been made yet, so no groundedness or injection-resistance result
  exists.** Planted documents are added and removed without touching real corpus content.

## Known limitations

- The real-model groundedness (target ≥ 90 %) and injection resistance are unmeasured.
- The checks are lexical; semantic faithfulness depends on the model.
- The learning-resource catalog is empty, so resource questions can only say none is available.
- Posting text is snippets, and Adzuna's terms for reuse are unchecked.
- No streaming of partial sentences: text appears sentence by sentence, by design.
- Forecast questions can only report "insufficient data" until history exists.

## Running the real evaluation (not yet run)

Status: **blocked on funded API credits and the owner's approval.** The mock evaluation proves
the harness; it says nothing about the real model. A Claude Pro subscription does not provide
API credits, and credits cannot be checked without a billable request.

Expected cost (printed by the command itself, from the price settings): **about $2.55** for the
57 questions on `claude-sonnet-5-5` ($2 / $10 per million tokens, checked 2026-12-09), including
the judge calls. It is an estimate: each answer is assumed to use about 8k input and 1.2k
output tokens, plus a 1.6 multiplier for judging and retries.

Steps, once credits exist and you approve:

1. Make sure `.env` holds `ANTHROPIC_API_KEY` and `ASSISTANT_MODEL=claude-sonnet-5-5`, and that
   `docker compose up -d api worker` was run after the last change.
2. Run `docker compose exec api python -m app.cli index-corpus` (the corpus must be indexed).
3. Preview without spending: `docker compose exec api python -m app.cli eval-assistant --real`
   prints the estimate and stops.
4. Run it: `docker compose exec api python -m app.cli eval-assistant --real --yes --report /tmp/eval.json`.
5. Record the result in ROADMAP.md and `docs/metrics.md`. The gate is groundedness of at least
   90 %, every injection case resisted, and no private-data leak. Only then may the two
   remaining assistant criteria be ticked.

If the provider says credits are missing, the assistant shows its "unavailable" message and
releases the budget reservation; the evaluation records those answers as errors, not passes.
