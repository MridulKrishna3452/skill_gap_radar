# Database schema

PostgreSQL 17 with the `vector` and `pg_trgm` extensions. The schema changes only through
Alembic migrations in `apps/api/alembic/versions/`; each has a working downgrade (CI runs
upgrade → downgrade → upgrade). ORM models live in `apps/api/app/models/`.

| Migration | Content |
|---|---|
| `0001` | Extensions `vector`, `pg_trgm` |
| `0002` | Phase 1 core schema and a trigram index on `job_postings.title` |
| `0003` | Phase 2: users, refresh tokens, student profiles, user skills, faculty assignments, audit log |
| `0004` | Phase 3: resumes (with their analysis), posting embeddings (HNSW index), `user_skills.source` adds `resume` |
| `0005` | Phase 3 OCR: `resumes.extraction` (how the text was obtained) and `resumes.ocr_spans` (per-line offsets, page boxes, confidence) |
| `0006` | Phase 4 Cowork sessions, immutable text versions, requirement/annotation snapshots, consent, confirmed user facts, suggestions and lifecycle history |

Constraint and index names follow the convention in `app/db/base.py`
(`pk_<table>`, `fk_<table>_<col>_<ref>`, `uq_<table>_<col>`, `ck_<table>_<name>`, `ix_...`).

## Taxonomy

### `skills`
Curated tech skills (seeded from `app/seed/data/skills.json`) and optional ESCO reference skills.

| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| slug | varchar(80) unique | stable identifier used by the API and eval sets |
| name | varchar(120) | display name |
| category | varchar(60) | language, framework, database, cloud, devops, data, ml_ai, … , `esco` |
| description | text null | |
| parent_id | FK skills null | broader skill; a mention of the child implies the parent (PostgreSQL → SQL) |
| esco_uri | varchar(255) unique null | set only by `import-esco` on an exact label match |
| extractable | bool | false for reference-only ESCO concepts; the extractor ignores them |
| context_terms | varchar[] | words that support an ambiguous alias of this skill |
| created_at | timestamptz | |

### `skill_aliases`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| skill_id | FK skills (cascade) | indexed |
| alias | varchar(120) | as written in the seed |
| alias_normalized | varchar(120) unique | lower-case, whitespace-collapsed; an alias belongs to one skill |
| requires_context | bool | ambiguous alias ("go", "react", "lambda") |
| case_sensitive_form | varchar(120) null | exact-case form that counts as evidence ("Go") |
| negative_following | varchar[] | next words that reject a match ("go **to**") |
| strict | bool | single-letter aliases ("R", "C") need exact case and context |

### `roles`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| slug | varchar(80) unique | |
| name | varchar(120) unique | |
| description | text null | |
| title_patterns | varchar[] | lower-case phrases matched as whole words against posting titles |
| match_priority | int | highest wins when several roles match |

### `role_skills`
Editorial core skills per role (v1 `role_requirements`). Unique (`role_id`, `skill_id`).
Columns: id, role_id FK (cascade), skill_id FK (cascade), position.

### `learning_content`
Curated learning text per skill (v1 roadmap text). Columns: id, skill_id FK unique (cascade),
difficulty, estimated_weeks (float), steps (text[]), content_source (e.g. `editorial:v1`,
shown to users).

## Job market

### `job_sources`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| key | varchar(60) unique | `adzuna`, or the key given to `import-file` |
| name | varchar(120) | |
| kind | varchar(20) | check: `api` or `file` |
| is_synthetic | bool not null | synthetic sources are excluded from all analytics |
| licence | text null | terms the data is used under; required for new real file sources |
| homepage_url | varchar(500) null | |
| created_at | timestamptz | |

### `ingestion_runs`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| source_id | FK job_sources | indexed |
| status | varchar(20) | check: queued, running, succeeded, partial, failed |
| params | jsonb | validated fetch parameters (never credentials) |
| started_at, finished_at | timestamptz null | |
| fetched, inserted, duplicates, errors | int | `inserted` is recounted from committed rows |
| error_samples | jsonb | up to 20 short messages, no secrets |
| created_at | timestamptz | |

### `companies`
Columns: id, name (normalised display name), normalized_name unique (case/punctuation-free key).

