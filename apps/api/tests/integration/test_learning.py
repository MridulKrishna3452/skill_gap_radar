"""End-to-end student gap, roadmap, prerequisites, resources and progress flow."""

import asyncio
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from app.core.config import Settings
from app.models import (
    JobPosting,
    LearningResource,
    LearningRoadmap,
    Resume,
    RoadmapProgressEvent,
    Skill,
    SkillDevelopmentEvidence,
)
from app.services.analytics.demand import refresh_monthly_demand
from tests.integration.test_cowork import _create_session, cowork_fixture  # noqa: F401
from tests.integration.test_pipeline import load, posting
from tests.integration.test_resumes import run_worker, upload
from tests.resumes import student_pdf

pytestmark = pytest.mark.integration
API = "/api/v1"


async def test_role_roadmap_progress_recalculation_and_owner_isolation(
    api: AsyncClient, make_user: Any
) -> None:
    student = await make_user("student")
    other = await make_user("student")
    roles_response = await api.get(f"{API}/roles")
    assert roles_response.status_code == 200
    role = next(row for row in roles_response.json() if row["core_skills"])

    gap = await api.get(f"{API}/gaps/me", params={"role": role["slug"]}, headers=student.headers)
    assert gap.status_code == 200
    assert gap.json()["skills"]
    assert all("explanation" in row for row in gap.json()["skills"])

    req_key = str(uuid.uuid4())
    created = await api.post(
        f"{API}/me/roadmaps",
        json={"role_slug": role["slug"], "request_key": req_key},
        headers=student.headers,
    )
    assert created.status_code == 201, created.text
    roadmap = created.json()
    assert roadmap["milestones"]

    # Idempotent retry with same request_key returns the same roadmap.
    retry = await api.post(
        f"{API}/me/roadmaps",
        json={"role_slug": role["slug"], "request_key": req_key},
        headers=student.headers,
    )
    assert retry.json()["id"] == roadmap["id"]

    first = roadmap["milestones"][0]["items"][0]
    assert first["priority_explanation"]
    assert first["evidence_state"] in {
        "missing",
        "no_recorded_evidence",
        "related",
        "resume_supported",
        "self_declared",
    }

    # Cross-user isolation checks (all personal endpoints return 404 to another user).
    assert (
        await api.get(f"{API}/me/roadmaps/{roadmap['id']}", headers=other.headers)
    ).status_code == 404
    assert (
        await api.get(f"{API}/me/roadmaps/{roadmap['id']}/progress", headers=other.headers)
    ).status_code == 404
    assert (
        await api.post(f"{API}/me/roadmaps/{roadmap['id']}/recalculate", headers=other.headers)
    ).status_code == 404
    assert (
        await api.patch(
            f"{API}/roadmap-items/{first['id']}",
            json={"status": "in_progress"},
            headers=other.headers,
        )
    ).status_code == 404

    started = await api.patch(
        f"{API}/roadmap-items/{first['id']}",
        json={"status": "in_progress"},
        headers=student.headers,
    )
    assert started.status_code == 200
    assert started.json()["milestones"][0]["items"][0]["start_date"] is not None

    patch_key = str(uuid.uuid4())
    updated = await api.patch(
        f"{API}/roadmap-items/{first['id']}",
        json={"status": "completed", "request_key": patch_key},
        headers=student.headers,
    )
    assert updated.status_code == 200, updated.text
    # Invalid transition: completed -> skipped is rejected.
    bad_transition = await api.patch(
        f"{API}/roadmap-items/{first['id']}",
        json={"status": "skipped"},
        headers=student.headers,
    )
    assert bad_transition.status_code == 422

    # Idempotent patch retry creates no duplicate event.
    await api.patch(
        f"{API}/roadmap-items/{first['id']}",
        json={"status": "completed", "request_key": patch_key},
        headers=student.headers,
    )
    progress = await api.get(f"{API}/me/roadmaps/{roadmap['id']}/progress", headers=student.headers)
    assert progress.status_code == 200
    assert len(progress.json()["items"]) == 2
    assert progress.json()["items"][0]["to_status"] == "completed"
    assert progress.json()["items"][0]["skill_name"] == first["skill_name"]
    # The gap report shows the progress without treating it as evidence.
    after = await api.get(f"{API}/gaps/me", params={"role": role["slug"]}, headers=student.headers)
    before_row = next(r for r in gap.json()["skills"] if r["skill_id"] == first["skill_id"])
    after_row = next(r for r in after.json()["skills"] if r["skill_id"] == first["skill_id"])
    assert before_row["learning_status"] is None
    assert after_row["learning_status"] == "completed"
    for unchanged in ("evidence_state", "gap_fraction", "priority_weight"):
        assert after_row[unchanged] == before_row[unchanged]
    # Self-reported completion must NEVER automatically verify/add a skill to inventory.
    assert (await api.get(f"{API}/me/skills", headers=student.headers)).json() == []

    revised = await api.post(
        f"{API}/me/roadmaps/{roadmap['id']}/recalculate", headers=student.headers
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["revision"] == roadmap["revision"] + 1
    assert revised.json()["parent_roadmap_id"] == roadmap["id"]
    assert any(
        item["status"] == "completed"
        for milestone in revised.json()["milestones"]
        for item in milestone["items"]
    )
    # Progress events from revision 1 remain visible on revision 2.
    rev2_progress = await api.get(
        f"{API}/me/roadmaps/{revised.json()['id']}/progress", headers=student.headers
    )
    assert len(rev2_progress.json()["items"]) == 2

    added_skill = await api.post(
        f"{API}/me/skills",
        json={"skill": first["skill_slug"], "proficiency": 3},
        headers=student.headers,
    )
    assert added_skill.status_code == 201, added_skill.text
    # Adding a skill marks the active roadmap stale.
    stale_view = await api.get(f"{API}/me/roadmaps/{revised.json()['id']}", headers=student.headers)
    assert stale_view.json()["is_stale"] is True

    refreshed_gap = await api.get(
        f"{API}/gaps/me", params={"role": role["slug"]}, headers=student.headers
    )
    assert any(
        row["slug"] == first["skill_slug"] and row["evidence_state"] == "self_declared"
        for row in refreshed_gap.json()["skills"]
    )
    latest = await api.post(
        f"{API}/me/roadmaps/{revised.json()['id']}/recalculate", headers=student.headers
    )
    assert latest.status_code == 200, latest.text
    assert latest.json()["revision"] == revised.json()["revision"] + 1
    assert latest.json()["is_stale"] is False
    assert first["skill_name"] in latest.json()["changes"]["newly_supported"]
    assert any(
        item["skill_name"] == first["skill_name"] and item["status"] == "completed"
        for milestone in latest.json()["milestones"]
        for item in milestone["items"]
    )
    # GET on latest revision retains changes summary.
    latest_get = await api.get(f"{API}/me/roadmaps/{latest.json()['id']}", headers=student.headers)
    assert latest_get.json()["changes"] is not None
    assert first["skill_name"] in latest_get.json()["changes"]["newly_supported"]

    # Skill development history recorded the added skill.
    history = await api.get(f"{API}/me/skill-development", headers=student.headers)
    assert history.status_code == 200
    assert any(row["evidence_state"] == "self_declared" for row in history.json()["items"])


async def test_priorities_change_when_market_demand_changes(
    api: AsyncClient, factory: async_sessionmaker[AsyncSession], make_user: Any
) -> None:
    student = await make_user("student")
    before = await api.get(
        f"{API}/gaps/me", params={"role": "backend-developer"}, headers=student.headers
    )
    assert before.status_code == 200
    assert before.json()["low_sample"] is True
    assert before.json()["skills"] == []

    # Load 30 real non-synthetic Backend Developer postings so demand meets the threshold.
    batch = [
        posting(
            9000 + i,
            "Required: Python and FastAPI." if i < 25 else "Required: Python and Docker.",
            "Backend Developer",
        )
        for i in range(30)
    ]
    await load(factory, batch, key="demand-change-test")
    async with factory() as session:
        await refresh_monthly_demand(session)
        await session.commit()

    after = await api.get(
        f"{API}/gaps/me", params={"role": "backend-developer"}, headers=student.headers
    )
    assert after.status_code == 200
    assert after.json()["low_sample"] is False
    by_slug = {row["slug"]: row for row in after.json()["skills"]}
    assert by_slug["python"]["priority_weight"] > by_slug["fastapi"]["priority_weight"]
    assert by_slug["fastapi"]["priority_weight"] > by_slug["docker"]["priority_weight"]


async def test_job_roadmap_auto_extracts_and_uses_resume_evidence(
    api: AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    make_user: Any,
    test_settings: Settings,
) -> None:
    student = await make_user("student")
    await load(
        factory,
        [posting(8801, "Python and SQL required; Docker preferred", "Backend Developer")],
        key="learning-job",
    )
    async with factory() as session:
        job = await session.scalar(select(JobPosting).where(JobPosting.external_id == "t8801"))
        assert job is not None
        job_id = job.id

    gap = await api.get(f"{API}/gaps/me", params={"job_id": job_id}, headers=student.headers)
    assert gap.status_code == 200
    assert {row["importance"] for row in gap.json()["skills"]} <= {
        "required",
        "nice_to_have",
        "unspecified",
    }
    created = await api.post(f"{API}/me/roadmaps", json={"job_id": job_id}, headers=student.headers)
    assert created.status_code == 201, created.text
    assert created.json()["target_type"] == "job"
    assert created.json()["target"]["id"] == job_id

    # Uploading and parsing a resume records skill evidence and marks the roadmap stale.
    uploaded = await upload(api, student.headers, student_pdf())
    assert uploaded.status_code == 202
    await run_worker(factory, test_settings, uploaded.json()["resume"]["id"])
    async with factory() as session:
        stored_roadmap = await session.get(LearningRoadmap, uuid.UUID(created.json()["id"]))
        assert stored_roadmap is not None and stored_roadmap.is_stale is True

    recalculated = await api.post(
        f"{API}/me/roadmaps/{created.json()['id']}/recalculate", headers=student.headers
    )
    assert recalculated.status_code == 200
    assert recalculated.json()["resume_id"] == uploaded.json()["resume"]["id"]
    assert "Python" in recalculated.json()["changes"]["newly_supported"]


async def test_admin_prerequisites_ordering_exclusion_and_resources(
    api: AsyncClient, factory: async_sessionmaker[AsyncSession], make_user: Any
) -> None:
    admin = await make_user("admin")
    student = await make_user("student")

    # Seed non-synthetic postings for co-occurrence candidate inspection.
    await load(
        factory,
        [posting(9500 + i, "Python and SQL required", "Data Engineer") for i in range(5)],
        key="cooccur-test",
    )
    cooccur = await api.get(
        f"{API}/admin/learning/prerequisites/cooccurrence-candidates",
        params={"min_postings": 5},
        headers=admin.headers,
    )
    assert cooccur.status_code == 200
    assert cooccur.json()["items"]
    assert all(row["direction_determined"] is False for row in cooccur.json()["items"])

    # Create three edges: one approved (git -> python), one pending (docker -> sql), one rejected.
    approved_edge = await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={
            "prerequisite_skill": "git",
            "target_skill": "python",
            "source": "curated",
            "rationale": "Synthetic test edge.",
        },
    )
    assert approved_edge.status_code == 201, approved_edge.text
    # Duplicate edge is rejected with 409.
    dup_edge = await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={"prerequisite_skill": "git", "target_skill": "python", "source": "curated"},
    )
    assert dup_edge.status_code == 409

    assert (
        await api.patch(
            f"{API}/admin/learning/prerequisites/{approved_edge.json()['id']}/review",
            headers=admin.headers,
            json={"status": "approved"},
        )
    ).json()["review_status"] == "approved"

    # Reverse edge causes cycle -> 409.
    reverse = await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={"prerequisite_skill": "python", "target_skill": "git", "source": "curated"},
    )
    assert (
        await api.patch(
            f"{API}/admin/learning/prerequisites/{reverse.json()['id']}/review",
            headers=admin.headers,
            json={"status": "approved"},
        )
    ).status_code == 409

    # Pending edge (kubernetes -> python) and rejected edge (terraform -> python) must NOT apply.
    await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={"prerequisite_skill": "kubernetes", "target_skill": "python", "source": "curated"},
    )
    rejected_edge = await api.post(
        f"{API}/admin/learning/prerequisites",
        headers=admin.headers,
        json={"prerequisite_skill": "terraform", "target_skill": "python", "source": "curated"},
    )
    await api.patch(
        f"{API}/admin/learning/prerequisites/{rejected_edge.json()['id']}/review",
        headers=admin.headers,
        json={"status": "rejected"},
    )

    # Create two resources: one approved, one pending. Only approved appears and contributes hours.
    res_ok = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json={
            "title": "Synthetic Git guide",
            "provider": "Integration fixture",
            "canonical_url": "https://learn.example.test/git",
            "resource_type": "tutorial",
            "difficulty": "beginner",
            "estimated_hours": 2.5,
            "pricing_status": "free",
            "description": "Test-only resource; not an external recommendation.",
            "provenance": "Synthetic integration fixture",
            "skill_slugs": ["git"],
        },
    )
    assert res_ok.status_code == 201, res_ok.text
    res_pending = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json={
            "title": "Unapproved Git guide",
            "provider": "Integration fixture",
            "canonical_url": "https://learn.example.test/git-pending",
            "resource_type": "tutorial",
            "provenance": "Synthetic integration fixture",
            "skill_slugs": ["git"],
        },
    )
    assert res_pending.status_code == 201
    await api.patch(
        f"{API}/admin/learning/resources/{res_ok.json()['id']}/review",
        headers=admin.headers,
        json={"status": "approved", "rationale": "Synthetic test approval."},
    )
    visible = await api.get(f"{API}/learning/resources?skill=git", headers=student.headers)
    assert [row["id"] for row in visible.json()] == [res_ok.json()["id"]]

    # Job asking only for Python should pull in approved prerequisite Git before Python,
    # exclude pending/rejected prerequisites, and include estimated_hours from approved resource.
    await load(factory, [posting(9901, "Python required", "Backend Developer")], key="prereq-job")
    async with factory() as session:
        git_skill = await session.scalar(select(Skill).where(Skill.slug == "git"))
        job = await session.scalar(select(JobPosting).where(JobPosting.external_id == "t9901"))
        assert git_skill is not None and job is not None
        job_id = job.id

    roadmap = (
        await api.post(f"{API}/me/roadmaps", json={"job_id": job_id}, headers=student.headers)
    ).json()
    ordered_slugs = [
        item["skill_slug"] for milestone in roadmap["milestones"] for item in milestone["items"]
    ]
    assert ordered_slugs == ["git", "python"]
    git_item = roadmap["milestones"][0]["items"][0]
    assert float(git_item["estimated_hours"]) == 2.5
    assert [r["id"] for r in git_item["resources"]] == [res_ok.json()["id"]]

    # Updating an approved resource with a duplicate URL returns 409, and valid edit resets review.
    dup_edit = await api.patch(
        f"{API}/admin/learning/resources/{res_pending.json()['id']}",
        headers=admin.headers,
        json={"canonical_url": "https://learn.example.test/git"},
    )
    assert dup_edit.status_code == 409
    edited = await api.patch(
        f"{API}/admin/learning/resources/{res_ok.json()['id']}",
        headers=admin.headers,
        json={"title": "Updated Git guide"},
    )
    assert edited.status_code == 200
    assert edited.json()["review_status"] == "pending"
    assert edited.json()["is_active"] is False


