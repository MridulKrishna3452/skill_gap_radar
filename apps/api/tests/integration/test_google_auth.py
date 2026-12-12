"""Google sign-in through Firebase: sign-up, sign-in, linking, refusals and regressions.

The Firebase verifier is replaced by a fake that maps test tokens to verified identities; the
real verifier's checks are covered in tests/unit/test_firebase_auth.py.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.auth import get_id_token_verifier
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.models import AuditLog, RefreshToken, User
from app.models.users import UNUSABLE_PASSWORD
from app.services.auth.firebase import FirebaseIdentity
from tests.integration.conftest import Account, RecordingQueue

pytestmark = pytest.mark.integration
Factory = async_sessionmaker[AsyncSession]
A = "/api/v1"
TOKEN_A = "token-for-alice-" + "x" * 20
TOKEN_B = "token-for-bob-" + "x" * 20
IDENTITIES = {
    TOKEN_A: FirebaseIdentity("uid-alice", "alice@example.test", "Alice"),
    TOKEN_B: FirebaseIdentity("uid-bob", "bob@example.test", "Bob"),
}


async def fake_verify(token: str) -> FirebaseIdentity:
    if token not in IDENTITIES:
        raise UnauthorizedError("Google sign-in could not be verified. Please try again.")
    return IDENTITIES[token]


@pytest.fixture
async def gapi(
    factory: Factory, test_settings: Settings, queue: RecordingQueue
) -> AsyncIterator[AsyncClient]:
    from app.main import create_app

    app = create_app(test_settings.model_copy(update={"FIREBASE_PROJECT_ID": "skillradar-test"}))
    app.dependency_overrides[get_id_token_verifier] = lambda: fake_verify
    async with app.router.lifespan_context(app):
        app.state.task_queue = queue
        await app.state.redis.flushdb()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
            yield client


async def google(api: AsyncClient, token: str = TOKEN_A) -> Any:
    return await api.post(f"{A}/auth/google", json={"id_token": token})


async def users(factory: Factory) -> list[User]:
    async with factory() as s:
        return list((await s.scalars(select(User).order_by(User.created_at))).all())


async def actions(factory: Factory) -> list[str]:
    async with factory() as s:
        return list((await s.scalars(select(AuditLog.action).order_by(AuditLog.id))).all())


def bearer(r: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_google_sign_up_creates_a_student_and_a_normal_session(
    gapi: AsyncClient, factory: Factory
) -> None:
    r = await google(gapi)
    assert r.status_code == 200, r.text
    assert r.json()["token_type"] == "bearer"
    assert "sr_refresh" in r.cookies
    me = await gapi.get(f"{A}/me", headers=bearer(r))
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "alice@example.test"
    assert body["role"] == "student"
    assert body["google_linked"] is True
    assert body["has_password"] is False
    (user,) = await users(factory)
    assert user.firebase_uid == "uid-alice"
    assert user.password_hash == UNUSABLE_PASSWORD
    assert await actions(factory) == ["auth.google_signup"]


async def test_google_sign_in_again_reuses_the_account(gapi: AsyncClient, factory: Factory) -> None:
    await google(gapi)
    r = await google(gapi)
    assert r.status_code == 200
    assert len(await users(factory)) == 1
    assert await actions(factory) == ["auth.google_signup", "auth.google_login"]
    assert (await users(factory))[0].last_login_at is not None


async def test_refresh_and_logout_use_the_existing_session_mechanism(gapi: AsyncClient) -> None:
    first = await google(gapi)
    headers = {"Origin": "http://localhost:3000"}
    refreshed = await gapi.post(f"{A}/auth/refresh", headers=headers)
    assert refreshed.status_code == 200
    assert (await gapi.get(f"{A}/me", headers=bearer(refreshed))).status_code == 200
    assert (await gapi.post(f"{A}/auth/logout", headers=headers)).status_code == 204
    assert (await gapi.post(f"{A}/auth/refresh", headers=headers)).status_code == 401
    assert first.json()["access_token"] != refreshed.json()["access_token"]


async def test_google_user_never_becomes_admin_and_role_cannot_be_requested(
    gapi: AsyncClient, factory: Factory
) -> None:
    r = await gapi.post(
        f"{A}/auth/google", json={"id_token": TOKEN_A, "role": "admin", "is_admin": True}
    )
    assert r.status_code == 422  # unknown fields are refused, not ignored
    r = await google(gapi)
    assert r.status_code == 200
    assert (await users(factory))[0].role == "student"
    admin = await gapi.get(f"{A}/admin/users", headers=bearer(r))
    assert admin.status_code == 403


async def test_existing_password_account_is_not_silently_linked(
    gapi: AsyncClient, factory: Factory, make_user: Callable[..., Awaitable[Account]]
) -> None:
    await make_user(email="alice@example.test")
    r = await google(gapi)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "account_exists"
    assert "sr_refresh" not in r.cookies
    (user,) = await users(factory)  # no duplicate account, nothing attached
    assert user.firebase_uid is None
    assert await actions(factory) == ["auth.google_rejected"]


async def test_linking_needs_the_signed_in_owner_and_a_matching_email(
    gapi: AsyncClient, factory: Factory, make_user: Callable[..., Awaitable[Account]]
) -> None:
    alice = await make_user(email="alice@example.test")
    assert (await gapi.post(f"{A}/auth/google/link", json={"id_token": TOKEN_A})).status_code == 401
    wrong = await gapi.post(
        f"{A}/auth/google/link", json={"id_token": TOKEN_B}, headers=alice.headers
    )
    assert wrong.status_code == 409
    assert wrong.json()["error"]["code"] == "google_email_mismatch"
    ok = await gapi.post(f"{A}/auth/google/link", json={"id_token": TOKEN_A}, headers=alice.headers)
    assert ok.status_code == 204
    assert (await users(factory))[0].firebase_uid == "uid-alice"
    again = await gapi.post(
        f"{A}/auth/google/link", json={"id_token": TOKEN_A}, headers=alice.headers
    )
    assert again.status_code == 204  # idempotent
    # Now Google works for that account, and the password still works.
    g = await google(gapi)
    assert g.status_code == 200
    pw = await gapi.post(f"{A}/auth/login", json={"email": alice.email, "password": alice.password})
    assert pw.status_code == 200
    assert "auth.google_link" in await actions(factory)
    assert len(await users(factory)) == 1


async def test_linked_account_keeps_its_role(
    gapi: AsyncClient, make_user: Callable[..., Awaitable[Account]]
) -> None:
    faculty = await make_user(role="faculty", email="alice@example.test")
    await gapi.post(f"{A}/auth/google/link", json={"id_token": TOKEN_A}, headers=faculty.headers)
    g = await google(gapi)
    me = await gapi.get(f"{A}/me", headers=bearer(g))
    assert me.json()["role"] == "faculty"


async def test_a_google_identity_cannot_be_linked_twice(
    gapi: AsyncClient, factory: Factory, make_user: Callable[..., Awaitable[Account]]
) -> None:
    await google(gapi)  # alice signs up with Google
    other = await make_user(email="bob@example.test")
    IDENTITIES["token-alice-as-bob-" + "x" * 10] = FirebaseIdentity(
        "uid-alice", "bob@example.test", None
    )
    r = await gapi.post(
        f"{A}/auth/google/link",
        json={"id_token": "token-alice-as-bob-" + "x" * 10},
        headers=other.headers,
    )
    try:
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "google_identity_in_use"
    finally:
        IDENTITIES.pop("token-alice-as-bob-" + "x" * 10)


async def test_a_different_google_account_for_a_linked_email_is_refused(
    gapi: AsyncClient, factory: Factory
) -> None:
    await google(gapi)
    IDENTITIES["token-new-alice-" + "x" * 10] = FirebaseIdentity(
        "uid-alice-2", "alice@example.test", None
    )
    try:
        r = await google(gapi, "token-new-alice-" + "x" * 10)
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "google_identity_mismatch"
        assert len(await users(factory)) == 1
    finally:
        IDENTITIES.pop("token-new-alice-" + "x" * 10)


async def test_disabled_accounts_cannot_sign_in_with_google(
    gapi: AsyncClient, factory: Factory
) -> None:
    await google(gapi)
    async with factory() as s:
        await s.execute(update(User).values(is_active=False))
        await s.commit()
    r = await google(gapi)
    assert r.status_code == 401
    assert "sr_refresh" not in r.cookies
    assert (await actions(factory))[-1] == "auth.google_rejected"


async def test_locked_accounts_cannot_sign_in_with_google(
    gapi: AsyncClient, factory: Factory
) -> None:
    await google(gapi)
    async with factory() as s:
        await s.execute(update(User).values(locked_until=datetime.now(tz=UTC) + timedelta(hours=1)))
        await s.commit()
    assert (await google(gapi)).status_code == 401


async def test_disabled_account_blocks_refresh_of_a_google_session(
    gapi: AsyncClient, factory: Factory
) -> None:
    await google(gapi)
    async with factory() as s:
        await s.execute(update(User).values(is_active=False))
        await s.commit()
    r = await gapi.post(f"{A}/auth/refresh", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 401


async def test_invalid_token_is_refused_and_creates_nothing(
    gapi: AsyncClient, factory: Factory
) -> None:
    r = await google(gapi, "not-a-real-token-" + "x" * 20)
    assert r.status_code == 401
    assert await users(factory) == []
    assert (await gapi.post(f"{A}/auth/google", json={"id_token": "short"})).status_code == 422


async def test_registration_closed_blocks_google_sign_up(
    factory: Factory, test_settings: Settings, queue: RecordingQueue
) -> None:
    from app.main import create_app

    app = create_app(
        test_settings.model_copy(
            update={"FIREBASE_PROJECT_ID": "skillradar-test", "ALLOW_REGISTRATION": False}
        )
    )
    app.dependency_overrides[get_id_token_verifier] = lambda: fake_verify
    async with app.router.lifespan_context(app):
        await app.state.redis.flushdb()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
            assert (await google(c)).status_code == 403
    assert await users(factory) == []


async def test_not_configured_returns_503_and_other_auth_is_unaffected(
    api: AsyncClient, make_user: Callable[..., Awaitable[Account]]
) -> None:
    r = await api.post(f"{A}/auth/google", json={"id_token": TOKEN_A})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "google_disabled"
    user = await make_user()
    login = await api.post(f"{A}/auth/login", json={"email": user.email, "password": user.password})
    assert login.status_code == 200


async def test_password_login_refresh_and_reuse_detection_are_unchanged(
    gapi: AsyncClient, factory: Factory
) -> None:
    password = "a long and unguessable passphrase"
    assert (
        await gapi.post(
            f"{A}/auth/register", json={"email": "pw@example.test", "password": password}
        )
    ).status_code == 201
    login = await gapi.post(
        f"{A}/auth/login", json={"email": "pw@example.test", "password": password}
    )
    assert login.status_code == 200
    stolen = gapi.cookies.get("sr_refresh", path=f"{A}/auth")
    assert (await gapi.post(f"{A}/auth/refresh")).status_code == 200
    gapi.cookies.clear()
    gapi.cookies.set("sr_refresh", stolen)
    assert (await gapi.post(f"{A}/auth/refresh")).status_code == 401  # reuse of a rotated token
    async with factory() as s:
        rows = (await s.scalars(select(RefreshToken))).all()
        assert all(row.revoked_at is not None for row in rows)
    me = await gapi.get(f"{A}/me", headers=bearer(login))
    assert me.json()["has_password"] is True
    assert me.json()["google_linked"] is False


async def test_google_only_account_cannot_use_password_login(
    gapi: AsyncClient,
) -> None:
    await google(gapi)
    r = await gapi.post(
        f"{A}/auth/login", json={"email": "alice@example.test", "password": UNUSABLE_PASSWORD}
    )
    assert r.status_code == 401


async def test_audit_entries_hold_no_tokens_or_emails(
    gapi: AsyncClient, factory: Factory, make_user: Callable[..., Awaitable[Account]]
) -> None:
    await google(gapi)
    await google(gapi, TOKEN_B)
    await make_user(email="carol@example.test")
    async with factory() as s:
        rows = (await s.scalars(select(AuditLog))).all()
    text = " ".join(f"{r.action} {r.details} {r.target_id}" for r in rows)
    assert "token-for" not in text
    assert "@" not in text


async def test_deleting_a_google_only_account_needs_a_matching_google_sign_in(
    gapi: AsyncClient, factory: Factory
) -> None:
    r = await google(gapi)
    h = bearer(r)
    assert (await gapi.request("DELETE", f"{A}/me", json={}, headers=h)).status_code == 422
    assert (
        await gapi.request("DELETE", f"{A}/me", json={"password": "anything-at-all"}, headers=h)
    ).status_code == 403  # no password exists to match
    assert (
        await gapi.request("DELETE", f"{A}/me", json={"id_token": TOKEN_B}, headers=h)
    ).status_code == 403
    assert (
        await gapi.request("DELETE", f"{A}/me", json={"id_token": TOKEN_A}, headers=h)
    ).status_code == 204
    assert await users(factory) == []