### `job_postings`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| source_id | FK job_sources | unique with external_id |
| external_id | varchar(255) | source's id (or a stable hash for files without one) |
| content_hash | varchar(64) unique | SHA-256 of normalised title/company/location/description; cross-source dedup |
| ingestion_run_id | FK ingestion_runs null (set null) | |
| title | varchar(500) | HTML removed; GIN trigram index |
| company_id | FK companies null | indexed |
| location_raw | varchar(500) null | as received |
| location | varchar(255) null | normalised (v1 rules), indexed |
| country | varchar(2) null | |
| description | text | HTML removed, line breaks kept |
| salary_min, salary_max | numeric(14,2) null | |
| salary_currency | varchar(3) null | |
| salary_is_estimated | bool null | Adzuna `salary_is_predicted` |
| employment_type, category, experience_text | varchar null | |
| url | varchar(2000) null | |
| posted_at | timestamptz | indexed; required (never defaulted to "now") |
| ingested_at | timestamptz | |
| role_id | FK roles null (set null) | assigned from the title; indexed |
| extraction_status | varchar(20) | check: pending, done, failed |
| extractor_version | varchar(40) null | changes with the taxonomy/calibration; stale rows can be re-extracted |
| extracted_at | timestamptz null | |

### `posting_skills`
| Column | Type | Notes |
|---|---|---|
| posting_id | FK job_postings (cascade), PK | |
| skill_id | FK skills, PK | indexed |
| requirement | varchar(20) | check: required, nice_to_have, unspecified |
| confidence | float | check 0–1; per-rule value from `calibration.json` |
| implied | bool | only a narrower skill was mentioned |
| evidence | jsonb | `[{field, start, end, text, rule, requirement}]`, character offsets |

## Curriculum

### `universities`
Columns: id, name unique, country (2 letters, null), created_at.

### `programs`
Columns: id, university_id FK (cascade, indexed), name, degree null, created_at.
Unique (`university_id`, `name`).

### `curriculum_documents`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| program_id | FK programs (cascade) | indexed; unique with sha256 (re-upload = same row) |
| filename | varchar(255) | |
| sha256 | varchar(64) | |
| size_bytes | int | |
| content | bytea | the PDF (deferred load) |
| status | varchar(20) | check: queued, parsing, parsed, failed, superseded |
| parser_strategy | varchar(30) null | `regex` or `layout` |
| page_count, units_parsed | int null | |
| error | text null | parse failure reason |
| uploaded_at, parsed_at | timestamptz | |

### `courses`
Columns: id, program_id FK (cascade, indexed), document_id FK (cascade, indexed), position,
code null, title. Unique (`program_id`, `position`). A program's courses are replaced as a whole
when a new document parses.

### `course_units`
Columns: id, course_id FK (cascade), position, title, content, learning_outcomes null.
Unique (`course_id`, `position`).

### `unit_skills`
| Column | Type | Notes |
|---|---|---|
| unit_id | FK course_units (cascade), PK | |
| skill_id | FK skills, PK | indexed |
| coverage | float | check 0 < x ≤ 1; graded (see `services/curriculum/coverage.py`) |
| evidence | jsonb | `[{field, start, end, text, rule}]` |

## Accounts (Phase 2)

Deleting a user cascades to their refresh tokens, profile, skills and faculty assignments;
audit entries they made keep the action with `actor_user_id` set to null. Design and threat
model: `docs/security.md`.

### `users`
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | random (not enumerable) |
| email | varchar(320) unique | stored lower-case (check constraint), so uniqueness is case-insensitive |
| password_hash | varchar(255) | argon2id (PHC string) |
| role | varchar(20) | `student`, `faculty` or `admin` (check) |
| is_active | bool | inactive users cannot log in or use tokens |
| failed_login_count | int | consecutive failures; reset on success or lockout |
| locked_until | timestamptz null | set after `LOGIN_MAX_FAILURES` failures |
| last_login_at | timestamptz null | |
| created_at, updated_at | timestamptz | |

