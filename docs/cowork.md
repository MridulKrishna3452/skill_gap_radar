# Phase 4: Cowork architecture and API contract

**Status:** Milestones 1-5 and Cowork comparison quality are implemented locally. On 2026-12-04 the full backend suite passed (441 tests), the frontend suite passed (15 tests), and web lint, typecheck and production build passed. Remote CI, manual screen-reader/device review and human semantic-evidence review remain open; Phase 4 is not production-ready.
This document defines the implementation contract. The roadmap and remaining milestone acceptance
criteria are in [ROADMAP.md](../ROADMAP.md). Proposed tables are documented in
[schema.md](schema.md); security policy is in [security.md](security.md).

## Product invariants

- A Cowork session compares one student's parsed resume with one job posting already stored in
  Skill Gap Radar. Pasted job descriptions are outside this phase.
- `resumes.content` and the parsed `resumes.text` are the immutable source. Cowork creates
  versioned working text; it never edits or replaces the source resume. The source remains
  until the user explicitly deletes the resume.
- No LLM output is applied automatically. Every replacement requires an individual user action.
- A generated claim must cite an exact span from the original/working resume or an explicit,
  confirmed user fact. Missing requirements are shown as gaps or questions; they are never
  rewritten as if the user had the skill or experience.
- Sending resume excerpts to Anthropic requires explicit, session-scoped consent. Deterministic
  comparison works without consent; all edits require explicit per-suggestion review.
- Every edit is an immutable version. Stale or ambiguous anchors fail safely and require
  review; offsets are never guessed.

## User flow

1. The authenticated student chooses an owned parsed resume, or uploads through the existing
   `/api/v1/resumes` flow and waits for `status: parsed`.
2. The student selects a posting from `GET /api/v1/jobs`; the client fetches its description
   and extracted skills from `GET /api/v1/jobs/{job_id}`.
3. Cowork creates a session and runs deterministic comparison in a worker. The workspace shows
   green/yellow resume evidence and red job requirement gaps.
4. AI suggestions are generated only after the user separately grants the session consent
   described in `docs/security.md`. Each suggestion is reviewed, accepted, rejected, or edited
   independently.
5. Each accepted or edited operation creates a new immutable version. The student compares any
   two versions and exports the selected version as a reflowed PDF.

## Comparison and annotations

Reuse `analysis.analyse`/`extract_skills`, stored `ResumeSkill.evidence`, the posting extractor's
`PostingSkill` evidence and the existing `matching.scoring.REQUIREMENT_WEIGHT` values. The
Phase 3 composite match score is not reused: it combines semantic similarity, seniority and
location, which are outside Cowork's evidence-based requirement score. Cowork does not change the
Phase 1-3 matching algorithm, evaluation results, datasets or metrics.

- **Green:** a specific resume span directly supports a job requirement.
- **Yellow:** related evidence exists, but the wording is vague, weakly connected, or could be
  clearer. A rewrite may only improve the cited evidence without changing its facts.
- **Red:** a requirement lacks support, or an existing claim needs verification. For missing
  requirements, red appears on the requirement row; it does not create resume text.

The comparison persists each requirement key, classification, importance, validated minimal job
excerpt and extractor version. It persists resume annotations with exact offsets, quote hashes,
version IDs and page references. The API assembles deterministic explanations from those stored
classifications and evidence; explanations do not come from an LLM. The job basis is its posting
id, description hash, extractor version and minimal requirement excerpts. Do not copy full job
descriptions into sessions without confirming source licence/retention requirements.

### Overall match score

The session detail API returns `match_score` with a nullable score, an unavailable reason,
requirements evaluated, supported/related/missing counts and the formula. Only distinct
requirements with validated title/description source excerpts are included. Importance weights
reuse the Phase 3 map:

| Importance | Weight |
|---|---:|
| Required | 1.0 |
| Unspecified | 0.7 |
| Nice to have | 0.4 |

Classification values are supported **1.0**, related **0.5**, and missing **0.0**. Cowork
calculates `100 * sum(importance weight * classification value) / sum(importance weight)` from
the persisted comparison classifications. A score requires at least **3 distinct valid job
requirements** and at least one validated resume skill evidence span. This threshold is a product
rule; do not silently change it. With fewer valid requirements, the API returns a null score and
`insufficient_requirements`. Without validated resume skill evidence, it returns a null score and
`no_resume_evidence`. Counts only include the valid, source-backed requirements that the score
evaluates. A zero score is reserved for a sufficiently evidenced comparison in which all
evaluated requirements are missing.

