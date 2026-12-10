# Phase 5: Learning roadmaps

Turns a student's skill gaps for a role or a job posting into an ordered, trackable plan.
Everything here is deterministic. No AI model or API key is used.

## Student flow

1. Open **Roadmaps** (`/roadmaps`) and choose a role or a job posting.
2. Read the gap analysis: what is supported, self-declared, related or missing, and why.
3. Build the roadmap. Items are ordered by approved prerequisites, then priority.
4. Record progress and dates. History is append-only.
5. When skills, resume, Cowork comparison or profile target role change, the roadmap is marked
   stale. Recalculating creates a new revision; earlier revisions stay readable.

## Evidence states

| State | Meaning | Gap fraction |
|---|---|---|
| `supported` | Current Cowork comparison found anchored resume evidence | 0.5 |
| `resume_supported` | Selected resume mentions it, or the student confirmed it from a resume | 0.5 |
| `self_declared` | Only in the student's own skill list | max(0.2, (5 − proficiency) / 5); 0.6 if unrated |
| `related` | Cowork found related evidence, or a taxonomy parent/child skill is held | 0.75 |
| `missing` | Cowork found no anchored evidence | 1.0 |
| `no_recorded_evidence` | Nothing recorded | 1.0 |

A mention is not proof of mastery, so supported skills keep a learning need and stay in the
plan. "Missing" never means the student does not know the skill.

For job targets, a Cowork comparison is reused only when it belongs to the same owner, resume
and job, succeeded, and both the resume text hash and job description hash still match.

## Priority formula

- Job target: `gap_fraction × importance_weight`
- Role target: `gap_fraction × (importance_weight + observed_demand_share)`

Importance weights: required 1.0, role core 1.0, unspecified 0.7, nice to have 0.4.

`observed_demand_share` is the share of the role's non-synthetic postings in the analytics
window that name the skill. Below `ANALYTICS_MIN_POSTINGS` it is omitted (not treated as zero),
the response sets `low_sample: true`, and the UI says so. Job targets show the role's demand for
context but do not weight by it.

Ties in the gap report break on the role's editorial skill position, then skill ID.

Resource availability is shown per skill (`reviewed_resource_count`) but deliberately does not
change the score: a hole in our catalog must not demote a skill the target needs.

A role with no editorial core skills and too little demand data has no skills to plan. The gap
report is empty and roadmap generation returns `409` instead of inventing a plan.

## Forecast growth (Phase 6)

For role targets only, when the role has a **published** demand forecast for a skill
([forecasting.md](forecasting.md)), the priority is
`gap_fraction × (importance_weight + observed_demand_share + 0.5 × clamp(growth, 0, 0.25))`,
where growth is the forecast's mean prediction minus the mean of the last three actual months.
Without a published forecast the term is absent and the result is identical to the formula
above. Today no forecast is published (too little history), so priorities are unchanged. The
gap report shows `forecast_growth` per skill and explains when it was used.

## Roadmaps marked stale

Besides the Phase 5 triggers, an active roadmap is flagged stale (never edited) when:
a resource linked to one of its skills is approved, rejected, disabled or edited; a prerequisite
touching one of its skills is approved or rejected; or a forecast run changes the published
growth of its role. Recalculating creates a new revision.

## Ordering and milestones

`skill_prerequisites` holds directed edges (prerequisite → target). `Skill.parent_id` is
taxonomy hierarchy only and is never used for ordering.

- Only `approved` edges are read. Pending and rejected edges have no effect.
- A skill's approved prerequisites are pulled into the plan, transitively.
- Order is a topological sort (Kahn). Among ready skills: higher priority first, then lower
  skill ID.
- Milestones are dependency depth: "Stage 1: Start here", "Stage 2: Builds on stage 1", and so
  on. With no dependencies there is one milestone, "Priority skills".
- Approval rejects cycles, serialized by a PostgreSQL advisory lock. Generation validates the
  graph again.
