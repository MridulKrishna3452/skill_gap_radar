# SkillRadar AI 2.0 â€” Development Roadmap

**This file is the single source of truth for project progress.** Update it whenever progress
changes. A phase is complete only when every item in its *Completion criteria* is checked and
its tests pass. See [CLAUDE.md](CLAUDE.md) for the working rules.

Architecture decisions (data sources, LLM, auth, infrastructure): [docs/decisions.md](docs/decisions.md).

## Status

| Phase | Name | Status | Depends on |
|---|---|---|---|
| 0 | Infrastructure and project setup | âœ… Complete (2026-11-18) | â€” |
| 1 | Stabilize existing V1 functionality | âœ… Complete (2026-11-21) | 0 |
| 2 | Authentication and student profiles | âœ… Complete (2026-11-21) | 0, 1 |
| 3 | Resume intelligence and semantic job matching | âœ… Complete (2026-12-01; PR #6 merged, three checks passed; Candidate B nDCG@10 = 0.8267) | 1, 2 |
| 4 | Cowork: evidence-grounded resume improvement | ✅ Complete (PR #7 merged, `503022c`; accessibility confirmed by the owner) | 1, 2, 3 |
| 5 | Personalized learning roadmaps | ✅ Complete (2026-12-05; PR #8 merged as `04d8caf`; five CI checks passed on the PR and on `main`) | 1, 2, 3, 4 |
| 6 | Demand forecasting and RAG career assistant | 🟡 In progress (merged to `main` as PR #10; 2 of 5 criteria met; real-model evaluation, real-data forecasts and the resource catalog are blocked on external dependencies; see [docs/phase6-acceptance.md](docs/phase6-acceptance.md)) | 1, 3, 4, 5 |
| 7 | Next.js frontend and complete integration | âšª Not started (reusable frontend foundation begins in Phase 4) | 2, 3, 4, 5, 6 |
| 8 | Testing, security and deployment | âšª Not started | 0â€“7 |

Legend: âšª Not started Â· ðŸ”µ Approved, not started Â· ðŸŸ¡ In progress Â· âœ… Complete

Phases run strictly in order. Each implementation phase starts only after the previous one is
âœ… and the project owner has approved starting it. Phase 4 Milestone 1 documented architecture;
implementation began after the owner's approval.

## Standards that apply to every phase

- **No mock data as real data.** Synthetic records exist only in test fixtures, or in sources
  flagged `is_synthetic`, which analytics exclude by default.
- **No hardcoded metrics.** Every number shown to a user is computed from stored data by a
  backend query, and an automated test proves it changes when the data changes.
- **Every feature works end to end.** Nothing is merged as a stub, a placeholder button or a
  "coming soon" path that looks functional.
- **Errors and validation.** Inputs are validated with Pydantic; errors use the standard error
  shape; failures are logged with the request ID and never leak internals.
- **Tests.** New code ships with unit tests; anything touching the DB, Redis, files or external
  APIs also gets integration tests. External APIs are mocked in tests, never called.
- **Schema changes only via Alembic migrations**, each with a working downgrade.
- **Documentation.** New endpoints appear in OpenAPI with descriptions and examples; schema
  changes are reflected in `docs/schema.md`.
- **Secrets** come from the environment only; nothing secret is committed.
- **Preserve functionality.** Nothing that works is removed without a written reason in this
  file or in `docs/decisions.md`.

## Phase gate checklist (run before marking any phase âœ…)

1. All completion criteria for the phase are checked, with evidence (test names, commands, URLs).
2. `ruff check .`, `ruff format --check .` and `mypy app` pass in `apps/api`.
3. `pytest` passes, including `RUN_INTEGRATION=1 pytest` against real Postgres and Redis.
4. CI is green on the commit that closes the phase.
5. `docker compose up --build` starts cleanly and `/api/v1/health/ready` returns 200.
6. This file is updated: status table, checked criteria, completion date, notes.

---

## Phase 0 â€” Infrastructure and project setup

**Objective.** A clean, reproducible foundation that every later phase builds on: monorepo,
local stack, database migrations, background workers and CI.

**Features**
- Monorepo layout (`apps/api`, later `apps/web` and `packages/ml`); v1 frozen in `legacy/`.
- FastAPI app factory: validated settings, standard error shape, request-ID and
  security-header middleware, liveness and readiness probes.
- Async SQLAlchemy, Alembic, Postgres extensions `vector` and `pg_trgm`.
- Celery worker on Redis.
- Docker Compose stack: `db` (pgvector), `redis`, `migrate`, `api`, `worker`.
- GitHub Actions: lint, types, migration round trip, tests with service containers, Docker
  build, secret scan.

**Dependencies.** None.

**Deliverables.** `apps/api` skeleton, `docker-compose.yml`, `.env.example`,
`.github/workflows/ci.yml`, `README.md`, `docs/decisions.md`, `legacy/NOTICE.md`.

**Testing requirements**
- Unit tests: health probes (ok, dependency down, timeout), error shape, request ID, security
  headers, CORS allow-list, settings validation, worker ping.
- Integration tests: readiness against real services, extensions present, vector distance query.

**Completion criteria**
- [x] Git repository initialised; v1 preserved unchanged in `legacy/` with a notice.
- [x] FastAPI skeleton with config, logging, errors, middleware and health endpoints.
- [x] Alembic configured; migration `0001` enables `vector` and `pg_trgm`; offline SQL renders.
- [x] Celery app and `system.ping` task.
- [x] Dockerfile (multi-stage, non-root) and Compose stack.
- [x] CI workflow defined.
- [x] Ruff, mypy and unit tests pass locally (20 unit tests).
- [x] `docker compose up --build` verified locally; `/api/v1/health/ready` returns 200
      (database ok, redis ok); all services healthy, `migrate` exits 0. *(2026-11-18)*
- [x] Integration tests pass (`RUN_INTEGRATION=1 pytest`) against the Compose services:
      23 passed (20 unit + 3 integration). *(2026-11-18)*
- [x] Alembic upgrade â†’ downgrade â†’ upgrade verified against a real database; ends at
      `0001 (head)`; Postgres 17.12 with `vector` 0.8.7 and `pg_trgm` 1.6. *(2026-11-16)*
- [x] Worker processes `system.ping` from the running stack (task received and succeeded
      in worker logs). *(2026-11-18)*
- [x] CI run green on GitHub: workflow run 44274767002 on `main` @ `12f10ff` (merge of PR #1),
      all three jobs passed: lint/types/tests, Docker build, secret scan. *(2026-11-18)*

**Notes.**
- Initial commit `df10e63`. Local verification completed 2026-11-18; container logs show no
  errors (only Postgres's standard notice that socket connections inside the container are
  trusted; network connections require the password).
- Fixes found during verification: the Compose host ports clashed with a Postgres (5432) and
  Redis (6379) installed natively on the dev machine, so host ports are now configurable and
  default to 5433 / 6380. Host URLs use `127.0.0.1` because on Windows `localhost` resolves to
  IPv6 `::1` first, adding ~2 s per connection and tripping the readiness timeout. Settings
  also read the repo-root `.env` when run from `apps/api`.
- The first push of `main` (run 44245923876, `c7b2f3b`) failed the gitleaks secret scan; the
  run logs need a GitHub login, so the cause was not inspected. The PR run and the `main` run
  after the merge both passed the scan.
- Phase gate: criteria all checked; local checks re-run 2026-11-18; CI green. Phase 0 complete.

---

## Phase 1 â€” Stabilize existing V1 functionality

**Objective.** Bring every v1 capability into the 2.0 backend, working correctly on real data:
ingestion, skill extraction, curriculum parsing, gap analysis, trends and recommendations. This
is where v1's bugs are fixed and its mock data is replaced, without losing any feature.

**Features**
- **Data model:** skills taxonomy (ESCO + curated tech subset, seeded from the v1 alias
  dictionary), job sources, ingestion runs, companies, job postings, posting skills, roles,
  universities, programs, courses, course units, unit skills, demand time series, gap reports.
- **Ingestion:** pluggable source framework; Adzuna API connector; CSV/JSON import for
  licensed datasets; tracked ingestion runs (fetched / inserted / duplicates / errors);
  content-hash dedup; idempotent re-runs. v1 normalizers ported with tests.
- **Skill extraction v2:** PhraseMatcher over the taxonomy, context disambiguation for
  ambiguous aliases (e.g. "react", "lambda", "go"), required vs nice-to-have detection,
  calibrated confidence, evidence spans. Runs as Celery tasks.
- **Curriculum:** upload real syllabus PDFs; per-unit parsing (v1 regex parser as one
  strategy, plus layout-aware fallback); unit-to-skill mapping; graded coverage 0â€“1; no
  duplicate rows on re-upload.
- **Gap analysis:** role-weighted gap from recent demand share, per program and role; fixes
  v1's biased coverage % (sorted by gap before taking the top 20).
- **Trends:** monthly skill demand share (not raw counts), month-over-month change.
- **Recommendations:** v1 role roadmaps and curated learning text preserved as labelled
  editorial content; priority driven by actual demand share, not fixed counts.
- **REST endpoints** for everything v1 exposed (`/jobs`, `/skills`, `/curriculum`, `/gap`,
  `/recommendations`), redesigned with pagination and filters under `/api/v1`.
- **Feature parity checklist** in `docs/v1-parity.md` mapping each v1 feature to its 2.0
  equivalent.

**Dependencies.** Phase 0. An Adzuna API key (owner) and at least one real syllabus PDF (owner).

**Deliverables.** Migrations for the core schema, ingestion workers, extraction module,
curriculum parser, gap/trend services, endpoints, `docs/schema.md`, `docs/v1-parity.md`,
labelled extraction evaluation set in `data/eval_sets/`.

**Testing requirements**
- Unit: normalizers (ported v1 tests), alias disambiguation, gap math with hand-computed
  expected values, coverage grading, trend share calculation.
- Integration: ingestion run end to end with a mocked Adzuna response; dedup on re-run;
  curriculum upload â†’ parsed units â†’ coverage; endpoints with pagination and filters.
- ML evaluation: extraction precision / recall / F1 on the labelled set, reported and gated in CI
  at a threshold agreed when the baseline is measured.
  *Agreed 2026-11-21: F1 â‰¥ 0.89, gated locally (the set is private); measured 0.925.*
- Regression tests for each v1 bug listed in `legacy/NOTICE.md`.

**Completion criteria**
- [x] Every v1 feature in `docs/v1-parity.md` has a working, tested 2.0 equivalent.
      *Met for the Phase 1 scope: every data, analytics and API feature is done and tested
      (test names in the parity doc). Two v1 features are scheduled later by this roadmap: the
      resume analyser (Phase 3) and the Dash pages (Phase 7; their data is served by Phase 1
      endpoints). Owner confirmed this reading on 2026-11-20.*
- [x] At least one real data source ingests successfully; no synthetic records in analytics.
      *Adzuna (India), 2026-11-18: 10 runs via `POST /ingestion/runs` (9 role searches, last 90
      days, 5 pages each, plus one 2-page test) stored 2,151 real postings, 99 duplicates
      skipped, all extracted. Two runs were `partial` because Adzuna returned HTTP 503 on one
      page after 3 attempts each. No synthetic sources exist; synthetic exclusion is tested in
      `test_synthetic_sources_are_excluded_from_analytics`.*
- [x] Re-running ingestion or re-uploading a curriculum creates no duplicates.
      *`test_adzuna_ingestion_end_to_end_and_idempotent` (re-run: 0 inserted, 60 duplicates),
      `test_cross_source_duplicate_content_is_skipped`,
      `test_curriculum_upload_parse_and_no_duplicates`. (2026-11-18)*
- [x] Extraction F1 measured on a labelled set of at least 100 postings and recorded here.
      *Measured 2026-11-21 on `extraction_v1.jsonl`: 120 real Adzuna postings, 210 labels over 65
      skills, 44 records with no labels, sha256 `e1da2b1dâ€¦78d5d5a8`, reviewed by the owner (MK).
      The file is git-ignored because it contains Adzuna text. All 120 records were evaluated
      and none skipped; records with no labels count every prediction as a false positive.
      Extractor `2.1+449ecffeb7`. **Micro precision 0.908, recall 0.943, F1 0.925** (TP 198,
      FP 20, FN 12; 95 % bootstrap interval for F1 0.893 to 0.953). Macro F1 0.812 over the 73
      skills labelled or predicted, and 0.912 over the 65 labelled skills. The production
      pipeline's stored predictions for the same 120 postings are identical. Full report:
      `reports/extraction_v1_eval.md`. **Caveats:** (1) 118 of 120 records are unchanged from
      the Claude draft, so this mostly measures the extractor against Claude-drafted, owner-
      checked labels, not independent human labels. (2) The labels use none of the 8 skills
      added on 2026-11-21, and 17 of the 32 errors come from that mismatch (e.g. the extractor
      says `test-automation` where the label says `unit-testing`). This is the score as
      labelled, and the labels were not changed.*
- [x] Gap and coverage numbers verified against hand-computed fixtures.
      *`test_gap_math.py`, `test_coverage.py`, `test_trends.py`; end to end through the API in
      `test_gap_matches_hand_computed_values` and `test_gap_by_role`. (2026-11-18)*
- [x] Each v1 bug in `legacy/NOTICE.md` has a regression test that passes.
      *Mapped in `docs/v1-parity.md`: `test_v1_regressions.py` (bugs 1, 2, 3, 5) and
      `test_gap_math.py::test_regression_v1_coverage_bias` (bug 4). (2026-11-18)*
- [x] `docs/schema.md` documents all tables; endpoints documented in OpenAPI.
      *All 18 tables in `docs/schema.md`; 25 paths in `/api/v1/openapi.json`, each with a
      summary and typed response model. (2026-11-18)*
- [x] Phase gate checklist passed.
      *Passed 2026-11-21 on `main` @ `7bcfd98` (merge of PR #2, reviewed and merged by the owner).
      (1) All seven criteria above are checked. (2) ruff, ruff format and mypy (strict) are clean,
      and `alembic check` shows no drift. (3) 204 tests pass with `RUN_INTEGRATION=1` (182 unit,
      22 integration). (4) CI is green on the closing commit: PR run 44910055396 and `main` push
      run 44912030930, with all 3 jobs (lint/types/tests, secret scan, Docker build) successful.
      (5) Compose stack healthy, `/api/v1/health/ready` â†’ 200. (6) This file is updated.
      **F1 gate** (threshold 0.89, run locally; the labelled set is private): on `7bcfd98`, at
      2026-11-21 14:06 UTC, `python -m app.cli eval-extraction --path
      ../../data/eval_sets/extraction_v1.jsonl --min-f1 0.89` gave **F1 0.9252** (P 0.9083,
      R 0.9429; 120 postings, none skipped; extractor `2.1+449ecffeb7`; ground truth sha256
      `e1da2b1dâ€¦78d5d5a8`), exit code 0. **Privacy check:** across the whole history of
      `origin/main`, no tracked dataset, draft, labelling page, PDF or `.env`; none of the 3
      credential values in `.env`; and no 60-character fragment of any of the 2,151 stored
      posting descriptions.*

**Post-merge verification (2026-11-18, `main` @ `12f10ff`).**
- *Migrations and schema:* dev DB at `0002 (head)`; up/down/up round trip on the test database;
  offline SQL creates 18 tables + `alembic_version`; every DB column appears in
  `docs/schema.md`. **Issue found and fixed:** `alembic check` reported drift (the trigram
  index existed only in the migration, so the next autogenerate would have dropped it). It is
  now declared on the model; `alembic check` passes and runs in CI.
- *Adzuna on real data:* 2,151 postings; run counts reconcile (fetched = inserted +
  duplicates for every run; sum of inserted = rows); no synthetic sources; no HTML left;
  stored monthly demand equals a direct recount (424 rows, 0 mismatches); live re-fetch of a
  real page gave 50 duplicates, 0 inserts. **Data issue (not fixed, documented):** 9 postings
  have `posted_at` up to 4 h 32 min after we ingested them; consistent with Adzuna India
  sending IST times marked as UTC (â‰¤ 5 h 30 min shift). Unconfirmed, so timestamps are stored
  as received.
- *Extraction on real data:* **Issue found and fixed:** Adzuna snippets end in "â€¦", so cut-off
  words were matched as other skills ("CI/Câ€¦" â†’ C, "Râ€¦" â†’ R, "Javaâ€¦" could be JavaScript).
  Matches cut off by an ellipsis are now dropped when the alias is the start of another
  skill's alias. Extractor bumped to 2.1 (code version now part of the version string) and all
  2,151 postings re-extracted. Other doubtful matches seen in a spot check (Oracle the company
  read as Oracle Database; "Transformers" as a model architecture) are left for the labelled
  set to quantify.
- *Test isolation fixed:* integration test settings read a developer's `.env`, so a configured
  Adzuna key changed a test's outcome. Test settings now blank Adzuna credentials.
- *F1:* draft labels and provisional F1 done 2026-11-20 (see the criterion above); owner review
  outstanding.
- *Real syllabus (2026-11-20):* Pondicherry University, B.Tech Computer Science and Engineering
  (affiliated colleges), curriculum 2023-24 revised 01-10-2024, a public PDF from
  `pondiuni.edu.in` (212 pages, 1,040,114 bytes, SHA-256 `e0337788â€¦d2bb83`; not committed,
  it is the university's document). Uploaded through `POST /programs/{id}/curriculum`, parsed
  by the worker. **Two parser bugs found and fixed:** (1) two-digit course codes (`CSH01`,
  `CSM03`) were not recognised, so 10 honours/minor courses were merged into the preceding
  capstone project; (2) "Text Books" / "References" / "Online/NPTEL" lists were read as the
  last unit's content, so book titles counted as coverage ("Computer Networking: A Top-Down
  Approach" under Web Technology). After the fixes, all 79 courses with units are parsed, 5
  units each (395 units); the other 20 headings are 18 labs and 2 capstone projects, which
  have no units in the PDF. Re-uploading the same file returns HTTP 200 and creates nothing.
  **Coverage audit:** all 200 unitâ€“skill matches were read against their evidence. Clear false
  positives fixed in the taxonomy: "ruby" lasers, "Bootstrap Loader", "electronic/engineering
  system design" (ruby, bootstrap and "system design" now need context; 30 postings were
  affected, provisional F1 unchanged). Left and documented: "File system design" (OS course)
  still read as System Design; "Web Services" in "Google Web Services" read as REST; "Red Hat"
  the company read as Linux. 196 matches remain. **Results** (window Junâ€“Nov 2026, 2,109
  postings): weighted coverage 0.344, top-20 coverage 0.395 (12 of 20 covered), gap index
  0.656. Largest gaps: DevOps, React, ETL, CI/CD, Angular, Generative AI. By role, gap index
  ranges 0.42 (ML engineer) to 0.77 (DevOps engineer); 5 roles flagged `low_sample`.

**Notes.**
- Started 2026-11-18 on the owner's instruction while Phase 0's last item (a green CI run on
  GitHub) was still open; that item and this phase's CI run can be closed together.
- Design choices (taxonomy changes from v1, disambiguation rules, coverage grades, gap and
  priority formulas, analysis window, low-sample flags): `docs/decisions.md`, "Phase 1 design
  choices".
- Data caveats: shares are relative to the postings fetched, and those were chosen by search
  terms, so they describe this sample, not the whole Indian job market. Adzuna gives description
  snippets: 788 of 2,151 postings (37 %) mention no taxonomy skill. November 2026 is a partial
  month. 179 postings match no role.
- Owner inputs needed to finish: (1) ~~Adzuna key~~ done 2026-11-18; (2) ~~a real
  syllabus PDF~~ done 2026-11-20 (public Pondicherry University syllabus, owner-approved);
  (3) ~~labelling process~~ approved 2026-11-20; remaining: **review the drafted labels**,
  after which the F1 is recorded here and the CI gate threshold agreed.
- Confidence values are uncalibrated priors until step (3) (`calibration.json` says
  `status: prior`).

---

## Phase 2 â€” Authentication and student profiles

**Objective.** Secure multi-user access with role-based permissions, and student profiles that
later phases personalise against.

**Features**
- Register, login, logout, refresh; argon2id password hashing; short-lived JWT access tokens;
  rotating refresh tokens stored hashed, sent as httpOnly Secure SameSite cookies; reuse
  detection revokes the token family.
- Roles: `student`, `faculty` (manages a program's curriculum), `admin`; permission
  dependencies on every protected route.
- Rate limiting (Redis) on auth and expensive endpoints; account lockout after repeated failures.
- Student profile: university, program, graduation year, target role, location preference.
- User skills inventory: self-declared skills with proficiency; source tracked.
- Protect Phase 1 endpoints: curriculum upload restricted to faculty/admin; ingestion triggers
  admin only.
- Account deletion endpoint that removes personal data.
- Audit log for admin and faculty actions.

**Dependencies.** Phases 0 and 1 (profiles reference programs, roles and skills).

**Deliverables.** Auth service and routes, users / refresh tokens / profiles / user skills /
audit log migrations, permission dependencies, `docs/security.md` (auth design).

**Testing requirements**
- Unit: password hashing, token creation and expiry, refresh rotation and reuse detection,
  permission checks per role.
- Integration: full register â†’ login â†’ refresh â†’ logout flow; expired and tampered tokens
  rejected; every protected endpoint returns 401 without a token and 403 for the wrong role
  (a parametrised test over the route table); rate limit and lockout triggers.

**Completion criteria**
- [x] All auth flows work end to end, including refresh rotation and reuse detection.
      *`test_full_session_flow`, `test_refresh_token_reuse_revokes_the_family`,
      `test_expired_and_overage_refresh_tokens_are_rejected`, `test_password_change_ends_every_session`,
      `test_logout_all`, `test_failed_logins_lock_the_account`, `test_rate_limits`. Also checked
      against the running Docker stack on 2026-11-21: login, `/me` 200 and anonymous 401, admin
      route 200, refresh 200, and replaying the rotated cookie gave 401 with an
      `auth.refresh_reuse` audit entry. The smoke-test accounts were deleted afterwards.*
- [x] Every non-public endpoint is covered by the 401/403 parametrised test.
      *`tests/integration/test_access.py`: an access rule for all 50 operations, read from the
      OpenAPI schema (fails on any unlisted route). The 30 protected operations get no token â†’ 401,
      wrong role â†’ 403, right role â†’ allowed. Checked by mutation: removing the admin guard from
      ingestion makes the test fail.*
- [x] Profiles and user skills CRUD work with validation.
      *`test_profile_crud_and_validation` (program/university mismatch, unknown role, year
      range, unknown field, unknown program â†’ 422; non-students 403), `test_skills_inventory`
      (duplicate 409, unknown slug and proficiency out of range 422, update, delete, 404).*
- [x] No password, token or secret appears in logs (test asserts this).
      *`test_no_password_token_or_secret_in_logs` checks raw records and printed output;
      `test_redaction` covers the redactor. Docker API logs from the smoke test contained no JWT
      or refresh-cookie value.*
- [x] Account deletion removes the user's personal data.
      *`test_account_deletion_removes_personal_data`: no row referencing the user in any of the
      6 account tables, and no email anywhere in the audit log.*
- [x] `docs/security.md` written.
- [x] Phase gate checklist passed.
      *Passed 2026-11-21 on `main` @ `0039bf7` (merge of PR #4, reviewed and merged by the owner;
      content identical to the reviewed commit `3c65759`).
      (1) All six criteria above are checked.
      (2) ruff, ruff format and mypy (strict) are clean; `alembic check` shows no drift.
      (3) 256 tests pass with `RUN_INTEGRATION=1` (215 unit, 41 integration).
      (4) CI is green: PR run 44923254876 and `main` push run 44923736829, with all 3 jobs
      (lint/types/tests, secret scan, Docker build) successful.
      (5) Compose rebuilt from `main` and healthy; `/api/v1/health/ready` â†’ 200.
      (6) This file is updated.
      **Migrations:** dev database at `0003 (head)`. Round trip on the test database:
      0003â†’0002â†’0003, then baseâ†’0003.
      **Live auth check** against the stack built from `main`:
      - CLI admin creation, student registration and login (cookie `HttpOnly; Secure;
        SameSite=Strict; Path=/api/v1/auth`);
      - profile PUT 200 and skill add 201;
      - student â†’ admin route 403, student â†’ curriculum upload 403;
      - anonymous gap 401, student gap 200;
      - refresh 200, and replaying the rotated cookie 401;
      - account deletion 204, then `/me` 401;
      - audit entries for each step, and no token, cookie value or password in the API logs.

      The smoke-test accounts, audit rows and rate-limit keys were deleted afterwards.
      **F1 gate** (local, threshold 0.89): on `0039bf7` at 16:21 UTC, F1 **0.9252** (P 0.9083,
      R 0.9429; 120 postings, none skipped), exit code 0.*

---

## Phase 3 â€” Resume intelligence and semantic job matching

**Objective.** Analyse a student's resume against the real market and match them to real jobs
with explainable scores.

**Features**
- Resume upload (PDF, DOCX): size and page limits, magic-byte check, private storage keyed by
  SHA-256, parsing in a worker with timeouts.
- Section segmentation; skill extraction with evidence spans; extracted skills merged into the
  user's skill inventory (with the user's confirmation).
- Rule-based ATS checks: contact details, standard sections, quantified bullet points, length.
- LLM feedback (Claude) grounded only in the extracted structure; all scores computed
  deterministically, never by the LLM.
- Embeddings: local sentence-transformers model (384-d) for postings and resumes; pgvector
  HNSW index.
- Matching: vector retrieval of top candidates, re-ranked by weighted required-skill overlap
  and seniority/location fit; per-match explanation of matched and missing skills.

**Dependencies.** Phase 1 (postings, taxonomy, extraction), Phase 2 (users, profiles).

**Deliverables.** Resume and matching services, embedding pipeline, endpoints
(`/resumes`, `/me/job-matches`, `/jobs/{id}/match`), labelled relevance set for matching.

**Testing requirements**
- Unit: upload validation (oversized, wrong type, renamed non-PDF), section parser, ATS rules,
  scoring formula.
- Integration: upload â†’ parse â†’ analysis end to end; matching returns ranked results with
  explanations; LLM client mocked, including its failure path.
- ML evaluation: matching nDCG@10 on the labelled relevance set, recorded and gated.

**Completion criteria**
- [x] Malicious or oversized uploads are rejected; parsing never runs in the API process.
      *2026-11-23. In the API: over 5 MB â†’ 413; empty, wrong extension, renamed executable,
      or signature not matching the extension â†’ 422 (`test_bad_uploads_are_rejected`,
      `test_docx_and_rejected_uploads`). In the worker: zip bomb (60 MB expanding from under
      200 KB), XML with a DOCTYPE, a ZIP that is not a Word file, PDFs over the page limit,
      password-protected and unreadable PDFs â†’ failed with a reason. The parse timeout is
      90 s, with a 240 s hard Celery limit. `test_upload_analyse_and_read` disables every
      parser during the upload request to show the API never parses.*
- [x] Resume analysis works on at least 5 real (anonymised) resumes.
      *2026-11-23, 5 real resumes from the owner (`data/resumes/`, git-ignored; reports
      record metadata only, never resume text or contact details). All 5 are image-only
      PDFs, so OCR was added with the owner's approval. All 5 parse via OCR, locally and
      through the API and worker in Docker, with identical results:

      | Resume | Confidence | Low-confidence lines | Text height | Sections | Skills | ATS |
      |---|---|---|---|---|---|---|
      | 1 | 0.978 | 1/40 | 31 px | 8 | 14 | 75 |
      | 2 | 0.990 | 0/37 | 37 px | 6 | 35 | 95 |
      | 3 | 0.990 | 0/36 | 36 px | 6 | 19 | 55 |
      | 4 | 0.980 | 1/47 | 24 px | 7 | 21 | 75 |
      | 5 | 0.983 | 0/38 | 41 px | 6 | 17 | 75 |

      Skill evidence offsets and OCR line boxes were verified exact. The remaining failed
      checks are genuine: no LinkedIn/GitHub URL in any image, few quantified bullets, and
      no contact details in resume 3's text. The files themselves are not anonymised (owner's
      originals); they stay local.*
- [x] Every match has an explanation built from stored data.
      *`test_matching_ranks_and_explains`: every item carries matched and missing skills
      (from `posting_skills` and the resume analysis), the four score components, and plain
      reasons. The score equals the documented weighted sum. Live on the stack: 2,151 real
      postings embedded (all-MiniLM-L6-v2 via fastembed, 47 s in the worker container,
      offline). A test student's top matches were Bengaluru data-engineering roles, each
      explained.*
- [x] Matching nDCG@10 measured and recorded here.
      *Tooling: `export-match-pool`, blind HTML labellers (`make_match_labeller.py`), and
      `eval-matching --min-ndcg` measure and gate.

      **Milestones:**
      - **v1 Baseline (2026-11-23):** nDCG@10 = 0.446 (mean over 5 resumes: 0.399, 0.328, 0.500,
        0.474, 0.530). Labels: 121 postings, Claude draft reviewed by owner (MK). Baselines:
        semantic 0.627, random 0.501. The original ranking placed below random due to
        skill-overlap score saturation on thin postings and internship students classed as mid.
      - **Ranking Fixes Applied (2026-11-23):** Skill overlap shrunk toward 0.5 by a 2-skill prior,
        unknown levels scored neutral, students with internships classed entry-level.
        Condensed diagnostic on v1 labels: 0.446 â†’ 0.687.
      - **Independent Evaluation `matching_v2` (2026-11-27):** 134 postings across r1â€“r5,
        fully blind human-graded by owner (MK) on 2026-11-24. Result with 45/35/10/10:
        nDCG@10 = 0.6215 (r1 0.5647, r2 0.6756, r3 0.5740, r4 0.4300, r5 0.8633). Outperformed
        random (0.5423) and skills (0.4059), but trailed semantic-only (0.6564) by 0.035.
      - **Controlled Re-weighting on v1 (Candidate B, 2026-11-27):** Experiments strictly on
        `matching_v1` showed 60% semantic, 20% skills, 10% seniority, 10% location maximized
        condensed nDCG (0.7318 vs 0.6868) while safeguarding technical profile differentiation.
        Owner approved Candidate B as frozen configuration.
      - **Independent Evaluation `matching_v3` (Candidate B, 2026-11-29):** 136 postings across
        r1â€“r5 (109 in prior sets, 27 new), fully blind human-graded by owner (MK) on 2026-11-28.
        **Candidate B nDCG@10 = 0.8267** (r1 0.8781, r2 0.8921, r3 0.8507, r4 0.8316, r5 0.6810).
        Baselines on the exact same dataset: semantic-only **0.6304**, random **0.5482**,
        skill-overlap **0.5185**.
      - Candidate B beats the semantic-only baseline by **+0.1963 (+31.1%)**, the random
        baseline by **+0.2785 (+50.8%)**, and outperforms all three baselines on every individual
        resume query (r1â€“r5). All 136 labels validated; report recorded in
        `data/eval_sets/matching_v3.report.json`. Criterion met and checked.*
- [x] LLM feedback degrades gracefully when the API is unavailable.
      *Tested with a mocked client: no key â†’ `not_configured`; timeout, connection error,
      500 â†’ `api_error`/`timeout`; refusal â†’ `refused`; malformed reply â†’ `invalid_response`.
      In every case the analysis, ATS score and matching still work
      (`test_feedback_degrades_gracefully`, `test_feedback_api_failures`,
      `test_feedback_with_a_mocked_claude_client`). No real Claude call has been made: there
      is no key yet (owner decision).*
- [x] Phase gate checklist passed.
      *Local verification on 2026-11-29: ruff, format, mypy (strict) and `alembic check` clean;
      359 tests pass with `RUN_INTEGRATION=1` (308 unit, 51 integration); migrations 0004 and
      0005 round-trip; Compose stack healthy; Candidate B nDCG@10 = 0.8267. Closed 2026-12-01:
      PR #6 merged to `main` as `4189172`; GitHub reported three checks passed.*

---

## Phase 4 â€” Cowork: evidence-grounded resume improvement

**Objective.** Help students improve a resume for one stored job posting without inventing
claims, changing the uploaded original, or applying edits without the student's review.

**Features and approved architecture**
- Choose an owned parsed resume or upload through the existing Phase 3 flow; choose a job from
  stored postings. Compare using existing resume analysis, posting-skill evidence and matching
  services.
- Deterministic green/yellow/red annotations with exact ranges; add page spans for text-layer
  PDFs. OCR page boxes are reused; DOCX page numbers remain unavailable unless rendered.
- Suggestions must cite source resume spans or explicit user-confirmed facts. Missing requirements
  are shown as gaps or questions, never rewritten as user qualifications.
- Explicit, session-scoped consent is required before selected, contact-masked excerpts are sent
  to Anthropic. Without consent/key, deterministic comparison remains usable.
- Individual pending/accepted/rejected/edited lifecycle, immutable versions, guarded text ranges,
  overlap/stale-offset conflicts, before/after diff and undo by creating a new version.
- Reusable Next.js App Router foundation begins here: shared shell, design system, auth, typed API
  client and Cowork route. Phases 5â€“7 extend this foundation; they do not start a second frontend.
- Reflowed professional PDF export from a selected version using PyMuPDF. The original upload is
  preserved until explicit user deletion; exact recreation of arbitrary source layouts is out of
  scope.

**Dependencies.** Phases 1â€“3 (stored jobs, authentication, resume analysis, extraction and
matching). Existing FastAPI, Postgres, Redis/Celery and PyMuPDF are reused.

**Deliverables.** `docs/cowork.md` architecture contract; migrations `0006` and `0007`; Cowork models,
services, schemas, routes and worker tasks; `apps/web` foundation and workspace; PDF export; tests,
security documentation and CI integration.

**Milestones and acceptance criteria**
1. [x] **Architecture and contracts (planning only).** Phase sequence, API contracts, schema and
   relationships, ownership, explicit AI consent, evidence validation, reusable frontend
   architecture, and acceptance criteria for all remaining milestones documented. No application
   code or migration created. Implementation began after the owner's approval.
2. [x] **Backend foundation and deterministic comparison.** Add migration/models, owner-scoped
   session and consent APIs, job-source hash/requirement snapshots, initial immutable resume text
   version, worker processing and green/yellow/red evidence annotations. Accept when only an owned
   parsed resume can start a session, job IDs are validated, every highlight quote equals its
   code-point range, missing requirements have no resume range, consent defaults off, resume
   deletion cascades Cowork data, and migration/test/lint/type checks pass.
3. [x] **Reusable frontend foundation and consent-gated suggestions (implemented).**
   Add the Next.js shell, rotating-cookie auth/client, Cowork setup/workspace, resume and job
   libraries, consent-gated Anthropic worker, output schema and conservative factual validation.
   Accept when future Phase 5â€“7 surfaces reuse the shell; no excerpt is sent without valid
   consent; each saved rewrite cites an exact source range; unsupported factual tokens are
   rejected; and keyless, revoked-consent, timeout and malformed-response paths preserve the
   deterministic comparison.
4. [x] **Editor, lifecycle and history (implemented for review).** Individual accept/reject/edit
   actions enforce expected-version checks, exact anchored text/hash validation, evidence-grounded
   replacements, overlap/stale conflict handling and serialized concurrent updates. Accepted and
   edited suggestions create immutable child versions with actor/time metadata; rejection changes
   only lifecycle history. Version listing, selected-version text inspection, Unicode-safe diff and
   restore-as-new-version are available. API integration and frontend interaction tests cover these
   paths; conflicts return `409` and undo preserves the old versions.
5. [x] **Professional PDF export (implemented).** Generate an on-demand, selectable-text PDF
   from the current immutable version using a professional ATS-friendly reflowed layout. API and
   frontend export paths validate current version and ownership; export tests cover included and
   excluded suggestion states, multi-page text, Unicode, stale/invalid versions, isolation and
   source preservation.
6. [x] **End-to-end release gate** (closed on PR #7 merge and the owner's accessibility confirmation). Local verification completed 2026-12-05: fresh full backend `RUN_INTEGRATION=1 pytest -q` passed **442 tests** (155.15 s). Separately, the Phase 3 OCR suite passed **28 tests**, Cowork unit suites passed **50 tests**, and Cowork integration passed **24 tests** on isolated PostgreSQL/Redis. Frontend verification passed **15 Vitest tests**, ESLint, TypeScript and production build. Ruff check/format and Mypy (94 files) passed. The isolated synthetic browser flow previously passed upload/parse, comparison, consent, suggestion lifecycle, version history/diff/restore and export checks, plus axe WCAG 2.0/2.1 A/AA scans and overflow checks at 390/768/1280 px; it does not replace manual screen-reader/device or broader visual contrast review. OpenAPI and generated frontend API types match the backend schema. A Gitleaks v8.24.2 scan of an isolated snapshot of 91 changed/untracked Git-visible files found no findings; it used `--no-git`, excluded ignored local configuration and caches, and did not scan Git history. No live Anthropic request was made. Remaining acceptance: run remote CI after approved branch publication, conduct manual accessibility review, and recognize lexical validation has no semantic-equivalence guarantee. Do not mark Phase 4 complete or production-ready until those review gates and CI evidence are verified.

Cowork comparison quality was implemented and locally verified on 2026-12-04: the API derives
an importance-weighted score from source-backed requirements and persisted classifications, with
counts and unavailable reasons. It requires three distinct valid requirements and validated
resume skill evidence. The workspace gives every requirement a visible explanation and its
anchored resume/job evidence. The Phase 3 composite matcher and evaluation data are unchanged.

**Phase 4 completion criteria**
- [x] Original uploaded bytes and parsed source remain unchanged unless the user explicitly
      deletes the resume.
- [x] Cowork score uses source-backed requirements, existing importance weights, persisted
      supported/related/missing classifications, and returns no score when its documented
      minimum-data rules are not met.
- [x] Every requirement displays its classification, importance, deterministic explanation and
      available anchored resume evidence plus job-source evidence; missing items do not receive
      fabricated resume ranges or imply the candidate lacks the skill.
- [x] Every annotation and suggestion points to a validated version/range or explicitly confirmed
      user fact; there are no unsupported AI-added claims.
- [x] Anthropic receives no resume excerpts without recorded session consent; unavailable AI does
      not block deterministic analysis or manual editing.
- [x] Suggestion lifecycle, optimistic version checks, overlap detection, history and undo are
      covered by tests.
- [x] Resume/session ownership is enforced for every endpoint, including diff, consent and export.
- [x] A professional PDF is generated from the selected version; the source upload is preserved.
- [x] Backend and web local checks, migration application/Alembic check, and Docker configuration/builds pass.
- [x] Isolated browser E2E covers the full synthetic-data workflow and source preservation; automated axe scans and keyboard sign-in/skip-link checks pass.
- [x] Manual accessibility review complete (confirmed by the project owner).

**Status reconciled 2026-12-05.** PR #7 is merged into `main` (`503022c`) and the owner
confirmed accessibility. The behaviour criteria above are covered by the Cowork unit,
integration and browser tests, which pass in the Phase 5 regression run. The results of
PR #7's remote checks were not verified from this repository and are not claimed here.
Evidence validation is lexical and carries no semantic-equivalence guarantee. The milestone
text above records the state before the merge.

### Cowork comparison-quality verification (2026-12-04)

The score and per-requirement explanations are implemented and locally verified. Full backend
suite: **441 passed**, including the Cowork API integration tests and Phase 1-3 matching tests.
Frontend: **15 Vitest tests passed**, ESLint, TypeScript, and production build passed. Ruff check
and format passed for changed Python files. Repository-wide Mypy reports one existing unused-ignore
error in the previously modified `apps/api/app/services/resume/text.py:141`; it reports no Cowork
typing errors. This does not close the release gate: remote CI and manual accessibility review
remain outstanding.

---

## Phase 5 â€” Personalized learning roadmaps

**Objective.** Turn a student's gaps into an ordered, trackable learning plan.

**Features**
- Skill prerequisite graph: curated relations plus relations mined from skills that co-occur in
  postings, reviewed by an admin.
- Roadmap generation for a target role: missing skills from the student's inventory and
  resume versus role demand, prioritised by gap weight, ordered by prerequisites.
- Learning resources per skill (title, provider, URL, level, cost, estimated hours), including
  the curated v1 roadmap content.
- Progress tracking: item status, dates; roadmap recalculates when skills are added.
- Student-level gap report (complements the program-level gap from Phase 1).

**Dependencies.** Phase 1 (gap analysis, demand), Phase 2 (profiles, skills), Phase 3
(resume-derived skills), and the Phase 4 reusable web foundation for student-facing roadmap UI.

**Deliverables.** Skill relations and resources schema, roadmap service, endpoints
(`/me/roadmaps`, `/roadmap-items/{id}`, `/gaps/me`), admin review for mined relations.

**Testing requirements**
- Unit: topological ordering (including cycle handling), priority calculation, recalculation
  when skills change.
- Integration: profile + resume â†’ roadmap â†’ mark items done â†’ updated roadmap and gap.

**Completion criteria**
- [x] Roadmap order always respects prerequisites (exhaustive test over every acyclic graph on
      five skills: `test_order_respects_prerequisites_for_every_small_graph`).
- [x] Priorities change when market demand data changes
      (`test_priorities_change_when_market_demand_changes`).
- [x] Progress persists and appears on the student's gap report as self-reported
      `learning_status`. It deliberately does not change evidence state or priority
      (`test_role_roadmap_progress_recalculation_and_owner_isolation`).
- [x] Phase gate checklist passed (record below).

**Gate record (2026-12-05).** PR #8, verified commit `342da3878c1a87fb7af98cdc724feff6f750c99d`,
[CI run](https://github.com/MridulKrishna3452/skill_gap_radar/actions/runs/47470586195):
- Web (lint, types, 27 tests, production build): passed.
- API (Ruff, Mypy, migrations up/down/up, `alembic check`, 457 tests): passed.
- API Docker build: passed.
- Cowork and roadmap browser E2E with accessibility (2 journeys, no retries): passed.
- Secret scan: passed.
- Merged: PR #8 is in `main` as `04d8caf`, where all five checks passed again
  ([run on `main`](https://github.com/MridulKrishna3452/skill_gap_radar/actions/runs/47471103581)).
- `docker compose up --build` with `/api/v1/health/ready`: covered by the browser E2E job's
  isolated stack.
- Extraction F1 gate: **0.9252**, run locally (the labelled set is private, so CI skips it).

The [first CI run](https://github.com/MridulKrishna3452/skill_gap_radar/actions/runs/47469518073) on `7b6d0e2` failed the browser job: the accessibility scan
sampled a button halfway through its colour transition. `342da38` makes the scan wait for CSS
transitions; no rule, viewport or assertion was removed. The automatic retry in that run also
hit the per-IP public rate limit (one `429`), so a retried browser run can fail for that reason.

Completion means the criteria above are verified and merged. Nothing has been deployed, and
production readiness is not claimed.

**Scope added by the owner's Phase 5 brief (2026-12-05):** job-specific roadmaps, explicit
milestones, roadmap revisions and skill-evidence history. Design: [docs/learning.md](docs/learning.md).

**Known limitations** (details in [docs/learning.md](docs/learning.md)):
- The resource catalog and prerequisite graph are both **empty** until an administrator curates
  them; nothing unverified is seeded. Until then ordering is by priority only.
- No admin web page.
- Roles without a core skill list need enough real postings before they can be planned.
- No resume picker in the web page; the latest parsed resume is used.
- Skill evidence history is not backfilled.
- Approving a resource or prerequisite does not automatically flag existing roadmaps for
  recalculation.
- Nothing has been deployed; production readiness is not claimed.

---

## Phase 6 â€” Demand forecasting and RAG career assistant

**Objective.** Forecast skill demand honestly and give students a grounded AI assistant.

**Features**
- **Forecasting:** monthly demand share per skill (and per role); models compared by
  rolling-origin backtest â€” seasonal naive, ETS (statsmodels), gradient boosting with lag
  features; best model per skill by sMAPE; prediction intervals; forecasts stored with model
  name, version and backtest error; "insufficient data" shown when history is too short
  (target â‰¥ 18 months).
- **RAG assistant:**
  - Corpus: learning resources, curriculum units, job postings, platform documentation; chunked
    with embeddings and Postgres full-text vectors.
  - Hybrid retrieval (full-text + vector, reciprocal rank fusion) with citations.
  - Tool calls for live numbers (e.g. skill demand, the student's gap and roadmap) so
    statistics come from the database, never from the model.
  - Claude via the official SDK, streamed over SSE; retrieved text treated as data, not
    instructions; per-user rate and token budgets; token usage logged.
- Roadmap priorities incorporate forecast growth.

**Dependencies.** Phase 1 (demand time series), Phase 3 (embeddings), Phase 5 (roadmaps the
assistant can reference), and the Phase 4 reusable web foundation.

**Deliverables.** Forecast training/scoring tasks, forecast endpoints, RAG indexing pipeline,
assistant endpoints (sessions, streamed messages, history), evaluation sets for both.

**Testing requirements**
- Unit: time-series feature building, backtest splitting, sMAPE, chunking, fusion ranking.
- Integration: scheduled forecast job writes forecasts; assistant answers with citations and
  correct tool-sourced numbers (LLM mocked).
- Evaluation: forecast backtest errors recorded; assistant groundedness on a set of at least 50
  questions, recorded and gated.
- Security: prompt-injection test documents in the corpus do not change assistant behaviour.

**Completion criteria**
- [x] Forecasts are shown only where backtest error and history length meet thresholds
      (`test_short_history_is_insufficient_data_with_no_forecast`,
      `test_error_threshold_blocks_publication`, `test_published_skip_idempotence_and_change_detection`,
      `test_insufficient_history_publishes_nothing_and_says_so`). On the real data every series is
      `insufficient_data`, so nothing is published today.
- [ ] Every assistant statistic comes from a tool call (test asserts this on the eval set).
      Enforced server-side and proven with scripted models (`test_unverifiable_sentences_are_withheld`,
      `test_assistant_eval.py`), but the eval-set run with the real model has **not** been made.
- [ ] Answers cite retrieved sources; groundedness score recorded here. Citation validation is
      implemented and tested; **no real-model groundedness score exists** (needs the owner's
      Anthropic key; target 90 %).
- [x] Rate and token budgets enforced (`test_concurrent_requests_cannot_overspend_the_message_budget`,
      `test_the_global_spending_limit_holds_under_concurrency`, `test_token_budget_limits_the_size_of_a_request_and_then_blocks`,
      `test_budgets_reset_each_utc_day`).
- [ ] Phase gate checklist passed. Local items pass (record below); CI on the closing commit and
      the real-model evaluation are outstanding, so this phase is **not** complete.

**Progress record (2026-12-06, branch `phase-6-forecasting-rag`; not merged, not deployed).**
Design: [docs/forecasting.md](docs/forecasting.md), [docs/assistant.md](docs/assistant.md),
[docs/decisions.md](docs/decisions.md). Implemented:
- Forecasting: seasonal naive, ETS, gradient boosting; rolling-origin backtest, separate final
  holdout, sMAPE and MAE, empirical 80 % intervals, publishability checks; idempotent single-flight
  runs; `GET /forecasts`, `GET /forecasts/{skill}`, admin run endpoint; weekly scheduler for the
  forecast refresh only (**no recurring Adzuna ingestion**, guarded by a test). Migration `0010`.
- RAG: allow-listed shared corpus, chunking, full-text + pgvector hybrid retrieval with rank
  fusion, query-time eligibility, idempotent reindex. Migration `0011`. Real-model retrieval
  evaluation on a synthetic corpus: hybrid recall@5 **1.000**, MRR **0.971**.
- Assistant: official SDK adapter, read-only tools, consent for personal data, sentence-level
  verification (numbers from tools, citations from retrieved sources), SSE streaming, per-user
  and global budgets reserved atomically, usage ledger, cancellation-safe settlement, no chat
  content in logs. Migration `0012`. 57-question evaluation set with 10 injection cases and a
  harness (mock mode only, labelled as not a real result).
- Roadmaps: forecast growth in role priorities (λ = 0.5; unchanged without a published
  forecast, tested); roadmaps flagged stale when resources, prerequisites or forecasts change.
- Web: `/forecasts` and `/assistant` (consent, citations, budget, all states); header fixed to
  fit six items.

**Stabilisation and acceptance audit (2026-12-10, local changes not yet committed or in CI).** Full audit in [docs/phase6-acceptance.md](docs/phase6-acceptance.md): 53 of 60 checklist items complete (engineering 45/45, automated validation 8/9, real-world outcomes 0/6). This is a progress indicator, not completion.
- Status by outcome: (1) engineering implementation **complete**; (2) automated validation **complete locally** (585 backend tests passed twice in a row, 50 web tests, 3 browser journeys, lint, types, build, migrations, secret scan), CI on the new changes pending a push; (3) real-model evaluation **blocked** (credits and approval; about $2.55); (4) real-data forecast publication **blocked** (3 of 18 months; ingestion needs approval and Adzuna's terms need a decision); (5) resource catalog **blocked** (empty; 17 official-site candidates prepared, none approved); (6) CI: PR #10 passed, the new changes have not been through CI.
- Fixed: a racy disconnect test (it slept instead of waiting for the model call) and an evaluation-harness defect where provider errors counted as grounded answers (a dead provider would have scored 100 %). Added tests for the resource review workflow through the admin API, for spending caps with Redis down, and for a disconnect before the model call.

**Known limitations and what remains**
- **No forecast can be published on today's data**: all 1,888 series are `insufficient_data`
  (3 usable months against 18). Needs monthly ingestion over time (not enabled; needs approval)
  or a licensed historical dataset. Forecast accuracy on real demand is unmeasured.
- **Real-model evaluation not run**: groundedness (≥ 90 % gate) and real injection resistance
  are unmeasured until the owner provides `ANTHROPIC_API_KEY` and approves the cost
  (`python -m app.cli eval-assistant --real --yes`).
- The learning-resource catalog is empty, so the assistant can only say none is available.
- Answer checks are lexical; semantic faithfulness depends on the model.
- Adzuna's terms for quoting posting text in answers are unchecked.
- The API image grew from 1.23 GB to 2.02 GB (pandas, SciPy, statsmodels, scikit-learn).
- PR #10 merged as `feea4c1`; CI on `main` passed. Outstanding: the blocked outcomes above.

---

## Phase 7 â€” Next.js frontend and complete integration

**Objective.** Extend the Phase 4 Next.js foundation into a complete, polished web application
on top of the finished APIs, replacing the v1 Dash UI.

**Features**
- Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, Recharts.
- Typed API client generated from the OpenAPI schema.
- Auth pages and session handling with the httpOnly cookie flow.
- Student area: dashboard, profile and skills, resume upload and analysis, job matches,
  roadmap with progress, market intelligence, forecasts, career assistant (streaming chat).
- Faculty area: program curriculum upload and coverage/gap reports.
- Admin dashboard: platform stats, ingestion runs and triggers, taxonomy review queue, users
  and roles, model evaluation metrics, audit log.
- Loading, empty and error states for every view; responsive layout; accessibility (WCAG AA).
- v1 Dash UI retired once `docs/v1-parity.md` shows full parity in the new UI.

**Dependencies.** Phases 2â€“6 (all APIs in place); Phase 4 supplies the shared app shell, auth,
design system and typed API foundation.

**Deliverables.** `apps/web`, generated API client, CI job for the frontend, updated
`docs/v1-parity.md`.

**Testing requirements**
- Component tests (Vitest + React Testing Library) for forms, charts and state handling.
- Type check (`tsc`) and lint (ESLint) in CI.
- End-to-end tests (Playwright): register â†’ profile â†’ upload resume â†’ see gap â†’ roadmap â†’
  ask the assistant; faculty curriculum upload; admin ingestion trigger.
- Accessibility checks (axe) on main pages.

**Completion criteria**
- [ ] Every button and view is wired to a real endpoint; no placeholder data in the UI.
- [ ] Every dashboard number traces to an API response (spot-checked in E2E tests).
- [ ] E2E suites pass in CI.
- [ ] Full v1 parity confirmed; Dash retirement recorded in `docs/decisions.md`.
- [ ] Phase gate checklist passed.

---

## Phase 8 â€” Testing, security and deployment

**Objective.** Production readiness: hardened, measured, deployed and documented.

**Features**
- Test coverage gates (backend â‰¥ 80% lines), load test of key endpoints (k6), slow-query review
  and indexes.
- Security review: dependency audit (pip-audit, npm audit), container scan (Trivy), OWASP
  top-10 checklist, secrets in AWS Secrets Manager, HTTPS everywhere, proxy-header trust
  limited to the load balancer.
- AWS deployment: Terraform-provisioned EC2 host running the Compose stack, managed backups
  for Postgres, TLS, logs and basic alerting.
- CD pipeline: build and push images to ECR on `main`, deploy with migrations, health-checked
  rollout, documented rollback.
- Lock files regenerated on Linux (adds `uvloop`).
- Operations docs: runbook, backup/restore procedure, incident checklist; final architecture
  and API docs.

**Dependencies.** Phases 0â€“7.

**Deliverables.** `infra/terraform/`, deploy workflow, `docs/runbook.md`, `docs/security.md`
update, load-test scripts and results, public demo URL.

**Testing requirements**
- Full suite green, coverage gate met.
- Load test results recorded against agreed targets (e.g. p95 latency for read endpoints).
- Restore from backup tested at least once.
- Smoke tests run automatically after each deploy.

**Completion criteria**
- [ ] No high or critical findings open in dependency and container scans.
- [ ] Application deployed on AWS over HTTPS; smoke tests pass after deploy.
- [ ] Rollback and backup restore each performed once and documented.
- [ ] Load-test results recorded here.
- [ ] Runbook and final docs complete.
- [ ] Phase gate checklist passed.

---

## Change log

| Date | Change |
|---|---|
| 2026-12-04 | Phase 4 comparison diagnosis found a Phase 3 PDF parsing gap: textless pages made from dense vector outlines were not OCRed. Fixed per-page detection and extraction metadata; blank and sparse vector pages remain skipped. Synthetic vector-text analysis now checks OCR recovery through sections, skill extraction and exact evidence offsets. Focused OCR/resume/extraction/matching unit tests: 133 passed, one unrelated pre-existing feedback assertion deselected; Ruff lint/format passed. Phase 1â€“3 evaluation data and expected results are unchanged. |
| 2026-12-01 | Phase 3 closed: PR #6 merged to `main` as `4189172`; GitHub reported 3 checks passed. Candidate B nDCG@10 remains 0.8267. Phase 4 approved as Cowork; Phase 4 is the architecture/planning gate followed by implementation only after owner approval. Re-sequenced prior roadmap phases without dropping scope: learning roadmaps â†’ Phase 5, forecasting/RAG â†’ Phase 6, full Next.js integration â†’ Phase 7, testing/security/deployment â†’ Phase 8. The reusable Next.js foundation begins in Phase 4. |
| 2026-11-16 | Roadmap created (Phases 0â€“7). Phase 0 build committed in `df10e63`; Docker verification pending. |
| 2026-11-18 | Phase 0 verified locally: Compose stack healthy, migrations round trip, 23 tests pass, worker ping. Fixed host-port clash and Windows `localhost` delay. Only the CI run remains. |
| 2026-11-18 | Phase 1 started on owner instruction. Built: migration `0002` (18 tables), taxonomy seed (110 skills / 467 aliases / 14 roles), Adzuna + file ingestion with run tracking and dedup, extraction v2, curriculum parser + graded coverage, demand series, gap (+ by role), trends, recommendations, 25 API paths, Celery tasks, CLI, `docs/schema.md`, `docs/v1-parity.md`. 169 tests pass (148 unit, 21 integration). 4 of 8 criteria met; remaining ones need the Adzuna key, a real syllabus, labelled postings and a CI run. |
| 2026-11-18 | First real data: Adzuna key configured (in `.env` only), 2,151 real postings ingested and extracted. 5 of 8 Phase 1 criteria met. |
| 2026-11-18 | PR #1 merged; CI green on `main` â†’ **Phase 0 complete**. Post-merge verification of Phase 1: fixed model/migration index drift, truncated-word false matches (extractor 2.1, all postings re-extracted) and test isolation; documented Adzuna timestamp offset. 175 tests pass. F1 and real-syllabus checks still open. |
| 2026-11-20 | Owner approved: parity reading (criterion ticked), a public syllabus, and a labelling process (Claude drafts blind, owner reviews). Real syllabus (Pondicherry University B.Tech CSE 2023-24) uploaded and parsed: fixed two parser bugs (two-digit course codes, reference lists read as content) and three ambiguous aliases (ruby, bootstrap, "system design"); all postings re-extracted, curriculum re-graded. Draft labels for 120 postings: provisional F1 0.955. 185 tests pass. 6 of 8 criteria met; open: owner label review â†’ final F1 + CI threshold â†’ phase gate. |
| 2026-11-21 | Owner review feedback applied. Taxonomy 110 â†’ 118 skills (test automation split from unit testing; manual, exploratory and regression testing; React Native; Tailwind CSS; Pega; Pega Smart Dispute), no slug removed. Role `software-development-manager` added (36 previously unclassified postings), `reclassify-roles` command. Labelling rules revised (company descriptions and role names in titles not labelled). Labelling page: review flags, explicit review marks, navigation, highlighting, JSONL restore; export keeps the same schema and records unreviewed rows; evaluator rejects duplicate ids. All postings re-extracted. Provisional F1 on the unreviewed draft 0.921 (stale draft labels; flagged for review). |
| 2026-11-21 | Owner delivered the reviewed ground truth (`extraction_v1.jsonl`, 120 postings, git-ignored). Evaluated with no records skipped: micro P 0.908 / R 0.943 / **F1 0.925** (95 % CI 0.893 to 0.953), macro F1 0.812 (all skills) / 0.912 (labelled skills). Pipeline cross-check: identical predictions for all 120. 17 of 32 errors come from labels that predate the 2026-11-21 skills. Report: `reports/extraction_v1_eval.md`. Evaluator gained per-skill and macro metrics. F1 criterion ticked; 7 of 8 criteria met. The 8th, the phase gate, is open: CI threshold agreement and a green CI run. |
| 2026-11-21 | Owner decisions: F1 gate threshold 0.89, run locally before each phase closes (labelled set stays private); optional changes deferred. Local gate passed (F1 0.9252). Phase 1 PR opened for review; Phase 1 is not complete until it is reviewed, merged and CI is green. |
| 2026-11-21 | PR #2 merged (`7bcfd98`). Post-merge verification: CI green on PR and `main` (runs 44910055396, 44912030930); local F1 gate passed (0.9252 â‰¥ 0.89); 204 tests and all static checks pass; stack healthy; no private data or secrets in history. **Phase 1 complete.** Phase 2 needs the owner's approval to start. |
| 2026-11-21 | **Phase 2 started** on the owner's instruction, with the proposal's recommended defaults (docs/decisions.md). Built: migration `0003` (6 tables); argon2id passwords, JWT access tokens and rotating refresh cookies with reuse detection; lockout and Redis rate limits; roles plus faculty program assignments; access rules on all 50 operations (21 new); profiles, skills inventory, account deletion, audit log, log redaction; a `create-user` CLI and `docs/security.md`. 256 tests pass. 6 of 7 criteria met; the phase gate awaits CI and review. |
| 2026-11-21 | PR #4 merged (`0039bf7`). Post-merge verification: CI green on the PR and on `main` (runs 44923254876, 44923736829); 256 tests and all static checks pass; migration round trip on the test database; live auth check against the stack built from `main`; local F1 gate passed (0.9252 â‰¥ 0.89). **Phase 2 complete.** Phase 3 needs the owner's approval to start. |
| 2026-11-23 | **Phase 3 started** on the owner's instruction. Decisions: owner provides 5+ real resumes; relevance labels drafted by Claude and reviewed by the owner; no Anthropic key yet (graceful degradation); fastembed/ONNX instead of sentence-transformers (same model). Built: migration `0004`, hardened PDF/DOCX upload with worker-only parsing, section/contact/skill analysis with exact offsets, 8 deterministic ATS checks, grounded Claude feedback, posting and resume embeddings with an HNSW index, explainable matching, nDCG tooling and a grading page. Fixed during verification: an ATS bullet-detection flaw and country-level locations scored as mismatches (33 % of postings). 313 tests pass. 3 of 6 criteria met. |
| 2026-11-23 | All 5 owner resumes were image-only PDFs, so OCR was added (owner-approved): RapidOCR 3.10 on ONNX Runtime, image pages only, offsets and page boxes per OCR line, a quality gate (approved 200 chars / 0.80 confidence / 30 % of lines below 0.70, plus a 12 px text-height rule added after a 40 DPI scan passed with wrong text), and no partial data on failure (migration `0005`). Fixed on real resumes: headings joined with their row, headings without spaces, a phone run into the email, missing heading variants, and an unreadable model cache in Docker. All 5 resumes analysed (confidence 0.978-0.990, ATS 55-95). 339 tests pass. 4 of 6 criteria met. |
| 2026-11-23 | Matching relevance set reviewed by the owner (121 postings, 5 resumes, 4 draft grades changed). **nDCG@10 = 0.446** (0.328-0.530 per resume). Baselines: semantic only 0.627, random 0.501. Issues: the skill-overlap score saturates on postings with few skills, and students with internships are classed mid level. Fixes proposed, not applied. The criterion stays unticked until they are fixed and re-evaluated (owner chose option b). No gate set. Still 4 of 6 criteria met. |
| 2026-11-23 | Ranking fixes applied (owner-approved): skill overlap shrunk toward neutral by a prior of two required skills; postings of unknown level score neutral; graduation year from the profile or the resume's education section (ongoing degree = studying); internships alone make a student entry level (`services/resume/experience.py`). Weights and labels unchanged. All 5 resumes now entry level (were mid). Condensed-list nDCG@10 0.446 â†’ 0.687 (each resume up 0.05-0.43; above semantic-only 0.627 and random 0.501). The standard protocol gives 0.449, biased by 24 ungraded postings now in the top 10. 359 tests pass. The criterion stays unticked until the new postings are graded and a gate is set. Still 4 of 6 criteria met. |
| 2026-11-23 | Independent evaluation preparation started (owner's request): fresh pools `matching_v2` from the updated ranking for the same 5 resumes, 134 postings (58 new, 76 also in v1), covering the updated, semantic-only and skill-score top 10s plus 5 random postings each. A human-only grading page with no drafts, scores, ranks or selection method, in title order. The v1 labels and reports are preserved by checksum. Validation passed. No score computed. Criterion unticked. Still 4 of 6 criteria met. |
| 2026-12-05 | **Phase 4 reconciled to complete** (PR #7 merged, accessibility confirmed by the owner; remote check results not verified here). **Phase 5 started** on the owner's instruction and implemented: gap reports for role or job, reviewed prerequisite graph and resource catalog, versioned roadmaps with progress and evidence history, migrations `0008` and `0009`, `/roadmaps` web page. Local gates: 457 backend tests, 27 web tests, 2 browser journeys, lint, types, build, migration round trip, extraction F1 0.9252. Not yet committed; CI outstanding, so Phase 5 stays in progress. |
| 2026-12-05 | **Phase 5 complete.** PR #8 opened; the first CI run failed the browser accessibility scan (colour sampled mid-transition), fixed in `342da38`; all five checks passed on that commit. PR #8 was merged as `04d8caf` and all five checks passed again on `main`. Nothing deployed. Phase 6 not started and needs approval. |
| 2026-12-06 | **Phase 6 implemented on branch `phase-6-forecasting-rag` (not merged; 2 of 5 criteria met).** Forecasting (3 models, rolling-origin backtest, holdout, intervals, publishability), hybrid RAG, the Claude career assistant with consent, verification and budgets, forecast-based roadmap priorities with staleness flags, `/forecasts` and `/assistant` pages, migrations `0010`-`0012`. Local gates: 580 backend tests, 50 web tests, 3 browser journeys, lint, types, build, migration round trip, extraction gate 0.9252. Real-model assistant evaluation not run (needs the owner's key); no forecast is publishable on the current data. Phase 6 stays in progress. |
| 2026-12-10 | **Phase 6 stabilisation audit (still In progress).** Two consecutive clean full backend runs (585 passed), 50 web tests, 3 browser journeys. Fixed a racy disconnect test and an evaluation harness defect (provider errors scored as grounded). Re-measured real data: still 3 usable months of 18. Reviewed Adzuna's terms (commercial analysis and aggregation need written agreement; attribution required). Real-model evaluation estimated at about $2.55 and blocked on credits and approval; resource catalog empty, 17 official-site candidates prepared for admin review. Local changes uncommitted. Nothing pushed or deployed. |
| 2026-12-12 | **Phase 6 re-audit (still In progress; no criterion changed).** Re-measured on `chore/phase-6-completion-audit`: 0 catalog resources, 17 candidates all HTTP 200, 4 months of posting history, 591 backend tests passed, 50 web tests, lint, types and build pass; browser E2E could not run (Docker BuildKit error twice). Found and fixed a real defect: the real-model evaluation would have crashed at question 21 on the per-user daily caps. Still blocked on the owner: catalog import and approval, the $2.55 real-model evaluation, and real forecast data and Adzuna terms. Details in [docs/phase6-acceptance.md](docs/phase6-acceptance.md). |

## Quality and change-separation audit update (2026-12-05)

- API: full suite **442 passed**; separate Phase 3 OCR tests **28 passed**; separate Phase 4 Cowork unit/integration tests **50/24 passed**. Ruff check and format passed; Mypy passed for 94 source files. The audit removed one obsolete PyMuPDF `type: ignore` that Mypy had flagged as unused.
- Web: **15 tests passed** across five files; ESLint, TypeScript and production build passed.
- The isolated browser accessibility flow passed (one complete user journey) after correcting a test assumption about tab-order and waiting for async controls to re-enable. axe WCAG 2.0/2.1 A/AA and document-overflow scans passed at 390, 768 and 1280 px on login, setup, comparison and suggestions screens. The run covered keyboard sign-in, skip link, setup controls, export reachability, and keyboard activation of upload, compare, consent, suggestion review, version history/restore and PDF export.
- Remote GitHub CI is not available for this local branch: it has no remote feature ref, the workflow has no manual dispatch trigger, and no GitHub authentication/connector is configured. The latest public run inspected is the successful `main` run for the common base commit from 2026-12-01; its jobs predate the current Cowork web/E2E workflow, so it is not Phase 4 evidence.
- Human screen-reader and device review, complete manual keyboard traversal, and semantic evidence validation remain open. The release gate is not complete; do not call Phase 4 production-ready.
- `docs/metrics.md` historical Phase 0-3 content was recovered directly from the `HEAD` blob. The Phase 0-3 prefix matches `HEAD` exactly and numeric tokens in all 122 historical metric-table rows compare equal to the pre-recovery working version. The preserved pre-recovery file and a hash-verified snapshot remain outside the repository; no ignored evaluation data was read or changed.