### Requirement explanations

Every requirement in the workspace shows its name, classification, importance and numeric weight,
an explanation, and available source evidence. Explanations are deterministic and based on the
persisted classification:

- **Supported:** says the parsed resume directly demonstrates the requirement and displays only
  green evidence annotations whose offsets, quote and hash validate against their immutable
  resume version.
- **Related:** says the resume contains related evidence but does not directly establish the exact
  requirement; it displays only validated yellow annotations. Related evidence is not described
  as proof of direct proficiency.
- **Missing:** says no sufficient parsed resume evidence was found and explicitly does not infer
  that the candidate lacks the skill. It displays the validated job-source excerpt and has no
  resume evidence span or text highlight.

The API also marks whether each requirement has valid job-source evidence for score inclusion.
Resume source text and offsets are preserved. AI-generated suggestions remain a separate,
consent-gated feature and cannot change the classification or score.

### Offsets and page references

The canonical API coordinate is a half-open `[start, end)` range in Python Unicode code points
into the exact version text. Preserve whitespace and Unicode; do not normalize text in the
browser. The Next.js client must convert code-point offsets to JavaScript UTF-16 positions for
rendering/selection, including surrogate pairs.

Phase 3 records page/box spans for OCR lines, but not for ordinary text-layer PDF pages. Extend
`ResumeText` extraction to record page spans for text-layer PDFs. OCR page and box metadata is
reused as-is. DOCX page numbers are omitted unless generated by a stable renderer. Every stored
annotation includes its base version and quote hash so the client can detect stale data.

## Suggestion contract

Each suggestion response contains:

```json
{
  "id": "uuid",
  "kind": "rewrite",
  "target": {
    "version_id": "uuid",
    "start": 240,
    "end": 292,
    "original_text": "the exact source passage",
    "anchor_hash": "sha256",
    "page_refs": []
  },
  "suggested_replacement": "a fact-preserving rewrite",
  "reason": "why this improves relevance or clarity",
  "requirement": {"id": "uuid", "label": "requirement text", "importance": "required"},
  "evidence": [
    {"source": "resume", "start": 240, "end": 292, "quote": "exact evidence"}
  ],
  "evidence_strength": "strong",
  "status": "pending"
}
```

`kind` may also be `clarification` or `gap`. Those records have no target replacement and ask
the user for verified detail; they cannot be accepted as resume text. Evidence can reference
the resume or a user-confirmed fact. Evidence strength is `strong`, `partial`, or `none`, based
on the cited evidenceâ€”not an uncalibrated LLM probability. Review status is one of `pending`,
`accepted`, `rejected`, or `edited`.

The worker supplies the model with selected source spans, stable span IDs, requirement IDs, and
masked excerpts only. The structured response must cite those IDs. The server verifies IDs,
quotes, offsets, range hashes, requirement membership, and factual tokens (notably numbers,
skills, employers, qualifications, and certifications). A response with uncited or novel facts
is rejected. The LLM cannot write versions or change suggestion state.

## Database contract

Migration `0006` adds the Cowork tables in `docs/schema.md`:

- `cowork_sessions`: resume/job relationship, source hashes and parser versions, comparison and
  AI generation states/errors, current revision, and timestamps.
- `cowork_consents`: appendable, session-scoped Anthropic consent grants/revocations with
  scope, policy version, and timestamps.
- `cowork_versions`: immutable full text snapshots, revision number, parent, hash, actor, and
  change summary. Revision 1 is initialized from `resumes.text`.
- `cowork_requirements`: versioned requirement keys and minimal job evidence excerpts.
- `cowork_annotations`: color, exact range, anchor hash, reason, evidence strength, and optional
  page/box references.
- `cowork_user_facts`: explicit user-provided, confirmed evidence tied to a requirement.
- `cowork_suggestions`: kind, target anchor, replacement, rationale, requirement, evidence
  strength, and current lifecycle status.
- `cowork_suggestion_evidence`: references resume spans or confirmed user facts.
- `cowork_suggestion_events`: actor, action, prior/new status, resulting version, and time.