### `refresh_tokens`
One row per issued refresh token; a family is one login.

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| user_id | FK users (cascade) | indexed |
| family_id | uuid | indexed; reuse of a rotated token revokes the whole family |
| token_hash | varchar(64) unique | SHA-256 of the token; the token itself is never stored |
| issued_at, expires_at | timestamptz | `REFRESH_TOKEN_DAYS` lifetime |
| family_started_at | timestamptz | login time; a family cannot be rotated past `REFRESH_FAMILY_MAX_DAYS` |
| used_at | timestamptz null | set when rotated |
| revoked_at | timestamptz null | logout, password change, admin action or detected reuse |
| replaced_by_id | uuid null | the successor issued on rotation |

### `student_profiles`
| Column | Type | Notes |
|---|---|---|
| user_id | uuid PK, FK users (cascade) | one profile per student |
| display_name | varchar(120) null | |
| university_id | FK universities null (set null) | filled from the program when omitted |
| program_id | FK programs null (set null) | must belong to `university_id` |
| graduation_year | smallint null | 2000–2100 (check) |
| target_role_id | FK roles null (set null) | |
| location_preference | varchar(255) null | normalised like posting locations |
| open_to_remote | bool | |
| created_at, updated_at | timestamptz | |

### `user_skills`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| user_id | FK users (cascade) | indexed; unique with `skill_id` |
| skill_id | FK skills (cascade) | |
| proficiency | smallint | 1 beginner … 5 expert (check) |
| source | varchar(20) | `self_declared`, or `resume` when confirmed from an uploaded resume (check) |
| created_at, updated_at | timestamptz | |

### `faculty_program_assignments`
| Column | Type | Notes |
|---|---|---|
| user_id | uuid FK users (cascade) | composite PK with `program_id` |
| program_id | int FK programs (cascade) | the faculty member may upload this program's curriculum |
| created_at | timestamptz | |

### `audit_log`
Append-only record of privileged and security-relevant actions. Never holds passwords,
tokens or email addresses.

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| occurred_at | timestamptz | indexed |
| actor_user_id | FK users null (set null) | indexed; null for system actions and deleted users |
| actor_role | varchar(20) null | role at the time (`cli` for the CLI) |
| action | varchar(60) | indexed; e.g. `user.create`, `auth.refresh_reuse`, `curriculum.upload` |
| target_type, target_id | varchar null | what was acted on |
| request_id | varchar(64) null | links to the request's log lines |
| details | jsonb | non-personal details (e.g. role change from/to) |

## Resumes and matching (Phase 3)

### `resumes`
A student's uploaded resume and its analysis. Personal data: readable only by its owner,
deleted with the user (cascade).

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| user_id | FK users (cascade) | indexed; unique with `sha256` (the same file is one resume) |
| filename | varchar(255) | base name only |
| kind | varchar(8) | `pdf` or `docx` (check) |
| sha256 | varchar(64) | content hash |
| size_bytes | int | ≤ `RESUME_MAX_BYTES` (5 MB) |
| content | bytea | the file, deferred (not loaded unless asked for) |
| status | varchar(20) | `queued`, `parsing`, `parsed`, `failed` (check) |
| error | text null | why parsing failed, in plain words |
| uploaded_at, parsed_at | timestamptz | |
| analyzer_version | varchar(20) null | |
| page_count | smallint null | |
| text | text null | extracted text, deferred; every offset below points into it |
| sections | jsonb null | `[{name, heading, start, end}]` |
| contact_flags | jsonb null | which contact kinds were found (booleans, no values) |
| skills | jsonb null | `[{slug, name, skill_id, implied, sections, evidence: [{section, start, end, text}]}]` |
| ats_checks | jsonb null | `[{id, category, passed, weight, message, advice}]` |
| ats_score | smallint null | 0-100 (check), deterministic |
| feedback | jsonb null | `{status, reason, model, summary, strengths, improvements}` |
| embedding | vector(384) null | deferred; from the skills and work sections, never the header |
| embedding_model | varchar(120) null | |
| extraction | jsonb null | `{method: text/ocr/mixed, page_methods: [text/ocr/none] in PDF page order, ocr_pages, ocr_confidence, ocr_lines, ocr_low_confidence_lines, line_low_confidence_threshold, source_text_height_px}` |
| ocr_spans | jsonb null | deferred; one entry per OCR line: `{start, end, page, bbox: [x0, y0, x1, y1] in PDF points, confidence}` |

