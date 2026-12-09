"""Operator commands. Run from apps/api:  python -m app.cli <command> --help

seed                 load taxonomy, roles, learning content and built-in sources
ingest-adzuna        fetch postings from Adzuna now (needs ADZUNA_APP_ID / ADZUNA_APP_KEY)
import-file          import a licensed CSV/JSON/JSONL dataset of postings
extract              extract skills from pending postings, then refresh demand
reextract            re-extract postings processed by an older taxonomy/extractor version
refresh-demand       rebuild the monthly skill demand series
reclassify-roles     re-assign posting roles with the current roles.json, then refresh demand
parse-curriculum     upload and parse a syllabus PDF for a program, synchronously
regrade-curriculum   recompute unit skill coverage with the current taxonomy
export-eval-sample   write a random sample of stored postings for hand labelling
eval-extraction      precision / recall / F1 on a labelled set (optionally calibrate)
import-esco          link curated skills to ESCO concepts from the ESCO skills CSV
create-user          create an account (e.g. the first admin); password from a prompt or stdin
embed-postings       compute embeddings for new or changed postings (matching)
index-corpus         build or refresh the assistant's search index (shared sources only)
run-forecast         compute demand forecasts from the stored demand series
eval-assistant       score the assistant on the labelled question set (mock by default)
analyse-resume       analyse a local resume file; prints an anonymised summary
export-match-pool    write postings to grade for the matching relevance set
eval-matching        matching nDCG@k on a graded relevance set (optionally gated)
"""

import argparse
import getpass
import json
import random
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.workers.db import run_with_db

Factory = async_sessionmaker[AsyncSession]


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


async def cmd_seed(factory: Factory, _: argparse.Namespace) -> None:
    from app.seed.loader import seed_reference_data

    async with factory() as session:
        result = await seed_reference_data(session)
        await session.commit()
    _print(result.__dict__)


async def _post_ingest(factory: Factory) -> dict[str, int]:
    from app.services.analytics.demand import refresh_monthly_demand
    from app.services.extraction.service import extract_pending

    extracted = await extract_pending(factory)
    async with factory() as session:
        rows = await refresh_monthly_demand(session)
        await session.commit()
    return {"extracted": extracted, "demand_rows": rows}


async def cmd_ingest_adzuna(factory: Factory, args: argparse.Namespace) -> None:
    from app.models import JobSource
    from app.services.ingestion.adzuna import AdzunaConnector
    from app.services.ingestion.runner import create_run, execute_run

    settings = get_settings()
    connector = AdzunaConnector(settings)
    params = {
        k: v
        for k, v in vars(args).items()
        if k in ("country", "what", "where", "category", "pages", "max_days_old") and v
    }
    params = AdzunaConnector.validate_params(params, settings.ADZUNA_MAX_PAGES_PER_RUN)
    async with factory() as session:
        source = await session.scalar(select(JobSource).where(JobSource.key == "adzuna"))
        if source is None:
            sys.exit("Source 'adzuna' missing: run `python -m app.cli seed` first")
        run = await create_run(session, source, params)
        await session.commit()
        run_id = run.id
    counts = await execute_run(factory, run_id, connector)
    _print(
        {
            "run_id": run_id,
            "fetched": counts.fetched,
            "inserted": counts.inserted,
            "duplicates": counts.duplicates,
            "errors": counts.errors,
            "error_samples": counts.error_samples,
            **await _post_ingest(factory),
        }
    )