Sessions are owned through `resume_id`; every route joins through `Resume.user_id`. Resume
deletion cascades Cowork data, but deleting a Cowork session never deletes the resume. A job
deletion nulls its live FK while preserving the approved minimal requirement snapshot. User
deletion follows existing resume cascades. Version/evidence/session content is personal data
and uses the same retention boundary as the resume.

## API contract

All Cowork routes require `require_student`, expensive-operation rate limiting where applicable,
and an ownership check through the session's resume. Inaccessible session IDs return the same
404 used by resume ownership checks.

| Method and route | Contract |
|---|---|
| `POST /api/v1/cowork/sessions` | Body: `resume_id`, `job_posting_id`. Verify ownership, parsed status and job existence; capture source hashes; create revision 1; queue comparison. Consent is not implied. Return `202` with session ID/status. |
| `GET /api/v1/cowork/sessions` | List only the caller's sessions, with pagination and status. |
| `GET /api/v1/cowork/sessions/{session_id}` | Return analysis state, `match_score`, requirement classifications/weights/explanations, source excerpts, anchored resume evidence, annotations, suggestions, consent state and current version. Resume text is returned only to its owner. |
| `POST /api/v1/cowork/sessions/{session_id}/consent` | Explicit grant for `send_resume_excerpts_to_anthropic`, with displayed `policy_version`. Record consent before queueing any AI work. |
| `DELETE /api/v1/cowork/sessions/{session_id}/consent` | Revoke future/pending sends and record revocation. A request already sent cannot be recalled; report that limitation. |
| `POST /api/v1/cowork/sessions/{session_id}/suggestions` | Recheck session consent and completed comparison, then queue AI generation. The worker rechecks consent immediately before sending a bounded set of masked evidence excerpts. Keyless state is returned without queueing. |
| `POST /api/v1/cowork/sessions/{session_id}/suggestions/{suggestion_id}/accept` | Require `expected_version_id`; validate and apply exactly one target range; return new version. |
| `POST /api/v1/cowork/sessions/{session_id}/suggestions/{suggestion_id}/reject` | Require expected version; record rejection without changing text. |
| `PATCH /api/v1/cowork/sessions/{session_id}/suggestions/{suggestion_id}` | Edit one replacement and apply as status `edited`; validate the same evidence/anchor rules as acceptance. |
| `PATCH /api/v1/cowork/sessions/{session_id}/text` | Optional manual range edit. Require expected version, exact original text/hash and replacement; create a new version. |
| `POST /api/v1/cowork/sessions/{session_id}/facts` | Add a user-entered fact only after explicit confirmation; return its evidence id. |
| `GET /api/v1/cowork/sessions/{session_id}/versions` | List immutable version metadata. |
| `GET /api/v1/cowork/sessions/{session_id}/diff?from={id}&to={id}` | Return a structured before/after diff between owned session versions. |
| `POST /api/v1/cowork/sessions/{session_id}/export` | Body selects `version_id`; stream a professional PDF of that exact version. |

Use standard API errors: `404` inaccessible/missing resource, `409` stale version or overlap,
`422` malformed range or invalid state transition, `429` rate limit, and sanitized `503` for
queue unavailability. Retries are idempotent by task/session generation.

### Safe edit algorithm

1. Lock the session row and verify `expected_version_id` is current.
2. Verify the suggestion belongs to the session and its base version is in that session.
3. Resolve its anchor against the current version using exact range text, hash, and context.
   Reject ambiguous or changed targets with `409`; never silently shift the range.
4. Reject overlap with another applied range unless the operation is an explicit user edit that
   resolves the conflict.
5. Apply one edit, write a new immutable version and a lifecycle event in one transaction.
   Pending suggestions whose ranges cannot be mapped uniquely become stale and need review.
6. Undo by creating a new version from the selected prior version; do not delete history.

## AI consent and graceful degradation

Deterministic comparison runs without Anthropic. The workspace must explain that only selected,
contact-masked resume excerpts and relevant job requirements are sent to Anthropic. Consent is
off by default, shown before the grant action, scoped to a session/policy version, and revocable.
No consent means no resume excerpt is sent. A missing key, refusal, timeout, API failure,
malformed response, or failed evidence validation leaves deterministic annotations intact and
reports AI availability separately. Milestone 4 provides immutable edits and review history.

