# Skill Gap Radar project changelog

This is the living, evidence-backed project record. It separates shipped code from roadmap
intent and distinguishes local verification from merged CI and production deployment. The
roadmap remains the source of phase status and acceptance gates: [ROADMAP.md](ROADMAP.md).

## 2026-12-06 - Phase 6 forecasting and career assistant (implemented; not merged, not complete)

**Added**
- Demand forecasting: seasonal naive, ETS and gradient boosting compared by rolling-origin
  backtest with a separate holdout, sMAPE/MAE and 80 % intervals. A forecast is published only
  with at least 18 consecutive months of 30+ postings, holdout sMAPE at most 30 % and a win over
  the baseline; otherwise the API and page say why and show no numbers.
- Forecast API, admin run endpoint, idempotent single-flight runs, and a scheduler that refreshes
  forecasts weekly from stored data. Recurring Adzuna ingestion is **not** enabled.
- Hybrid retrieval (full-text + pgvector) over approved resources, curriculum units, postings and
  help pages; resumes and other private data are never indexed.
- Career assistant on the official Anthropic SDK: read-only tools, consent for personal data,
  server-side checks that numbers come from tools and citations from retrieved sources, SSE
  streaming, per-user and global budgets, usage ledger.
- Role roadmap priorities include forecast growth (weight 0.5, only for published forecasts);
  roadmaps are flagged stale when resources, prerequisites or forecasts change.
- `/forecasts` and `/assistant` web pages; migrations `0010`-`0012`; 57-question assistant
  evaluation set and harness. Docs: [docs/forecasting.md](docs/forecasting.md),
  [docs/assistant.md](docs/assistant.md).

**Changed**
- App header shows icons only below 1024 px (labels from `lg`) so six items fit.
- OpenAPI spec and generated types refreshed (102 operations on 80 paths).

**Fixed during verification**
- ETS was silently skipped at 9 months of history; the minimum training window is now 10 and the
  run records which models were evaluated.
- The assistant evaluation harness deleted real help pages when planting a test document; it is
  now additive only.
- Browser accessibility: an ARIA id containing a space, and a mobile grid that overflowed.

**Verified locally:** 580 backend tests, 50 web tests, 3 browser journeys (no retries), lint,
types, build, migration round trip, `alembic check`, extraction gate 0.9252, Gitleaks.

