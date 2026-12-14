# SkillRadar AI 2.0

Skill Gap Radar is a career intelligence platform. Phases zero through three deliver real job-market data,
taxonomy-backed skill extraction, curriculum and gap analytics, resume analysis and semantic
job matching. Phase 4 adds Cowork resume tailoring, Phase 5 personalized learning roadmaps, and Phase 6
demand forecasting and a cited career assistant.

> Status: **Phases 0-5 are complete and merged. Phase 6 (forecasting and the career assistant) is implemented on a branch and in progress: see [`ROADMAP.md`](ROADMAP.md) for exactly which completion criteria are met.** Nothing is deployed and production readiness is not claimed. Phases 7-8 are planned. The v1 Dash/SQLite app is frozen in [`legacy/`](legacy/NOTICE.md).
> Progress and phase plan: [`ROADMAP.md`](ROADMAP.md) | [Project changelog and verified achievement record](CHANGELOG.md) | Architecture decisions: [`docs/decisions.md`](docs/decisions.md).

## Repository layout

```
apps/api/        FastAPI backend + Celery workers (Python 3.12)
apps/web/        Next.js frontend, auth and Cowork workspace (Phase 4); later phases extend it
packages/ml/     Shared ML package (when introduced)
docs/            Architecture decisions, API and schema docs
legacy/          Frozen v1, reference only
```

## Run the stack (Docker)

```bash
cp .env.example .env          # then edit the placeholder password
docker compose up --build
```

- API docs: http://localhost:8000/docs
- Web app: http://localhost:3000
- Readiness (checks Postgres + Redis): http://localhost:8000/api/v1/health/ready

## Backend development without Docker for the app

Postgres (with pgvector) and Redis still need to be running, e.g. `docker compose up db redis`.

```bash
cd apps/api
py -3.12 -m venv .venv            # or python3.12 -m venv .venv
.venv/Scripts/activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.lock && pip install --no-deps -e .
alembic upgrade head
uvicorn app.main:app --reload
```

## Web development

With the API, Postgres and Redis running, start the Next.js app in a second terminal:

```bash
cd apps/web
npm ci
npm run dev
```

The browser client uses `NEXT_PUBLIC_API_BASE_URL` (default
`http://localhost:8000/api/v1`). The API's `CORS_ORIGINS` must include the exact web origin.

## Loading real data (Phase 1)

Reference data (skills taxonomy, roles, sources) is loaded automatically by the `migrate`
service, or by hand with `python -m app.cli seed`. Run commands from `apps/api`
(`python -m app.cli --help` lists them all):

```bash
# Job postings from Adzuna: set ADZUNA_APP_ID / ADZUNA_APP_KEY in .env first
python -m app.cli ingest-adzuna --country in --what "software developer" --pages 5
#   or through the API: POST /api/v1/ingestion/runs (runs in the worker)

# A licensed dataset (CSV / JSON / JSONL), with a column map if needed
python -m app.cli import-file --path jobs.csv --source my-dataset --name "My dataset" \
    --licence "CC BY 4.0, https://..." --map title=job_title posted_at=date

# A real syllabus PDF: create a university and program via the API, then upload
#   POST /api/v1/programs/{id}/curriculum   (parsed in the worker)
python -m app.cli parse-curriculum --program-id 1 --path syllabus.pdf   # or synchronously
```

Analytics (demand, trends, gap, recommendations) only count non-synthetic sources and flag
results computed from fewer than `ANALYTICS_MIN_POSTINGS` postings. Extraction quality is
measured on a hand-labelled set: see [`data/eval_sets/README.md`](data/eval_sets/README.md).
Docs: [`docs/schema.md`](docs/schema.md), [`docs/v1-parity.md`](docs/v1-parity.md).

## Accounts (Phase 2)

Writes and personal data need an account. Create the first admin from `apps/api` (the
password is read from a prompt, or from stdin with `--password-stdin`):

```bash
python -m app.cli create-user --email you@example.com --role admin
```

Then sign in with `POST /api/v1/auth/login` and send the returned `access_token` as
`Authorization: Bearer <token>`. Students register with `POST /api/v1/auth/register`, or sign in with Google through Firebase
([docs/google-auth.md](docs/google-auth.md)).
Faculty accounts are created by an admin (`POST /api/v1/admin/users`) and assigned to programs.
Roles, tokens, rate limits and the full access table: [`docs/security.md`](docs/security.md).

## Resumes and matching (Phase 3)

Students upload a resume (PDF or DOCX) with `POST /api/v1/resumes`. The worker extracts
sections, skills with evidence and rule-based ATS checks, adds Claude feedback when
`ANTHROPIC_API_KEY` is set, and embeds the resume. `GET /api/v1/me/job-matches` then ranks
real postings with matched and missing skills. Postings are embedded automatically after
ingestion, or by hand from `apps/api`:

```bash
python -m app.cli embed-postings                    # all-MiniLM-L6-v2 via fastembed (ONNX)
python -m app.cli analyse-resume --path cv.pdf      # local check; prints no personal data
python -m app.cli export-match-pool --out ../../data/eval_sets/matching_v1.pool.jsonl
python -m app.cli eval-matching --path ../../data/eval_sets/matching_v1.jsonl --k 10
```

Design and weights: `docs/decisions.md` (Phase 3). Upload hardening and privacy:
`docs/security.md`.

## Learning roadmaps (Phase 5)

`/roadmaps` in the web app. Rules, formulas, the admin review workflow and limitations:
[docs/learning.md](docs/learning.md). No new environment variables or API keys. `docker compose
up --build` applies migrations `0008` and `0009`. The resource catalog and prerequisite graph
start empty.

## Forecasts and the career assistant (Phase 6)

`/forecasts` and `/assistant` in the web app. Forecasts appear only with at least 18 months of
usable history, which the stored data does not have yet, so the page explains what is missing.
The assistant answers from this platform's documents and live database numbers, with citations,
and refuses rather than guesses. Design: [docs/forecasting.md](docs/forecasting.md) and
[docs/assistant.md](docs/assistant.md).

- `docker compose up --build` applies migrations `0010`-`0012` and starts a `scheduler` service
  that refreshes forecasts weekly from stored data. It does not call Adzuna.
- The assistant needs `ANTHROPIC_API_KEY` in your `.env` (see `.env.example`); without it, it
  says it is not configured. Build its search index once:
  `docker compose exec api python -m app.cli index-corpus`.
- Evaluate it (a real run costs money and needs `--yes`):
  `python -m app.cli eval-assistant` (mock, harness check only) or `... --real --yes`.

## Checks

```bash
cd apps/api
ruff check . && ruff format --check . && mypy app
pytest                         # unit tests
RUN_INTEGRATION=1 pytest       # + integration tests against real Postgres/Redis

cd ../web
npm run lint && npm run typecheck && npm test && npm run build
npm run e2e                    # isolated Docker stack + Playwright browser journeys
```

CI (GitHub Actions) runs all of the above, a migration up/down/up round trip, a Docker build and
a secret scan on every push and pull request.

## Dependencies

`pyproject.toml` declares version ranges; `requirements.lock` (runtime, used by the Docker image)
and `requirements-dev.lock` (runtime + tooling, used by CI) pin exact versions. To update:
reinstall in a fresh venv and re-run `pip freeze --exclude skillradar-api` into each file.
