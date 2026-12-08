"""What may enter the corpus, and the same rules re-checked at query time.

Allow-list, not block-list: only these four shared sources exist here. There is deliberately
no function that reads resumes, profiles, roadmaps, gap reports or Cowork data, so private
text cannot be indexed by accident (tests/integration/test_rag.py asserts this).
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import ColumnElement, String, and_, cast, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Company,
    Course,
    CourseUnit,
    CurriculumDocument,
    JobPosting,
    LearningResource,
    Program,
    RagDocument,
    University,
)
from app.services.analytics.demand import counted_postings
from app.services.rag.chunking import chunk_text

HELP_DIR = Path(__file__).parent / "help"


@dataclass(frozen=True)
class DesiredDocument:
    source_type: str
    source_ref: str
    title: str
    url: str | None
    text: str
    meta: dict[str, str] = field(default_factory=dict)

    @property
    def chunks(self) -> list[str]:
        return chunk_text(self.text)

    def content_hash(self, model: str) -> str:
        payload = "\x1f".join([self.title, self.url or "", self.text, model])
        return hashlib.sha256(payload.encode()).hexdigest()


def eligible_clause() -> ColumnElement[bool]:
    """SQL condition on rag_documents: the source row is still approved/current. Applied at
    query time too, so a resource disabled a moment ago stops being retrievable before any
    reindex runs."""
    ref = RagDocument.source_ref
    resource = exists().where(
        cast(LearningResource.id, String) == ref,
        LearningResource.review_status == "approved",
        LearningResource.is_active.is_(True),
    )
    unit = exists().where(
        cast(CourseUnit.id, String) == ref,
        CourseUnit.course_id == Course.id,
        Course.document_id == CurriculumDocument.id,
        CurriculumDocument.status == "parsed",
    )
    posting = exists().where(cast(JobPosting.id, String) == ref, counted_postings())
    return or_(
        and_(RagDocument.source_type == "learning_resource", resource),
        and_(RagDocument.source_type == "curriculum_unit", unit),
        and_(RagDocument.source_type == "job_posting", posting),
        RagDocument.source_type == "platform_doc",
    )


async def learning_resources(session: AsyncSession) -> list[DesiredDocument]:
    rows = (
        await session.scalars(
            select(LearningResource).where(
                LearningResource.review_status == "approved",
                LearningResource.is_active.is_(True),
            )
        )
    ).all()
    out = []
    for r in rows:
        facts = [
            f"{r.resource_type} from {r.provider}",
            f"level {r.difficulty}" if r.difficulty else "",
            f"about {r.estimated_hours} hours" if r.estimated_hours else "",
            "free" if r.pricing_status == "free" else "",
        ]
        text = ". ".join([r.title, ", ".join(f for f in facts if f), r.description or ""]).strip()
        out.append(DesiredDocument("learning_resource", str(r.id), r.title, r.canonical_url, text))
    return out


async def curriculum_units(session: AsyncSession) -> list[DesiredDocument]:
    rows = (
        await session.execute(
            select(CourseUnit, Course, Program, University)
            .join(Course, Course.id == CourseUnit.course_id)
            .join(CurriculumDocument, CurriculumDocument.id == Course.document_id)
            .join(Program, Program.id == Course.program_id)
            .join(University, University.id == Program.university_id)
            .where(CurriculumDocument.status == "parsed")
        )
    ).all()
    out = []
    for unit, course, program, university in rows:
        title = f"{course.title}: {unit.title}"
        text = ". ".join(
            part
            for part in (
                f"{university.name}, {program.name}. Course {course.title}. Unit {unit.title}",
                unit.content,
                f"Learning outcomes: {unit.learning_outcomes}" if unit.learning_outcomes else "",
            )
            if part
        )
        out.append(DesiredDocument("curriculum_unit", str(unit.id), title, None, text))
    return out


async def job_postings(session: AsyncSession) -> list[DesiredDocument]:
    rows = (
        await session.execute(
            select(JobPosting, Company.name)
            .outerjoin(Company, Company.id == JobPosting.company_id)
            .where(counted_postings())
        )
    ).all()
    out = []
    for posting, company in rows:
        header = f"{posting.title}" + (f" at {company}" if company else "")
        if posting.location:
            header += f", {posting.location}"
        out.append(
            DesiredDocument(
                "job_posting",
                str(posting.id),
                header,
                posting.url,
                f"{header}. {posting.description}",
            )
        )
    return out


def platform_docs(directory: Path = HELP_DIR) -> list[DesiredDocument]:
    out = []
    for path in sorted(directory.glob("*.md")):
        body = path.read_text(encoding="utf-8").strip()
        first = body.splitlines()[0] if body else path.stem
        title = first.lstrip("# ").strip() or path.stem
        out.append(DesiredDocument("platform_doc", path.stem, title, None, body))
    return out


async def desired_documents(
    session: AsyncSession, source_types: Sequence[str] | None = None
) -> dict[str, list[DesiredDocument]]:
    wanted = set(
        source_types or ("learning_resource", "curriculum_unit", "job_posting", "platform_doc")
    )
    out: dict[str, list[DesiredDocument]] = {}
    if "learning_resource" in wanted:
        out["learning_resource"] = await learning_resources(session)
    if "curriculum_unit" in wanted:
        out["curriculum_unit"] = await curriculum_units(session)
    if "job_posting" in wanted:
        out["job_posting"] = await job_postings(session)
    if "platform_doc" in wanted:
        out["platform_doc"] = platform_docs()
    return out
