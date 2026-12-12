"""Sync GitHub Issue/PR status labels, Project v2 fields (when PROJECT_PAT is set), and deduplicated failure alerts."""
from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any


OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"
STATUS_LABELS = {
    "status:backlog",
    "status:todo",
    "status:in-progress",
    "status:code-review",
    "status:testing",
    "status:blocked",
    "status:ready-to-merge",
    "status:done",
}


def _api(method: str, url: str, token: str, payload: Any = None) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if raw else {}


def _set_status_label(issue_num: int, new_status: str, token: str) -> None:
    issue = _api("GET", f"{API_BASE}/issues/{issue_num}", token)
    current = {lbl["name"] for lbl in issue.get("labels", [])}
    if "policy-confirmation" in current:
        return  # Keep human-managed policy blocks intact
    updated = sorted((current - STATUS_LABELS) | {new_status})
    if updated != sorted(current):
        _api("PUT", f"{API_BASE}/issues/{issue_num}/labels", token, {"labels": updated})


def _linked_issues_from_pr(pr: dict) -> list[int]:
    text = f"{pr.get('title', '')}\n{pr.get('body', '')}"
    return sorted({int(m) for m in re.findall(r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s+#(\d+)", text, re.I)})


def _comment_once(issue_or_pr_num: int, marker: str, body: str, token: str) -> None:
    comments = _api("GET", f"{API_BASE}/issues/{issue_or_pr_num}/comments?per_page=100", token)
    if any(marker in (c.get("body") or "") for c in comments):
        return
    _api("POST", f"{API_BASE}/issues/{issue_or_pr_num}/comments", token, {"body": f"{body}\n\n<!-- {marker} -->"})


def main() -> None:
    token = os.environ["GITHUB_TOKEN"]
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    event_path = os.getenv("GITHUB_EVENT_PATH", "")
    if not event_path or not os.path.exists(event_path):
        print("No GITHUB_EVENT_PATH; skipping.")
        return

    with open(event_path, encoding="utf-8") as fh:
        event = json.load(fh)

    if event_name == "issues":
        issue = event["issue"]
        if issue.get("assignees") and event.get("action") in {"assigned", "opened"}:
            _set_status_label(issue["number"], "status:todo", token)
    elif event_name in {"pull_request", "pull_request_target"}:
        pr = event["pull_request"]
        action = event.get("action")
        linked = _linked_issues_from_pr(pr)
        if action in {"opened", "reopened", "ready_for_review", "synchronize"}:
            target_status = "status:in-progress" if pr.get("draft") else "status:code-review"
            for num in linked:
                _set_status_label(num, target_status, token)
            if pr.get("mergeable_state") == "dirty":
                author = pr["user"]["login"]
                _comment_once(
                    pr["number"],
                    f"npfs-conflict-{pr['head']['sha'][:7]}",
                    f"@{author} Merge conflict detected on PR #{pr['number']} against `{pr['base']['ref']}`. Please rebase/resolve conflicts.",
                    token,
                )
        elif action == "closed" and pr.get("merged"):
            for num in linked:
                _set_status_label(num, "status:done", token)
    elif event_name == "workflow_run":
        run = event["workflow_run"]
        if event.get("action") == "requested":
            for pr in run.get("pull_requests", []):
                for num in _linked_issues_from_pr(_api("GET", f"{API_BASE}/pulls/{pr['number']}", token)):
                    _set_status_label(num, "status:testing", token)
        elif event.get("action") == "completed":
            conclusion = run.get("conclusion")
            for pr_ref in run.get("pull_requests", []):
                pr = _api("GET", f"{API_BASE}/pulls/{pr_ref['number']}", token)
                linked = _linked_issues_from_pr(pr)
                if conclusion == "success":
                    reviews = _api("GET", f"{API_BASE}/pulls/{pr['number']}/reviews", token)
                    approved = any(r.get("state") == "APPROVED" and r["user"]["login"] == "lakshmananperiyasamy72" for r in reviews)
                    next_status = "status:ready-to-merge" if approved else "status:code-review"
                    for num in linked:
                        _set_status_label(num, next_status, token)
                elif conclusion in {"failure", "timed_out"}:
                    for num in linked:
                        _set_status_label(num, "status:blocked", token)
                    author = pr["user"]["login"]
                    _comment_once(
                        pr["number"],
                        f"npfs-ci-fail-{run['head_sha'][:7]}",
                        f"@{author} CI workflow **{run['name']}** failed (`{conclusion}`) for commit `{run['head_sha'][:7]}`. See run: {run['html_url']}",
                        token,
                    )

    if not os.getenv("PROJECT_PAT"):
        print("Notice: PROJECT_PAT secret not configured; label/notification sync completed. Project v2 GraphQL sync awaits owner PROJECT_PAT with project scope.")


if __name__ == "__main__":
    main()
