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


def main() -> None:
    if not PROJECT_ID:
        fail("CI_PROJECT_ID required")
    if not TOKEN:
        fail(
            "ERROR: set CI/CD variable GITLAB_TOKEN (Project Access Token, api scope).\n"
            "Until then, open an MR manually:\n"
            "  git push -o merge_request.create -o merge_request.target=staging"
        )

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
        print("Source branch updated by push; merge manually when ready.")
        return

    title = f"Release: {SOURCE} → {TARGET}"
    description = (
        f"Auto-opened by CI after push to `{SOURCE}`.\n\n"
        f"Merge **manually** when ready — that triggers the staging deploy pipeline."
    )
    print(f"==> Creating MR {SOURCE} → {TARGET}")
    mr = api(
        "POST",
        f"/projects/{PROJECT_ID}/merge_requests",
        {
            "source_branch": SOURCE,
            "target_branch": TARGET,
            "title": title,
            "description": description,
            "remove_source_branch": False,
        },
    )
    if not mr or "iid" not in mr:
        fail(f"Unexpected create response: {mr}")
    print(f"Opened MR !{mr['iid']} — {mr.get('web_url', '')}")
    print("Merge it manually in GitLab to deploy staging.")


if __name__ == "__main__":
    main()