Never log prompts, resume text, job excerpts, evidence, suggested replacement text, or PDF
bytes. Log request/session IDs and sanitized error types only. Do not put Cowork content in the
global append-only audit log.

## Reusable Next.js foundation

Create `apps/web` during Phase 4, not at Phase 7. The Phase 4 foundation establishes the
platform that later phases extend:

- Next.js App Router, TypeScript, Tailwind, shadcn/ui, shared design tokens and accessible
  layout primitives.
- Shared app shell, page navigation, form/error/loading patterns and role-aware route layouts.
- OpenAPI-generated typed API client; shared request/error helpers.
- Auth provider using the existing short-lived bearer token in memory and HttpOnly refresh
  cookie. Serialize refresh calls with one in-flight refresh promise; never put tokens in
  localStorage. Configure exact-origin credentialed CORS.
- Shared feature, API, auth, component and test directories so Phase 5â€“7 pages add routes and
  components without replacing the shell or auth foundation.
- Cowork setup and workspace routes are the first product surface. The later Phase 7 work
  expands profile, roadmap, market, forecast, assistant, faculty and admin pages.

Use a controlled text/block editor with a rendered annotation overlay rather than unrestricted
`contentEditable`; this keeps offsets and edit operations explicit. Use Playwright for browser
flows, Vitest/React Testing Library for components, and CI lint/type/build jobs for `apps/web`.

## PDF export contract

Generate a clean, reflowed resume PDF from the chosen immutable version using the existing
PyMuPDF dependency. Preserve section order, headings and bullets; use a professional type scale,
margins, embedded Unicode-capable fonts, pagination and selectable text. Export only the chosen
version; do not mutate or recreate the original uploaded file. Validate page count and output
size, and stream the file without persisting a temporary copy. Exact recreation of arbitrary
source layouts is explicitly out of scope.

## Repository implementation map (proposed)

These are planned touchpoints, not files changed in Milestone 1. Reuse the existing Phase 3
services and extend them only where Cowork needs new behavior:

| Area | Existing files to reuse/extend | New files proposed after approval |
|---|---|---|
| Resume upload, parsing, source preservation | `apps/api/app/api/v1/resumes.py`, `resume_schemas.py`; `apps/api/app/models/resumes.py`; `apps/api/app/services/resume/{service,text,ocr,analysis,sections,contacts,feedback,ats}.py` | Cowork-specific API schemas/routes and services under `apps/api/app/api/v1/` and `apps/api/app/services/cowork/` |
| Stored jobs and matching | `apps/api/app/api/v1/jobs.py`; `apps/api/app/models/jobs.py`; `apps/api/app/services/matching/{service,scoring,embeddings}.py` | Deterministic comparison in `apps/api/app/services/cowork.py` |
| Authentication, authorization, settings | `apps/api/app/api/deps.py`; `apps/api/app/core/config.py` | Cowork ownership dependency/policy helpers only if shared checks cannot express the session-to-resume ownership chain |
| Persistence and async work | `apps/api/app/models/__init__.py`; `apps/api/app/workers/{tasks,queue,celery_app}.py`; `apps/api/alembic/versions/` | Cowork ORM model module; Alembic `0006` revision; task module/registration and any migration-aware worker wiring |
| Frontend platform | No `apps/web` exists today | `apps/web` Next.js App Router shell, auth provider, generated typed API client, shared UI primitives, feature modules, Cowork routes/components and frontend tests/config |
| Deployment and quality gates | Root `docker-compose.yml`; `apps/api/Dockerfile`; existing API pytest/ruff/mypy and CI configuration | Web Docker/CI jobs and Cowork API/component/integration/E2E tests; update Compose and CI only as needed |
| Documentation | `ROADMAP.md`, `docs/decisions.md`, `docs/schema.md`, `docs/security.md`, `docs/v1-parity.md`, `docs/metrics.md` | This contract, `docs/cowork.md`; update API/schema/security docs as implementation is approved and delivered |

Do not modify Phase 3 matching weights, evaluation labels/results, or the `matching_v1` and
`matching_v2` fixtures as part of Cowork. Existing upload, matching and authentication behavior
must retain its current contracts and test coverage.

## Milestones