async def _create_resource(api: AsyncClient, admin: Any, slug: str, url: str, **extra: Any) -> Any:
    response = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json={
            "title": f"Synthetic {slug} guide",
            "provider": "Integration fixture",
            "canonical_url": url,
            "resource_type": "tutorial",
            "provenance": "Synthetic integration fixture",
            "skill_slugs": [slug],
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _review(api: AsyncClient, admin: Any, resource_id: int, status: str) -> None:
    response = await api.patch(
        f"{API}/admin/learning/resources/{resource_id}/review",
        headers=admin.headers,
        json={"status": status},
    )
    assert response.status_code == 200, response.text


def _items(roadmap: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for milestone in roadmap["milestones"] for item in milestone["items"]]


async def _job_id(factory: async_sessionmaker[AsyncSession], external_id: str) -> int:
    async with factory() as session:
        job_id = await session.scalar(
            select(JobPosting.id).where(JobPosting.external_id == external_id)
        )
        assert job_id is not None
        return job_id


async def test_withdrawn_resources_are_hidden_and_invalid_edits_are_rejected(
    api: AsyncClient, factory: async_sessionmaker[AsyncSession], make_user: Any
) -> None:
    admin = await make_user("admin")
    student = await make_user("student")
    await load(factory, [posting(7001, "Python required", "Backend Developer")], key="withdrawn")
    advanced = await _create_resource(
        api, admin, "python", "https://learn.example.test/a", difficulty="advanced"
    )
    beginner = await _create_resource(
        api, admin, "python", "https://learn.example.test/b", difficulty="beginner"
    )
    middle = await _create_resource(
        api, admin, "python", "https://learn.example.test/c", difficulty="intermediate"
    )
    for row in (advanced, beginner, middle):
        await _review(api, admin, row["id"], "approved")

    job_id = await _job_id(factory, "t7001")
    gap = await api.get(f"{API}/gaps/me", params={"job_id": job_id}, headers=student.headers)
    assert gap.json()["skills"][0]["reviewed_resource_count"] == 3
    roadmap = (
        await api.post(f"{API}/me/roadmaps", json={"job_id": job_id}, headers=student.headers)
    ).json()
    assert [r["difficulty"] for r in _items(roadmap)[0]["resources"]] == [
        "beginner",
        "intermediate",
        "advanced",
    ]

    # Disabled, rejected and edited-but-unreviewed links must all disappear from the old roadmap.
    await _review(api, admin, advanced["id"], "disabled")
    await _review(api, admin, middle["id"], "rejected")
    edit = await api.patch(
        f"{API}/admin/learning/resources/{beginner['id']}",
        headers=admin.headers,
        json={"canonical_url": "https://learn.example.test/changed"},
    )
    assert edit.status_code == 200, edit.text
    view = await api.get(f"{API}/me/roadmaps/{roadmap['id']}", headers=student.headers)
    assert _items(view.json())[0]["resources"] == []

    for bad in (
        {"title": None},
        {"pricing_status": "paid"},
    ):
        response = await api.patch(
            f"{API}/admin/learning/resources/{beginner['id']}", headers=admin.headers, json=bad
        )
        assert response.status_code == 422, (bad, response.text)
    listing = await api.get(f"{API}/admin/learning/resources?limit=2", headers=admin.headers)
    assert listing.json()["total"] == 3 and len(listing.json()["items"]) == 2


async def test_changing_target_and_returning_keeps_completed_work(
    api: AsyncClient, factory: async_sessionmaker[AsyncSession], make_user: Any
) -> None:
    student = await make_user("student")
    await load(
        factory,
        [
            posting(7101, "Python required", "Backend Developer"),
            posting(7102, "Docker required", "DevOps Engineer"),
        ],
        key="retarget",
    )
    python_job = await _job_id(factory, "t7101")
    docker_job = await _job_id(factory, "t7102")
    first = (
        await api.post(f"{API}/me/roadmaps", json={"job_id": python_job}, headers=student.headers)
    ).json()
    done = await api.patch(
        f"{API}/roadmap-items/{_items(first)[0]['id']}",
        json={"status": "completed", "target_date": "2027-01-15"},
        headers=student.headers,
    )
    assert done.json()["overall_progress"] == 1.0
    assert done.json()["milestones"][0]["target_date"] == "2027-01-15"

    moved = await api.post(
        f"{API}/me/roadmaps/{first['id']}/recalculate",
        json={"job_id": docker_job},
        headers=student.headers,
    )
    assert moved.status_code == 200, moved.text
    by_name = {item["skill_slug"]: item for item in _items(moved.json())}
    assert by_name["docker"]["change"] == "new"
    assert by_name["python"]["change"] == "no_longer_required"
    assert by_name["python"]["status"] == "completed"
    # History is read-only: neither the old revision nor the retained item can be edited.
    for item_id in (_items(first)[0]["id"], by_name["python"]["id"]):
        assert (
            await api.patch(
                f"{API}/roadmap-items/{item_id}",
                json={"status": "in_progress"},
                headers=student.headers,
            )
        ).status_code == 409
    assert (
        await api.post(f"{API}/me/roadmaps/{first['id']}/recalculate", headers=student.headers)
    ).status_code == 409

    # Planning the first target again (POST, not recalculate) keeps its completed item.
    again = await api.post(
        f"{API}/me/roadmaps", json={"job_id": python_job}, headers=student.headers
    )
    assert again.status_code == 201, again.text
    assert again.json()["revision"] == 2
    assert _items(again.json())[0]["status"] == "completed"
    history = await api.get(
        f"{API}/me/roadmaps/{again.json()['id']}/progress", headers=student.headers
    )
    assert [event["to_status"] for event in history.json()["items"]] == ["completed"]

    page = await api.get(
        f"{API}/me/roadmaps", params={"status": "active", "limit": 1}, headers=student.headers
    )
    assert page.json()["total"] == 2 and len(page.json()["items"]) == 1


async def test_concurrent_retries_create_one_roadmap_and_account_deletion_removes_it(
    api: AsyncClient, factory: async_sessionmaker[AsyncSession], make_user: Any
) -> None:
    admin = await make_user("admin")
    student = await make_user("student")
    await load(factory, [posting(7201, "Python required", "Backend Developer")], key="retry")
    resource = await _create_resource(api, admin, "python", "https://learn.example.test/retry")
    await _review(api, admin, resource["id"], "approved")
    body = {"job_id": await _job_id(factory, "t7201"), "request_key": str(uuid.uuid4())}

    responses = await asyncio.gather(
        *(api.post(f"{API}/me/roadmaps", json=body, headers=student.headers) for _ in range(4))
    )
    assert {r.status_code for r in responses} == {201}, [r.text for r in responses]
    assert len({r.json()["id"] for r in responses}) == 1
    item_id = _items(responses[0].json())[0]["id"]
    await api.patch(
        f"{API}/roadmap-items/{item_id}", json={"status": "completed"}, headers=student.headers
    )
    await api.post(
        f"{API}/me/skills", json={"skill": "python", "proficiency": 2}, headers=student.headers
    )

    deleted = await api.request(
        "DELETE", f"{API}/me", json={"password": student.password}, headers=student.headers
    )
    assert deleted.status_code == 204, deleted.text
    async with factory() as session:
        for model in (LearningRoadmap, RoadmapProgressEvent, SkillDevelopmentEvidence):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
        # The shared catalog survives.
        assert await session.scalar(select(func.count()).select_from(LearningResource)) == 1


async def test_invalid_targets_ids_and_thin_data(api: AsyncClient, make_user: Any) -> None:
    student = await make_user("student")
    headers = student.headers
    missing = "00000000-0000-4000-8000-000000000000"
    cases: list[tuple[str, str, dict[str, Any] | None, int]] = [
        ("POST", "/me/roadmaps", {}, 422),
        ("POST", "/me/roadmaps", {"role_slug": "ai-engineer", "job_id": 1}, 422),
        ("POST", "/me/roadmaps", {"role_slug": "no-such-role"}, 404),
        ("POST", "/me/roadmaps", {"job_id": 999999}, 404),
        ("POST", "/me/roadmaps", {"role_slug": "ai-engineer", "resume_id": missing}, 404),
        # No core skill list and no demand sample: refuse rather than build an empty plan.
        ("POST", "/me/roadmaps", {"role_slug": "backend-developer"}, 409),
        ("GET", f"/me/roadmaps/{missing}", None, 404),
        ("GET", "/me/roadmaps/not-a-uuid", None, 422),
        ("PATCH", f"/roadmap-items/{missing}", {"status": "completed"}, 404),
        ("PATCH", f"/roadmap-items/{missing}", {}, 422),
        ("PATCH", f"/roadmap-items/{missing}", {"status": "mastered"}, 422),
        ("GET", "/gaps/me?role=ai-engineer&job_id=1", None, 422),
        ("GET", "/gaps/me", None, 422),
        ("GET", "/learning/resources?skill=no-such-skill", None, 404),
        ("GET", "/admin/learning/resources", None, 403),
    ]
    for method, path, body, expected in cases:
        response = await api.request(method, f"{API}{path}", json=body, headers=headers)
        assert response.status_code == expected, (method, path, body, response.text)


async def test_cowork_comparison_is_reused_and_recorded_without_resume_text(
    api: AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    cowork_fixture: Any,  # noqa: F811
) -> None:
    from app.services.cowork import compare_session

    student, resume_id, _, posting_id = cowork_fixture
    created = await _create_session(api, student, resume_id, posting_id)
    session_id = created.json()["id"]
    await compare_session(factory, uuid.UUID(session_id))

    gap = await api.get(f"{API}/gaps/me", params={"job_id": posting_id}, headers=student.headers)
    assert gap.status_code == 200, gap.text
    assert gap.json()["cowork_session_id"] == session_id
    by_slug = {row["slug"]: row for row in gap.json()["skills"]}
    assert by_slug["python"]["evidence_state"] == "supported"
    assert "cowork_resume_comparison" in by_slug["python"]["evidence_sources"]

    history = await api.get(f"{API}/me/skill-development", headers=student.headers)
    cowork_rows = [r for r in history.json()["items"] if r["source_type"] == "cowork"]
    assert cowork_rows
    assert {r["cowork_session_id"] for r in cowork_rows} == {session_id}
    assert len({r["skill_id"] for r in cowork_rows}) == len(cowork_rows)

    roadmap = await api.post(
        f"{API}/me/roadmaps", json={"job_id": posting_id}, headers=student.headers
    )
    assert roadmap.status_code == 201, roadmap.text
    assert roadmap.json()["cowork_session_id"] == session_id
    async with factory() as session:
        resume = await session.get(Resume, uuid.UUID(resume_id), options=[undefer(Resume.text)])
        assert resume is not None and resume.text
        lines = [line.strip() for line in resume.text.splitlines() if len(line.strip()) > 25]
    exposed = gap.text + roadmap.text + history.text
    assert lines and not [line for line in lines if line in exposed]
