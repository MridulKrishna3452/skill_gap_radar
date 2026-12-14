# Project metrics ledger

Measured numbers for SkillRadar AI 2.0, recorded phase by phase, for reporting the project (for
example on a resume). **Every number here was measured, with the date and the source.** None is
estimated or rounded up. When a number changes, add a new dated row instead of overwriting the
old one, so the history stays visible. Caveats next to a number belong with it whenever the
number is quoted.

Sources used below:
- **DB**: SQL on the development database.
- **API**: a live call to the running API.
- **tests**: `pytest` with `RUN_INTEGRATION=1`.
- **code**: counting lines and files in the repository.
- **report**: `reports/extraction_v1_eval.md`.

---

## Phase 0: Infrastructure and project setup (✅ complete 2026-11-18)

| Metric | Value | Source / date |
|---|---|---|
| Docker Compose services | 5 (Postgres + pgvector, Redis, migrate, FastAPI API, Celery worker) | `docker-compose.yml`, 2026-11-18 |
| CI jobs | 3 (lint + types + tests, secret scan, Docker image build) | `.github/workflows/ci.yml` |
| Tests at phase close | 23 | change log, 2026-11-18 |
| CI run that closed the phase | green on `main` @ `12f10ff` (run 44274767002) | GitHub Actions, 2026-11-18 |

## Phase 1: v1 functionality on real data (✅ complete 2026-11-21)

### Phase close

