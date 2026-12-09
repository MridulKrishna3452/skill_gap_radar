# Architecture decisions

Approved 2026-11-16 (recommended defaults from the v1 audit).

| # | Decision | Choice |
|---|---|---|
| 1 | Job data | Adzuna API for live postings (India and other markets) plus a public historical dataset, after its licence and date range are checked. No scraping of sites whose terms forbid it. Forecasts show "insufficient data" until enough history exists. |
| 2 | Synthetic data | v1 mock scrapers removed from production code. Synthetic data only in test fixtures, and any synthetic source is flagged `is_synthetic` and excluded from analytics. |
| 3 | UI | Plotly Dash retired once the Next.js frontend reaches parity. |
| 4 | Skill taxonomy | ESCO plus a curated tech subset; v1 alias dictionary seeds the alias table. |
| 5 | LLM | Claude via the official `anthropic` SDK, default `claude-sonnet-5`; `claude-haiku-4-5-20251001` is optional for bulk work. Scores and metrics are never produced by the LLM. |
| 6 | Embeddings | Local sentence-transformers model (384-dimensional), stored in pgvector. |
| 7 | Auth | In-house JWT: short-lived access tokens, rotating refresh tokens in httpOnly cookies, argon2id hashes. |
| 8 | Roles | `student`, `faculty` (manages a program's curriculum), `admin`. |
| 9 | Task queue | Celery with Redis as broker. |
| 10 | AWS | Single EC2 host running Docker Compose, provisioned with Terraform. Can move to ECS Fargate + RDS + ElastiCache later. |
| 11 | Curriculum data | Real syllabus PDFs supplied by the project owner (e.g. own university, AICTE model curriculum). |
| 12 | Repository | Monorepo under git. Kept in place for now; moving it out of OneDrive is recommended. |
| 13 | Forecasting | statsmodels added for ETS baselines alongside scikit-learn models. |

## Phase plan

The phase plan, its status and completion criteria live in [ROADMAP.md](../ROADMAP.md)
(Phases 0–8), which supersedes the 14-step plan (P0–P13) proposed in the initial audit.
How the audit's steps map onto the roadmap:

| Roadmap phase | Audit steps folded in |
|---|---|
| 0 Infrastructure and project setup | P0 |
| 1 Stabilize existing V1 functionality | P2 ingestion, P3 extraction, P5 curriculum, P6 gap analysis, market APIs from P4 |
| 2 Authentication and student profiles | P1 |
| 3 Resume intelligence and semantic job matching | P7, P8 |
| 4 Cowork: evidence-grounded resume improvement and reusable Next.js foundation | New Phase 4 product scope; frontend foundation from P4 |
| 5 Personalized learning roadmaps | P9 |
| 6 Demand forecasting and RAG career assistant | P10, P11 |
| 7 Next.js frontend and complete integration | Extend frontend from Phase 4; P12 admin dashboard |
| 8 Testing, security and deployment | P13 |

## P0 conventions

- One error shape for every response: `{"error": {"code", "message", "request_id", "details"?}}`.
  Unexpected errors return a generic 500; details go to logs only, keyed by request ID.
- Every response carries `X-Request-ID` and baseline security headers; HSTS in production.
- No side effects at import time: DB engine and Redis are created in the app lifespan.
- Settings validate themselves: wildcard CORS is rejected, production requires a strong
  `JWT_SECRET` and https origins.
- Health: `/api/v1/health/live` (process only) and `/api/v1/health/ready` (Postgres + Redis,
  503 if either is down).
- Migrations are the only way the schema changes; CI runs upgrade, downgrade, upgrade.

## Phase 1 design choices

Made while building Phase 1 (2026-11-18). Each is documented in code next to where it applies.

- **Taxonomy.** 110 curated tech skills, 467 aliases, seeded from v1's alias dictionary. v1
  aliases that were too broad became child skills with a parent (PostgreSQL → SQL, Helm →
  Kubernetes, PySpark → Spark); a mention of a child counts as implied evidence for the parent.
  Some v1 mappings were corrected rather than kept: `bash` / shell scripting is its own skill
  (v1 counted it as Linux); `py`, `tf` as Terraform, `hcl`, `yarn`, `pig`, `iam`, `adf`,
  `rails`, `containers` and bare `algorithms` were dropped or made context-dependent because
  they produce false matches. ESCO is linked by exact label match only (`import-esco`); no ESCO
  URI is ever typed by hand.
- **Ambiguous aliases** ("go", "react", "lambda", "spark", "excel", "R", "C", …) need
  supporting context (a context word nearby, a delimited skill list, or the exact case form
  next to another skill) and are rejected by negative cues ("go to", "react quickly").
- **Confidence** is a per-rule value in `calibration.json`. Until the labelled set exists the
  values are priors, and the file says so (`status: prior`).
- **Requirement level** comes from section headers and sentence cues; when a sentence has both
  required and nice-to-have cues, nice-to-have wins.
- **Coverage grades** (0–1): unit title 1.0, course title 0.8, content 0.5 / 0.6 / 0.7 for 1 /
  2 / 3+ mentions, outcomes only 0.4. Program coverage = the best unit. A heuristic, documented
  as one.
- **Gap**: per skill `demand_share × (1 − coverage)`; summary = demand-weighted coverage over all
  demanded skills, plus mean coverage of the top-N skills **by demand** (fixes v1's bias).
- **Window**: the last 6 whole months ending at the latest month with data (or `as_of`).
  Results with fewer than 30 postings are flagged `low_sample`; trend movers are not computed
  then, and recommendation priority is `insufficient_data`.
- **Recommendation priority** from the role's demand share: high ≥ 30 %, medium ≥ 10 %, else
  low. Replaces v1's fixed mention-count cut-offs.
- **Curriculum versions**: a program has one current curriculum. Re-uploading identical bytes is
  a no-op; a new file replaces the courses when it parses; the old document is marked
  `superseded`. PDFs are stored in Postgres so API and worker need no shared volume.
- **Adzuna descriptions are snippets** (a few hundred characters), so extraction on Adzuna
  postings sees part of each ad. Recorded on the source's licence note and here; the eval set
  should be drawn from the same data so the measured F1 reflects it.
- **Truncated snippets** (added after the first real-data check). A match that runs straight
  into "…" / "..." is dropped when its alias is the start of another skill's alias
  ("Java…" might be JavaScript, "C…" might be C++ or CI/CD). Complete words such as "AWS…" are
  kept.
- **Extractor version** = `EXTRACTOR_VERSION` (bumped by hand on any change to matching logic)
  + a hash of the taxonomy and calibration. Any change re-queues stored postings via
  `python -m app.cli reextract`.
- **Adzuna timestamps** are stored as received. Some India postings are dated up to ~4.5 h after
  we fetched them, which suggests IST times labelled as UTC; this is unconfirmed, so no
  correction is applied. Impact: at most a 5.5 h shift, which only matters at month
  boundaries.
- **Labelling process for the F1 set** (owner-approved 2026-11-20). Claude drafts labels blind
  (from the text only, never from the extractor's output), and the owner reviews every posting.
  This is faster than labelling from scratch. The risk is that the reviewer anchors on the draft,
  and that the draft's author also wrote the taxonomy aliases, so agreement with the extractor
  may be optimistic. The output records both names, and an F1 on the unreviewed draft is
  reported as provisional only.
- **Syllabus sections after the last unit** ("Text Books", "References", "Online/NPTEL
  courses", "Suggested readings") end the unit. Book titles are not taught content, and they
  inflated coverage on the first real syllabus. These labels end a unit only when followed by
  a colon or alone on a heading-styled line, so "Text mining" stays content.
- **Course codes with two digits** (`CSH01`, `CSM03`) start a course. Outcome labels that look
  like codes (`CO 12`, `PO1`, `PSO2`) are excluded.
- **Taxonomy: ambiguous aliases found on the first real syllabus.** "ruby" (lasers), "bootstrap"
  (the loader) and "system design" (electronic / engineering / file system design) now need
  supporting context, like "go" and "react". This affected 30 stored postings and left the
  provisional F1 unchanged. Known and left: "File system design" next to "caching" /
  "architecture" still counts as System Design, because rejecting it needs a "preceding word"
  rule and a schema change.
- **Taxonomy and role additions after review (2026-11-21, owner request).** Eight skills added
  and none removed or renamed by slug:
  - `unit-testing` (renamed "Unit & Integration Testing") was split. Its automation aliases
    (test automation, automation testing, Selenium, Cypress, Playwright) moved to a new
    `test-automation`, with new aliases automated testing/tests, QA automation, Appium and TestNG.
    `manual-testing`, `exploratory-testing` and `regression-testing` are new, so methodologies
    are no longer read as automation. Tools stay aliases of `test-automation`; they can be split
    into their own skills if their demand is worth tracking separately.
  - `react-native` (parent `react`) and `tailwind-css` (parent `css`) took over the aliases they
    previously shared with their parents. Analytics still count the parent as implied, but
    labels and the F1 use the specific skill.
  - `pega` and `pega-smart-dispute` (parent `pega`) are new, for the Pega roles found in the data.

  One role was added: `software-development-manager`. It covers 36 postings that previously
  had no role, and no posting changed from another role. The other requested role names
  already map to existing families: Senior/Software QA Engineer → `qa-engineer`, Senior MongoDB
  Cloud Engineer → `cloud-engineer`, Software Developer → `software-engineer`. Seniority is not
  a role: splitting families by seniority would leave most of them below the 30-posting
  minimum, and 480 postings (22 %) have a senior/lead/staff title. A separate seniority field
  is the better design. Roles are assigned at ingestion, so `python -m app.cli
  reclassify-roles` re-applies `roles.json` to stored postings.
- **Labelling rules revised by the owner (2026-11-21).** Company-description mentions and role
  names in titles are no longer labelled (data/eval_sets/README.md). The extractor still counts
  both: under the new rule, 66 of 306 DevOps and 59 of 192 machine-learning mentions come only
  from role names in titles. Whether the extractor should ignore role names in titles is open;
  it changes demand shares, so it is the owner's decision.
- **Extraction evaluation (2026-11-21).** The ground truth is scored as delivered: no record is
  skipped or edited, and records with no labels stay in, so every prediction on them is a
  false positive. Micro averages are the headline because they weight every (posting, skill)
  decision equally. Macro averages are reported over all labelled-or-predicted skills and over
  labelled skills only; a zero denominator counts as 0. A 95 % bootstrap interval over postings
  (2,000 resamples, fixed seed) shows how much 120 postings can tell. Reports contain ids,
  slugs and matched alias text only, never posting text. Known issue: the extractor version
  hash includes numeric skill ids, so a seed-built and a database-built extractor with the
  same taxonomy get different version strings. Predictions are unaffected (identical for all
  120 postings). Hashing by slug would fix it, but would also re-extract every posting once.

## Phase 2 design choices

- **Defaults adopted when Phase 2 started (2026-11-21).** The owner said "start phase 2"
  without changing the proposal, so its recommendations apply. Each can be reversed:
  - market data stays public, with a per-IP limit;
  - gap reports and the CSV export need a signed-in user;
  - curriculum writes need an admin or the program's assigned faculty;
  - ingestion is admin only;
  - users and tokens have UUID keys (everything else stays integer);
  - email verification and password reset by email are deferred until there is an email
    provider (admins can reset passwords);
  - the reusable frontend foundation starts in Phase 4; full application parity is Phase 7;
  - account deletion is a hard delete, and the audit log keeps entries with the actor cleared;
  - open registration creates students only.
- **Libraries.** `argon2-cffi` (argon2id) and `PyJWT`. Nothing else is new: rate limiting
  uses the existing Redis, and the email check is a simple pattern, to avoid an extra
  dependency.
- **Access token in memory, refresh token in an httpOnly cookie** scoped to `/api/v1/auth`.
  Every request reloads the user, so revocation is immediate without a token blocklist.
- **Failures that must survive the request** (failed-login count, lockout, family revocation
  on reuse) are committed before the error is raised, because the request session rolls back
  on errors.
- **Dev secret.** An empty `JWT_SECRET` outside production becomes a random per-process secret
  with a warning, so a fresh checkout runs without configuration. Production still refuses to
  start.
- **Route enumeration in tests uses the OpenAPI schema.** FastAPI 0.163 includes routers
  lazily, so `app.routes` does not list their routes.
- **Tests use Redis database 15**, flushed per test, and an https test client, so Secure
  cookies behave as in a browser.

## Phase 3 design choices

- **Owner decisions at the start (2026-11-23).** Five or more real resumes are provided by
  the owner and kept out of git (`data/resumes/` is ignored). The matching relevance set is
  drafted by Claude blind and reviewed by the owner, as for the F1 set. There is no Anthropic
  key yet, so feedback ships with graceful degradation. Embeddings use **fastembed (ONNX)**
  with the same all-MiniLM-L6-v2 model and 384-d vectors, instead of sentence-transformers.
  That avoids PyTorch, which would add 1-2 GB to the image. This is the one departure from
  the roadmap's wording.
- **Upload hardening in two layers.**
  - The API process checks only the size (5 MB), the extension and the file signature: a
    PDF must start with `%PDF-`, a DOCX with the ZIP signature. A renamed executable fails
    the signature check.
  - Everything that parses runs in the worker. For DOCX, it first checks the ZIP central
    directory: at most 500 entries, at most 20 MB uncompressed, the required Word parts
    present, and no encryption. It then refuses XML with a DOCTYPE or ENTITY, so no entity
    expansion happens. For PDF, it enforces a 6-page limit and refuses password-protected files.
  - Parsing has an in-process timeout (90 s), backed by Celery's hard time limit (240 s).
  - Files are stored privately in the database, keyed by (user, SHA-256), so the same file
    is one resume.
- **Pure analysis core.** `services/resume/analysis.analyse()` takes bytes and returns
  sections, contacts, skills with evidence and ATS checks, with no database or network.
  Every offset (sections, skill evidence) points into the stored extracted text.
- **Skills from resumes** reuse the posting extractor section by section. The header (name,
  contact line), interests and languages sections are not skill evidence. Skills join the
  user's inventory only when the student confirms them (`POST /resumes/{id}/skills`), stored
  with source `resume`. Only skills the analysis found can be confirmed this way.
- **ATS checks** are 8 rules with weights summing to 100:
  - contact: email 10, phone 10, LinkedIn or GitHub 5;
  - sections: Education 15, Experience or Projects 15, Skills 15;
  - content: at least 30 % of 3 or more experience/project bullets contain a number, 20;
  - length: 250-1000 words on at most 2 pages, 10.

  The score is the weighted share of passed checks. Bullets are marker lines when the
  section uses markers, otherwise lines of 6 or more words.
- **Feedback from Claude** (`claude-sonnet-5`, structured JSON output, effort `medium`,
  server-side refusal fallbacks on) sees only the extracted structure: section names, skill
  slugs, check results, and the target role with its most demanded skills. It never sees
  the resume text or contact details, and it never produces a score. Without a key, or on a
  timeout, API error, refusal or malformed reply, feedback is `unavailable` with a reason,
  and the rest of the analysis is unaffected.
- **Matching.** Retrieval takes the 200 nearest postings by cosine distance (pgvector HNSW)
  among recent, non-synthetic, extracted postings. The original re-ranking formula,
  `score = 0.45 semantic + 0.35 skill overlap + 0.10 seniority + 0.10 location`, was used
  for the earlier matching_v1 and matching_v2 evaluations; it is historical and superseded.
  The active Candidate B formula, selected after controlled tuning on v1 and evaluated
  independently on matching_v3, is
  `score = 0.60 semantic + 0.20 skill overlap + 0.10 seniority + 0.10 location`.
  - Skill overlap weights required skills 1.0, unspecified 0.7, nice-to-have 0.4, and halves
    implied parents. A posting with no extracted skills gets a neutral 0.5.
    *Revised 2026-11-23 after the evaluation (owner-approved):* the share is shrunk toward
    0.5 by a prior worth two required skills, `(matched + 2 × 0.5) / (total + 2)`. Before
    this, a posting with one extracted skill the student has scored 1.0, as high as one
    where all ten match. Those thin postings filled the top 10. Now 1/1 gives 0.667 and
    10/10 gives 0.917. The value is always within [0, 1], and K = 2 was fixed before
    re-measuring, not tuned on the labels.
  - Seniority comes from the title and stated experience, against the graduation year.
    *Revised 2026-11-23 (owner-approved):*
    - A posting whose level is not stated is unknown and scores a neutral 0.5; it used to
      be assumed "mid".
    - The candidate's graduation year comes from the profile, otherwise from the resume's
      education section. An ongoing degree ("2023 - Present") counts as still studying.
    - Without a graduation year, internships alone make a student entry level, where any
      experience section used to make them mid. Full-time roles count by their years
      (under 2 entry, under 6 mid, else senior).
    - A role is an internship when "intern/trainee/apprentice" appears on its dates line,
      on up to two title lines beside it (following the section's layout, stopping at a
      bullet), or in the section heading. That logic is in `services/resume/experience.py`.
  - Location is a substring match, or remote when the candidate is open to remote work.

  Every match lists the matched and missing skills (required first) and four plain reasons.
  All of it is computed from stored data. The API process never loads the model: it compares
  stored vectors. The resume is embedded from its skills and work sections, never its header.
- **Tests never run the real model:** `EMBEDDING_BACKEND=hashing` swaps in a deterministic
  feature-hashing stand-in, which production refuses. The Docker image downloads the model
  at build time and runs with `HF_HUB_OFFLINE=1`.
- **Relevance set (nDCG@10).** For each analysed resume, `export-match-pool` pools the top
  10 by final score, by semantic similarity and by skill overlap, plus 5 random candidates,
  and shuffles them. Pooling across signals avoids grading only what the system already
  ranks first. Grades are 0-3. nDCG uses the exponential gain (2^g - 1), and ungraded
  postings count as 0.
  - **Pooling bias (found 2026-11-23).** When the ranking changes, it can bring postings
    nobody graded into the top 10. Those count as 0, which penalises the new ranking. After
    the two fixes, 24 of the 50 top-10 slots held ungraded postings.
  - So a changed ranking is compared on the *condensed list*: only graded postings ranked,
    with the same labels. The headline protocol number is trusted only after the newly
    surfaced postings are graded.
  - Neither number is used to tune weights; the labels that measure a change must not also
    choose it.

### Phase 4 Cowork (approved architecture; Milestone 2 implemented)

The owner approved Cowork as Phase 4 and approved its architecture subject to the contracts in
[docs/cowork.md](cowork.md). Phase 4 compares an owned parsed resume with an existing stored
job posting. It does not accept pasted job descriptions. Existing Phase 3 extraction, evidence,
matching and ATS services are reused; no duplicate analyzer or scoring implementation is
planned.

- `resumes.content` and `resumes.text` remain the immutable source until explicit resume deletion.
  Cowork edits create immutable versions and never overwrite the uploaded resume.
- Each suggestion identifies the exact target text, replacement, reason, posting requirement,
  supporting resume span or explicitly confirmed user fact, evidence strength, status and base
  version. Missing requirements are gaps/questions, never generated qualifications.
- Anthropic receives selected contact-masked excerpts only after explicit session-scoped consent.
  Consent defaults off; no API key or failed generation leaves deterministic comparison and
  manual editing available.
- Canonical offsets are Python Unicode code-point ranges anchored to a version and quote hash.
  Stale/overlapping edits fail safely; every accepted/edited action makes a new version.
- Phase 4 starts the reusable Next.js App Router foundation (`apps/web`); Phase 7 extends it to
  full application parity. Export is a professional reflowed PDF, not a recreation of arbitrary
  uploaded layouts.

### OCR for image-based PDFs (Phase 3, owner-approved 2026-11-23)

- **Why:** all five real resumes the owner provided are single images inside PDFs (scans or
  image exports, no text layer). Without OCR none could be analysed.
- **Engine:** `rapidocr` 3.10 (Apache-2.0) on the onnxruntime already used for embeddings,
  with headless OpenCV. Its PP-OCRv6 detection and recognition models and the orientation
  model ship inside the package (about 30 MB), so it runs offline. This was verified with a
  dead proxy locally and with `docker run --network none`. Tests run the real models.
- **Detection, per page:** a page whose text layer has fewer than 30 non-space characters is
  OCR'd when it contains an embedded image or dense, small vector drawings aligned on repeated
  baselines (outlined text). Blank pages and sparse vector artwork are skipped. Ordinary
  text-layer pages and DOCX go through the same extraction path as before OCR; tests compare
  text-layer output with the old assembly. PDF `page_methods` records `text`, `ocr` or `none`
  in page order; document `method` summarizes content actually extracted as `text`, `ocr` or
  `mixed`, ignoring blank/non-text pages.
- **Rendering:** the page is rendered at up to 300 DPI with the longer side capped at
  2,000 px. RapidOCR shrinks larger images anyway, and the cap bounds memory and time
  (about 3-5 s per page on the development machine). The cap uses an exact zoom factor:
  a first version with a 72 DPI floor broke it on huge pages, and a test caught that.
- **Reading order:** boxes are grouped into rows (vertical-centre overlap) and joined left
  to right.
  - A section heading that shares its row with content ("SKILLS  Python, …", "Experience
    Jun 2025 - Aug 2025") stays a separate line. Found on the real resumes: without this
    rule, whole sections were missed.
  - Two-column pages are detected by a vertical gutter with substantial text on both sides
    (right-aligned dates do not count), and are read column by column.
- **Offsets and boxes:** OCR lines go into the same plain text the analysis uses, so
  sections, skill evidence and checks are unchanged. Each OCR line is stored in `ocr_spans`
  with `[start, end)` offsets into `resumes.text`, its page, its bounding box in PDF points,
  and its confidence. That lets a later per-job review (Resume Cowork) draw highlights on
  the page image.
- **Flags:** `resumes.extraction` records the method, the OCR'd pages, the
  character-weighted confidence, the line counts and the median text height in the scan's
  own pixels. Claude's feedback request includes `text_source`, so it does not comment on
  spelling that may be a misreading.
- **Quality gate.** OCR output is refused, and nothing is analysed or stored, when any of
  these holds:
  1. fewer than **200** characters are recognised;
  2. the character-weighted mean confidence is below **0.80**;
  3. more than **30 %** of lines are low-confidence. A line is low-confidence when its
     recognition score is **below 0.70**; this threshold is fixed in
     `services/resume/ocr.py` and was set before any real resume was measured;
  4. (added during testing) the median OCR line height in the scan's own pixels is below
     **12 px**.

  Rule 4 exists because a 40 DPI synthetic scan produced visibly wrong text ("Warkad vith
  daunudet") with confidence 0.81, which passed rules 1-3. Confidence alone cannot detect
  text that is too small to read. The rule only makes the gate stricter. The approved
  thresholds 1-3 are unchanged.
- **Failures never leave partial data:** the analysis raises before producing anything. If
  a later step fails (feedback, embedding), the resume is marked `failed` and every analysis
  column is cleared, including results from an earlier successful run, before the error is
  re-raised.
- **Fixes found on the real resumes (all generic):**
  - a phone number run into the email with no space ("+91-9876543210name@…");
  - headings OCR'd without spaces ("TECHNICALSKILLS");
  - missing heading variants ("LEADERSHIP & ACHIEVEMENTS", "ACHIEVEMENTS & CERTIFICATIONS");
  - in Docker, a model cache unreadable by the non-root user.

## Phase 6 design choices (owner decisions 2026-12-06)

- **Forecast publication.** At least 18 consecutive months with 30 or more postings each;
  partial months excluded; low-sample months are missing, not zero; selection by rolling-origin
  backtest, a separate final holdout, sMAPE ≤ 30 % and strictly better than seasonal naive.
  Details and the evidence for each rule: [forecasting.md](forecasting.md).
- **No forecast without history.** The stored data has 3 usable months, so the pages show
  "insufficient data" and nothing is invented. Collecting history (scheduled ingestion) or
  licensing a historical dataset each needs a separate approval; scheduled Adzuna ingestion is
  **not enabled**, and a test guards the beat schedule.
- **Forecast growth in roadmaps.** λ = 0.5, increases only, capped at 0.25 share points, role
  targets only, published forecasts only. Without one the Phase 5 priority is unchanged.
- **Assistant model.** Configurable `ASSISTANT_MODEL`, default `claude-sonnet-5-5` (changed from `claude-sonnet-5` on 2026-12-09: same $2/$10 price, current Sonnet; `ANTHROPIC_MODEL` for resume feedback and Cowork is unchanged).
  Real-model evaluation is deferred until the owner provides a key; the gate is 90 %
  groundedness.
- **Budgets.** 20 messages and 150,000 tokens per user per UTC day, 16,000 tokens per request,
  and a global dollar ceiling (default $5 per day, a setting). Reserved atomically in Postgres
  rather than Redis, so the ledger and the limit cannot disagree and a Redis outage cannot
  disable the limit.
- **Consent.** Explicit and revocable before gap or roadmap data is sent to Anthropic.
  Questions themselves are processed by Anthropic and the page says so.
- **Verification by server code, not by prompt.** Numbers must come from tools, citations
  from retrieved sources, and answers are stripped of URLs and images. The model is trusted for
  neither honesty nor safety. The cost is that some correct sentences may be withheld; the
  evaluation reports how many.
- **Embedding model in the API process.** The assistant embeds the question in the API process
  (the Phase 3 note that the API never loads the model no longer holds for this one endpoint).
  The image ships the model, so nothing is downloaded at run time.
- **Postgres full-text uses AND semantics** (`websearch_to_tsquery`). On natural-language
  questions it alone recalled 32 % of answers while vector search recalled all of them (real
  model, synthetic corpus), so hybrid retrieval depends on the vector arm for recall and on
  full-text for exact terms.
- **Mocked tests and the SDK.** The SDK's HTTP layer (`httpx2`) is not intercepted by `respx`;
  tests inject a mock transport and the suite points the SDK at a closed local port.
- **Evaluation integrity (2026-12-10).** A provider error is never an answer: it counts as ungrounded, makes the run incomplete (the gate cannot be met) and a run stops after three consecutive errors. Found because an unfunded key would otherwise have scored 100 %.
- **Redis outage (2026-12-10).** The assistant's per-minute rate limit stays fail-open so an outage does not take the assistant down; spending is bounded by the PostgreSQL budgets, which are tested with Redis down.
- **Adzuna terms (2026-12-10).** Commercial analysis and aggregation such as vacancy counts require Adzuna's written agreement, and displayed listings need attribution. Recurring ingestion stays off until the owner decides.

## Phase 5 design choices

- **Separate prerequisite table.** `Skill.parent_id` is taxonomy hierarchy, not learning order.
- **Nothing unverified is seeded.** The resource catalog and prerequisite graph start empty; v1
  editorial steps are shown as editorial guidance.
- **Mined pairs have no direction.** Co-occurrence only lists candidates; an admin chooses the
  direction and approves.
- **Completion is not evidence.** It appears on the gap report as `learning_status` and changes
  no score, skill or proficiency.
- **Resource availability does not change priority,** so catalog gaps cannot demote skills.
- **Revisions are copies.** Recalculation creates a new roadmap and never edits history.
- **No AI.** Gap, priority and ordering are deterministic.
