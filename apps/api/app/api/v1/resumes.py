"""Resume upload and analysis (students only). Files are checked cheaply here and parsed only
in the worker; a resume is visible to its owner alone."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.api.deps import (
    expensive_rate_limit,
    get_app_settings,
    get_db,
    get_task_queue,
    require_student,
)
from app.api.v1.resume_schemas import (
    ConfirmSkillsIn,
    ConfirmSkillsOut,
    ResumeDetail,
    ResumeOut,
    ResumeUploadOut,
    detail,
)
from app.core.config import Settings
from app.models import Resume, User
from app.services.learning.roadmaps import mark_user_roadmaps_stale
from app.services.resume.service import confirm_skills, create_resume, owned_resume
from app.services.resume.validation import ResumeTooLargeError
from app.workers.queue import TaskQueue

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post(
    "",
    response_model=ResumeUploadOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a resume (PDF or DOCX) for analysis",
    description="Checks the size, the file signature and the extension, stores the file "
    "privately (keyed by its SHA-256) and queues analysis in a worker. Uploading the same file "
    "again returns the existing resume (HTTP 200).",
    dependencies=[Depends(expensive_rate_limit)],
    responses={
        200: {"model": ResumeUploadOut, "description": "Same file already uploaded"},
        409: {"description": "Resume limit reached"},
        413: {"description": "File too large"},
        422: {"description": "Not a PDF or DOCX (or the extension does not match the content)"},
    },
)
async def upload(
    response: Response,
    file: UploadFile = File(..., description="Resume, PDF or DOCX"),
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    queue: TaskQueue = Depends(get_task_queue),
) -> dict[str, Any]:
    data = await file.read(settings.RESUME_MAX_BYTES + 1)
    if len(data) > settings.RESUME_MAX_BYTES:
        raise ResumeTooLargeError(
            f"File exceeds the {settings.RESUME_MAX_BYTES // (1024 * 1024)} MB limit"
        )
    resume, created = await create_resume(session, user, data, file.filename, settings)
    queued = created or resume.status == "failed"
    if queued:
        resume.status, resume.error = "queued", None
    if not created:
        response.status_code = status.HTTP_200_OK
    await session.commit()
    if queued:
        await queue.send("resume.process", str(resume.id))
    return {"resume": resume, "created": created, "queued": queued}


@router.get("", response_model=list[ResumeOut], summary="The current student's resumes")
async def list_resumes(
    user: User = Depends(require_student), session: AsyncSession = Depends(get_db)
) -> list[Resume]:
    return list(
        (
            await session.scalars(
                select(Resume).where(Resume.user_id == user.id).order_by(Resume.uploaded_at.desc())
            )
        ).all()
    )


@router.get(
    "/{resume_id}",
    response_model=ResumeDetail,
    summary="A resume's analysis: sections, skills with evidence, ATS checks, feedback",
    responses={404: {"description": "No such resume for this user"}},
)
async def get_resume(
    resume_id: uuid.UUID,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await owned_resume(session, user, resume_id)
    resume = await session.scalar(
        select(Resume)
        .where(Resume.id == resume_id)
        .options(undefer(Resume.text), undefer(Resume.ocr_spans))
    )
    return detail(resume)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a resume")
async def delete_resume(
    resume_id: uuid.UUID,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> Response:
    resume = await owned_resume(session, user, resume_id)
    was_parsed = resume.status == "parsed"
    await session.delete(resume)
    if was_parsed:
        await mark_user_roadmaps_stale(session, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{resume_id}/skills",
    response_model=ConfirmSkillsOut,
    summary="Add skills found in the resume to your skills inventory",
    description="Only skills the analysis found in this resume can be added. They are stored "
    "with source 'resume' and the proficiency you choose.",
)
async def confirm(
    resume_id: uuid.UUID,
    body: ConfirmSkillsIn,
    user: User = Depends(require_student),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    resume = await owned_resume(session, user, resume_id)
    return await confirm_skills(
        session, user, resume, [(s.skill, s.proficiency) for s in body.skills]
    )