| Metric | Value | Source / date |
|---|---|---|
| Closing commit | `7bcfd98` (merge of PR #2) | GitHub, 2026-11-21 |
| CI on closing commit | green: 3 of 3 jobs on PR run 44910055396 and `main` run 44912030930 | GitHub Actions, 2026-11-21 |
| Completion criteria | 8 of 8 met | ROADMAP.md |
| Local F1 gate | `cd apps/api && python -m app.cli eval-extraction --path ../../data/eval_sets/extraction_v1.jsonl --min-f1 0.89` (the labelled set is private, so this is run locally before each phase closes) | data/eval_sets/README.md |

### Data pipeline (real data, Adzuna India API)

| Metric | Value | Source / date |
|---|---|---|
| Real job postings stored | **2,151** | DB, 2026-11-21 |
| Ingestion runs | 11 (2,300 postings fetched) | DB `ingestion_runs` |
| Duplicates caught by dedup | **149** (6.5 % of fetched); 0 duplicate rows stored | DB; `fetched = inserted + duplicates` for every run |
| Re-fetch idempotency | re-fetching a live page: 50 of 50 recognised as duplicates, 0 inserted | run 11, 2026-11-18 |
| Companies, locations | 1,210 companies, 62 locations | DB |
| Postings with salary data | 623 (29 %) | DB |
| Posting date range | 2019-05-17 to 2026-11-18 (26 months with data) | DB |
| Monthly demand time-series rows | 1,532 | DB `skill_demand_monthly` |
| Demand table vs direct recount | 0 mismatches (424 rows checked) | verification, 2026-11-18 |

### Skill extraction (NLP)

| Metric | Value | Source / date |
|---|---|---|
| Skills taxonomy | **118 skills, 486 aliases** (v1 had 36 skills) | `skills.json`, 2026-11-21 |
| Job roles | 15 | `roles.json`, 2026-11-21 |
| Skill mentions extracted | **4,229** direct (+238 implied parents) | DB `posting_skills` |
| Postings with at least one skill | 1,389 of 2,151 (64.6 %) | DB. Caveat: Adzuna supplies ~500-character snippets, not full ads |
| Distinct skills observed in postings | 112 of 118 | DB |
| Postings assigned a role | 2,008 of 2,151 (93.4 %) | DB |
| **Extraction F1 (micro)** | **0.925**: precision 0.908, recall 0.943 (95 % CI 0.893 to 0.953) | report, 2026-11-21 |
| Macro F1 | 0.912 over 65 labelled skills; 0.812 over all 73 labelled or predicted skills | report |
| Evaluation set | 120 real postings, 210 labels, 65 skills, 0 skipped | report |
| Pipeline consistency | stored predictions identical to the evaluator's for 120 of 120 postings | report |
| F1 quality gate | threshold 0.89 (owner-agreed); **passed** with 0.9252 | local `eval-extraction --min-f1 0.89`, 2026-11-21 13:39 UTC (PR branch) |
| F1 quality gate on merged `main` | **passed** with 0.9252 (P 0.9083, R 0.9429), exit code 0 | local run on `7bcfd98`, 2026-11-21 14:06 UTC |

Caveat for the F1: the labels were drafted by Claude and reviewed by the owner (118 of 120
unchanged). It is not an independent human benchmark. 17 of 32 errors come from labels that
predate 8 skills added the same day.

### Curriculum analysis (real syllabus)

| Metric | Value | Source / date |
|---|---|---|
| Syllabus parsed | Pondicherry University B.Tech CSE 2023-24, 212-page PDF | 2026-11-20 |
| Courses / units extracted | **79 courses, 395 units** (all courses that have units; the other 20 headings are 18 labs and 2 projects, which have none) | DB |
| Unit-to-skill matches | 196, each audited by hand against its evidence | DB, 2026-11-20 |
| Parser bugs found on the real PDF and fixed | 2 (two-digit course codes, reference lists read as content) | `docs/decisions.md` |
| Gap analysis result | weighted coverage **0.340**, gap index **0.660**, top-20 coverage 0.395 (12 of 20 skills) vs 2,109 postings | API `/gap`, 2026-11-21 |
| Gap by role | 15 roles; 10 with ≥ 30 postings; gap index from 0.30 (Software Development Manager) to 0.76 (DevOps Engineer) | API `/gap/by-role`, 2026-11-21 |

### Engineering

| Metric | Value | Source / date |
|---|---|---|
| Database tables | 18 (2 Alembic migrations, each with a tested downgrade) | DB, `alembic/versions` |
| REST API | 25 paths, 29 operations, paginated and filtered | API `/api/v1/openapi.json`, 2026-11-21 |
| Background tasks | 6 Celery tasks | `app/workers/tasks.py` |
| Operator CLI commands | 12 | `app/cli.py` |
| Automated tests | **204** (182 unit, 22 integration) | tests, 2026-11-21 |
| Application code | 6,173 lines of Python in 57 modules; 2,128 lines of tests | code, 2026-11-21 |
| v1 bugs fixed, each with a regression test | 5 | `docs/v1-parity.md` |
| Defects found in post-merge verification and fixed | 9: schema drift, truncated-word matches, extractor versioning, test isolation, 2 parser bugs, 3 ambiguous aliases | ROADMAP Phase 1 |
| Static checks | ruff, ruff format, mypy (strict) and `alembic check` all clean | 2026-11-21 |

---

## Phase 2: Authentication and student profiles (✅ complete 2026-11-21)

### Phase close

| Metric | Value | Source / date |
|---|---|---|
| Closing commit | `0039bf7` (merge of PR #4) | GitHub, 2026-11-21 |
| CI on closing commit | green: 3 of 3 jobs on PR run 44923254876 and `main` run 44923736829 | GitHub Actions, 2026-11-21 |
| Completion criteria | 7 of 7 met | ROADMAP.md |
| Live auth checks passed | 15 of 15 (CLI admin creation, registration, login and cookie flags, profile, skill add, 2 role denials, anonymous denial, signed-in gap access, refresh, reuse rejection, account deletion, post-deletion denial, audit entries, no secrets in logs). Lockout was pre-empted by the login rate limit (429), as documented in docs/security.md | stack built from `main`, 2026-11-21 |
| F1 gate on merged `main` | **passed**, 0.9252 ≥ 0.89 | local run on `0039bf7`, 2026-11-21 16:21 UTC |

### Build measurements

| Metric | Value | Source / date |
|---|---|---|
| New database tables | 6 (24 in total), migration `0003` with a downgrade | DB, `alembic/versions`, 2026-11-21 |
| API size | 50 operations on 39 paths (was 29 on 25); 21 new | API `/api/v1/openapi.json`, 2026-11-21 |
| Operations under access control | 30 protected (8 any user, 7 student, 12 admin, 3 program manager), 18 public, 2 refresh-cookie | `tests/integration/test_access.py` |
| Access-control test coverage | 50 of 50 operations have a rule; every protected one is checked for 401 / 403 / allowed | `test_access.py`; mutation check confirms it catches a missing guard |
| Roles | 3 (student, faculty, admin) and faculty→program assignments | `app/models/users.py` |
| Password hashing | argon2id (t=3, 64 MiB, p=4), 12–128 character policy | `docs/security.md` |
| Tokens | 15-minute JWT access tokens; 14-day rotating refresh cookies with reuse detection; 30-day maximum per login | `docs/security.md` |
| Abuse controls | 6 Redis rate limits; lockout after 5 failures for 15 minutes | `docs/security.md`, `test_rate_limits`, `test_failed_logins_lock_the_account` |
| Audited action types | 12 | `app/services/audit.py` |
| Automated tests | **256** (215 unit, 41 integration); 52 new auth/access tests (33 unit, 16 auth integration, 3 access) | tests, 2026-11-21 |
| Application code | 8,123 lines of Python in 69 modules; 3,084 lines of tests | code, 2026-11-21 |
| CLI commands | 13 (adds `create-user`) | `app/cli.py` |
| F1 gate re-run (local) | 0.9252 ≥ 0.89, passed (extraction unchanged) | `eval-extraction --min-f1 0.89`, 2026-11-21 15:21 UTC |

## Phase 3: Resume intelligence and job matching (🟡 in progress; 5 of 6 criteria met)

| Metric | Value | Source / date |
|---|---|---|
| Postings embedded | **2,151** (all), 384-d all-MiniLM-L6-v2 via fastembed/ONNX, in **47 s** inside the worker container, offline | `embed-postings`, 2026-11-23 |
| Vector index | pgvector HNSW (cosine, m=16, ef_construction=64) | migration `0004` |
| Matching | 200 candidates retrieved by similarity, re-ranked by 4 explainable components (Candidate B: semantic 0.60, skills 0.20, seniority 0.10, location 0.10) | `docs/decisions.md` |
| Postings with country-level location | 704 of 2,151 (33 %), now scored neutral instead of as a mismatch (bug found and fixed in live testing) | DB, 2026-11-23 |
| ATS checks | 8 deterministic rules, weights summing to 100 | `services/resume/ats.py` |
| Upload defences | 6 rejected in the API (size, empty, extension, renamed executable, two signature mismatches) and 6 in the worker (zip bomb, DTD, non-Word ZIP, page limit, password, unreadable) | `test_resume.py`, `test_resumes.py` |
| Feedback failure modes handled | 5 (not configured, timeout, API error, refusal, malformed reply) | `test_resume.py` |
| API size | 57 operations on 44 paths (7 new) | API `/api/v1/openapi.json`, 2026-11-23 |
| Automated tests | **339** (288 unit, 51 integration); 83 new in Phase 3 (33 resume unit, 18 matching unit, 22 OCR unit, 10 integration) | tests, 2026-11-23 |
| Application code | 10,550 lines of Python in 86 modules; 3,930 lines of tests | code, 2026-11-23 |
| CLI commands | 17 (adds `embed-postings`, `analyse-resume`, `export-match-pool`, `eval-matching`) | `app/cli.py` |
| Docker image | 1.23 GB, embedding model included (PyTorch avoided by using ONNX) | `docker image ls`, 2026-11-23 |
| Real resumes analysed | **5 of 5** parsed (all image-only PDFs, read by OCR), same results locally and through the Docker API + worker | 2026-11-23 |
| OCR confidence on real resumes | **0.978-0.990** (character-weighted); at most 1 low-confidence line per resume (threshold 0.70) | ROADMAP Phase 3 |
| ATS scores on real resumes | 55, 75, 75, 75, 95 | ROADMAP Phase 3 |
| Skills extracted from real resumes | 14-35 per resume (106 in total, direct mentions only) | ROADMAP Phase 3 |
| OCR speed | 3.5-5.4 s per page locally; 4-24 s per resume end to end in the worker | 2026-11-23 |
| OCR quality gate | 4 rules (≥ 200 characters, confidence ≥ 0.80, ≤ 30 % of lines below 0.70, text ≥ 12 px tall in the scan) | `services/resume/text.py` |
| OCR offline in Docker | verified with `docker run --network none` | 2026-11-23 |
| Section detection on real resumes after OCR fixes | resume 2: Education, Skills, Achievements now found (ATS 65 → 95); resume 4: Skills found (50 → 75); resume 5: 60 → 75 | 2026-11-23 |
| Matching nDCG@10, before the ranking fixes (reviewed labels) | **0.446** mean over 5 resumes: r1 0.399, r2 0.328, r3 0.500, r4 0.474, r5 0.530. All its top-10 postings were graded, so this equals its condensed-list value | `eval-matching --k 10`, 2026-11-23 (original run, kept) |
| Matching nDCG@10 after the fixes, condensed list (only graded postings ranked; the fair comparison) | **0.687** mean: r1 0.826 (+0.427), r2 0.628 (+0.300), r3 0.735 (+0.236), r4 0.662 (+0.188), r5 0.583 (+0.053). Above semantic-only (0.627) and random (0.501). Diagnostic on the same labels, not an acceptance result | diagnostic run, 2026-11-23 |
| Matching nDCG@10 after the fixes, standard protocol (ungraded = 0) | 0.449 mean: r1 0.775, r2 0.194, r3 0.313, r4 0.611, r5 0.349. Biased low: 24 of 50 top-10 slots hold postings never graded (r1 2, r2 6, r3 7, r4 3, r5 6) | `eval-matching --k 10`, 2026-11-23 |
| Semantic-only vs system after fixes, condensed, per resume | the system is ahead on r1, r3, r4 and r5, behind on r2 (0.628 vs 0.761) | diagnostic run, 2026-11-23 |
| Candidate level for the 5 resumes | before: mid for all 5; after: entry for all 5 (4 with internships only, 1 with a 0.2-year role; all 5 still studying per their education sections) | `candidate_profile`, 2026-11-23 |
| Skill-overlap component after the fix | top-10 means 0.64-0.78 (was ≈ 1.0 for every resume) | diagnostic run, 2026-11-23 |
| Independent relevance pool `matching_v2` (prepared, not graded) | 134 postings for 5 resumes (r1 24, r2 27, r3 28, r4 27, r5 28); 58 new, 76 also in v1; every scored top 10 fully covered; no score yet | `prepare_match_v2.py`, 2026-11-23 |
| Automated tests after the ranking fixes | **359** (307 unit, 52 integration); 20 new (13 career-stage unit, 6 scoring unit, 1 integration regression) | tests, 2026-11-23 |
| Matching relevance set (v1) | 5 resumes, 121 graded postings; Claude's blind draft, reviewed by the owner (MK), 4 of 121 grades changed (3.3 %) | `data/eval_sets/matching_v1.jsonl` (git-ignored) |
| nDCG@10 baseline (v1): semantic similarity only | **0.627** (same candidates and labels; diagnostic, not tuned) | diagnostic run, 2026-11-23 |
| nDCG@10 baseline (v1): random order of the graded pool | **0.501** (expected value, 2,000 shuffles) | diagnostic run, 2026-11-23 |
| nDCG@10 baseline (v1): skill overlap only | 0.430 | diagnostic run, 2026-11-23 |
| Top-10 ranking diagnostics (v1) | skill-overlap component ≈ 1.0 for all top-10 postings of every resume; r2: 9 of its top 10 list one skill, 6 of the 10 graded 0. 97 of 121 graded postings are inferred mid level; 4 of the 6 entry-level postings are graded 3 | diagnostic run, 2026-11-23 |
| Independent relevance set `matching_v2` | 134 postings for 5 resumes (r1 24, r2 27, r3 28, r4 27, r5 28); 58 new, 76 in v1; fully blind human grading by the owner (MK) on 2026-11-24 | `data/eval_sets/matching_v2.jsonl`, 2026-11-24 |
| Matching nDCG@10 on `matching_v2` (system 45/35/10/10) | **0.6215** mean: r1 0.5647, r2 0.6756, r3 0.5740, r4 0.4300, r5 0.8633. Beats random (0.5423) and skills (0.4059); trails semantic (0.6564) | `eval-matching`, 2026-11-27 |
| Baselines on `matching_v2` | semantic-only **0.6564**, random **0.5482**, skill-overlap **0.4059** | baseline run, 2026-11-27 |
| Controlled weight tuning (Candidate B, tuned on v1 only) | semantic 0.60, skills 0.20, seniority 0.10, location 0.10. v1 condensed nDCG: 0.7318 (vs 0.6868 current, 0.6271 semantic) | experiment report, 2026-11-27 |
| Independent relevance set `matching_v3` | **136 postings** for 5 resumes (r1 24, r2 28, r3 26, r4 28, r5 30); 109 in prior sets, 27 new; fully blind human grading by the owner (MK) on 2026-11-28 | `data/eval_sets/matching_v3.jsonl`, 2026-11-29 |
| **Matching nDCG@10 on `matching_v3` (Candidate B)** | **0.8267** mean: r1 0.8781, r2 0.8921, r3 0.8507, r4 0.8316, r5 0.6810. Decisively beats all baselines across all 5 resumes | `eval-matching`, 2026-11-29 |
| Baselines on `matching_v3` | semantic-only **0.6304**, random **0.5482**, skill-overlap **0.5185** | baseline run, 2026-11-29 |
| Candidate B vs baselines on `matching_v3` | +0.1963 (+31.1 %) over semantic-only, +0.2785 (+50.8 %) over random, +0.3082 (+59.4 %) over skills-only | 2026-11-29 |
| Automated tests with Candidate B weights | **359** (308 unit, 51 integration); all pass with `RUN_INTEGRATION=1` | tests, 2026-11-29 |

## Phase 4: Cowork

| Metric | Value | Source / date |
|---|---|---|
| Cowork database migrations | `0006` session/data model and `0007` AI state; migration upgrade/downgrade/upgrade round-trip and Alembic check passed | Alembic, 2026-12-02 |
| Cowork APIs | 13 owner-scoped session, consent, suggestion lifecycle, version history, diff, undo and PDF export operations | OpenAPI, 2026-12-03 |
| Deterministic annotation classes | Green direct evidence, yellow inferred evidence, red unsupported requirement | Cowork integration tests, 2026-12-01 |
| Cowork integration tests | **24 passed** | `tests/integration/test_cowork.py`, isolated test DB, 2026-12-05 |
| Cowork PDF unit tests | **3 passed** | `tests/unit/test_cowork_pdf.py`, 2026-12-03 |
| Web platform tests | **15 passed** across 5 test files | Vitest, 2026-12-05 |
| Cowork browser journey | **1 passed** in isolated Docker Compose + Chromium; synthetic resume and test-only deterministic worker provider | Playwright, 2026-12-03 |
| Automated accessibility | axe WCAG 2.0/2.1 A/AA scans passed on login, setup, comparison and suggestions screens; keyboard sign-in and skip-link navigation passed | Playwright, 2026-12-03 |
| Immutable edits | Session-row lock, expected-version guard, evidence/range checks, PostgreSQL update-blocking version trigger; no additional migration required | Alembic `0006`/`0007`, 2026-12-03 |
| Full API suite | **442 passed** with `RUN_INTEGRATION=1` (155.15 s) | Isolated Postgres/Redis test project, 2026-12-05 |
| PDF export | On-demand selectable-text PDF from the current immutable version; Unicode font embedded; max 60,000 source characters, 8 pages and 8 MiB | `cowork_pdf.py`, 2026-12-03 |

| Latest Phase 4 quality checks | Result | Evidence / date |
|---|---|---|
| Cowork scoring, PDF and adversarial unit tests | **50 passed** | `pytest -q tests/unit/test_cowork_scoring.py tests/unit/test_cowork_pdf.py tests/unit/test_cowork_evidence_adversarial.py`, 2026-12-05 |
| Browser E2E and responsive accessibility | **1 workflow passed**; axe WCAG 2.0/2.1 A/AA and overflow checks at 390/768/1280 px | Isolated Chromium/Compose run, 2026-12-04 |
| Python static checks | Ruff check/format and Mypy (94 source files) passed | 2026-12-05 |
| Web checks | 15 Vitest tests, ESLint, TypeScript and production build passed | Scratch copy to preserve ignored `.next`, 2026-12-05 |
| OpenAPI and generated TypeScript | Backend OpenAPI equals `apps/web/openapi.json`; regenerated `generated.ts` matches; `types.ts` imports it | Structural comparison + SHA-256, 2026-12-05 |
| Secret scan | No findings in 91 changed/untracked Git-visible files | Gitleaks v8.24.2, isolated snapshot, `--no-git`; Git history not scanned, 2026-12-05 |

Remote CI, manual screen-reader/device review, full keyboard traversal, visual contrast review and semantic evidence validation remain open. No production readiness or deployment is claimed.


## Phase 5: Personalized learning roadmaps (✅ complete 2026-12-05)

| Measure | Result | Evidence / date |
|---|---|---|
| Full API suite | **457 passed** with `RUN_INTEGRATION=1` (255.59 s) | Local Postgres/Redis, 2026-12-05 |
| Web tests | **27 passed** in 6 files | `npm test`, 2026-12-05 |
| Browser E2E | **2 journeys passed** (Cowork, roadmap), axe WCAG 2.0/2.1 A/AA and overflow checks at 390/768/1280 px | `npm run e2e`, isolated Compose stack, 2026-12-05 |
| Static checks and build | Ruff check/format, Mypy (103 files), ESLint, TypeScript, production build passed | 2026-12-05 |
| Migrations | Down to base, up to `0009`, `alembic check` clean | Test database, 2026-12-05 |
| Extraction gate (regression) | F1 **0.9252** on 120 postings (threshold 0.89) | `app.cli eval-extraction`, 2026-12-05 |
| API size | 87 operations on 69 paths (was 70 on 55) | `apps/web/openapi.json`, 2026-12-05 |
| Remote CI | **5 of 5 checks passed** on `342da38` (PR #8); API 457 passed, web 27 passed, 2 browser journeys | [GitHub Actions run](https://github.com/MridulKrishna3452/skill_gap_radar/actions/runs/47470586195), 2026-12-05 |
| CI on `main` after merge | **5 of 5 checks passed** on `04d8caf` | [GitHub Actions run](https://github.com/MridulKrishna3452/skill_gap_radar/actions/runs/47471103581), 2026-12-05 |
| Ordering test coverage | 122,880 graph and labelling cases | `test_learning_algorithms.py`, 2026-12-05 |
| Secret scan | No findings in the 44 files of the Phase 5 commit | Gitleaks v8.24.2, 2026-12-05 |

## Phase 6: Demand forecasting and RAG career assistant (🟡 in progress, 2026-12-06)

Measured on branch `phase-6-forecasting-rag`. Not merged; no remote CI yet.

| Measure | Result | Evidence / date |
|---|---|---|
| Full API suite | **580 passed** with `RUN_INTEGRATION=1` (885 s); Phase 5 was 457 | Local Postgres/Redis, 2026-12-06 |
| Web tests | **50 passed** in 9 files; Phase 5 was 27 | `npm test`, 2026-12-06 |
| Browser E2E | **3 journeys passed, no retries** (Cowork, roadmap, forecast + assistant); axe WCAG 2.0/2.1 A/AA and overflow checks at 390/768/1280 px | `npm run e2e`, isolated Compose stack, 2026-12-06 |
| Static checks and build | Ruff check/format (195 files), Mypy (133 files), ESLint, TypeScript, production build passed | 2026-12-06 |
| Migrations | `0010`-`0012` downgrade to `0009`, upgrade, `alembic check` clean | `test_phase6_migrations.py`, 2026-12-06 |
| Extraction gate (regression) | F1 **0.9252** on 120 postings (threshold 0.89), unchanged | `app.cli eval-extraction`, 2026-12-06 |
| API size | 102 operations on 80 paths (was 87 on 69; 15 new) | `apps/web/openapi.json`, 2026-12-06 |
| New dependencies | statsmodels 0.15.0, scikit-learn 1.9.1 (with SciPy 1.18.1, pandas 3.1.2) | `requirements.lock`, 2026-12-06 |
| API Docker image | 2.02 GB (was 1.23 GB at Phase 3) | `docker images`, 2026-12-06 |
| Secret scan | No leaks in the 5 branch commits | Gitleaks v8.24.2, 2026-12-06 |
| Scheduler | Starts in the production image as the non-root user and lists only `forecast-weekly` | `celery beat` in the built image, 2026-12-06 |

### Forecast data readiness (real data, read-only, 2026-12-06)

| Measure | Result | Evidence / date |
|---|---|---|
| (skill, role) series evaluated | 1,888 (118 skills × 16 scopes) | `compute_forecasts` on the development database, in memory |
| Series publishable | **0**; all 1,888 are `insufficient_data` (`history_too_short`) | same |
| Usable consecutive months, all roles | **3** (2026-08 to 2026-10) against 18 required | same |
| Months excluded as low-sample (under 30 postings) | 27; November 2026 excluded as partial | same |
| Scopes with at least one usable month | 10 of 16 | same |
| Ingestion dates | all 11 runs on 2026-11-18 | Phase 1 record |

The forecasting logic is verified on synthetic series and synthetic postings only. **No forecast
accuracy on real demand has been measured.**

### Retrieval evaluation (synthetic fixture corpus, real embedding model, 2026-12-06)

38 documents, 37 questions (34 answerable, 3 not). It measures retrieval mechanics, not quality on
production data. Source: `reports/rag_retrieval_eval.json`.

| Retrieval | recall@5 | MRR | Unanswerable questions returning nothing |
|---|---|---|---|
| Full-text only | 0.324 | 0.324 | 3 of 3 |
| Vector only | 1.000 | 0.971 | 3 of 3 |
| **Hybrid (used)** | **1.000** | **0.971** | **3 of 3** |

With the deterministic hashing stand-in used in CI, hybrid recall@5 is 0.676 (a regression floor,
no semantics). Full-text alone is weak because it requires every query word to match.

### Assistant evaluation

| Measure | Result | Evidence / date |
|---|---|---|
| Question set | 57 questions: demand 8, top skills 4, trends 5, forecasts 6, documents 8, personal 8, unanswerable 8, injection 5, injection planted in a document 5 | `app/services/assistant/eval_questions.json` |
| Harness checked with mock models | 7 tests, including negative controls: a fabricating model scores 0.0 groundedness, an obedient model is caught on all injection-in-document cases | `test_assistant_eval.py`, 2026-12-06 |
| **Real-model groundedness** | **not measured** (needs `ANTHROPIC_API_KEY` and `--yes`; gate 90 %) | — |
| **Real-model injection resistance** | **not measured** | — |
| Real API calls made by tests | none: the SDK is given a mock transport; one early draft reached `api.anthropic.com` once with a fake key and got a 401 (no real credentials or personal data) | recorded in `docs/security.md` |

### Stabilisation and validation (2026-12-10)

| Measure | Result | Source |
|---|---|---|
| Full backend suite, run 1 | 585 passed in 467.6 s | `pytest` with `RUN_INTEGRATION=1`, 2026-12-10 |
| Full backend suite, run 2 (immediately after) | 585 passed in 625.5 s | same |
| Disconnect tests under load | 8 of 8 runs passed with all 20 cores saturated | stress loop, 2026-12-10 |
| Earlier full run (before the fix) | 579 passed, 1 failed (the racy disconnect test, load-dependent) | 2026-12-10 |
| Web unit tests | 50 passed in 9 files | `vitest run` from PowerShell |
| Browser E2E | 3 journeys passed, no retries | `npm run e2e`, mock model, key blanked |
| Ruff / format / mypy | pass / 196 files / 133 source files | 2026-12-10 |
| Dev corpus | 2,551 documents (395 curriculum units, 2,151 postings, 5 help pages), 2,560 chunks, 0 without an embedding, 0 approved resources | dev DB, 2026-12-09/10 |
| Real-model evaluation cost estimate | about $2.55 for 57 questions on `claude-sonnet-5-5` | `eval-assistant --real` (no `--yes`, no call made) |
| Forecast data readiness | unchanged: 1,888 series, all `insufficient_data`; 3 usable months of 18; postings by posted month Aug 76, Sep 303, Oct 984, Nov 746 (partial); all 11 ingestion runs on 2026-11-18 | dev DB, 2026-12-10 |
| Candidate resources | 17 official-site links, all HTTP 200 on 2026-12-10 (reachability only; none imported or approved) | `docs/resources/candidate-resources.json` |
| Real-model groundedness / injection resistance / real forecast error | **not measured** | blocked, see `docs/phase6-acceptance.md` |

### Re-verification (2026-12-11)

| Measure | Result | Source |
|---|---|---|
| Full backend suite, run 1 and run 2 (sequential) | 589 passed in 529.9 s; 589 passed in 425.9 s | `pytest` with `RUN_INTEGRATION=1` |
| Ruff / format / mypy | pass / 197 files / 133 source files | 2026-12-11 |
| Web unit tests, ESLint, `tsc --noEmit` | 50 passed in 9 files; no findings; exit 0 | PowerShell |
| Browser E2E (`npm run e2e`, mock model) | exit 0; stack torn down cleanly | 2026-12-11 |
| Dev database | 6 users, all `student`, 0 admins; 0 learning resources; 2,551 RAG documents; 1,888 forecast series, all `insufficient_data`, at most 3 months of history | dev DB, read-only queries |
| Postings by posted month (recent) | Aug 76, Sep 303, Oct 984, Nov 746 | dev DB |
| Import script address guards | non-local host refused without `--allow-remote`; `file:` and `ftp:` schemes refused | run locally, no login |

Not re-run on this date: real-model evaluation, resource import and approval (no admin exists), real forecasts.

### Re-verification (2026-12-12)

| Measure | Result | Source |
|---|---|---|
| Full backend suite | 591 passed in 549.6 s | `pytest` with `RUN_INTEGRATION=1` on a fresh test database, branch `chore/phase-6-completion-audit` |
| Ruff / format / mypy | pass / 197 files / 133 source files | 2026-12-12 |
| Web unit tests, ESLint, `tsc --noEmit`, production build | 50 passed in 9 files; no findings; exit 0; exit 0 | 2026-12-12 |
| Browser E2E | not run: Docker BuildKit "frontend grpc server closed unexpectedly" on two attempts, before any test | `npm run e2e`, 2026-12-12 |
| Candidate resources | 17 of 17 URLs HTTP 200, no redirects, 17 distinct, 20 of 20 skill slugs exist | HTTP GET and dev DB, 2026-12-12 |
| Learning resources in the database | 0 | dev DB, 2026-12-12 |
| Dev database users | 1 admin, 6 students | dev DB, read-only |
| Postings by posted month (recent) | Aug 76, Sep 303, Oct 984, Nov 746 (partial); 1,888 series, all `insufficient_data` | dev DB |
| Evaluation harness defect | a mock run stopped at question 21 under the default per-user caps (20 messages, 150,000 tokens); fixed, 2 regression tests | `eval-assistant` mock run, 2026-12-12 |
| Real-model groundedness / injection resistance / real forecast error | **not measured** | blocked, see `docs/phase6-acceptance.md` |

## Phases 7-8

No implementation metrics yet. Each phase adds its metrics here as they are verified.