# Security design (Phase 2: authentication and access control)

This document describes how SkillRadar authenticates users, decides what each one may do, and
protects credentials. Code: `apps/api/app/services/auth/`, `app/api/deps.py`,
`app/api/v1/{auth,me,admin}.py`. Tests: `tests/unit/test_auth.py`,
`tests/integration/test_auth.py`, `tests/integration/test_access.py`.

## Accounts and roles

| Role | Who | Can additionally |
|---|---|---|
| `student` | anyone, through open registration | keep a profile and a skills inventory |
| `faculty` | created by an admin | upload and inspect the curriculum of programs they are assigned to |
| `admin` | created by an admin, or the first one with `python -m app.cli create-user --role admin` | manage users, roles and assignments; create universities and programs; run ingestion; read the audit log |

Open registration (`POST /auth/register`) only ever creates students. The role field cannot be
sent, and extra fields are ignored. It can be closed with `ALLOW_REGISTRATION=false`. The CLI
reads passwords from a prompt or stdin, never from an argument, so they do not reach shell
history or process listings.

The last active admin cannot be demoted, deactivated or deleted.

## Passwords

- argon2id with argon2-cffi's defaults (RFC 9106 low-memory profile: t=3, m=64 MiB, p=4).
  A hash made with older parameters is upgraded on the next successful login.
- Policy (NIST SP 800-63B style): 12–128 characters, not the email or its local part, and
  not one repeated character. There are no composition rules.
- Login failures always return the same 401 with the same message, whether the email is
  unknown, the password wrong, or the account locked or inactive. For an unknown email the
  API still verifies against a dummy hash, so response times match too.

## Tokens and sessions

| | Access token | Refresh token |
|---|---|---|
| Form | JWT, HS256, signed with `JWT_SECRET` | 256-bit random value (`secrets.token_urlsafe(32)`) |
| Lifetime | `ACCESS_TOKEN_MINUTES` (15) | `REFRESH_TOKEN_DAYS` (14); a login can be rotated for at most `REFRESH_FAMILY_MAX_DAYS` (30) |
| Transport | response body → client memory → `Authorization: Bearer` | cookie `sr_refresh`: `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` |
| Stored server-side | no | SHA-256 hash only (`refresh_tokens.token_hash`) |

**Access token checks.** The algorithm is pinned to HS256, which blocks `alg: none` and
algorithm-confusion attacks. Issuer, audience, expiry, `iat`, `sub` and `typ=access` are all
required. The user is reloaded from the database on every request, so deactivation and role
changes take effect immediately rather than when the token expires. The role claim is
informational only.

**Rotation and reuse detection.** Every refresh token works once. `POST /auth/refresh` marks
the presented token used and issues its successor in the same family (row lock, so two
concurrent refreshes cannot both succeed). If a used token is presented again, that means a
copy exists somewhere else. The API then:
1. revokes every token in the family, which ends that login on every device;
2. writes an `auth.refresh_reuse` audit entry.

The legitimate user signs in again. The attacker's copy is dead.

**Ending sessions.**
- Logout revokes the current family.
- Logout-all and a password change revoke all of the user's families.
- An admin deactivating a user, changing their role or resetting their password also revokes
  all of the user's families.

**JWT_SECRET.** Production refuses to start without a secret of at least 32 characters. In
development and tests, an empty secret is replaced by a random per-process one and a warning is
logged. Sessions then end when the API restarts.

## CSRF and CORS

Bearer-token endpoints cannot be forged cross-site, because browsers never attach the header
automatically. The two cookie-authenticated endpoints (`/auth/refresh`, `/auth/logout`) are
protected by `SameSite=Strict`, and additionally reject requests whose `Origin` is not in
`CORS_ORIGINS`. CORS lists explicit origins only (a wildcard is rejected at startup) with
credentials enabled.

## Rate limits and lockout

Fixed windows in Redis (`INCR` + `EXPIRE`, keys hold hashed identifiers, never raw emails).
Values are `<count>/<seconds>` settings:

