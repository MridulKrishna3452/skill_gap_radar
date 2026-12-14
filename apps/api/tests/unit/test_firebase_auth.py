"""Firebase ID-token verification: what is accepted and what is refused, with the Admin SDK's
network and key handling replaced by a stub."""

import time
from typing import Any

import pytest
from firebase_admin import auth as fb_auth

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, UnauthorizedError
from app.services.auth import firebase

PROJECT = "skillradar-test"


def settings(**kw: Any) -> Settings:
    return Settings(ENV="test", FIREBASE_PROJECT_ID=PROJECT, **kw)


def claims(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "aud": PROJECT,
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "sub": "uid-123",
        "uid": "uid-123",
        "email": "Student@Example.TEST",
        "email_verified": True,
        "name": "Sam Student",
        "auth_time": int(time.time()) - 5,
        "firebase": {"sign_in_provider": "google.com"},
    }
    base.update(over)
    return base


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Any:
    state: dict[str, Any] = {"result": claims()}

    def fake_verify(token: str, app: Any = None, **_: Any) -> dict[str, Any]:
        result = state["result"]
        if isinstance(result, Exception):
            raise result
        return result  # type: ignore[no-any-return]

    monkeypatch.setattr(fb_auth, "verify_id_token", fake_verify)
    monkeypatch.setattr(firebase, "_app", lambda s: None)
    return state


def verify(**kw: Any) -> firebase.FirebaseIdentity:
    return firebase.verify_id_token_sync("a-token", settings(**kw))


def test_accepts_a_valid_google_token_and_lowercases_the_email(stub: Any) -> None:
    identity = verify()
    assert identity.uid == "uid-123"
    assert identity.email == "student@example.test"
    assert identity.name == "Sam Student"


@pytest.mark.parametrize(
    "error", [fb_auth.InvalidIdTokenError("bad"), fb_auth.RevokedIdTokenError("x"), ValueError("x")]
)
def test_invalid_token_is_unauthorized(stub: Any, error: Exception) -> None:
    stub["result"] = error
    with pytest.raises(UnauthorizedError):
        verify()


def test_expired_token_is_unauthorized_with_a_clear_message(stub: Any) -> None:
    stub["result"] = fb_auth.ExpiredIdTokenError("expired", cause=None)
    with pytest.raises(UnauthorizedError, match="expired"):
        verify()


def test_key_fetch_failure_is_a_503_not_a_401(stub: Any) -> None:
    stub["result"] = fb_auth.CertificateFetchError("down", cause=None)
    with pytest.raises(ServiceUnavailableError):
        verify()


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": "another-project"},
        {"iss": "https://securetoken.google.com/another-project"},
        {"email_verified": False},
        {"email_verified": "true"},
        {"email": None},
        {"uid": "", "sub": ""},
        {"firebase": {"sign_in_provider": "password"}},
        {"firebase": {}},
        {"auth_time": int(time.time()) - 3600},
        {"auth_time": None},
    ],
)
def test_wrong_project_unverified_or_stale_claims_are_refused(
    stub: Any, bad: dict[str, Any]
) -> None:
    stub["result"] = claims(**bad)
    with pytest.raises(UnauthorizedError):
        verify()


def test_service_account_file_is_optional() -> None:
    assert settings().FIREBASE_CREDENTIALS_FILE == ""
    assert settings().google_auth_enabled
    assert not Settings(ENV="test", FIREBASE_PROJECT_ID="").google_auth_enabled


def test_real_sdk_rejects_a_garbage_token_with_401_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the real Admin SDK (not a stub) must not look for default credentials.

    A well-formed but bogus token used to raise DefaultCredentialsError, surfacing as a 500.
    """
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    monkeypatch.setattr("google.auth.default", _no_default_credentials)
    with pytest.raises(UnauthorizedError):
        firebase.verify_id_token_sync("a" * 40, settings())


def _no_default_credentials(*_: Any, **__: Any) -> Any:
    from google.auth.exceptions import DefaultCredentialsError

    raise DefaultCredentialsError("no ADC in this environment")


def test_unexpected_sdk_errors_are_a_generic_503(stub: Any) -> None:
    stub["result"] = RuntimeError("secret-internal-detail")
    with pytest.raises(ServiceUnavailableError) as info:
        verify()
    assert "secret-internal-detail" not in str(info.value)