1. **Architecture and contracts â€” complete in this planning change.** Roadmap sequence,
   requirements, API contracts, schema/relationships, ownership, consent, evidence validation,
   frontend foundation and remaining milestone acceptance criteria are documented. No
   application code or migration is included.
2. **Backend foundation and deterministic comparison â€” implemented.** Add migration/models,
   owner-scoped sessions and consent history, job-source hash/requirement snapshots, revision 1,
   queued worker processing and green/yellow/red evidence annotations. Accept when only an owned
   parsed resume can start a session, every highlight range matches its quote, missing requirements
   have no resume range, consent defaults off, deletion cascades correctly and backend quality
   gates pass.
3. **Reusable web foundation and consent-gated evidence suggestions â€” implemented for review.** Start `apps/web` shell,
   auth/client and Cowork workspace; add Anthropic worker, consent grant/revoke, schema,
   validation and graceful fallback. Accept when no prompt is sent without valid consent, every
   rewrite cites matching source evidence, unsupported facts are rejected, keyless/refusal/
   timeout/malformed-response paths preserve deterministic results, and later phase UI can extend
   the same shell/auth/client foundation.
4. **Editor, lifecycle and history â€” implemented.** Individual accept/reject/edit actions use
   session row locks, expected-version IDs, exact text/hash anchors, evidence validation and
   overlap/stale conflict checks. Accepted and edited suggestions create immutable versions and
   actor events; reject preserves text. Version history, Unicode-code-point diffs and restore-as-
   new-version are available. Accept when every action affects only its anchored range, concurrent
   requests serialize, history is immutable, conflicts return `409`, and undo creates a revision;
   covered by API integration and web interaction tests.
5. **Professional PDF export (implemented).** Generate an on-demand, selectable-text PDF from
   the current immutable working version using an ATS-friendly reflowed layout. Accept when
   accepted and edited content is present, pending/rejected content is absent, multi-page and
   Unicode text render correctly, export is owner-scoped and version-checked, and original
   uploaded bytes and parsed text remain unchanged.
6. **End-to-end release gate.** Complete end-to-end, security, accessibility and CI checks; record
   evidence in `ROADMAP.md`. Accept when all Phase 4 completion criteria pass and the phase gate
   is reviewed.


## Milestone 6 verification record (2026-12-03)

Fresh final verification: full backend suite with `RUN_INTEGRATION=1 pytest -q` (428 passed in 184.78 seconds), including the keyless-client regression and synthetic adversarial corpus; frontend tests (14 passed across 5 files), lint and TypeScript checks; Ruff check/format; Mypy (94 files); migration upgrade/downgrade/upgrade round-trip, Alembic check; `git diff --check`; and production web image build. The isolated browser run also built current API/web/worker images and applied migrations successfully.


## Release-gate browser and accessibility record

`npm run e2e` passed locally in an isolated, uniquely named Docker Compose project. It built the current branch, applied migrations, waited for a real Celery worker, inserted one fictional job, and ran Chromium against a synthetic PDF and temporary accounts. A test-only deterministic provider handled queued Cowork suggestion generation; no Anthropic key or live model request was used. The runner removed only its uniquely named disposable DB/Redis volumes and containers. It verifies the original upload byte hash and parsed-text hash, and reports no resume contents.

The browser flow covered keyboard sign-in and skip-link navigation; keyboard activation of upload, compare, consent, suggestion accept/reject/edit, version compare/restore and export controls; upload and worker parsing; job selection and deterministic comparison; consent-off then explicit consent; mocked suggestions; accept, reject and edit; history, diff and restore-as-new-version; selectable PDF text for the displayed revision; source preservation; cross-account session denial; and consent revocation. axe WCAG 2.0/2.1 A/AA scans passed on login, setup, comparison and suggestion screens at 390 px mobile, 768 px tablet and 1280 px desktop widths; automated checks found no document-level horizontal overflow. The axe scans include automated contrast checks where supported. This does not replace manual device review, keyboard traversal of every control, screen-reader testing, or comprehensive visual contrast review.

The runner uses `docker-compose.e2e.yml`, `apps/web/e2e/run-stack.mjs` and `apps/web/e2e/flow.spec.ts`. It uses only fictional values and local test credentials, and the provider adapter does not call Anthropic. The pre-existing API container on port 8000 was stale and returned 404 for Cowork routes; the isolated runner rebuilt and tested current branch images on separate ports without touching that stack or ignored `.next-m4` output.

