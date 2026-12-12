"""Verification of Firebase Authentication ID tokens (Google sign-in) with the Admin SDK.

The browser signs in with Google through Firebase and sends the resulting ID token here. Nothing
the browser says about the user is trusted except what is inside a token this module verified:
signature (Google's public keys), expiry, issuer and audience (our Firebase project), a verified
email, the Google provider, and a recent sign-in. The token is used once to establish identity
and is never stored; the application issues its own session afterwards.
"""

import asyncio
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import firebase_admin
from firebase_admin import auth as fb_auth
from firebase_admin import credentials

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, UnauthorizedError

logger = logging.getLogger(__name__)
GOOGLE_PROVIDER = "google.com"
INVALID = "Google sign-in could not be verified. Please try again."
_APP_NAME = "skillradar-google-auth"
_lock = threading.Lock()


@dataclass(frozen=True)
class FirebaseIdentity:
    """What a verified Firebase ID token proves. `email` is lower-cased and verified."""

    uid: str
    email: str
    name: str | None


IdTokenVerifier = Callable[[str], Awaitable[FirebaseIdentity]]


def _app(settings: Settings) -> firebase_admin.App:
    """The Admin SDK app, created on first use (never at import time) for the configured project."""
    with _lock:
        try:
            existing = firebase_admin.get_app(_APP_NAME)
        except ValueError:
            existing = None
        if existing is not None and existing.project_id == settings.FIREBASE_PROJECT_ID:
            return existing
        if existing is not None:
            firebase_admin.delete_app(existing)
        cred = (
            credentials.Certificate(settings.FIREBASE_CREDENTIALS_FILE)
            if settings.FIREBASE_CREDENTIALS_FILE
            else None
        )
        return firebase_admin.initialize_app(
            cred, {"projectId": settings.FIREBASE_PROJECT_ID}, name=_APP_NAME
        )


def _identity_from_claims(claims: dict[str, Any], settings: Settings) -> FirebaseIdentity:
    project = settings.FIREBASE_PROJECT_ID
    # The SDK already checks these; they are repeated so a wrong-project token can never pass
    # because of a library change or a mocked verifier in a test.
    if (
        claims.get("aud") != project
        or claims.get("iss") != f"https://securetoken.google.com/{project}"
    ):
        raise UnauthorizedError(INVALID)
    uid = claims.get("uid") or claims.get("sub")
    email = claims.get("email")
    if not isinstance(uid, str) or not uid or not isinstance(email, str) or not email:
        raise UnauthorizedError(INVALID)
    if claims.get("email_verified") is not True:
        raise UnauthorizedError("Your Google account's email address is not verified.")
    firebase = claims.get("firebase")
    if not isinstance(firebase, dict) or firebase.get("sign_in_provider") != GOOGLE_PROVIDER:
        raise UnauthorizedError(INVALID)
    auth_time = claims.get("auth_time")
    if not isinstance(auth_time, int | float) or (
        time.time() - auth_time > settings.FIREBASE_AUTH_MAX_AGE_SECONDS
    ):
        raise UnauthorizedError("Your Google sign-in has expired. Please sign in again.")
    name = claims.get("name")
    return FirebaseIdentity(
        uid=uid, email=email.strip().lower(), name=name if isinstance(name, str) else None
    )


def verify_id_token_sync(token: str, settings: Settings) -> FirebaseIdentity:
    try:
        claims = fb_auth.verify_id_token(token, app=_app(settings))
    except fb_auth.ExpiredIdTokenError as exc:
        raise UnauthorizedError("Your Google sign-in has expired. Please sign in again.") from exc
    except fb_auth.CertificateFetchError as exc:
        logger.warning("Could not fetch Google signing keys to verify a sign-in")
        raise ServiceUnavailableError("Google sign-in is temporarily unavailable") from exc
    except (fb_auth.InvalidIdTokenError, ValueError) as exc:
        raise UnauthorizedError(INVALID) from exc
    return _identity_from_claims(claims, settings)


def make_verifier(settings: Settings) -> IdTokenVerifier:
    async def verify(token: str) -> FirebaseIdentity:
        # The SDK is synchronous and may fetch certificates over the network.
        return await asyncio.to_thread(verify_id_token_sync, token, settings)

    return verify
