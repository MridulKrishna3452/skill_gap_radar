"""Import the candidate learning resources through the admin API, and approve them.

Run it yourself, in your own terminal, signed in as your own admin account: every create and
approve call is then recorded in the audit log under that account. Nothing here is automatic.

    python docs/resources/import_catalog.py --email YOU@example.com            # dry run (default)
    python docs/resources/import_catalog.py --email YOU@example.com --create   # add as PENDING
    python docs/resources/import_catalog.py --email YOU@example.com --approve  # approve, asks first

- The password is read from a hidden prompt (or CATALOG_ADMIN_PASSWORD). It is never printed,
  stored or sent anywhere except to the local API's login endpoint.
- Only resources listed in candidate-resources.json are touched, matched by URL. Anything else
  in the catalog is left alone, and a resource that is already rejected or disabled is reported,
  never changed.
- Creating is safe to repeat: existing URLs are skipped. Approving only moves PENDING resources
  that are in the file to approved, one at a time, after you type APPROVE.
- Uses only the standard library. It talks to the local API only, unless --allow-remote is given.
"""

import argparse
import contextlib
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_API = "http://localhost:8000/api/v1"
DEFAULT_FILE = Path(__file__).with_name("candidate-resources.json")


def call(api: str, method: str, path: str, token: str | None = None, body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # The scheme is checked in main(), so this cannot open file: or custom schemes.
    request = urllib.request.Request(  # noqa: S310
        api + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        detail = ""
        with contextlib.suppress(ValueError, AttributeError):
            detail = json.loads(exc.read()).get("error", {}).get("message", "")
        raise SystemExit(f"{method} {path} failed: HTTP {exc.code} {detail}") from None
    except urllib.error.URLError as exc:
        raise SystemExit(f"Cannot reach the API at {api}: {exc.reason}") from None


def existing_by_url(api: str, token: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    offset = 0
    while True:
        page = call(api, "GET", f"/admin/learning/resources?limit=100&offset={offset}", token)
        for item in page["items"]:
            found[item["canonical_url"]] = item
        offset += 100
        if offset >= page["total"]:
            return found


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--email", required=True, help="your admin account's email")
    parser.add_argument("--api", default=DEFAULT_API)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--create", action="store_true", help="add missing resources as pending")
    parser.add_argument(
        "--approve", action="store_true", help="approve pending resources from the file"
    )
    parser.add_argument("--allow-remote", action="store_true", help="allow a non-local API address")
    args = parser.parse_args()

    parsed = urllib.parse.urlparse(args.api)
    if parsed.scheme not in ("http", "https"):
        raise SystemExit("The API address must start with http:// or https://")
    host = parsed.hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1") and not args.allow_remote:
        raise SystemExit("Refusing to talk to a non-local API without --allow-remote.")

    candidates = json.loads(args.file.read_text(encoding="utf-8"))["resources"]
    password = os.environ.get("CATALOG_ADMIN_PASSWORD") or getpass.getpass("Admin password: ")
    login = call(
        args.api,
        "POST",
        "/auth/login",
        body={"email": args.email, "password": password},
    )
    del password
    token = login["access_token"]
    me = call(args.api, "GET", "/me", token)
    if me.get("role") != "admin":
        raise SystemExit("This account is not an admin; nothing was changed.")
    print(f"Signed in as an admin ({me.get('email')}). Actions are recorded under this account.\n")

    have = existing_by_url(args.api, token)
    plan = []
    for row in candidates:
        current = have.get(row["canonical_url"])
        status = current["review_status"] if current else "missing"
        plan.append((row, current, status))

    print(f"{'#':>2}  {'state':<9} title")
    for i, (row, _, status) in enumerate(plan, 1):
        print(f"{i:>2}  {status:<9} {row['title']}")
    print()

    if not (args.create or args.approve):
        print("Dry run: nothing was changed. Add --create, then --approve, when you are ready.")
        return

    if args.create:
        made = 0
        for row, current, _ in plan:
            if current is None:
                created = call(args.api, "POST", "/admin/learning/resources", token, row)
                have[row["canonical_url"]] = created
                made += 1
                print(f"created (pending): {row['title']}  [id {created['id']}]")
        print(f"\n{made} created, {len(plan) - made} already present.\n")

    if args.approve:
        to_approve = [
            (row, have[row["canonical_url"]])
            for row, _, _ in plan
            if row["canonical_url"] in have
            and have[row["canonical_url"]]["review_status"] == "pending"
        ]
        skipped = [
            (row["title"], have[row["canonical_url"]]["review_status"])
            for row, _, _ in plan
            if row["canonical_url"] in have
            and have[row["canonical_url"]]["review_status"] != "pending"
        ]
        for title, state in skipped:
            print(f"not changed ({state}): {title}")
        if not to_approve:
            print("Nothing pending to approve.")
            return
        print(f"\nAbout to APPROVE {len(to_approve)} resources as {me.get('email')}:")
        for row, item in to_approve:
            print(f"  - {row['title']}  [id {item['id']}]  {row['canonical_url']}")
        if input("\nType APPROVE to continue: ").strip() != "APPROVE":
            raise SystemExit("Not confirmed; nothing was approved.")
        for row, item in to_approve:
            call(
                args.api,
                "PATCH",
                f"/admin/learning/resources/{item['id']}/review",
                token,
                {"status": "approved"},
            )
            print(f"approved: {row['title']}")
        print("\nDone. Next, rebuild the assistant index:")
        print("  docker compose exec api python -m app.cli index-corpus")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Cancelled; nothing further was changed.")