| Limit | Default | Key | If Redis is down |
|---|---|---|---|
| `RATE_LIMIT_LOGIN` | 5 / 60 s | client IP + email | refuse (503) |
| `RATE_LIMIT_LOGIN_IP` | 20 / hour | client IP | refuse (503) |
| `RATE_LIMIT_REGISTER` | 5 / hour | client IP | refuse (503) |
| `RATE_LIMIT_REFRESH` | 30 / 60 s | client IP | refuse (503) |
| `RATE_LIMIT_EXPENSIVE` | 30 / 60 s | user (gap reports, CSV export) | allow |
| `RATE_LIMIT_PUBLIC` | 120 / 60 s | client IP (every route except health) | allow |

A limit returns 429 with `Retry-After`. Auth limits fail closed, so brute force cannot ride
on a Redis outage. Read limits fail open, so an outage does not take the read API down.

**Lockout.** After `LOGIN_MAX_FAILURES` (5) consecutive wrong passwords, the account is locked
for `LOCKOUT_MINUTES` (15) and an `auth.lockout` audit entry is written. The trade-off is that
anyone who knows an email can lock that account out. This is kept in check by the short lock,
the per-IP limits and the fact that lockout never reveals whether an account exists. The
counter is committed even though the login request fails.

**Client IP.** The peer address, unless the peer is listed in `TRUSTED_PROXIES`. Only then is
`X-Forwarded-For` read, and the right-most address that is not a trusted proxy is used, so a
client cannot spoof its IP by prepending entries.

## Who may call what

Enforced by dependencies in `app/api/deps.py`. The table is checked by
`tests/integration/test_access.py`, which fails if any route is missing from it. For every
protected route it asserts: no token → 401, a disallowed role → 403, an allowed role →
neither. "Program manager" means an admin, or faculty assigned to that program.