async def cmd_import_file(factory: Factory, args: argparse.Namespace) -> None:
    from app.services.ingestion.file_import import FileConnector
    from app.services.ingestion.runner import create_run, execute_run, get_or_create_source

    mapping = dict(pair.split("=", 1) for pair in args.map) if args.map else {}
    connector = FileConnector(Path(args.path), mapping)
    async with factory() as session:
        source = await get_or_create_source(
            session,
            args.source,
            name=args.name,
            kind="file",
            is_synthetic=args.synthetic,
            licence=args.licence,
        )
        if not source.licence and not source.is_synthetic:
            sys.exit("A new real data source needs --licence (who published it, under what terms)")
        run = await create_run(session, source, {"file": Path(args.path).name, "map": mapping})
        await session.commit()
        run_id = run.id
    counts = await execute_run(factory, run_id, connector)
    _print(
        {
            "run_id": run_id,
            "fetched": counts.fetched,
            "inserted": counts.inserted,
            "duplicates": counts.duplicates,
            "errors": counts.errors,
            "error_samples": counts.error_samples,
            **await _post_ingest(factory),
        }
    )


async def cmd_extract(factory: Factory, _: argparse.Namespace) -> None:
    _print(await _post_ingest(factory))


async def cmd_reextract(factory: Factory, _: argparse.Namespace) -> None:
    from app.services.extraction.service import mark_stale

    async with factory() as session:
        marked = await mark_stale(session)
        await session.commit()
    _print({"marked": marked, **await _post_ingest(factory)})


async def cmd_reclassify_roles(factory: Factory, _: argparse.Namespace) -> None:
    from app.services.analytics.demand import refresh_monthly_demand
    from app.services.roles import reclassify_postings

    async with factory() as session:
        result = await reclassify_postings(session)
        result["demand_rows"] = await refresh_monthly_demand(session)
        await session.commit()
    _print(result)


async def cmd_refresh_demand(factory: Factory, _: argparse.Namespace) -> None:
    from app.services.analytics.demand import refresh_monthly_demand

    async with factory() as session:
        rows = await refresh_monthly_demand(session)
        await session.commit()
    _print({"demand_rows": rows})


async def cmd_parse_curriculum(factory: Factory, args: argparse.Namespace) -> None:
    from app.services.curriculum.service import create_document, parse_document

    settings = get_settings()
    path = Path(args.path)
    async with factory() as session:
        doc, created = await create_document(
            session, args.program_id, path.name, path.read_bytes(), settings
        )
        await session.commit()
        doc_id = doc.id
    parsed = await parse_document(factory, doc_id, settings)
    _print(
        {
            "document_id": doc_id,
            "created": created,
            "status": parsed.status,
            "strategy": parsed.parser_strategy,
            "units": parsed.units_parsed,
            "error": parsed.error,
        }
    )


async def cmd_regrade(factory: Factory, _: argparse.Namespace) -> None:
    from app.services.curriculum.service import recompute_unit_skills

    async with factory() as session:
        units = await recompute_unit_skills(session)
        await session.commit()
    _print({"units_regraded": units})


