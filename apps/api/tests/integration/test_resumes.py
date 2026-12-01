"""Phase 3 end to end: resume upload → worker analysis → results; skills merge; matching
with explanations; feedback with a mocked Claude client, including its failure path."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import PostingEmbedding, Resume, UserSkill
from app.services.matching.embeddings import HashingEmbedder
from app.services.matching.service import embed_pending_postings
from app.services.resume.service import process_resume
from tests.integration.conftest import RecordingQueue
from tests.integration.test_pipeline import load, posting
from tests.resumes import student_docx, student_pdf, zip_bomb_docx
from tests.unit.test_resume import GOOD, FakeClient, _reply

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]
A = "/api/v1"
PDF = "application/pdf"


async def upload(
    api: AsyncClient, headers: dict[str, str], data: bytes, name: str = "cv.pdf"
) -> Any:
    return await api.post(f"{A}/resumes", headers=headers, files={"file": (name, data, PDF)})


async def run_worker(
    factory: Factory, settings: Settings, resume_id: str, llm: Any = None
) -> Resume:
    return await process_resume(factory, uuid.UUID(resume_id), settings, HashingEmbedder(), llm)


async def test_upload_analyse_and_read(
    api: AsyncClient,
    factory: Factory,
    make_user: Any,
    queue: RecordingQueue,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student = await make_user("student")

    # Parsing must never run in the API process: make every parser explode during upload.
    import app.services.resume.service as svc
    import app.services.resume.text as text_mod

    def boom(*_: Any, **__: Any) -> Any:
        raise AssertionError("parsed in the API process")

    pdf = student_pdf()  # built before the parser is disabled (the fixture uses PyMuPDF)
    monkeypatch.setattr(svc, "analyse", boom)
    monkeypatch.setattr(text_mod.pymupdf, "open", boom)
    r = await upload(api, student.headers, pdf)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["created"] and body["queued"] and body["resume"]["status"] == "queued"
    rid = body["resume"]["id"]
    assert queue.sent == [("resume.process", (rid,))]
    monkeypatch.undo()

    # The same bytes again: same resume, nothing queued. (Each student_pdf() call embeds a
    # new timestamp, so the original bytes are reused.)
    again = await upload(api, student.headers, pdf)
    assert again.status_code == 200 and again.json()["created"] is False
    assert len(queue.sent) == 1

    done = await run_worker(factory, test_settings, rid)
    assert done.status == "parsed"
    d = (await api.get(f"{A}/resumes/{rid}", headers=student.headers)).json()
    assert d["ats_score"] == 100 and d["page_count"] == 1
    assert [s["name"] for s in d["sections"]][:3] == ["header", "summary", "skills"]
    slugs = {s["slug"] for s in d["skills"] if not s["implied"]}
    assert {"python", "spark", "airflow", "postgresql"} <= slugs
    for skill in d["skills"]:
        for ev in skill["evidence"]:
            assert d["text"][ev["start"] : ev["end"]] == ev["text"]
    assert d["contact_flags"] == {
        "email": True,
        "phone": True,
        "linkedin": False,
        "github": True,
        "other_link": False,
    }
    assert d["feedback"]["status"] == "unavailable" and d["feedback"]["reason"] == "not_configured"
    listed = (await api.get(f"{A}/resumes", headers=student.headers)).json()
    assert [x["id"] for x in listed] == [rid] and "text" not in listed[0]


async def test_docx_and_rejected_uploads(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    h = (await make_user("student")).headers
    r = await upload(api, h, student_docx(), "cv.docx")
    assert r.status_code == 202
    assert (await run_worker(factory, test_settings, r.json()["resume"]["id"])).status == "parsed"

    renamed_exe = await upload(api, h, b"MZ\x90\x00 an executable file", "cv.pdf")
    assert renamed_exe.status_code == 422
    too_big = await upload(api, h, b"%PDF-" + b"0" * (5 * 1024 * 1024))
    assert too_big.status_code == 413
    assert too_big.json()["error"]["code"] == "payload_too_large"

    # A zip bomb passes the cheap API checks (it is a ZIP) and is refused by the worker.
    bomb = await upload(api, h, zip_bomb_docx(60 * 1024 * 1024), "bomb.docx")
    assert bomb.status_code == 202
    failed = await run_worker(factory, test_settings, bomb.json()["resume"]["id"])
    assert failed.status == "failed" and "expands" in (failed.error or "")
    async with factory() as s:
        stored = await s.scalar(
            select(func.count()).select_from(Resume).where(Resume.text.is_not(None))
        )
    assert stored == 1  # only the docx produced text


async def test_resumes_are_private(api: AsyncClient, make_user: Any, factory: Factory) -> None:
    owner, other = await make_user("student"), await make_user("student")
    rid = (await upload(api, owner.headers, student_pdf())).json()["resume"]["id"]
    assert (await api.get(f"{A}/resumes/{rid}", headers=other.headers)).status_code == 404
    assert (await api.delete(f"{A}/resumes/{rid}", headers=other.headers)).status_code == 404
    faculty = await make_user("faculty")
    assert (await api.get(f"{A}/resumes/{rid}", headers=faculty.headers)).status_code == 403
    assert (await api.delete(f"{A}/resumes/{rid}", headers=owner.headers)).status_code == 204
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(Resume)) == 0


async def test_confirm_skills_into_inventory(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    student = await make_user("student")
    h = student.headers
    await api.post(f"{A}/me/skills", headers=h, json={"skill": "python", "proficiency": 2})
    rid = (await upload(api, h, student_pdf())).json()["resume"]["id"]
    early = await api.post(
        f"{A}/resumes/{rid}/skills",
        headers=h,
        json={"skills": [{"skill": "python", "proficiency": 4}]},
    )
    assert early.status_code == 409  # not analysed yet
    await run_worker(factory, test_settings, rid)
    bad = await api.post(
        f"{A}/resumes/{rid}/skills",
        headers=h,
        json={"skills": [{"skill": "react", "proficiency": 3}]},
    )
    assert bad.status_code == 422 and bad.json()["error"]["details"]["skills"] == ["react"]
    ok = await api.post(
        f"{A}/resumes/{rid}/skills",
        headers=h,
        json={
            "skills": [
                {"skill": "python", "proficiency": 4},
                {"skill": "spark", "proficiency": 3},
                {"skill": "spark", "proficiency": 2},
            ]
        },
    )
    assert ok.status_code == 200 and ok.json() == {"added": 1, "updated": 1}
    async with factory() as s:
        rows = {
            (sl, src, p)
            for sl, src, p in (
                await s.execute(select(UserSkill.skill_id, UserSkill.source, UserSkill.proficiency))
            ).all()
        }
    sources = sorted(src for _, src, _ in rows)
    assert sources == ["resume", "self_declared"]  # python stays self-declared, spark from resume
    assert {p for _, _, p in rows} == {4, 2}


async def test_feedback_with_a_mocked_claude_client(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    student = await make_user("student")
    rid = (await upload(api, student.headers, student_pdf())).json()["resume"]["id"]
    client = FakeClient(_reply(GOOD))
    await run_worker(factory, test_settings, rid, llm=client)
    fb = (await api.get(f"{A}/resumes/{rid}", headers=student.headers)).json()["feedback"]
    assert fb["status"] == "ok" and fb["improvements"][0]["area"] == "Skills"
    prompt = client.calls[0]["messages"][0]["content"]
    assert "asha@example.test" not in prompt and "Asha Example" not in prompt

    # The failure path: the API is down. Analysis still succeeds; feedback says unavailable.
    import anthropic
    import httpx2

    rid2 = (await upload(api, student.headers, student_docx(), "cv.docx")).json()["resume"]["id"]
    down = FakeClient(
        error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
    )
    resume = await run_worker(factory, test_settings, rid2, llm=down)
    assert resume.status == "parsed" and resume.ats_score == 100
    assert resume.feedback == {
        "status": "unavailable",
        "reason": "api_error",
        "model": test_settings.ANTHROPIC_MODEL,
        "summary": None,
        "strengths": [],
        "improvements": [],
    }


async def _market(factory: Factory) -> None:
    await load(
        factory,
        [
            posting(
                1,
                "Build ETL pipelines in Python and Apache Spark, schedule with Airflow, "
                "PostgreSQL and SQL required",
                title="Data Engineer",
            ),
            posting(
                2,
                "Spark and Python data pipelines on Databricks, Kafka streaming",
                title="Senior Data Engineer",
            ),
            posting(
                3,
                "React, TypeScript and CSS for our design system, Next.js",
                title="Frontend Developer",
            ),
            posting(
                4, "Manual testing and regression testing of desktop software", title="QA Engineer"
            ),
        ],
    )
    await embed_pending_postings(factory, HashingEmbedder())


async def test_matching_ranks_and_explains(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    await _market(factory)
    student = await make_user("student")
    h = student.headers
    assert (await api.get(f"{A}/me/job-matches", headers=h)).status_code == 409  # no resume yet
    await api.put(f"{A}/me/profile", headers=h, json={"graduation_year": 2026})
    rid = (await upload(api, h, student_pdf())).json()["resume"]["id"]
    await run_worker(factory, test_settings, rid)

    r = await api.get(f"{A}/me/job-matches?limit=4", headers=h)
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["candidates_considered"] == 4 and len(m["items"]) == 4
    titles = [i["posting"]["title"] for i in m["items"]]
    assert titles[0] == "Data Engineer"  # strongest skill overlap, entry-level fit
    assert titles.index("Data Engineer") < titles.index("Frontend Developer")
    scores = [i["score"] for i in m["items"]]
    assert scores == sorted(scores, reverse=True)
    top = m["items"][0]
    matched = {s["slug"] for s in top["matched_skills"]}
    assert {"python", "spark", "airflow", "postgresql"} <= matched
    # A 2026 graduate is entry level; "Data Engineer" with no experience stated is mid (0.5),
    # "Senior Data Engineer" is senior (0.0).
    by_title = {i["posting"]["title"]: i for i in m["items"]}
    assert top["components"]["seniority"] == 0.5
    assert by_title["Senior Data Engineer"]["components"]["seniority"] == 0.0
    for item in m["items"]:  # every match is explained from stored data
        assert item["reasons"] and set(item["components"]) == {
            "semantic",
            "skills",
            "seniority",
            "location",
        }
        expected = (
            0.60 * item["components"]["semantic"]
            + 0.20 * item["components"]["skills"]
            + 0.10 * item["components"]["seniority"]
            + 0.10 * item["components"]["location"]
        )
        assert item["score"] == pytest.approx(expected, abs=1e-3)

    one = (await api.get(f"{A}/jobs/{top['posting']['id']}/match", headers=h)).json()
    assert one["score"] == top["score"] and one["matched_skills"] == top["matched_skills"]
    assert (await api.get(f"{A}/jobs/999999/match", headers=h)).status_code == 404


async def test_student_without_profile_year_is_entry_level(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    """Regression (Phase 3 evaluation): no graduation year in the profile and only an
    internship used to make a student "mid", so intern postings scored half on level."""
    await load(
        factory,
        [
            posting(
                11, "Python ETL pipelines with Spark and Airflow", title="Data Engineering Intern"
            ),
            posting(12, "Python ETL pipelines with Spark and Airflow", title="Data Engineer"),
            posting(
                13, "Python ETL pipelines with Spark and Airflow", title="Senior Data Engineer"
            ),
        ],
    )
    await embed_pending_postings(factory, HashingEmbedder())
    student = await make_user("student")  # no profile: the year comes from the resume
    rid = (await upload(api, student.headers, student_pdf())).json()["resume"]["id"]
    await run_worker(factory, test_settings, rid)

    items = (await api.get(f"{A}/me/job-matches?limit=3", headers=student.headers)).json()["items"]
    by_title = {i["posting"]["title"]: i for i in items}
    intern, unknown, senior = (
        by_title["Data Engineering Intern"],
        by_title["Data Engineer"],
        by_title["Senior Data Engineer"],
    )
    assert intern["components"]["seniority"] == 1.0  # entry student, entry posting
    assert "yours entry" in intern["reasons"][2]
    assert unknown["components"]["seniority"] == 0.5  # level not stated: neutral
    assert unknown["reasons"][2] == "Role level not stated, yours entry"
    assert senior["components"]["seniority"] == 0.0
    # Same text and skills, so the level alone orders them.
    assert [i["posting"]["title"] for i in items] == [
        "Data Engineering Intern",
        "Data Engineer",
        "Senior Data Engineer",
    ]
    for item in items:
        assert 0.0 <= item["components"]["skills"] <= 1.0


async def test_embeddings_are_recomputed_only_when_text_changes(factory: Factory) -> None:
    await _market(factory)
    assert await embed_pending_postings(factory, HashingEmbedder()) == 0
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(PostingEmbedding)) == 4


# ---- OCR (image-based PDFs) ---------------------------------------------------------------

ANALYSIS_FIELDS = (
    "text",
    "sections",
    "contact_flags",
    "skills",
    "ats_checks",
    "ats_score",
    "feedback",
    "embedding",
    "extraction",
    "ocr_spans",
    "page_count",
    "analyzer_version",
)


async def _stored(factory: Factory, rid: str) -> Resume:
    from sqlalchemy.orm import undefer

    async with factory() as s:
        resume = await s.scalar(
            select(Resume)
            .where(Resume.id == uuid.UUID(rid))
            .options(undefer(Resume.text), undefer(Resume.embedding), undefer(Resume.ocr_spans))
        )
    assert resume is not None
    return resume


async def test_scanned_resume_through_the_api(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    from tests.resumes import scanned_student_pdf

    h = (await make_user("student")).headers
    rid = (await upload(api, h, scanned_student_pdf(200), "scan.pdf")).json()["resume"]["id"]
    done = await run_worker(factory, test_settings, rid)
    assert done.status == "parsed", done.error
    d = (await api.get(f"{A}/resumes/{rid}", headers=h)).json()
    e = d["extraction"]
    assert e["method"] == "ocr" and e["ocr_pages"] == [1] and e["ocr_confidence"] >= 0.9
    assert e["line_low_confidence_threshold"] == 0.70
    assert len(d["ocr_lines"]) == e["ocr_lines"]
    for line in d["ocr_lines"]:
        segment = d["text"][line["start"] : line["end"]]
        assert segment.strip() == segment and len(line["bbox"]) == 4 and line["page"] == 1
    assert {"python", "spark", "airflow"} <= {s["slug"] for s in d["skills"] if not s["implied"]}
    # Text PDFs report the text layer and carry no OCR lines.
    rid2 = (await upload(api, h, student_pdf())).json()["resume"]["id"]
    await run_worker(factory, test_settings, rid2)
    d2 = (await api.get(f"{A}/resumes/{rid2}", headers=h)).json()
    assert d2["extraction"]["method"] == "text" and d2["ocr_lines"] is None


async def test_poor_scan_fails_cleanly(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    from tests.resumes import scanned_student_pdf

    h = (await make_user("student")).headers
    rid = (await upload(api, h, scanned_student_pdf(40), "bad.pdf")).json()["resume"]["id"]
    failed = await run_worker(factory, test_settings, rid)
    assert failed.status == "failed" and "low-resolution" in (failed.error or "")
    stored = await _stored(factory, rid)
    assert all(getattr(stored, f) is None for f in ANALYSIS_FIELDS)
    d = (await api.get(f"{A}/resumes/{rid}", headers=h)).json()
    assert d["skills"] is None and d["ats_score"] is None and d["extraction"] is None


async def test_failure_after_analysis_leaves_nothing_partial(
    api: AsyncClient, factory: Factory, make_user: Any, test_settings: Settings
) -> None:
    h = (await make_user("student")).headers
    rid = (await upload(api, h, student_pdf())).json()["resume"]["id"]
    assert (await run_worker(factory, test_settings, rid)).status == "parsed"

    class BrokenEmbedder(HashingEmbedder):
        def embed(self, texts: Any) -> list[list[float]]:
            raise RuntimeError("model files missing")

    with pytest.raises(RuntimeError, match="model files missing"):
        await process_resume(factory, uuid.UUID(rid), test_settings, BrokenEmbedder(), None)
    stored = await _stored(factory, rid)
    assert stored.status == "failed" and "upload the file again" in (stored.error or "")
    assert all(getattr(stored, f) is None for f in ANALYSIS_FIELDS)  # the earlier analysis too