The release gate remains open. Remote GitHub CI has not run on this branch; no manual screen-reader/device or complete visual contrast review has been performed; the synthetic adversarial corpus is not a human-labeled semantic evidence-validation evaluation. The lexical evidence validator cannot prove semantic entailment, and prompt-injection defenses are not guarantees. Do not describe Cowork as production-ready until those remaining checks and operational deployment work are reviewed.


## Final local release-gate verification (2026-12-03)

- Backend: `RUN_INTEGRATION=1 pytest -q`: **428 passed**. This includes 37 synthetic adversarial rewrite cases (33 expected rejections, 4 supported wording/formatting cases) and an integration assertion that malicious job-description text is not sent in the Anthropic prompt. The corpus had zero observed false accepts or false rejects against its expected outcomes; it is not a semantic safety guarantee.
- Frontend: 15 Vitest tests passed; ESLint, TypeScript and production build passed. The current-source isolated Docker/Chromium E2E passed (1 workflow), rebuilding the API, web and worker images, applying migrations and passing `alembic check`.
- Accessibility automation: axe WCAG 2.0/2.1 A/AA scans on four key screens at 390/768/1280 px; no document horizontal overflow. Keyboard exercised login, skip link, upload/compare, consent, suggestion actions, history/restore and PDF export. Manual screen-reader, full tab-order, dialogs/Escape and physical-device review remain human tasks.
- Secrets: the 2026-12-05 Gitleaks v8.24.2 scan found no findings in an isolated snapshot of the 91 changed/untracked Git-visible files. It used `--no-git` and did not scan repository history; ignored local configuration and generated caches were excluded. The PR's GitHub Actions secret-scan remains required.
- GitHub Actions was inspected but not executed remotely. The current branch has no remote feature branch, and the user has not authorized a push. The local scanner result does not substitute for the CI secret-scan job.

Status remains **not production-ready**: remote CI and manual accessibility review are incomplete, and lexical evidence validation cannot guarantee semantic entailment or complete resistance to prompt injection. No live Anthropic request was made and no deployment is claimed.

## Final quality and change-separation audit update (2026-12-05)

- Local API verification: full suite **442 passed**; the Phase 3 OCR suite passed **28 tests**, and separate Phase 4 Cowork unit/integration suites passed **50** and **24 tests**. Ruff check/format and Mypy (94 source files) passed. The Mypy cleanup removed an obsolete type-ignore on PyMuPDF's typed `get_drawings()` method.
- Local web verification: **15 tests passed** across five files; ESLint, TypeScript and production build passed from a scratch copy to preserve existing ignored `.next` outputs.
- Isolated `npm run e2e`: **1 complete Cowork journey passed** using synthetic resume/job data and disposable uniquely named Compose resources. Current API/web/worker images built, migrations and `alembic check` passed. The flow covered auth, upload/parse, compare, displayed score/explanations, consent, suggestions and edits, version history/restore, source preservation, owner isolation and PDF export.
- axe WCAG 2.0/2.1 A/AA scans and no-horizontal-overflow checks passed at 390, 768 and 1280 px for login, setup, comparison and suggestions screens. Keyboard coverage exercised login, skip link, setup tab order, export reachability and activation of the principal actions. This is automated coverage; manual screen-reader, physical-device, full tab traversal and visual contrast review are still required.
- GitHub CI was not run for this local branch. The branch has no remote feature ref and the workflow has no manual dispatch trigger; the latest public run is for the common `main` base from 2026-12-01 and predates the Cowork UI/E2E checks. No push was made.
- `docs/metrics.md` was recovered from the exact `HEAD` blob for historical Phase 0-3 content, then only reviewed Phase 4 material was ported. The pre-recovery working version was preserved separately. Numeric tokens in all 122 historical metric table rows compared equal before and after; the historical Phase 0-3 prefix now matches `HEAD` exactly.
- The Phase 3 vector-text OCR fix is kept as a separate change set from Cowork. A hash-verified pre-edit snapshot preserves all 91 original modified/untracked Git-visible files; the ignored evaluation data was not copied or changed.

Phase 4 remains in progress and is **not PR-ready** until the current local work is separated/reviewed, remote CI runs on the proposed change, and manual accessibility and semantic evidence review are completed. No production readiness or deployment is claimed.