async def cmd_export_sample(factory: Factory, args: argparse.Namespace) -> None:
    from app.models import JobPosting, JobSource

    async with factory() as session:
        rows = (
            await session.execute(
                select(
                    JobPosting.id,
                    JobSource.key,
                    JobPosting.external_id,
                    JobPosting.title,
                    JobPosting.description,
                )
                .join(JobSource, JobSource.id == JobPosting.source_id)
                .where(JobSource.is_synthetic.is_(False))
                .order_by(func.md5(func.concat(JobPosting.id, str(args.seed))))
                .limit(args.n)
            )
        ).all()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for _id, source, ext, title, desc in rows:
            fh.write(
                json.dumps(
                    {
                        "id": f"{source}:{ext}",
                        "title": title,
                        "description": desc,
                        "skills": [],
                        "labelled_by": None,
                        "labelled_at": None,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    _print(
        {
            "written": len(rows),
            "path": str(out),
            "next": "fill in 'skills' (taxonomy slugs) and 'labelled_by' for every line",
        }
    )


def cmd_eval(args: argparse.Namespace) -> None:
    from app.services.extraction.evaluation import calibrate, evaluate, load_eval_set
    from app.services.extraction.extractor import SkillExtractor, load_calibration
    from app.services.extraction.taxonomy import specs_from_seed

    specs = specs_from_seed()
    extractor = SkillExtractor(specs)
    items = load_eval_set(Path(args.path), {s.slug for s in specs})
    unlabelled = [i.id for i in items if not i.skills]
    report = evaluate(extractor, items)
    result: dict[str, Any] = {
        "eval_set": Path(args.path).name,
        "extractor": extractor.version,
        **report.as_dict(),
    }
    if unlabelled:
        result["warning"] = f"{len(unlabelled)} postings have no labelled skills"
    if args.errors:
        result["errors"] = report.errors
    if args.calibrate:
        cal_path = Path(__file__).parent / "services" / "extraction" / "calibration.json"
        new = calibrate(report, load_calibration(), Path(args.path).name)
        cal_path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
        result["calibration"] = new
    if args.report:
        Path(args.report).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    _print(result)
    if report.f1 < args.min_f1:
        sys.exit(f"Extraction F1 {report.f1:.4f} is below the gate of {args.min_f1}")


async def cmd_import_esco(factory: Factory, args: argparse.Namespace) -> None:
    from app.seed.esco import import_esco

    async with factory() as session:
        result = await import_esco(session, Path(args.path), include_unlinked=args.include_unlinked)
        await session.commit()
    _print(result.__dict__)


def _read_password(args: argparse.Namespace) -> str:
    """From stdin (--password-stdin) or an interactive prompt; never a command-line argument,
    which would end up in shell history and process listings."""
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Repeat password: ") != first:
        sys.exit("Passwords do not match")
    return first


async def cmd_create_user(factory: Factory, args: argparse.Namespace) -> None:
    from app.services import audit
    from app.services.auth.service import create_user

    password = _read_password(args)
    async with factory() as session:
        user = await create_user(session, args.email, password, role=args.role)
        audit.record(
            session,
            "user.create",
            actor_role="cli",
            target_type="user",
            target_id=user.id,
            details={"role": user.role, "via": "cli"},
        )
        await session.commit()
    _print({"id": str(user.id), "email": user.email, "role": user.role})


async def cmd_embed_postings(factory: Factory, args: argparse.Namespace) -> None:
    from app.services.matching.embeddings import get_embedder
    from app.services.matching.service import embed_pending_postings

    embedder = get_embedder(get_settings())
    done = await embed_pending_postings(factory, embedder, limit=args.limit)
    _print({"embedded": done, "model": embedder.model_name})


async def cmd_index_corpus(factory: Factory, args: argparse.Namespace) -> None:
    from app.services.matching.embeddings import get_embedder
    from app.services.rag.indexer import reindex

    embedder = get_embedder(get_settings())
    stats = await reindex(factory, embedder, args.source or None)
    _print({**stats.as_dict(), "model": embedder.model_name})


async def cmd_run_forecast(factory: Factory, _: argparse.Namespace) -> None:
    from app.services.forecasting.service import run_forecast

    _print(await run_forecast(factory, get_settings(), trigger="manual"))


async def cmd_eval_assistant(factory: Factory, args: argparse.Namespace) -> None:
    from app.services.assistant.evaluation import GROUNDEDNESS_GATE, run_evaluation
    from app.services.assistant.llm import AnthropicLLM, LLMClient
    from app.services.assistant.mock import MockLLM
    from app.services.matching.embeddings import get_embedder

    settings = get_settings()
    if args.real:
        if not settings.ANTHROPIC_API_KEY.get_secret_value():
            raise SystemExit("A real evaluation needs ANTHROPIC_API_KEY in the environment.")
        questions = 57 if not args.limit else args.limit
        # About 8k tokens per answer plus a judge call; prices from settings, not hardcoded.
        estimate = (
            questions
            * (
                8000 * settings.ASSISTANT_PRICE_INPUT_PER_MTOK
                + 1200 * settings.ASSISTANT_PRICE_OUTPUT_PER_MTOK
            )
            / 1_000_000
            * 1.6
        )
        print(
            f"Estimated cost: about ${estimate:.2f} for {questions} questions "
            f"(model {settings.ASSISTANT_MODEL})."
        )
        if not args.yes:
            raise SystemExit("This spends real money. Re-run with --yes to approve it.")
        llm: LLMClient = AnthropicLLM(settings)
        judge: LLMClient | None = llm
        mode = "real"
    else:
        llm, judge, mode = MockLLM(), None, "mock"
    report = await run_evaluation(
        factory,
        settings,
        llm,
        get_embedder(settings),
        mode=mode,
        judge=judge,
        limit=args.limit,
    )
    if args.report:
        Path(args.report).write_text(report.as_json(), encoding="utf-8")
    _print(
        {
            "mode": report.mode,
            "questions": report.questions,
            "groundedness": round(report.groundedness, 4),
            "gate": GROUNDEDNESS_GATE,
            "gate_met": report.gate_met,
            "answer_errors": report.answer_errors,
            "incomplete": report.incomplete,
            "claims_real_model_result": report.claims_real_model_result,
            "metrics": {k: round(v, 4) for k, v in report.metrics.items()},
        }
    )
    if args.real and not report.gate_met:
        raise SystemExit(1)


def cmd_analyse_resume(args: argparse.Namespace) -> None:
    """Analyse a local resume file and print an anonymised summary: no resume text and no
    contact values, only what was found."""
    from app.services.extraction.extractor import SkillExtractor
    from app.services.extraction.taxonomy import specs_from_seed
    from app.services.resume.analysis import analyse
    from app.services.resume.text import OcrSettings
    from app.services.resume.validation import check_upload

    settings = get_settings()
    path = Path(args.path)
    data = path.read_bytes()
    try:
        checked = check_upload(data, path.name, settings.RESUME_MAX_BYTES)
        analysis = analyse(
            data,
            checked.kind,
            SkillExtractor(specs_from_seed()),
            max_pages=settings.RESUME_MAX_PAGES,
            max_unzipped=settings.RESUME_MAX_UNZIPPED_BYTES,
            ocr_settings=OcrSettings.from_settings(settings),
        )
    except AppError as exc:  # the same refusal the worker would record
        _print({"file": path.name, "status": "failed", "reason": exc.message})
        sys.exit(1)
    _print(
        {
            "kind": checked.kind,
            "extraction": analysis.source.extraction(),
            "pages": analysis.pages,
            "words": len(analysis.text.split()),
            "sections": [s.name for s in analysis.sections],
            "contact_found": analysis.contact_flags(),
            "skills": analysis.direct_skill_slugs,
            "implied_skills": [s.slug for s in analysis.skills if s.implied],
            "ats_score": analysis.ats_score,
            "checks": {c.id: c.passed for c in analysis.checks},
        }
    )


async def cmd_export_match_pool(factory: Factory, args: argparse.Namespace) -> None:
    """For each analysed resume, write the postings to grade for the matching relevance set.

    The pool is the union of the top 10 by final score, by text similarity and by skill
    overlap, plus 5 random candidates, shuffled so the grader cannot see the ranking. Lines
    hold posting text (Adzuna content), so the output belongs in a git-ignored file."""
    import random
    import uuid as uuid_mod

    from app.models import JobPosting, Resume, User
    from app.services.matching.service import job_profiles, rank_for_resume

    settings = get_settings()
    rng = random.Random(args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    async with factory() as session:
        conds = [Resume.status == "parsed"]
        if args.resume_id:
            conds.append(Resume.id.in_([uuid_mod.UUID(r) for r in args.resume_id]))
        resumes = (await session.scalars(select(Resume).where(*conds))).all()
        with out.open("w", encoding="utf-8") as fh:
            for n, resume in enumerate(resumes, start=1):
                user = await session.get(User, resume.user_id)
                if user is None:
                    continue
                scored, _ = await rank_for_resume(session, user, resume, settings)
                if not scored:
                    continue
                by = {
                    "final": [m.job_id for m in scored],
                    "semantic": [
                        m.job_id for m in sorted(scored, key=lambda m: -m.components["semantic"])
                    ],
                    "skills": [
                        m.job_id for m in sorted(scored, key=lambda m: -m.components["skills"])
                    ],
                }
                pool = {pid for ids in by.values() for pid in ids[:10] if pid is not None}
                rest = [m.job_id for m in scored if m.job_id not in pool and m.job_id is not None]
                pool |= set(rng.sample(rest, min(5, len(rest))))
                ids = sorted(pool)
                rng.shuffle(ids)
                profiles = await job_profiles(session, ids)
                postings = {
                    p.id: p
                    for p in (
                        await session.scalars(select(JobPosting).where(JobPosting.id.in_(ids)))
                    ).all()
                }
                fh.write(
                    json.dumps(
                        {
                            "query_id": f"r{n}",
                            "resume_id": str(resume.id),
                            "resume": {
                                "skills": [
                                    s["slug"] for s in (resume.skills or []) if not s["implied"]
                                ],
                                "sections": [s["name"] for s in (resume.sections or [])],
                            },
                            "candidates": [
                                {
                                    "posting_id": pid,
                                    "title": postings[pid].title,
                                    "location": postings[pid].location,
                                    "skills": [s.slug for s in profiles[pid].skills],
                                    "description": postings[pid].description,
                                }
                                for pid in ids
                            ],
                            "grades": {},
                            "labelled_by": None,
                            "labelled_at": None,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                written += 1
    _print({"queries": written, "path": str(out), "next": "grade each candidate 0-3"})


async def cmd_eval_matching(factory: Factory, args: argparse.Namespace) -> None:
    import uuid as uuid_mod

    from app.models import Resume, User
    from app.services.matching.evaluation import load_relevance_set, ndcg_at_k
    from app.services.matching.service import rank_for_resume

    settings = get_settings()
    queries = load_relevance_set(Path(args.path))
    per_query: list[dict[str, Any]] = []
    async with factory() as session:
        for q in queries:
            resume = await session.get(Resume, uuid_mod.UUID(q.resume_id))
            user = await session.get(User, resume.user_id) if resume else None
            if resume is None or user is None:
                per_query.append({"query_id": q.query_id, "skipped": "resume not found"})
                continue
            scored, _ = await rank_for_resume(session, user, resume, settings)
            ranked = [m.job_id for m in scored if m.job_id is not None]
            per_query.append(
                {
                    "query_id": q.query_id,
                    "ndcg": round(ndcg_at_k(ranked, q.grades, args.k), 4),
                    "graded": len(q.grades),
                    "relevant": sum(1 for g in q.grades.values() if g > 0),
                }
            )
    scores = [p["ndcg"] for p in per_query if "ndcg" in p]
    mean = round(sum(scores) / len(scores), 4) if scores else 0.0
    result = {
        "relevance_set": Path(args.path).name,
        "k": args.k,
        "queries": len(queries),
        "evaluated": len(scores),
        "skipped": len(queries) - len(scores),
        f"ndcg@{args.k}": mean,
        "per_query": per_query,
    }
    if args.report:
        Path(args.report).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    _print(result)
    if mean < args.min_ndcg:
        sys.exit(f"Matching nDCG@{args.k} {mean:.4f} is below the gate of {args.min_ndcg}")


ASYNC_COMMANDS: dict[str, Callable[[Factory, argparse.Namespace], Awaitable[None]]] = {
    "seed": cmd_seed,
    "ingest-adzuna": cmd_ingest_adzuna,
    "import-file": cmd_import_file,
    "extract": cmd_extract,
    "reextract": cmd_reextract,
    "refresh-demand": cmd_refresh_demand,
    "reclassify-roles": cmd_reclassify_roles,
    "parse-curriculum": cmd_parse_curriculum,
    "regrade-curriculum": cmd_regrade,
    "export-eval-sample": cmd_export_sample,
    "import-esco": cmd_import_esco,
    "create-user": cmd_create_user,
    "embed-postings": cmd_embed_postings,
    "export-match-pool": cmd_export_match_pool,
    "eval-matching": cmd_eval_matching,
    "index-corpus": cmd_index_corpus,
    "run-forecast": cmd_run_forecast,
    "eval-assistant": cmd_eval_assistant,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in (
        "seed",
        "extract",
        "reextract",
        "refresh-demand",
        "reclassify-roles",
        "regrade-curriculum",
    ):
        sub.add_parser(name)

    p = sub.add_parser("ingest-adzuna")
    p.add_argument("--country", default="in")
    p.add_argument("--what")
    p.add_argument("--where")
    p.add_argument("--category")
    p.add_argument("--pages", type=int, default=1)
    p.add_argument("--max-days-old", type=int)

    p = sub.add_parser("import-file")
    p.add_argument("--path", required=True)
    p.add_argument("--source", required=True, help="source key, e.g. kaggle-xyz-2024")
    p.add_argument("--name", help="display name for a new source")
    p.add_argument("--licence", help="required for a new non-synthetic source")
    p.add_argument(
        "--synthetic",
        action="store_true",
        help="mark the source synthetic (excluded from analytics)",
    )
    p.add_argument(
        "--map",
        nargs="*",
        metavar="FIELD=COLUMN",
        help="column map, e.g. title=job_title posted_at=date",
    )

    p = sub.add_parser("parse-curriculum")
    p.add_argument("--program-id", type=int, required=True)
    p.add_argument("--path", required=True)

    p = sub.add_parser("export-eval-sample")
    p.add_argument("--n", type=int, default=120)
    p.add_argument("--seed", type=int, default=random.randrange(1_000_000))
    p.add_argument("--out", required=True)

    p = sub.add_parser("create-user")
    p.add_argument("--email", required=True)
    p.add_argument("--role", choices=["student", "faculty", "admin"], default="admin")
    p.add_argument("--password-stdin", action="store_true", help="read the password from stdin")

    p = sub.add_parser("embed-postings")
    p.add_argument("--limit", type=int, help="embed at most this many postings")

    p = sub.add_parser("index-corpus")
    p.add_argument(
        "--source",
        action="append",
        choices=["learning_resource", "curriculum_unit", "job_posting", "platform_doc"],
        help="limit to a source type (repeatable)",
    )

    sub.add_parser("run-forecast")

    p = sub.add_parser("eval-assistant")
    p.add_argument("--real", action="store_true", help="use the real model (spends money)")
    p.add_argument("--yes", action="store_true", help="approve the cost estimate for --real")
    p.add_argument("--limit", type=int, help="only the first N questions")
    p.add_argument("--report", help="write the full JSON report here")

    p = sub.add_parser("analyse-resume")
    p.add_argument("--path", required=True)

    p = sub.add_parser("export-match-pool")
    p.add_argument("--out", required=True)
    p.add_argument("--resume-id", action="append", help="limit to these resumes (repeatable)")
    p.add_argument("--seed", type=int, default=20261123)

    p = sub.add_parser("eval-matching")
    p.add_argument("--path", required=True)
    p.add_argument("--k", type=int, default=10)
    p.add_argument("--report", help="also write the result JSON here")
    p.add_argument("--min-ndcg", type=float, default=0.0, help="fail if nDCG is below this")

    p = sub.add_parser("eval-extraction")
    p.add_argument("--path", required=True)
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--errors", action="store_true", help="list false positives/negatives")
    p.add_argument("--report", help="also write the result JSON here")
    p.add_argument("--min-f1", type=float, default=0.0, help="fail if F1 is below this")

    p = sub.add_parser("import-esco")
    p.add_argument("--path", required=True)
    p.add_argument("--include-unlinked", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    configure_logging(get_settings().LOG_LEVEL, json_output=False)
    if args.command == "eval-extraction":
        cmd_eval(args)
        return
    if args.command == "analyse-resume":
        cmd_analyse_resume(args)
        return
    command = ASYNC_COMMANDS[args.command]
    run_with_db(lambda factory: command(factory, args))


if __name__ == "__main__":
    main()
