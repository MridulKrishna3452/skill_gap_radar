"""The learning-resource review workflow, end to end, as the assistant sees it.

Resources reach the assistant only through the admin review workflow: created pending, approved
by an admin, indexed, retrievable. Any edit sends a resource back to review and hides it at once.
The RAG tests change rows directly; this drives the real admin API.
"""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.matching.embeddings import HashingEmbedder
from app.services.rag.indexer import reindex
from app.services.rag.retrieval import retrieve

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]
API = "/api/v1"
EMBEDDER = HashingEmbedder()
QUERY = "Zymurgy fermentation ledger workshop"


async def found_resource_ids(factory: Factory) -> set[str]:
    async with factory() as s:
        hits = await retrieve(s, EMBEDDER, QUERY)
    return {h.source_ref for h in hits if h.source_type == "learning_resource"}


async def patch(api: AsyncClient, admin: Any, path: str, body: dict[str, Any]) -> Any:
    return await api.patch(f"{API}/admin/learning/{path}", headers=admin.headers, json=body)


async def test_a_resource_is_findable_only_while_approved_and_unedited(
    api: AsyncClient, factory: Factory, make_user: Any
) -> None:
    admin = await make_user("admin")
    created = await api.post(
        f"{API}/admin/learning/resources",
        headers=admin.headers,
        json={
            "title": "Zymurgy fermentation ledger workshop",
            "description": "A hands-on workshop about the fermentation ledger.",
            "provider": "Integration fixture",
            "canonical_url": "https://learn.example.test/zymurgy",
            "resource_type": "tutorial",
            "provenance": "Synthetic integration fixture",
            "skill_slugs": ["python"],
        },
    )
    assert created.status_code == 201, created.text
    rid = str(created.json()["id"])
    assert created.json()["review_status"] == "pending"

    # Pending: never indexed, never found.
    await reindex(factory, EMBEDDER)
    assert await found_resource_ids(factory) == set()

    # Approved by an admin, then indexed: the assistant can find it.
    assert (await patch(api, admin, f"resources/{rid}/review", {"status": "approved"})).is_success
    await reindex(factory, EMBEDDER)
    assert await found_resource_ids(factory) == {rid}

    # An edit sends it back to review and hides it immediately, before any reindex runs.
    edit = await patch(api, admin, f"resources/{rid}", {"title": "Zymurgy ledger workshop v2"})
    assert edit.status_code == 200, edit.text
    assert edit.json()["review_status"] == "pending"
    assert await found_resource_ids(factory) == set()

    # Re-approved and reindexed: findable again, now with the edited text.
    assert (await patch(api, admin, f"resources/{rid}/review", {"status": "approved"})).is_success
    await reindex(factory, EMBEDDER)
    assert await found_resource_ids(factory) == {rid}

    # Rejection removes it again, at query time and from the index.
    assert (await patch(api, admin, f"resources/{rid}/review", {"status": "rejected"})).is_success
    assert await found_resource_ids(factory) == set()
    await reindex(factory, EMBEDDER)
    assert await found_resource_ids(factory) == set()


async def test_resource_input_is_validated_and_admin_only(api: AsyncClient, make_user: Any) -> None:
    admin = await make_user("admin")
    student = await make_user("student")
    body = {
        "title": "Plain http link",
        "provider": "Integration fixture",
        "canonical_url": "http://learn.example.test/insecure",
        "resource_type": "tutorial",
        "provenance": "Synthetic integration fixture",
        "skill_slugs": ["python"],
    }
    assert (
        await api.post(f"{API}/admin/learning/resources", headers=admin.headers, json=body)
    ).status_code == 422  # only HTTPS links are accepted
    body["canonical_url"] = "https://learn.example.test/ok"
    as_student = await api.post(
        f"{API}/admin/learning/resources", headers=student.headers, json=body
    )
    assert as_student.status_code == 403  # students cannot add or approve resources
    unauth = await api.post(f"{API}/admin/learning/resources", json=body)
    assert unauth.status_code == 401
