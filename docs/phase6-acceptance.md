# Phase 6 acceptance audit (2026-12-10)

A requirement-by-requirement check of Phase 6 against the code, the tests and the real
database. A line is **COMPLETE** only when the behaviour exists *and* a named test, run or
measurement shows it. Status words: COMPLETE, INCOMPLETE (needs implementation), BLOCKED
(needs an external dependency or the owner's decision), N/A.

Scope of this audit: the merged Phase 6 (PR #10, `feea4c1`) plus the local, **uncommitted**
stabilisation work described at the end. Nothing here has been pushed or run in CI yet.

## Summary

| Question | Answer |
|---|---|
| Is Phase 6 complete? | **No.** Six mandatory outcomes depend on things outside the code (credits, data, approvals). |
| Engineering implementation | 45 of 45 items complete |
| Automated testing and validation | 8 of 9 items complete (CI on the new local changes not yet run) |
| Real-world outcome validation | 0 of 6 items complete (all blocked) |
| Overall | 53 of 60 items = **88 %**, which is not completion |

Calculation: 45 + 8 + 0 = 53 complete items out of 45 + 9 + 6 = 60. The percentage counts
items equally and is only a progress indicator; the phase gate needs every mandatory outcome.

## A. Engineering implementation (45 of 45 complete)

### Forecasting

| # | Requirement | Status | Evidence |
|---|---|---|---|
| F1 | Seasonal naive baseline | COMPLETE | `test_seasonal_naive_repeats_last_year_or_last_value` |
| F2 | ETS (Holt-Winters) | COMPLETE | `test_ets_and_boosting_follow_an_upward_trend`, `test_all_three_models_are_evaluated_at_the_minimum_history` |
| F3 | Gradient boosting on lag features | COMPLETE | same tests; `test_models_are_deterministic_bounded_and_the_right_length` |
| F4 | Rolling-origin backtest and a separate final holdout | COMPLETE | `test_each_origin_trains_only_on_earlier_months`, `test_changing_the_holdout_cannot_change_model_selection`, `test_a_future_value_cannot_change_an_earlier_forecast` |
| F5 | sMAPE selection, MAE, 80 % intervals | COMPLETE | `test_smape_known_values`, `test_mae_known_value_and_input_checks`, `test_clean_trend_is_published_with_ordered_intervals` |
| F6 | Model name, version and error metrics stored and returned | COMPLETE | `test_published_skip_idempotence_and_change_detection`, `test_api_access_and_errors` |
| F7 | Idempotent, serialised runs | COMPLETE | `test_concurrent_runs_do_not_duplicate`, `test_failed_run_is_recorded_and_does_not_block_the_next` |
| F8 | Publication gates: 18 consecutive months, 30 postings, sMAPE at most 30 %, beats baseline | COMPLETE | `test_error_threshold_blocks_publication`, `test_publication_requires_beating_baseline_on_the_holdout`, `test_a_series_the_baseline_wins_is_not_published`, `test_noise_is_never_published` |
| F9 | Insufficient data is reported honestly; nothing fabricated | COMPLETE | `test_short_history_is_insufficient_data_with_no_forecast`, `test_low_sample_months_are_missing_not_zero`, `test_insufficient_history_publishes_nothing_and_says_so`, `test_synthetic_sources_never_feed_a_forecast` |
| F10 | Scheduled forecast refresh; ingestion not scheduled | COMPLETE | `test_only_the_forecast_refresh_is_scheduled`; beat starts in the Docker image |
| F11 | Forecast API and page: insufficient and published states, intervals, metadata, loading, error, accessibility | COMPLETE | `forecast-workspace.test.tsx`, E2E journey 3, axe at 390/768/1280 px |
| F14 | Ingestion is reliable and repeatable | COMPLETE | code review in `docs/forecasting.md`; runs 2-11 show database-enforced dedupe |

### Retrieval

| # | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Corpus from approved resources, parsed curriculum, counted postings, help pages (allow-list) | COMPLETE | `test_only_approved_current_shared_sources_are_indexed`; dev DB: 395 curriculum units, 2,151 postings, 5 help pages |
| R2 | Chunking, metadata and embeddings complete | COMPLETE | `test_rag_pure.py`; dev DB: 2,560 chunks, 0 without embeddings |
| R3 | Hybrid full-text plus pgvector with rank fusion | COMPLETE | live check on the dev DB; synthetic eval recall@5 1.000, MRR 0.971 |
| R4 | Source permissions applied before ranking | COMPLETE | `test_a_source_stops_being_retrievable_before_the_reindex_runs` (eligibility is in the SQL) |
| R5 | Deleted or changed sources are removed or reindexed | COMPLETE | `test_reindex_is_idempotent_and_tracks_changes` |
| R6 | Citations resolve to retrieved chunks | COMPLETE | `test_answer_streams_tool_numbers_and_citations` |
| R7 | Resumes and private profile data never indexed | COMPLETE | `test_private_user_data_is_never_indexed`; dev DB has only the three shared source types |
| R8 | Irrelevant questions return nothing | COMPLETE | live check ("recipe for chocolate cake": 0 hits); 3 of 3 unanswerable in the eval |

### Assistant

| # | Requirement | Status | Evidence |
|---|---|---|---|
| A1 | Official SDK; model chosen by `ASSISTANT_MODEL` | COMPLETE | `test_assistant_llm.py` (mock transport); both containers report `claude-sonnet-5-5` |
| A2 | SSE streaming | COMPLETE | `test_answer_streams_tool_numbers_and_citations`, E2E journey 3 |
| A3 | Sessions, history, deletion | COMPLETE | `test_conversations_are_private_to_their_owner`, `test_deleting_an_account_removes_its_conversations` |
| A4 | Consent grant and withdrawal | COMPLETE | `test_consent_is_explicit_idempotent_and_revocable`, `test_withdrawing_consent_stops_old_personal_context_being_resent` |
| A5 | Read-only tools; identity set by the server | COMPLETE | `test_personal_tools_work_only_with_consent_and_are_flagged`, `test_a_hijacked_model_cannot_use_tools_it_was_not_given` |
| A6 | Sentence-level numeric verification | COMPLETE | `test_unverifiable_sentences_are_withheld`, `test_assistant_validation.py` |
| A7 | Citation validation; links and images stripped | COMPLETE | `test_markdown_images_and_links_never_reach_the_client` |
| A8 | Provider errors and refusals handled | COMPLETE | `test_a_provider_failure_is_reported_and_costs_nothing`, `test_a_refusal_is_not_shown_as_an_answer` (simulated provider) |
| A9 | Disconnect handling | COMPLETE | `test_a_client_disconnect_still_settles_the_budget_and_the_message` (now deterministic), `test_a_disconnect_before_the_model_call_releases_the_reservation` (new), `test_closing_the_stream_early_settles_too` |
| A10 | Per-user and global budgets, atomic reservation | COMPLETE | `test_concurrent_requests_cannot_overspend_the_message_budget`, `test_the_global_spending_limit_holds_under_concurrency`, `test_budgets_reset_each_utc_day` |
| A11 | No private chat content in logs | COMPLETE | `test_chat_content_is_never_logged` |
| A12 | Spending stays capped when Redis is down | COMPLETE | `test_spending_stays_capped_when_redis_is_down` (new) |
| A13 | The evaluation harness is trustworthy | COMPLETE | `test_assistant_eval.py` (8 tests); a defect found and fixed, see below |

### Learning resources, roadmaps, security, interface

| # | Requirement | Status | Evidence |
|---|---|---|---|
| L1 | Resource validation, HTTPS only, admin only | COMPLETE | `test_resource_input_is_validated_and_admin_only` (new), `test_learning_schema_url_and_consistency_validation` |
| L2 | Approve, reject, edit, disable; edits need re-approval | COMPLETE | `test_a_resource_is_findable_only_while_approved_and_unedited` (new), `test_withdrawn_resources_are_hidden_and_invalid_edits_are_rejected` |
| L3 | Resources are findable by the assistant only when approved and unedited | COMPLETE | same new test, via the real admin API |
| L4 | Prerequisite approval, cycle rejection, admin-controlled direction | COMPLETE | `test_admin_prerequisites_ordering_exclusion_and_resources`, `test_topological_order_rejects_self_loops_and_cycles` |
| M1 | Forecast growth with lambda 0.5, capped, never negative | COMPLETE | `test_growth_adds_half_its_size_before_the_gap_is_applied`, `test_only_rising_demand_counts_and_it_is_capped` |
| M2 | No published forecast gives exactly the Phase 5 priorities | COMPLETE | `test_without_a_forecast_every_priority_is_exactly_the_phase_5_value`, `test_without_a_publishable_forecast_priorities_equal_phase_5_exactly` |
| M3 | Forecast, prerequisite and resource changes flag stale roadmaps | COMPLETE | `test_roadmaps_are_flagged_stale_when_resources_prerequisites_or_forecasts_change` |
| M4 | Completed work survives recalculation | COMPLETE | `test_changing_target_and_returning_keeps_completed_work` |
| M5 | Ordering is deterministic | COMPLETE | `test_topological_order_respects_edges_then_priority_and_stable_ties`, `test_order_respects_prerequisites_for_every_small_graph` |
| S1 | Security review of isolation, consent, injection, tools, citations, numbers, budgets, Redis, SSE, logging, secrets | COMPLETE | table in `docs/security.md` |
| U1 | `/assistant` and `/forecasts` at 390, 768 and 1280 px, keyboard and axe | COMPLETE | E2E journey 3 and the existing accessibility scans: 3 of 3 passed 2026-12-10 |
| U2 | Assistant UI: streaming, citations, consent, budget, empty, unavailable and error states | COMPLETE | `assistant-workspace.test.tsx`, E2E journey 3 (mock model) |

## B. Automated validation (8 of 9 complete)

| # | Check | Status | Result |
|---|---|---|---|
| V1 | Full backend suite, repeated | COMPLETE | 585 passed twice, back to back (7m47s and 10m25s), no failures |
| V2 | Ruff, format check, mypy strict | COMPLETE | pass; 196 files; mypy 133 source files |
| V3 | Migration round trip and `alembic check` | COMPLETE | `test_phase_6_migrations_round_trip_and_match_the_models` inside V1; DB at `0012 (head)` |
| V4 | Web unit tests, ESLint, TypeScript, production build | COMPLETE | 50 tests in 9 files; all exit 0 |
| V5 | Browser E2E | COMPLETE | 3 journeys passed, no retries, isolated stack removed afterwards |
| V6 | Docker stack and services | COMPLETE | api, worker, scheduler, db, redis, web up; `/health/ready` ok; worker answers a ping; `/forecasts` answers; `alembic current` is 0012 |
| V7 | Secret scan | COMPLETE | Gitleaks v8.24.2: no leaks in the branch commits or in the changed and new files |
| V8 | CI on the stabilisation changes | **BLOCKED** | not pushed; needs the owner's approval to push |
| V9 | CI on the merged Phase 6 | COMPLETE | PR #10: five checks passed; five checks passed on `main` at `feea4c1` |

## C. Real-world outcomes (0 of 6 complete, all blocked)

| # | Outcome | Status | Why, and what unblocks it |
|---|---|---|---|
| F12 | A forecast is published on real demand data | BLOCKED | Real history is 3 usable months against 18 (re-measured 2026-12-10: all ingestion on 2026-11-18; posted months Aug 76, Sep 303, Oct 984). Needs monthly ingestion over time or a licensed dataset, plus the owner's approval. |
| F13 | Forecast accuracy on real data is measured | BLOCKED | Needs F12. No real forecast error exists; tests use synthetic series. |
| F15 | Adzuna's terms allow the intended use | BLOCKED | The terms require written agreement for commercial analysis and aggregation such as vacancy counts, and attribution on shown listings; AI processing is not addressed. Owner decision, ideally confirmed with Adzuna. See `docs/forecasting.md`. |
| A14 | Real-model groundedness at least 90 % and injection resistance on 57 questions | BLOCKED | Needs funded API credits and approval; estimated cost about $2.55. A Claude Pro plan does not provide API credits. Credits cannot be checked without a billable request. Steps in `docs/assistant.md`. |
| A15 | The SDK adapter is proven against the live API (streaming, tool replay, billing and auth error shapes) | BLOCKED | Same dependency as A14; tested only against a mock transport. |
| L5 | The catalog is populated with verified resources | BLOCKED | Zero resources exist in the database (checked 2026-12-10) and there is no admin account yet. 17 candidates from official sites are prepared and corrected in `docs/resources/candidate-resources.json` (every page checked against its live URL, tested against the admin schema); the owner approved them for import, but nothing is imported or approved until the owner creates an admin account and runs `docs/resources/import_catalog.py` (steps in `docs/learning.md`). |

## Defects found and fixed during this audit (local, uncommitted)

1. **Flaky test.** `test_a_client_disconnect_still_settles_the_budget_and_the_message` slept 0.5 s
   and assumed the model call had started. On a busy machine retrieval had not finished, so the
   engine correctly *released* the reservation (no tokens were spent) and the test saw
   `released` instead of `finalised`. The engine was right; the test was racy. The fake model
   now exposes a `started` event and the test waits for it. A new test covers the other branch:
   a disconnect during retrieval, before any model call, must release the reservation.
   Stress check: 8 of 8 passes with every CPU core saturated, and two clean full runs.
2. **Evaluation harness counted provider errors as grounded answers.** If the provider is
   unreachable or has no credits, every answer was empty with nothing withheld, so a real run
   reported 100 % groundedness and met the gate. Errors are now recorded per question, count as
   ungrounded, make the run `incomplete` (which can never meet the gate), and a run stops after
   three consecutive provider errors. Guarded by
   `test_provider_errors_never_count_as_grounded_answers`.

Files: `apps/api/app/services/assistant/evaluation.py`, `apps/api/app/cli.py` (prints
`answer_errors` and `incomplete`), `apps/api/tests/integration/test_assistant.py`,
`apps/api/tests/integration/test_assistant_eval.py`, new
`apps/api/tests/integration/test_resource_assistant.py`, new
`docs/resources/candidate-resources.json`, and the docs listed in `ROADMAP.md`.

## Status of the six mandatory outcomes

1. Engineering implementation: **complete**.
2. Automated validation: **complete locally**; CI on the new changes is pending a push.
3. Real-model evaluation: **externally blocked** (credits and approval).
4. Real-data forecast publication: **externally blocked** (data and approval).
5. Learning-resource catalog populated and verified: **blocked** (admin approval).
6. CI and release checks: **PR #10 passed; the stabilisation changes have not been through CI**.