**Not done / limitations:** no real-model assistant evaluation (needs the owner's API key); no
forecast is publishable on the current data (3 usable months of 18 needed); the resource catalog
is empty; remote CI and merge are pending. Nothing deployed.

## 2026-12-05 - Phase 5 learning roadmaps (complete; PR #8 merged as `04d8caf`)

**Added**
- Gap reports for a target role or job posting, keeping resume, self-declared, Cowork, related
  and no-evidence states distinct, with a documented deterministic priority formula.
- Prerequisite graph with admin review and cycle rejection; learning-resource catalog with
  review. Both start empty: no unverified link or dependency is seeded.
- Versioned roadmaps with milestones, progress, dates, append-only history and recalculation
  that keeps completed work; skill-evidence history.
- `/roadmaps` web page; migrations `0008` and `0009`. Details: [docs/learning.md](docs/learning.md).

**Changed**
- App header: brand text and account email now appear from the large breakpoint, so the added
  navigation item fits at 390 and 768 px.
- Skill, resume, profile-target and Cowork changes mark active roadmaps stale and record
  evidence history.

**Verified locally:** 457 backend tests, 27 web tests, 2 browser journeys, lint, types, build,
migrations, extraction gate.

**Remote CI:** all five checks passed on `342da38` after one fix to the browser accessibility
test's timing, and again on `main` after PR #8 was merged as `04d8caf`.

**Known limitations:** the resource catalog and prerequisite graph are empty; there is no admin
web page; some roles need more job-posting data before they can be planned; there is no resume
picker; skill evidence history is not backfilled; approving a resource or prerequisite does not
automatically flag existing roadmaps for recalculation. Nothing has been deployed and
production readiness is not claimed.

## Project status at 2026-12-06

- Phases 0-3 are complete. Phase 3 was merged to `main` in PR #6 (`4189172`); the recorded
  matching evaluation is Candidate B nDCG@10 **0.8267** on `matching_v3`.
- Phase 4 is complete: PR #7 is merged (`503022c`) and the owner confirmed accessibility.
  Evidence validation is lexical, with no semantic-equivalence guarantee.
- Phase 5 is complete: PR #8 is merged (`04d8caf`).
- Phase 6 is implemented on branch `phase-6-forecasting-rag` and in progress: not merged; the
  real-model assistant evaluation has not run and no forecast is publishable on current data.
- Phases 7-8 are planned, not implemented. Phase 4 started a reusable Next.js foundation; that
  does not mean Phase 7 is complete. No deployment or production readiness is claimed.

## 2026-12-05 - Phase 3 vector-text OCR correction

- PDF pages with insufficient text-layer content now trigger OCR for embedded images or dense,
  repeated small vector paths that resemble outlined text. Blank and sparse vector-art pages are
  skipped. Per-page extraction records `text`, `ocr` or `none`; the document method summarizes
  the sources actually processed.
- Added a vector-drawn resume regression fixture plus blank, sparse-art and dense non-text scatter
  artwork coverage. The resume OCR test module passed **28 tests**. The full API suite passed
  **442 tests** after this test was added. Phase 1-3 evaluation data and numeric results are
  unchanged.
- This parser correction is prepared as a separate Phase 3 change from the Phase 4 Cowork
  implementation.

## 2026-12-04 - Cowork match score and requirement explanations

- Implemented a deterministic, importance-weighted Cowork score from persisted classifications.
  It uses the Phase 3 requirement weights (required 1.0, unspecified 0.7, nice-to-have 0.4),
  classification values (supported 1.0, related 0.5, missing 0.0), and requires at least three
  distinct valid job requirements plus validated resume skill evidence. Insufficient inputs return
  a null score with a reason. The Phase 1-3 composite matcher and evaluation data are unchanged.
- The session API now includes score counts, formula metadata, score eligibility, deterministic
  explanations, source excerpts, and only resume evidence whose stored offsets and quote hash
  validate against the relevant immutable version. Missing requirements receive no resume ranges
  and are explicitly described as an absence of parsed evidence, not proof the candidate lacks a
  skill.
- Cowork displays the score and coverage counts alongside a readable requirement breakdown with
  classification, importance weight, explanation, resume evidence, and job-source evidence.
- Verification: full backend suite **442 passed**; frontend **15 tests passed**, ESLint,
  TypeScript, and production build passed. Ruff check/format passed on changed Python files.
  A subsequent quality audit removed the now-unused PyMuPDF type-ignore and confirmed repository-
  wide Mypy passes on all 94 API source files.

## Phase 0 - Infrastructure and project setup (complete)

- Established the monorepo, FastAPI app factory, async SQLAlchemy, Alembic, PostgreSQL with
  `pgvector`/`pg_trgm`, Redis/Celery, Docker Compose and GitHub Actions CI.
- Added request IDs, standard error responses, security headers, health/readiness checks and
  non-root multi-stage API image.
- Verification recorded in ROADMAP: migration round-trip, service readiness, worker ping,
  23 tests and GitHub Actions run 44274767002 passed on `main` at `12f10ff`.
- Evidence: `docker-compose.yml`, `apps/api/app/`, `apps/api/alembic/versions/`,
  `.github/workflows/ci.yml`, ROADMAP Phase 0. Status: implemented, locally verified and CI
  verified; no production deployment claimed.

## Phase 1 - Skill taxonomy and job posting dataset (complete)

- Implemented a curated skill taxonomy, aliases and role catalog; ingestion for Adzuna and
  licensed CSV/JSON sources; deduplication, ingestion run tracking and Celery processing.
- Implemented taxonomy-backed skill extraction with context disambiguation and evidence spans,
  curriculum PDF parsing and skill coverage, demand series, gap analysis, trends and
  recommendations. Preserved v1 learning content as labelled editorial data.
- Loaded 10 Adzuna ingestion runs (nine role searches). The taxonomy began at 110 skills, 467
  aliases and 14 roles, then expanded to 118 skills with reviewed additions. Historical rollout
  recorded 25 API paths; this is not asserted as the current route count.
- Labelled extraction set: 120 postings. Local evaluation: micro precision **0.9083**, recall
  **0.9429**, F1 **0.9252**, above the agreed 0.89 gate; macro F1 0.812 across all labels and
  0.912 across 65 labelled skills. Labels/evaluation data are private and excluded from Git. Phase closure recorded 204 passing tests; the subsequent Phase 2 closure recorded 256.
- Evidence: migration `0002`, `apps/api/app/services/extraction/`, `apps/api/app/services/`
  modules for ingestion/curriculum/analytics, `apps/api/tests/`, `docs/metrics.md`,
  `docs/v1-parity.md`, ROADMAP Phase 1. Status: implemented, tested, locally evaluated and
  merged; Phase 1 CI/merge evidence is recorded in ROADMAP.

## Phase 2 - Authentication, user management and profiles (complete)

- Added registration/login, short-lived JWT access tokens, rotating HttpOnly refresh cookies,
  logout/revocation, password change, role-based access control, student profiles and skills,
  admin operations and audit records.
- Applied owner-scoped data access, account/password protections, request validation and rate
  limits. Email verification, email password reset and MFA are not implemented; see
  `docs/security.md`.
- Evidence: migration `0003`, `apps/api/app/api/v1/auth.py`, `me.py`, `admin.py`, auth service
  and dependencies, auth/access integration tests, ROADMAP Phase 2. Phase closure recorded 256 passing tests, migration
  round-trip and post-merge CI. Status: implemented, tested and merged; evidence is recorded in ROADMAP.

## Phase 3 - Resume parsing and intelligent job matching (complete)

- Added private PDF/DOCX uploads, worker-side parsing and defenses, resume sections, skill
  evidence offsets, ATS checks, optional grounded Anthropic feedback, job/resume embeddings,
  vector retrieval and explainable Candidate B ranking.
- Added OCR for image-only PDFs using RapidOCR/ONNX Runtime with page spans and a scan-quality
  gate. Five owner-provided image-only resumes were parsed locally for verification; their
  contents and identities are intentionally not included here.
- Embedded 2,151 postings with 384-dimensional all-MiniLM-L6-v2 vectors using fastembed/ONNX in
  47 seconds in the worker container (recorded local run). OCR confidence on the five private
  resumes was 0.978-0.990; recorded processing was 3.5-5.4 seconds per page locally and 4-24
  seconds per resume in the worker. These are measured test-run observations, not service-level
  guarantees.
- Independent `matching_v3`: 136 postings for five resumes, 27 new postings versus earlier
  pools, blind owner grading. Candidate B weights are semantic 0.60, skills 0.20, seniority
  0.10, location 0.10. Mean nDCG@10 **0.8267** (per-resume values 0.8781, 0.8921, 0.8507,
  0.8316, 0.6810), versus semantic-only 0.6304, random 0.5482 and skill overlap 0.5185.
- Phase closure recorded 359 passing tests (308 unit, 51 integration), migrations `0004` and
  `0005` round-trip, and three GitHub checks passed after PR #6 merged. The later Phase 4 local
  suite has 390 passing backend tests; counts refer to different snapshots and must not be
  conflated.
- Evidence: migrations `0004`/`0005`, `apps/api/app/services/resume/`,
  `apps/api/app/services/matching/`, `apps/api/app/services/resume/ocr.py`, matching evaluation
  CLI and private `matching_v3` evaluation records, `docs/metrics.md`, ROADMAP Phase 3. Status:
  implemented, evaluated, merged; no modification to Phase 3 scores or labels is part of Phase 4.

## Phase 4 - Cowork resume tailoring (implementation complete; release gate open)

- Added owner-scoped Cowork sessions and job snapshots, deterministic job requirement
  comparison, evidence annotations, explicit session-scoped Anthropic consent/revocation,
  excerpt minimization, suggestion lifecycle, immutable resume versions, guarded accept/edit,
  reject, history, restore-as-new-version, version diffs and selectable-text PDF export.
- Added a Next.js App Router / React / TypeScript / Tailwind foundation, authentication provider,
  typed API layer, shared shell, resume/job setup and Cowork workspace. This is the platform base
  future phases can extend, not completion of Phase 7.
- Added migrations `0006` and `0007`. Fresh final verification on 2026-12-03: backend suite with
  `RUN_INTEGRATION=1` **428 passed in 184.78 seconds**, including the Cowork integration/PDF tests,
  37 synthetic adversarial rewrites and a job-prompt injection assertion; frontend tests **14
  passed across 5 files**; frontend lint, TypeScript, production Docker build, Ruff lint/format,
  Mypy (94 source files), Alembic check and `git diff --check` passed. A previous 390-test run was
  an earlier snapshot and is superseded. Results are local, not a remote CI run.
- Added isolated Chromium E2E using synthetic resume/job data and a test-only Celery worker
  provider. The full flow passed: login, upload/parse, compare, explicit consent, mocked
  suggestions, accept/reject/edit, history/diff/restore, current-version PDF export, original
  source hashes, cross-user denial and consent revocation. axe WCAG 2.0/2.1 A/AA scans passed on login, setup, comparison and suggestions at 390, 768 and
  1280 px, with no document-level horizontal overflow. Keyboard sign-in, skip-link navigation and
  key workflow actions passed. No live
  Anthropic request was made.
- Fixed full-suite OCR contention by bounding ONNX intra-op threads. API, Postgres, Redis and
  worker were healthy during the local Docker verification; the web server was not running.
- **Resume parsing follow-up (verified 2026-12-04):** OCR now detects textless PDF pages with
  dense outlined vector text, records each PDF page's extraction method, and avoids OCR on blank
  or sparse vector-art pages. A synthetic vector-text resume verifies recovered sections,
  skills and exact evidence offsets. The focused OCR/resume/extraction/matching unit run passed
  133 tests (one unrelated pre-existing feedback assertion was deselected); Ruff lint and format
  checks passed. No Phase 1–3 evaluation data or expected results changed.
- Remaining release blockers: remote CI has not run on this branch; manual screen-reader/device
  and full visual contrast review have not been performed; the synthetic corpus is not a
  human-labeled semantic evaluation. Evidence validation remains lexical and cannot guarantee
  semantic equivalence or defeat every prompt injection. The pre-existing API
  image was stale and returned 404 during inspection, but the isolated E2E rebuilt and tested
  current branch images. Details and limitations are in [docs/cowork.md](docs/cowork.md) and
  [docs/security.md](docs/security.md).
- Evidence: migrations `0006`/`0007`, `apps/api/app/api/v1/cowork.py`,
  `apps/api/app/services/cowork.py`, `apps/api/app/services/cowork_pdf.py`,
  `apps/web/src/features/cowork/`, `apps/web/e2e/`, `apps/api/tests/integration/test_cowork.py`,
  `apps/api/tests/unit/test_cowork_pdf.py`, `apps/web/src/features/cowork/*.test.tsx`,
  `docs/metrics.md`, ROADMAP Phase 4. Status: implemented and locally tested; browser and release
  gate incomplete; not merged or deployed.

## Phase 5 - Personalized learning roadmaps (planned; not started)

- Planned: student gap-driven roadmaps, curated resources, tracked progress, and updates when
  skills change. No roadmap service, endpoint or student roadmap UI is claimed as implemented.
- Evidence: planned scope only in ROADMAP Phase 5 and `docs/decisions.md`. Status: not started.

## Phase 6 - Demand forecasting and RAG career assistant (planned; not started)

- Planned: per-skill demand forecasting with backtesting, prediction intervals, a grounded RAG
  assistant, citations, live data tools, and token/rate budgets. Existing demand analytics and
  embeddings from earlier phases are prerequisites, not the planned forecast or RAG features.
- Evidence: planned scope only in ROADMAP Phase 6. No forecasting model, RAG index or career
  assistant is claimed as implemented. Status: not started.

## Phase 7 - Next.js frontend and complete integration (planned; partial foundation exists)

- Phase 4 created the shared Next.js shell, auth, API client and Cowork pages. The planned
  complete student/faculty/admin experience, Phase 5/6 screens, full v1 Dash parity and
  Playwright end-to-end suite are not implemented or verified.
- Evidence: `apps/web/`, `docs/v1-parity.md`, ROADMAP Phase 7. Status: foundation implemented;
  phase incomplete and not started as a full integration phase.

## Phase 8 - Testing, security and deployment (planned; not started)

- The repository has local and historical CI checks, security controls, Docker Compose and
  secret scanning. These do not constitute the planned Phase 8 security/deployment phase.
- Planned but not implemented/verified: Terraform/AWS deployment, production operations,
  backup/restore and incident runbooks, load testing and agreed latency objectives. No
  production deployment is claimed.
- Evidence: `ROADMAP.md` Phase 8, `docs/security.md`, Docker and CI config. Status: not started.

## Verified project technology and competency record

| Area | Demonstrated by implemented code | Evidence/status boundary |
|---|---|---|
| Languages and backend | Python 3.12, FastAPI, Pydantic, async SQLAlchemy, REST/OpenAPI, Celery | Implemented and tested in `apps/api`; project experience, not an employment credential |
| Frontend | Next.js App Router, React, TypeScript, Tailwind CSS, Vitest/Testing Library | Phase 4 foundation and Cowork UI implemented; full platform integration is incomplete |
| Data/database | PostgreSQL, `pgvector`, `pg_trgm`, Redis, Alembic, relational design, JSONB | Implemented for phases 0-4; migrations and local checks recorded |
| Data engineering | Adzuna connector, file imports, deduplication, ingestion runs, skill taxonomy, curriculum and posting preprocessing | Phase 1 implementation; no current claim of a continuously operated production pipeline |
| NLP/ML/IR | PhraseMatcher taxonomy extraction, evidence spans, fastembed/ONNX embeddings, HNSW retrieval, explainable weighted ranking, F1/nDCG evaluation | Implemented and evaluated; metrics retain dataset/protocol context above |
| Document processing | PDF/DOCX validation/parsing, RapidOCR, page spans, PDF text generation | Implemented and locally tested; OCR page refs have documented format limitations |
| AI/LLM | Anthropic integrations for optional feedback and Cowork suggestions, prompt structuring, excerpt minimization, schema/evidence filtering | Implemented with mocked tests; no live Phase 4 Anthropic call in release verification; semantic guarantees are limited |
| Security | JWT/refresh-cookie auth, role/owner checks, rate limiting, input validation, consent records, secret scanning | Implemented/tested in scope; complete security audit and production hardening remain open |
| DevOps/quality | Docker, Compose, GitHub Actions, Ruff, Mypy, Alembic checks, Pytest, Vitest | Local checks and historical CI have evidence; current branch remote CI not run |
| Cloud/deployment | No cloud deployment or Terraform implementation verified | Planned Phase 8 only; do not claim AWS/cloud deployment experience from this project |
| RAG/forecasting | No project implementation verified | Planned Phase 6 only; do not claim working RAG/forecasting skills based on this repository |

## Draft project resume bullets (verify personal ownership before use)

- Built a FastAPI/PostgreSQL career-intelligence platform with taxonomy-backed job-skill
  extraction, asynchronous ingestion and curriculum/gap analytics; measured extraction F1 of
  0.9252 on a reviewed 120-posting labelled set (private evaluation data).
- Implemented semantic job retrieval and explainable four-factor ranking; Candidate B reached
  nDCG@10 0.8267 on the independently graded 136-posting `matching_v3` set, above the
  same-set semantic-only baseline of 0.6304.
- Developed worker-based PDF/DOCX resume parsing and OCR for image-only PDFs; verified five
  private test resumes with character-weighted OCR confidence between 0.978 and 0.990.
- Implemented a consent-gated resume-tailoring workflow with immutable versions, source-range
  validation and on-demand PDF export; local Phase 4 verification passed 428 backend tests and
  14 frontend tests. The isolated full-flow browser test and automated axe scans passed; remote
  CI, manual screen-reader review and semantic evidence-validation assurance remain open. The Playwright responsive checks are automated viewport checks, not manual device testing.

These are project accomplishment drafts, not claims about employment, customer adoption,
production traffic, deployment, or qualifications outside the repository evidence.

## Interview topics supported by the implementation

- API boundaries, async request handling, authentication, refresh-token rotation and object-level
  authorization.
- Relational schema design, Alembic migration strategy, cascade/retention behavior and immutable
  version records with optimistic concurrency.
- Background work with Celery/Redis, failure states, OCR CPU thread bounds and container resource
  behavior.
- Taxonomy-based extraction, ambiguous aliases, evidence spans, ranking features, graded
  relevance, nDCG@10, baselines and evaluation leakage control.
- PDF/DOCX parsing limits, OCR quality gates, offsets/page references and Unicode-safe edits.
- AI consent, prompt injection as untrusted data, excerpt minimization, output validation,
  lexical factual checks and limits of automated semantic assurance.
- Docker/Compose and CI workflow design; distinction between local checks, remote CI and actual
  production operations.

## Changelog maintenance

When a later phase is approved, add its verified implementation, tests, metrics and source
references here. Keep planned work clearly labelled until code and acceptance evidence exist.
Never include evaluation text, personal resume content, contact details, credentials or tokens.