- Effort comes only from reviewed resources: an item takes the hours of its first listed
  resource; a milestone sums the items that have hours. Otherwise it is "not estimated".

## Resource and prerequisite review

**The catalog and the prerequisite graph start empty.** No external URL, price, provider or
dependency is seeded, because none has been verified. Until an administrator adds them, items
show "No verified resource is currently available", plus the editorial study steps carried over
from v1 (`learning_content`, labelled with their source), and ordering is by priority alone.

Administrators work through the API (`/api/v1/admin/learning/*`, also in Swagger UI). There is
no admin web page.

1. `POST /admin/learning/resources`: creates a `pending`, inactive resource with skill links.
2. Open the link and check title, provider, price and level by hand.
3. `PATCH /admin/learning/resources/{id}/review` with `approved`, `rejected` or `disabled`.
4. Editing any field or skill link returns the resource to `pending`. It disappears from
   existing roadmaps until approved again.

URLs must be public HTTPS without credentials or custom ports; localhost, private addresses and
internal names are refused. The server never fetches them, so review is the check that a link is
real and current.

Prerequisites: `GET /admin/learning/prerequisites/cooccurrence-candidates` lists skill pairs
that appear together in real postings. Co-occurrence has **no direction**
(`direction_determined: false`). An administrator chooses the direction, creates the edge with
`POST /admin/learning/prerequisites` (for `cooccurrence`, with the observed count and window),
then approves or rejects it.

## Progress

Statuses: `not_started`, `in_progress`, `completed`, `skipped`.

| From | Allowed to |
|---|---|
| not_started, in_progress | any status |
| completed | in_progress |
| skipped | not_started, in_progress |

Every status or date change appends a `roadmap_progress_events` row with actor and time.
Progress = completed required items ÷ all required items (skipped items stay in the total).
A milestone's due date is the latest target date of its items. Superseded revisions are
read-only.

Completion is self-reported. It never adds a skill, changes proficiency or creates evidence.

## Revisions

- One active roadmap per student and target (partial unique index).
- Recalculating, or generating a target again, copies status and dates by skill into a new
  revision and links it to the parent.
- Items not in the new target's gap report are kept under "No longer required" with their
  progress.
- The change summary lists new, carried, completed, newly supported, newly missing and no
  longer required skills.
- `request_key` (UUID) makes creation, recalculation and item updates safe to retry. Writes for
  one student are serialized by locking the user row.

## Skill evidence history

`skill_development_evidence` is appended when a student adds, rates or removes a skill, a resume
is parsed or its skills confirmed, or a Cowork comparison succeeds. It stores states, ratings
and foreign keys, never resume text.

## API

Student routes need the student role; another student's IDs return `404`.

| Route | Purpose |
|---|---|
| `GET /gaps/me?role=` or `?job_id=` (`resume_id` optional) | Gap report. With neither, uses the profile's target role |
| `GET /me/roadmaps?status=&limit=&offset=` | List revisions |
| `POST /me/roadmaps` | Generate (`role_slug` or `job_id`) |
| `GET /me/roadmaps/{id}` | Milestones, items, resources, changes |
| `POST /me/roadmaps/{id}/recalculate` | New revision; optional new target or resume |
| `GET /me/roadmaps/{id}/progress` | Events across the revision chain |
| `PATCH /roadmap-items/{id}` | Status and dates |
| `GET /me/skill-development` | Evidence changes |
| `GET /learning/resources?skill=&resource_type=` | Approved resources |
| `/admin/learning/...` | Resource and prerequisite management |

## Code map

| Area | Location |
|---|---|
| Models, migrations | `app/models/learning.py`; Alembic `0008`, `0009` |
| Formulas and ordering | `app/services/learning/algorithms.py` |
| Gap report | `app/services/learning/gaps.py` |
| Generation, progress, revisions | `app/services/learning/roadmaps.py` |
| Evidence history | `app/services/learning/evidence.py` |
| Routes and schemas | `app/api/v1/learning*.py` |
| Web | `apps/web/src/app/roadmaps/`, `apps/web/src/features/learning/` |