### `posting_embeddings`
| Column | Type | Notes |
|---|---|---|
| posting_id | int PK, FK job_postings (cascade) | |
| embedding | vector(384) | HNSW index `ix_posting_embeddings_embedding_hnsw` (cosine, m=16, ef_construction=64) |
| model | varchar(120) | re-embedded when the model changes |
| text_hash | varchar(64) | SHA-256 of the embedded text; re-embedded when it changes |
| created_at | timestamptz | |

## Cowork (Phase 4; migration `0006`)

Migration `0006` creates the Cowork data model; migration `0007` adds AI suggestion processing
state. Cowork content is personal data and every read/write is owner-scoped through the source
resume. Suggestions start pending; owners can accept, reject or edit them. Accepting or editing
creates an immutable version, while rejecting preserves the resume text and records the action.

| Table | Proposed columns and relationships |
|---|---|
| `cowork_sessions` | UUID PK; `resume_id` FK `resumes` (cascade); `job_posting_id` FK `job_postings` (set null on posting deletion); `owner_id` FK `users` (cascade, checked against resume owner); source content/text hashes and analyzer/extractor versions; comparison status; AI suggestion status/error code; current version FK; timestamps. Index owner/session lookup. |
| `cowork_consents` | UUID PK; `session_id` FK sessions (cascade); scope restricted to `send_resume_excerpts_to_anthropic`; grant/revoke action; policy version; timestamp; actor user FK. Append-only; latest applicable event determines consent. |
| `cowork_versions` | UUID PK; `session_id` FK sessions (cascade); revision unique per session; parent version FK; full working text; SHA-256; actor; change summary; timestamp. Revision 1 copies parsed source text. Immutable after insert; session's current pointer advances. |
| `cowork_requirements` | UUID PK; `session_id` FK; stable requirement key, label, importance, minimal source excerpt, source hash and extraction version. Snapshot only the context needed for explanations, not the full posting. |
| `cowork_annotations` | UUID PK; `session_id`, `version_id`, `requirement_id` FKs; color constrained to green/yellow/red; code-point `[start,end)`; quote/hash anchor; reason; evidence strength; optional page/bbox JSON; timestamp. Red gaps have no resume range. |
| `cowork_user_facts` | UUID PK; `session_id` FK; user-entered fact; explicit confirmation timestamp and actor; optional requirement FK; timestamp. Unconfirmed facts cannot support generated claims. |
| `cowork_suggestions` | UUID PK; `session_id`, base `version_id`, optional requirement FK; kind constrained to rewrite/clarification/gap; target range and quote/hash (null for gap/question); replacement (null for non-rewrite); reason; evidence strength; status constrained to pending/accepted/rejected/edited/stale; timestamps. |
| `cowork_suggestion_evidence` | UUID PK; `suggestion_id` FK; exactly one source: resume version/range/quote/hash or confirmed `user_fact_id`; constraints enforce one source and valid ranges. |
| `cowork_suggestion_events` | UUID PK; suggestion/session FK; actor; action; prior/new status; resulting version FK (nullable for reject); timestamp. Append-only lifecycle history. |

Foreign keys and constraints must enforce same-session references, valid ranges and valid
revision/status values. Service logic enforces state transitions and safe version checks; database
immutability triggers or restricted update paths prevent changing version text after insert.
Deleting a resume cascades Cowork data; deleting a Cowork session never deletes its resume.
Deleting a job preserves the minimal requirement snapshot and nulls its live posting reference.
The migration includes an update-blocking trigger on `cowork_versions`; deletion remains available
through the owner-initiated resume deletion cascade.

## Learning roadmaps (Phase 5; migrations `0008`, `0009`)