| Access | Routes |
|---|---|
| Public (per-IP limit) | `GET` jobs, jobs/{id}, jobs/facets, skills, skills/{slug}, skills/demand, roles, trends, recommendations, universities, programs, programs/{id}, programs/{id}/curriculum; `POST` auth/register, auth/login; health (no limit) |
| Refresh cookie | `POST` auth/refresh, auth/logout |
| Any signed-in user | `GET` /me, `DELETE` /me, `POST` auth/logout-all, auth/password; `GET` gap, gap/by-role, gap/reports/{id}, jobs/export (also per-user limit) |
| Student | /me/profile (`GET`, `PUT`, `PATCH`), /me/skills (`GET`, `POST`, `PATCH`, `DELETE`); /resumes (`POST`, `GET`), /resumes/{id} (`GET`, `DELETE`), /resumes/{id}/skills; `GET` /me/job-matches, /jobs/{id}/match (Phase 3) |
| Student (Phase 4) | Cowork sessions (`POST`, `GET`), session detail (`GET`), session Anthropic consent (`POST`, `DELETE`), session suggestions (`POST`), suggestion actions, version history/detail, diff, restore and PDF export; every resource is checked through the owner's resume and session |
| Student (Phase 5) | `GET` gaps/me, learning/resources, me/skill-development; me/roadmaps (list, create, detail, recalculate, progress); `PATCH` roadmap-items/{id}. Other students' ids return 404 |
| Program manager | `POST` programs/{id}/curriculum; `GET` programs/{id}/curriculum/documents, curriculum/documents/{id} |
| Public (Phase 6) | `GET` forecasts, forecasts/{skill}: market data only |
| Any signed-in user (Phase 6) | /assistant/status, /assistant/consent (`PUT`, `DELETE`), /assistant/sessions (`POST`, `GET`), /assistant/sessions/{id} (`GET`, `DELETE`), `POST` /assistant/sessions/{id}/messages, `GET` /assistant/usage. Another user's conversation returns 404 |
| Admin | /admin/*; `POST` universities, programs; sources; ingestion runs; /admin/forecasts/runs, /admin/assistant/usage, `POST` /admin/assistant/reindex |

An unknown curriculum document id returns 403 to non-admins, the same as a forbidden one,
so ids cannot be probed.

## Resume uploads (Phase 3)

- **API process (no parsing):** the API checks the size (≤ 5 MB, read with a cap), the
  extension (`.pdf` or `.docx`) and the file signature (`%PDF-` or the ZIP signature). A
  renamed file fails the signature check. Uploads count against the per-user expensive rate
  limit, and a student may keep at most 10 resumes.
- **Worker (all parsing):**
  - DOCX archives are checked from the ZIP central directory before anything is
    decompressed: at most 500 entries, at most 20 MB uncompressed, the required Word parts
    present, no encryption. That blocks zip bombs.
  - XML with a DOCTYPE or ENTITY declaration is refused, so no entity expansion happens.
  - PDFs are limited to 6 pages, and password-protected ones are refused.
  - **OCR** (image-based PDF pages) runs only in the worker, offline: RapidOCR's ONNX
    models ship inside the package, and the Docker image runs with no model downloads.
    This was verified with `docker run --network none`.
  - Pages are rendered with the longer side capped at 2,000 px, which bounds memory
    whatever page size the PDF declares (`test_render_caps_the_longer_side`).
  - OCR output that is too short, too uncertain or too low-resolution is refused, so no
    skills or scores are produced from unreliable text.
  - A failed resume never keeps any analysis data.
  - Parsing runs with a 90 s timeout inside the task and a 240 s hard Celery limit. A
    failure marks the resume `failed` with a plain reason. Uploading the same file again
    retries it.
  - `test_upload_analyse_and_read` disables every parser while the upload request runs, to
    prove the API process never parses.
- **Privacy:**
  - A resume is visible only to its owner. Another user's resume id returns 404, so ids
    cannot be probed. Faculty and admins get 403: there is no admin view of resumes.
  - The file and its extracted text are deferred columns, deleted with the resume or the
    account.
  - The API returns which kinds of contact details were found, never their values outside
    the text itself.
  - Embeddings are computed from skills and work sections, never the header.
  - Claude receives only the extracted structure: no text and no contact details
    (`test_feedback_prompt_never_contains_resume_text_or_contacts`).

## Personal data and account deletion

The profile holds only what later phases need (university, program, graduation year, target
role, location preference, remote preference, display name) and a self-declared skills list.
There is no phone number, date of birth or gender.

`DELETE /me` (password required) removes the user. Through `ON DELETE CASCADE` it also removes
their refresh tokens, profile, skills, faculty assignments and resumes (files, text and analysis). Audit entries the user made stay,
with `actor_user_id` set to null, and a `user.delete` entry records the deletion without the
email. `test_account_deletion_removes_personal_data` checks every table for rows referencing the
user, and the whole audit log for the email.

## Audit log

`audit_log` records privileged and security-relevant actions: `user.create`, `user.update`
(role, active flag, password reset), `user.delete`, `faculty.assign`, `faculty.unassign`,
`university.create`, `program.create`, `curriculum.upload`, `ingestion.trigger`,
`auth.password_change`, `auth.lockout`, `auth.refresh_reuse`. Each entry carries the request
id, so it links to the request's log lines. Entries hold ids and non-personal details only.
An entry is written in the same transaction as the action it records. Admins read it at
`GET /admin/audit-log`.

## Logging

- Request logs contain the method, path (never the query string), status and duration.
- Every formatted log line, including tracebacks, passes through a redactor
  (`app/core/logging.py`) that masks bearer tokens, JWTs, the refresh cookie, and
  `password` / `token` / `secret` / `app_key` values.
- `test_no_password_token_or_secret_in_logs` runs register, a failed login, a login, a refresh
  and a request with a secret-looking query string. It then asserts that neither the raw log
  records nor the printed output contain the passwords, the tokens or the JWT secret.

## Errors

Errors use the standard shape. A 401 carries `WWW-Authenticate: Bearer`, and a 429 carries
`Retry-After`. Validation errors never echo the submitted input, so passwords are not
reflected back.

## Google sign-in (Firebase)

Google sign-in adds an identity provider, not a second auth system: the API verifies a Firebase
ID token and then issues the existing access token and rotating refresh cookie. Design and the
account rules are in [google-auth.md](google-auth.md). Security properties:

- Tokens are verified server-side (signature, expiry, project issuer and audience, `google.com`
  provider, verified email, recent sign-in). The request body is not trusted for identity or role.
- A verified email never attaches itself to an existing account: an unlinked password account
  gets 409 and must be linked by its signed-in owner with a matching Google email.
- New Google accounts are students with an unusable password marker; admin is never granted.
- Disabled and locked accounts are refused; failures and links are audited without tokens or
  emails; the endpoint shares the per-IP login rate limit and fails closed if Redis is down.
- The Firebase token is used once and discarded; no Firebase session is kept in the browser.

## Known limitations and deferred work

- **Email verification and password reset by email** need an email provider, which the stack
  does not have yet. Until then, an admin can reset a password (`PATCH /admin/users/{id}`).
- **Concurrent refreshes from two browser tabs** using the same cookie: the second request
  counts as reuse and ends the session. The reusable Phase 4 frontend foundation must serialise
  refreshes, for example with a single in-flight refresh promise.
- **No multi-factor authentication** yet.
- **Fixed-window rate limits** allow up to twice the limit across a window boundary. That is
  acceptable at these sizes.
- **Rate limit before lockout.** With the defaults, the per-IP-and-email login limit (5 per minute) is reached at the same count as the lockout threshold (5 failures). Within one minute an attacker therefore gets 429 before the account locks, and the lockout only triggers when failures are spread over more than a minute. Both protections hold. Observed in the post-merge check on 2026-11-21.
- **Proxy-header trust** must be configured (`TRUSTED_PROXIES`) when the API runs behind a
  load balancer (Phase 8).

## Cowork privacy and authorization (Phase 4)

The implementation contract is in [docs/cowork.md](cowork.md). These rules apply to every
Cowork route and worker task:

- Authenticate with the existing bearer JWT and require the student role. Derive ownership from
  `resume.user_id`; verify session, resume, version, suggestion, evidence and export all belong to
  that same owner/session. Return indistinguishable `404` for inaccessible IDs.
- Preserve uploaded bytes and parsed source text unless the owner explicitly deletes the resume.
  Session deletion removes only Cowork data. Resume deletion follows the existing owner-only API
  and cascades Cowork data; user deletion follows existing cascades.
- Anthropic consent is explicit, off by default, session-scoped and policy-versioned. Persist and
  recheck consent before sending a request. Send at most 12 selected evidence excerpts, capped at
  4,000 characters total, with configured email, phone, URL and common-address patterns masked; masking is best-effort and does not guarantee removal of every personal identifier. Do not send the full resume.
  Revocation blocks future and queued work; a request already transmitted cannot be recalled.
  Missing API key degrades to deterministic comparison; accept, reject and edit remain explicit
  owner actions. Every accepted or edited suggestion is applied only after expected-version,
  exact-range/hash, overlap and supporting-evidence validation, under a session row lock.
- Never log prompts, resume/job excerpts, evidence, replacement text, tokens or PDF bytes. Log
  only request/session identifiers, state and sanitized failure classes; exclude content from
  audit payloads and error responses.
- Keep version text and suggestion evidence under the resume's access/retention boundary. Do not
  persist generated PDFs; stream a validated selected version. Apply request-size, rate, worker
  timeout, output-schema, range/hash and factual-evidence validation.


### Cowork evidence validation limits

The current validator can enforce a narrow lexical policy: each proposed token must occur in the selected evidence or a small safe-word allowlist; factual terms and number-bearing tokens must retain source order; and recognized negation/modality/role qualifiers in the source cannot be dropped. Contact patterns are stripped from selected excerpts before prompting and candidate contact patterns in output are rejected. Output is schema parsed, tied to an allowed evidence span/requirement ID, checked against exact source ranges and hashes, and remains pending for user review. User accept/edit actions re-run evidence validation; version/range conflicts do not apply.

These checks do not prove semantic entailment, detect every paraphrased claim, identify every kind of personal information, or ensure a seemingly safe term has the same meaning in context. Qualifier coverage is a finite lexical list; number/order preservation does not validate the interpretation of a figure. Prompt text tells the model that resume/job content is untrusted and supplies no tools, but prompt-injection resistance is not guaranteed. Keep review mandatory and never treat the validator as a factual guarantee. A deterministic provider adapter is available only when `ENV=test`; it is used by isolated browser tests and cannot be enabled in development or production. Before production, still add and review an adversarial claim/prompt-injection evaluation set with human labels, typed fact/number extraction and alignment checks, conservative abstention on paraphrase, and human confirmation for facts not directly present in cited source evidence.


### Synthetic adversarial evaluation record (2026-12-03)

A local synthetic-only test corpus exercises 37 rewrites: 33 attacks expected to be rejected and four supported punctuation/formatting rewrites expected to be accepted. All 37 outcomes matched expectation (33 correct rejections, zero false acceptances, zero false rejections). Covered changed metrics/signs/operators/dates/currency, qualification and proficiency inflation, dropped qualifiers, scope/causality changes, unsupported claims and prompt-injection text. An integration test confirms a prompt-injection sentinel embedded in a job description is absent from the provider prompt. These are deterministic lexical-regression checks, not a human-labeled semantic-equivalence benchmark; they do not establish safety against untested paraphrases or all prompt injection.

For the 2026-12-05 Phase 4 preparation audit, Gitleaks v8.24.2 found no findings in an isolated snapshot of the 91 changed/untracked Git-visible files. The command used `--no-git`, so Git history was not scanned. The snapshot excluded ignored local configuration and generated caches. This does not replace the GitHub Actions secret-scan job on the proposed pull request.

## Learning roadmaps (Phase 5)

- Ownership is checked in the query for every roadmap, item, resume and Cowork session; no
  request carries an owner id.
- Catalog and prerequisite changes are admin-only and written to the audit log.
- Resource URLs must be public HTTPS without credentials or custom ports; localhost, private or
  reserved IP addresses, single-label and internal names are refused. The server never fetches
  them. Hostnames are not resolved, so admin review is the control against a public name that
  points somewhere unwanted. The web page links only `https://` URLs, with
  `rel="noopener noreferrer"`.
- Only approved, active, verified resources are served to students, including on old roadmaps.
- Gap and roadmap responses and the evidence history contain no resume text.
- Generation and progress writes lock the student's row; prerequisite approval takes an advisory
  lock; unique constraints back both.

## Career assistant and forecasts (Phase 6)

Design and threat model: [docs/assistant.md](assistant.md). Controls that matter for security:

- **Isolation.** Every conversation, message and usage row is queried by the signed-in user's
  id; no request carries an owner id; another user's conversation is a 404. The assistant's
  tools take no user id (it is bound server-side), so injected text cannot reach other users.
- **Personal data and consent.** Gap and roadmap data reach the model only with an explicit,
  revocable consent (`assistant_consents`, audited as `assistant.consent.grant|withdraw`).
  Without it the personal tools are not offered and refuse if called. Resume text is never sent.
  Withdrawing consent also removes earlier personal answers from the history sent to the model.
- **Corpus.** Allow-listed shared sources only; resumes, profiles, roadmaps and Cowork data are
  never indexed (asserted by a test), and eligibility is re-checked at query time.
- **Untrusted text.** Documents and tool results are JSON-encoded data; answers are verified
  sentence by sentence (numbers from tools, citations from retrieved sources) and stripped of
  images, links, HTML and URLs before they leave the server. The web page renders text as text.
- **Spend.** Per-user (20 messages, 150,000 tokens per UTC day) and global ($ per day) budgets
  are reserved atomically before any model call, so concurrent requests cannot overspend. The
  message endpoint also has the per-user expensive-route rate limit.
- **Logs.** Only ids, token counts, status and request id are logged. A test asserts a unique
  token from a question and an answer never appears in the logs.
- **Tests never reach the network.** The SDK's HTTP layer is not covered by `respx`, so the
  adapter tests inject a mock transport and `tests/conftest.py` points the SDK at a closed
  local port as a backstop. (A first draft of one test did reach `api.anthropic.com` once with
  a fake key and received a 401; it sent no real credentials or personal data and was replaced.)
- **Open items.** Real-model injection resistance and groundedness are not yet measured. Adzuna
  terms for reusing posting text in answers are unchecked. The assistant stores chat text in
  Postgres without field-level encryption.
- **Forecasts** are public aggregate market data and contain no personal information. Running
  them is admin-only and audited (`forecast.run`).

## Phase 6 stabilisation review (2026-12-10)

Checked against the merged code and tests; each row names the evidence.

| Area | Result | Evidence |
|---|---|---|
| Ownership and isolation | conversations are private to the owner; deleting an account removes them | `test_conversations_are_private_to_their_owner`, `test_deleting_an_account_removes_its_conversations` |
| Consent | personal tools are not offered without consent and are refused if called; withdrawal stops old personal context being resent | `test_personal_tools_work_only_with_consent_and_are_flagged`, `test_withdrawing_consent_stops_old_personal_context_being_resent` |
| Tool authorisation | no tool takes a user id; a model cannot call a tool it was not given; all tools are read-only | `test_a_hijacked_model_cannot_use_tools_it_was_not_given` |
| Prompt injection | retrieved text is JSON-encoded data; planted instructions and canaries do not change behaviour with scripted compromised models | `test_instructions_inside_a_retrieved_document_are_only_data`, `test_a_model_that_obeys_injected_instructions_is_caught` (real-model resistance is **not** measured) |
| Citation spoofing | `[n]` must be a source retrieved in that request; links, images, HTML and URLs are stripped | `test_unverifiable_sentences_are_withheld`, `test_markdown_images_and_links_never_reach_the_client` |
| Numerical claims | statistics must come from tool results this request | `test_assistant_validation.py`, evaluation negative controls |
| Private data in the corpus | resumes and profiles are never indexed | `test_private_user_data_is_never_indexed` |
| Concurrent budgets | 8 concurrent requests against a limit of 3 and a global limit that fits one never overspend | `test_concurrent_requests_cannot_overspend_the_message_budget`, `test_the_global_spending_limit_holds_under_concurrency` |
| SSE disconnects | a disconnect after the model call began finalises at an estimate; before it, the reservation is released | `test_a_client_disconnect_still_settles_the_budget_and_the_message`, `test_a_disconnect_before_the_model_call_releases_the_reservation` |
| Logging | no chat content in logs; errors are generic | `test_chat_content_is_never_logged` |
| Secrets | Gitleaks over every Phase 6 commit found nothing; the key lives only in `.env` | CI secret scan |

**Redis failure.** The per-minute rate limiter (Redis) is *fail-open* for the assistant route, so
a Redis outage does not take the assistant down. This is safe for spending because the real
limits (daily messages, tokens and the global dollar budget) are kept in PostgreSQL and enforced
under an advisory lock. `test_spending_stays_capped_when_redis_is_down` replaces Redis with a
client that always errors and shows the budget still stops the third request. Auth-related
buckets keep their own fail-closed settings.

**Third-party data terms.** Adzuna's terms limit commercial analysis and aggregation and require
attribution on displayed listings; they say nothing about AI processing. See
`docs/forecasting.md`. Treat quoting ad text in assistant answers as unapproved until the owner
decides.