## Known limitations

- Empty resource catalog and prerequisite graph until an administrator curates them.
- No admin web page.
- Several seeded roles (including Backend, Frontend and Full Stack Developer) have no editorial
  core skill list, so they need enough real postings before they can be planned.
- Approving a resource or prerequisite does not mark existing roadmaps stale; students see the
  change after recalculating.
- Related skills come from one-level taxonomy links and Cowork fits only.
- The gap report uses the latest parsed resume unless the API is given `resume_id`; the web page
  has no resume picker.
- Evidence history starts when this phase is deployed; earlier changes are not backfilled.
- The web page loads up to 100 roadmap revisions and 50 evidence events.

## Resource review workflow and candidate catalog (2026-12-10)

The workflow is unchanged from Phase 5 and verified end to end for the assistant by
`tests/integration/test_resource_assistant.py`:

1. An admin creates a resource (`POST /admin/learning/resources`). Only HTTPS links are accepted
   (no private or reserved addresses); it starts `pending` and inactive.
2. An admin approves, rejects or disables it (`PATCH .../review`). Only approved, active
   resources are shown to students, used in roadmaps and indexed for the assistant.
3. Any edit (`PATCH .../resources/{id}`) sends it back to `pending` and inactive, and it
   disappears from retrieval at once, before any reindex.
4. After approval, `index-corpus` (or the `rag.reindex` task) makes it findable by the assistant.
5. Prerequisite edges are created and approved only by admins, one approval at a time, and an
   approval that would close a cycle is refused.

**The catalog is still empty. Nothing has been imported or approved.**
[resources/candidate-resources.json](resources/candidate-resources.json) holds 17 candidates from
official sites. The owner approved them for import on 2026-12-10, subject to the corrections below,
which are applied. Each page was fetched on 2026-12-10 and its URL, status (200 for all 17),
title, provider and topic compared with the entry. The file is checked on every test run
(`tests/unit/test_candidate_resources.py`) against the real admin schema, HTTPS-only URLs,
unique URLs and titles, taxonomy slugs, and the absence of invented hours or prices.

What was corrected: titles for Docker ("Docker Learn"), TypeScript ("The TypeScript Handbook"),
React ("React Quick Start") and Redis ("Redis quick starts", a hub of several quick starts, so no
difficulty); the `python` tag was removed from FastAPI, pandas and NumPy (they keep their own
skill tags); descriptions now state only what each page says; difficulty is kept only where the
page itself signals an introduction (Python tutorial, PostgreSQL tutorial, Kubernetes basics,
TypeScript, React quick start, NumPy beginners, S3 getting started) and removed elsewhere. No
hours, prices or prerequisite relationships are given, and the prerequisite graph stays empty
until supported relationships exist.

### Importing and approving (owner only)

There is no admin account in the development database yet. Create your own; the password is
typed at a hidden prompt and never goes through chat, the command line or a file:

```
docker compose exec api python -m app.cli create-user --email YOU@example.com --role admin
```

Then, from the repository root and in your own terminal (the script also asks for your password
at a hidden prompt, so the audit log records *your* account as the actor):

```
python docs/resources/import_catalog.py --email YOU@example.com            # dry run, changes nothing
python docs/resources/import_catalog.py --email YOU@example.com --create   # adds the 17 as PENDING
python docs/resources/import_catalog.py --email YOU@example.com --approve  # lists them, asks you to type APPROVE
docker compose exec api python -m app.cli index-corpus                     # makes them findable
```

Pending resources are never indexed and never shown. Only the 17 listed URLs are touched; the
script refuses a non-local API address and never changes a rejected or disabled resource.
The catalog counts as populated only after the database shows 17 approved resources and the
index shows 17 more documents.