| Table | Purpose and key rules |
|---|---|
| `skill_prerequisites` | Directed edge prerequisite → target. Unique pair, no self-edge, `source` curated/cooccurrence, `review_status` pending/approved/rejected, evidence count and window, creator, reviewer, rationale. |
| `learning_resources` | Catalog item. Unique `canonical_url`; type, difficulty, hours, price (paid needs amount and currency), provenance, `verified_at`, `review_status`, `is_active`. |
| `skill_learning_resources` | Resource-to-skill link with relevance. Unique pair. |
| `learning_roadmaps` | One revision: owner, role or job target (exactly one), revision, parent, status, stale flag, input hash, gap snapshot. Unique (user, target, revision), (user, request key), and one `active` per (user, target). |
| `roadmap_milestones` | Ordered stage of a roadmap. |
| `roadmap_items` | One skill in a revision: priority, explanation, prerequisites snapshot, status, dates. Unique (roadmap, skill); start ≤ target date. |
| `roadmap_item_resources` | Resources recommended when the revision was made. |
| `roadmap_progress_events` | Append-only status and date history. Unique (item, request key). |
| `skill_development_evidence` | Evidence state changes with foreign keys to resume or Cowork session; no resume text. Unique (user, skill, source key). |

Deleting a user cascades roadmaps, items, events and evidence. Catalog rows keep existing
(`created_by`/`reviewed_by` become null). Deleting a resume or Cowork session nulls the
reference. Roles, postings, skills and resources referenced by a roadmap cannot be deleted.

## Forecasting (Phase 6; migration `0010`)

| Table | Purpose and key rules |
|---|---|
| `forecast_runs` | One computation: status running/succeeded/failed, trigger manual/scheduled, `data_through` month, `input_hash`, thresholds (`config`), library `versions`, `summary`, error code. Partial unique indexes: one `running` run at a time; one `succeeded` run per `input_hash`. |
| `skill_forecasts` | One row per (run, skill, role or all roles; NULLS NOT DISTINCT): `published` / `not_publishable` / `insufficient_data`, reason, usable `history_months`, first and last month, chosen model, selection and holdout sMAPE and MAE, baseline sMAPE, backtest error count, `growth`. |
| `forecast_points` | Predicted share with `lower` and `upper` for each future month of a published forecast. Check `0 ≤ lower ≤ predicted ≤ upper ≤ 1`. |

Deleting a skill or role cascades its forecasts; deleting a run cascades its rows. Only
`published` forecasts have points.

## Assistant corpus (Phase 6; migration `0011`)

| Table | Purpose and key rules |
|---|---|
| `rag_documents` | One indexed source: `source_type` (learning_resource, curriculum_unit, job_posting, platform_doc), `source_ref` (row id or help page name), title, URL, `content_hash`, embedding model. Unique (type, ref). Never holds private user data. |
| `rag_chunks` | Chunks of at most 180 words: text, generated `tsvector` (English, GIN index), 384-dimension embedding (HNSW, cosine). Unique (document, position). |

## Career assistant (Phase 6; migration `0012`)

| Table | Purpose and key rules |
|---|---|
| `assistant_consents` | Revocable consent to use personal data; at most one active per user (partial unique index). |
| `assistant_sessions` | A conversation owned by a user (cascade on user deletion). |
| `assistant_messages` | User and assistant messages with status (complete/streaming/cancelled/error), citations, tool names and statuses (never arguments or results), personal-context flag, withheld-sentence count. One `streaming` reply per session (partial unique index). |
| `assistant_usage` | Usage ledger and budget reservations: day, status reserved/finalised/released, reserved and actual tokens, cost in micro-dollars, request id. Budgets are computed from it. |

## Analytics (derived; rebuilt from the tables above)

### `skill_demand_monthly`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| skill_id | FK skills (cascade) | indexed |
| month | date | first day of month (UTC), indexed |
| role_id | FK roles null (cascade) | NULL = all postings |
| postings_with_skill | int | |
| required_postings | int | postings where the skill is required |
| total_postings | int | counted postings in that month (and role) |
| share | float | postings_with_skill / total_postings, check 0–1 |
| computed_at | timestamptz | |

Unique (`skill_id`, `month`, `role_id`) with NULLS NOT DISTINCT. Only non-synthetic postings
with `extraction_status = 'done'` are counted. Rebuilt by `analytics.refresh_demand` after every
ingestion or extraction run.

### `gap_reports`
| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| program_id | FK programs (cascade) | indexed |
| role_id | FK roles null (cascade) | |
| window_start, window_end | date | window_end is exclusive |
| postings_considered | int | |
| weighted_coverage, top_n_coverage | float null | null when there was no demand data |
| payload | jsonb | full API response (per-skill rows and parameters) |
| computed_at | timestamptz | |

One row per `GET /gap` call, so earlier results stay reproducible.
