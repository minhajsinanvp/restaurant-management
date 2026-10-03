#!/usr/bin/env python3
"""Create (or reuse) MR: v2/foundation → staging. Needs GITLAB_TOKEN (api scope)."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4").rstrip("/")
PROJECT_ID = os.environ.get("CI_PROJECT_ID")
SOURCE = os.environ.get("CI_COMMIT_BRANCH", "v2/foundation")
TARGET = "staging"
TOKEN = os.environ.get("GITLAB_TOKEN", "")
# Email notification: assign MR to this GitLab user (username or email).
ASSIGNEE = os.environ.get("GITLAB_MR_ASSIGNEE", "minhajsinanvp").strip()


def fail(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def api(method: str, path: str, body: dict | None = None):
    url = f"{API}{path}"
    data = None
    headers = {"PRIVATE-TOKEN": TOKEN, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as res:
            raw = res.read().decode()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        fail(f"GitLab API {method} {path} → HTTP {e.code}: {detail}")


def resolve_assignee_id() -> int | None:
    if not ASSIGNEE:
        return None
    if ASSIGNEE.isdigit():
        return int(ASSIGNEE)
    # Prefer username match; also try email search.
    qs = urllib.parse.urlencode({"username": ASSIGNEE})
    users = api("GET", f"/users?{qs}") or []
    if users and isinstance(users, list):
        return int(users[0]["id"])
    if "@" in ASSIGNEE:
        qs = urllib.parse.urlencode({"search": ASSIGNEE})
        users = api("GET", f"/users?{qs}") or []
        for u in users if isinstance(users, list) else []:
            if (u.get("public_email") or "").lower() == ASSIGNEE.lower():
                return int(u["id"])
            if ASSIGNEE.lower() in (u.get("username") or "").lower():
                return int(u["id"])
        if users:
            return int(users[0]["id"])
    qs = urllib.parse.urlencode({"search": ASSIGNEE})
    users = api("GET", f"/users?{qs}") or []
    if users and isinstance(users, list):
        return int(users[0]["id"])
    print(f"WARN: could not resolve assignee {ASSIGNEE!r}; MR will be unassigned")
    return None


def ensure_assignee(mr: dict, assignee_id: int | None) -> None:
    if not assignee_id or not mr.get("iid"):
        return
    current = {a.get("id") for a in (mr.get("assignees") or []) if a.get("id")}
    if assignee_id in current:
        return
    api(
        "PUT",
        f"/projects/{PROJECT_ID}/merge_requests/{mr['iid']}",
        {"assignee_ids": [assignee_id]},
    )
    print(f"Assigned MR !{mr['iid']} → user id {assignee_id} ({ASSIGNEE})")


def main() -> None:
    if not PROJECT_ID:
        fail("CI_PROJECT_ID required")
    if not TOKEN:
        fail(
            "ERROR: set CI/CD variable GITLAB_TOKEN (Project Access Token, api scope).\n"
            "Until then, open an MR manually:\n"
            "  git push -o merge_request.create -o merge_request.target=staging \\\n"
            "    -o merge_request.assign=minhajsinanvp"
        )

    assignee_id = resolve_assignee_id()

    qs = urllib.parse.urlencode(
        {
            "state": "opened",
            "source_branch": SOURCE,
            "target_branch": TARGET,
        }
    )
    print(f"==> Looking for open MR {SOURCE} → {TARGET}")
    existing = api("GET", f"/projects/{PROJECT_ID}/merge_requests?{qs}") or []
    if existing:
        mr = existing[0]
        print(f"MR !{mr['iid']} already open — {mr.get('web_url', '')}")
        ensure_assignee(mr, assignee_id)
        print("Source branch updated by push; merge manually when ready.")
        return

    title = f"Release: {SOURCE} → {TARGET}"
    description = (
        f"Auto-opened by CI after push to `{SOURCE}`.\n\n"
        f"Merge **manually** when ready — that triggers the staging deploy pipeline.\n\n"
        f"Assignee: `{ASSIGNEE}` (merge notification)."
    )
    body: dict = {
        "source_branch": SOURCE,
        "target_branch": TARGET,
        "title": title,
        "description": description,
        "remove_source_branch": False,
    }
    if assignee_id:
        body["assignee_ids"] = [assignee_id]

    print(f"==> Creating MR {SOURCE} → {TARGET}")
    mr = api("POST", f"/projects/{PROJECT_ID}/merge_requests", body)
    if not mr or "iid" not in mr:
        fail(f"Unexpected create response: {mr}")
    print(f"Opened MR !{mr['iid']} — {mr.get('web_url', '')}")
    if assignee_id:
        print(f"Assigned to {ASSIGNEE} (id {assignee_id})")
    print("Merge it manually in GitLab to deploy staging.")


if __name__ == "__main__":
    main()
