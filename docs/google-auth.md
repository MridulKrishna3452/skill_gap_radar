# Google sign-in (Firebase Authentication)

Google sign-in is an additional way to get a normal Skill Gap Radar session. Email and password
sign-in is unchanged. Firebase only proves who the person is; the API decides everything else.

## How it works

1. The browser signs in with Google through Firebase (pop-up on desktop, redirect on phones).
2. The browser sends the resulting **Firebase ID token** to `POST /api/v1/auth/google`.
3. The API verifies it with the Firebase Admin SDK: signature, expiry, issuer and audience (our
   project), a **verified email**, the `google.com` provider and a sign-in no older than
   `FIREBASE_AUTH_MAX_AGE_SECONDS` (default 300).
4. The API matches the token's Firebase uid to a user, or creates one, and issues the **usual**
   access token and refresh cookie. The Firebase token is used once and never stored; the
   browser signs out of Firebase straight after. Refresh, logout, roles, lockout and rate limits
   are the existing ones.

The request carries only `id_token`. Email, uid and role are read from the verified token and the
database, never from the request body (unknown fields are rejected).

### Accounts

| Situation | Result |
|---|---|
| New Google user | A **student** account (never faculty or admin), no password, `firebase_uid` set. Refused with 403 if `ALLOW_REGISTRATION=false`. |
| Returning Google user | Signed in by uid. Their role is whatever it is in the database. |
| Email already has a password account, not linked | **409 `account_exists`**. Nothing is attached and no second account is created. |
| Email belongs to an account linked to a different Google account | 409 `google_identity_mismatch`. |
| Disabled or locked account | 401, no session. Recorded as `auth.google_rejected`. |
| Unverified Google email, wrong project, non-Google provider, stale sign-in | 401. |

**Linking an existing password account.** The owner signs in with their password, then chooses
"Link your Google account" in the page footer (`POST /api/v1/auth/google/link`). The Google
account's verified email must equal the account's email, and the Google identity must not be
linked elsewhere. That is the only way an existing account gains Google sign-in. There is no
unlink endpoint yet.

Accounts created with Google have no password (`has_password: false`). Deleting one needs a fresh
Google sign-in instead of a password. Setting a password for them is not built.

Audit events: `auth.google_signup`, `auth.google_login`, `auth.google_link`,
`auth.google_rejected`. They hold ids and a reason, never tokens or email addresses.

## Firebase project setup

1. In the [Firebase console](https://console.firebase.google.com/) create a project (or use an
   existing one). Analytics is not needed.
2. **Build > Authentication > Get started > Sign-in method > Google > Enable.** Choose a support
   email and save.
3. **Project settings > General > Your apps > Add app > Web (`</>`).** Register it and copy the
   config values into the web variables below. They are public by design.
4. **Authentication > Settings > Authorized domains.** `localhost` is there by default. Add each
   host that serves the web app (for example `app.example.com`). Pop-up and redirect sign-in fail
   with `auth/unauthorized-domain` on any host not listed. `127.0.0.1` is a different host from
   `localhost`: add it only if you browse that way.
5. Nothing else is needed on the API side: verifying ID tokens needs only the project id. A
   service-account key is **not** required. If you ever need one, store it outside the repository,
   point `FIREBASE_CREDENTIALS_FILE` at it, and never commit it.

## Environment variables

Set these in the repo-root `.env` (copy `.env.example`; `.env` is git-ignored). Leave them empty to
turn Google sign-in off: the API answers 503 `google_disabled` for those endpoints and the button
is disabled.

| Variable | Used by | Notes |
|---|---|---|
| `FIREBASE_PROJECT_ID` | API | The Firebase project id. Enables the endpoints. |
| `NEXT_PUBLIC_FIREBASE_PROJECT_ID` | Web | Same project id. |
| `NEXT_PUBLIC_FIREBASE_API_KEY` | Web | Firebase web API key (public identifier, not a secret). |
| `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN` | Web | Normally `<project-id>.firebaseapp.com`. |
| `NEXT_PUBLIC_FIREBASE_APP_ID` | Web | From the registered web app. |
| `FIREBASE_AUTH_MAX_AGE_SECONDS` | API | Optional, default 300. |
| `FIREBASE_CREDENTIALS_FILE` | API | Optional; not needed for sign-in. |

`NEXT_PUBLIC_*` values are compiled into the web build, so **rebuild the web image after changing
them**: `docker compose up -d --build web api`.

## Testing locally

1. Complete the Firebase setup above and fill the five required variables in `.env`.
2. Apply the migration (adds a nullable, unique `users.firebase_uid`; existing users are untouched):
   `docker compose up -d --build` (the `migrate` service runs it), or from `apps/api`:
   `alembic upgrade head`.
3. Open http://localhost:3000/login (use `localhost`, not `127.0.0.1`, unless you authorised it).
4. **Sign up:** choose "Continue with Google" with an address that has no account. You land in the
   workspace as a student.
5. **Sign in:** sign out, then use the button again. The same account opens.
6. **Existing password account:** choose Google with an address that already has a password
   account. You get the message to sign in with your password. Do that, then use "Link your Google
   account" in the footer; afterwards the Google button works for that account too.
7. **Errors:** close the Google window (no error is shown); block pop-ups (it falls back to a
   redirect); use an unlisted host (a clear "not authorised" message).

Automated tests need no Firebase project:

```bash
cd apps/api
pytest tests/unit/test_firebase_auth.py                       # token verification rules
RUN_INTEGRATION=1 pytest tests/integration/test_google_auth.py # sign-up, sign-in, linking, refusals
cd ../web && npm test                                          # button behaviour and error messages
```

## Known limitations

- Redirect sign-in (phones) relies on the browser keeping Firebase's session storage across the
  round trip; some browsers that block third-party storage need the Firebase auth domain to be a
  first-party domain.
- No unlink, no way for a Google-only account to add a password, and no admin screen for linked
  identities.
- The real Google round trip has not been exercised in this repository's automated tests; the
  tests stub the Firebase verifier. It needs a Firebase project and a manual run.
