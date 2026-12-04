"""Owner-scoped Cowork comparison sessions and explicit AI consent records."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    Pagination,
    expensive_rate_limit,
    get_app_settings,
    get_db,
    get_task_queue,
    pagination,
    require_student,
)
from app.api.v1.cowork_schemas import (
    CoworkConsentIn,
    CoworkConsentOut,
    CoworkDiffOut,
    CoworkPdfExportIn,
    CoworkSessionCreate,
    CoworkSessionCreated,
    CoworkSessionDetail,
    CoworkSessionListItem,
    CoworkSuggestionActionIn,
    CoworkSuggestionActionOut,
    CoworkSuggestionEditIn,
    CoworkSuggestionRequestOut,
    CoworkUndoIn,
    CoworkVersionOut,
)
from app.api.v1.schemas import Page
from app.core.config import Settings
from app.core.errors import ConflictError, InvalidInputError, NotFoundError, ServiceUnavailableError
from app.models import CoworkConsent, CoworkSession, CoworkVersion, Resume, User
from app.services.cowork import (
    CONSENT_POLICY_VERSION,
    CONSENT_SCOPE,
    accept_suggestion,
    create_session,
    current_consent,
    edit_suggestion,
    enqueue_consent,
    list_versions,
    owned_session,
    reject_suggestion,
    restore_version,
    session_detail,
    version_diff,
)
from app.services.cowork_pdf import PdfExportError, generate_resume_pdf
from app.workers.queue import TaskQueue

router = APIRouter(prefix="/cowork/sessions", tags=["cowork"])


@router.post(
    "",
    response_model=CoworkSessionCreated,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Start a deterministic resume comparison for a stored job posting",
    responses={
        404: {"description": "Resume or job posting not found"},
        409: {"description": "Resume is not parsed"},
    },
)
async def create(
    body: CoworkSessionCreate,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
) -> CoworkSession:
    row = await create_session(db, user, body.resume_id, body.job_posting_id)
    await db.commit()
    try:
        await queue.send("cowork.compare", str(row.id))
    except Exception as exc:
        row.status, row.error_code = "failed", "queue_unavailable"
        await db.commit()
        raise ServiceUnavailableError("Cowork comparison could not be queued") from exc
    return row


@router.get(
    "",
    response_model=Page[CoworkSessionListItem],
    summary="List the current student's Cowork sessions",
)
async def list_sessions(
    user: User = Depends(require_student),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> Page[CoworkSessionListItem]:
    base = (
        select(CoworkSession)
        .join(Resume, Resume.id == CoworkSession.resume_id)
        .where(CoworkSession.owner_id == user.id, Resume.user_id == user.id)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(
        (
            await db.scalars(
                base.order_by(CoworkSession.created_at.desc()).limit(page.limit).offset(page.offset)
            )
        ).all()
    )
    items = [CoworkSessionListItem.model_validate(row) for row in rows]
    return Page(items=items, total=int(total), limit=page.limit, offset=page.offset)


@router.get(
    "/{session_id}",
    response_model=CoworkSessionDetail,
    summary="Read a Cowork comparison and its evidence annotations",
    responses={404: {"description": "Cowork session not found"}},
)
async def get_session(
    session_id: uuid.UUID,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    return await session_detail(db, user, session_id)


@router.post(
    "/{session_id}/consent",
    response_model=CoworkConsentOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Record explicit consent for future Anthropic excerpt processing",
)
async def grant_consent(
    session_id: uuid.UUID,
    body: CoworkConsentIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    consent = await enqueue_consent(db, user, session_id, "grant", body.policy_version)
    await db.commit()
    return {
        "consented": True,
        "scope": CONSENT_SCOPE,
        "policy_version": consent.policy_version,
        "recorded_at": consent.created_at,
    }


@router.delete(
    "/{session_id}/consent",
    response_model=CoworkConsentOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Revoke consent for future Anthropic excerpt processing",
)
async def revoke_consent(
    session_id: uuid.UUID,
    response: Response,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    row = await owned_session(db, user, session_id)
    latest = await db.scalar(
        select(CoworkConsent)
        .where(CoworkConsent.session_id == row.id, CoworkConsent.scope == CONSENT_SCOPE)
        .order_by(CoworkConsent.created_at.desc(), CoworkConsent.id.desc())
        .limit(1)
    )
    policy = latest.policy_version if latest else CONSENT_POLICY_VERSION
    consent = await enqueue_consent(db, user, session_id, "revoke", policy)
    await db.commit()
    response.headers["X-Cowork-Consent-Status"] = "revoked"
    return {
        "consented": await current_consent(db, row.id),
        "scope": CONSENT_SCOPE,
        "policy_version": consent.policy_version,
        "recorded_at": consent.created_at,
    }


@router.post(
    "/{session_id}/suggestions",
    response_model=CoworkSuggestionRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Queue evidence-validated suggestions after explicit session consent",
)
async def request_suggestions(
    session_id: uuid.UUID,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    row = await owned_session(db, user, session_id)
    if not await current_consent(db, row.id):
        raise ConflictError("Explicit Anthropic consent is required before generating suggestions")
    if row.status != "succeeded":
        raise ConflictError("Comparison must finish before generating suggestions")
    if not settings.feedback_enabled:
        row.ai_status, row.ai_error_code = "unavailable", "not_configured"
        await db.commit()
        return {"ai_status": "unavailable", "message": "AI suggestions are not configured"}
    if row.ai_status in {"queued", "processing"}:
        return {"ai_status": "queued", "message": "Suggestions are already being prepared"}
    if row.ai_status == "succeeded":
        raise ConflictError("Suggestions have already been generated for this version")
    row.ai_status, row.ai_error_code = "queued", None
    await db.commit()
    try:
        await queue.send("cowork.suggestions", str(row.id))
    except Exception as exc:
        row.ai_status, row.ai_error_code = "failed", "queue_unavailable"
        await db.commit()
        raise ServiceUnavailableError("Suggestions could not be queued") from exc
    return {"ai_status": "queued", "message": "Suggestions are being prepared"}


@router.post(
    "/{session_id}/suggestions/{suggestion_id}/accept",
    response_model=CoworkSuggestionActionOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Accept one evidence-validated suggestion into a new immutable version",
)
async def accept(
    session_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    body: CoworkSuggestionActionIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    suggestion, version = await accept_suggestion(
        db, user, session_id, suggestion_id, body.expected_version_id
    )
    await db.commit()
    return {"status": suggestion.status, "version": version}


@router.post(
    "/{session_id}/suggestions/{suggestion_id}/reject",
    response_model=CoworkSuggestionActionOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Reject one pending suggestion without changing resume text",
)
async def reject(
    session_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    body: CoworkSuggestionActionIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    suggestion = await reject_suggestion(
        db, user, session_id, suggestion_id, body.expected_version_id
    )
    await db.commit()
    return {"status": suggestion.status, "version": None}


@router.patch(
    "/{session_id}/suggestions/{suggestion_id}",
    response_model=CoworkSuggestionActionOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Edit and apply one suggestion into a new immutable version",
)
async def edit(
    session_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    body: CoworkSuggestionEditIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    suggestion, version = await edit_suggestion(
        db,
        user,
        session_id,
        suggestion_id,
        body.expected_version_id,
        body.suggested_replacement,
    )
    await db.commit()
    return {"status": suggestion.status, "version": version}


@router.get(
    "/{session_id}/versions",
    response_model=list[CoworkVersionOut],
    summary="List immutable working versions for the current student",
)
async def versions(
    session_id: uuid.UUID,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> list[CoworkVersion]:
    return await list_versions(db, user, session_id)


@router.get(
    "/{session_id}/diff",
    response_model=CoworkDiffOut,
    summary="Compare two immutable versions using Unicode code-point offsets",
)
async def diff(
    session_id: uuid.UUID,
    from_version_id: uuid.UUID,
    to_version_id: uuid.UUID,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    return await version_diff(db, user, session_id, from_version_id, to_version_id)


@router.post(
    "/{session_id}/undo",
    response_model=CoworkVersionOut,
    dependencies=[Depends(expensive_rate_limit)],
    summary="Restore a prior text as a new immutable version",
)
async def undo(
    session_id: uuid.UUID,
    body: CoworkUndoIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> object:
    version = await restore_version(
        db,
        user,
        session_id,
        body.expected_version_id,
        body.target_version_id,
    )
    await db.commit()
    return version


@router.post(
    "/{session_id}/export",
    dependencies=[Depends(expensive_rate_limit)],
    summary="Export the current immutable resume version as a professional PDF",
    responses={
        200: {"content": {"application/pdf": {}}},
        404: {"description": "Cowork session or version not found"},
        409: {"description": "Requested version is no longer current"},
        422: {"description": "Resume exceeds export limits or has no text"},
    },
)
async def export_pdf(
    session_id: uuid.UUID,
    body: CoworkPdfExportIn,
    user: User = Depends(require_student),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    await owned_session(db, user, session_id)
    row = await db.scalar(
        select(CoworkSession)
        .where(CoworkSession.id == session_id, CoworkSession.owner_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFoundError("Cowork session not found")
    version = await db.scalar(
        select(CoworkVersion).where(
            CoworkVersion.id == body.version_id,
            CoworkVersion.session_id == session_id,
        )
    )
    if version is None:
        raise NotFoundError("Cowork version not found")
    if row.current_version_id != body.version_id:
        raise ConflictError(
            "This resume version is stale; reload the current version before export"
        )
    try:
        generated = await run_in_threadpool(generate_resume_pdf, version.text)
    except PdfExportError as exc:
        raise InvalidInputError(str(exc)) from None
    except Exception:
        raise ServiceUnavailableError("Resume PDF export is temporarily unavailable") from None
    revision = version.revision
    # Release the session lock before the response body is streamed.
    await db.rollback()
    filename = f"resume-{session_id.hex[:8]}-r{revision}.pdf"
    return StreamingResponse(
        iter((generated.content,)),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(generated.content)),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
