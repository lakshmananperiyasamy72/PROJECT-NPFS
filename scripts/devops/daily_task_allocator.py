"""9:00 AM IST Daily Task Allocator & Overdue/Blocked Detector for PROJECT-NPFS."""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from typing import Any


OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"
MAX_ACTIVE_PER_DEV = int(os.getenv("NPFS_MAX_ACTIVE_PER_DEV", "5"))

DEV1_MODULES = {"module:budget", "module:aa", "module:supporting-approvals"}
DEV2_MODULES = {"module:pr-tendering", "module:te-fs", "module:po-grn", "module:assets-bills"}
PRIORITY_RANK = {"priority:p0-critical": 0, "priority:p1-high": 1, "priority:p2-medium": 2, "priority:p3-low": 3}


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


def _owner_for_issue(labels: set[str]) -> str:
    if labels & DEV1_MODULES:
        return "ramanan-sethuraman"
    if labels & DEV2_MODULES:
        return "rahulyadav54"
    return "lakshmananperiyasamy72"


def _priority_score(labels: set[str]) -> int:
    return min((PRIORITY_RANK[lbl] for lbl in labels if lbl in PRIORITY_RANK), default=9)


def main() -> None:
    token = os.environ["GITHUB_TOKEN"]
    issues = [i for i in _api("GET", f"{API_BASE}/issues?state=open&per_page=100", token) if "pull_request" not in i]
    now = dt.datetime.now(dt.timezone.utc)
    ist_now = now + dt.timedelta(hours=5, minutes=30)

    active_counts = {"ramanan-sethuraman": 0, "rahulyadav54": 0, "lakshmananperiyasamy72": 0}
    overdue: list[dict] = []
    blocked: list[dict] = []
    backlog: list[dict] = []

    for issue in issues:
        labels = {lbl["name"] for lbl in issue.get("labels", [])}
        if "daily-report" in labels:
            continue
        assignees = [a["login"] for a in issue.get("assignees", [])]
        if "status:blocked" in labels or "policy-confirmation" in labels:
            blocked.append(issue)
        updated_at = dt.datetime.fromisoformat(issue["updated_at"].replace("Z", "+00:00"))
        if "status:in-progress" in labels and (now - updated_at).days >= 5:
            overdue.append(issue)
            if "overdue" not in labels:
                _api("POST", f"{API_BASE}/issues/{issue['number']}/labels", token, {"labels": ["overdue"]})
        if assignees and ({"status:todo", "status:in-progress"} & labels):
            for a in assignees:
                if a in active_counts:
                    active_counts[a] += 1
        if not assignees and "status:backlog" in labels and "status:blocked" not in labels and "policy-confirmation" not in labels:
            backlog.append(issue)

    backlog.sort(key=lambda i: (_priority_score({l["name"] for l in i.get("labels", [])}), i["number"]))
    newly_assigned: list[str] = []
    for issue in backlog:
        labels = {lbl["name"] for lbl in issue.get("labels", [])}
        target_dev = _owner_for_issue(labels)
        if active_counts.get(target_dev, 0) >= MAX_ACTIVE_PER_DEV:
            continue
        _api("POST", f"{API_BASE}/issues/{issue['number']}/assignees", token, {"assignees": [target_dev]})
        new_labels = [l for l in labels if l != "status:backlog"] + ["status:todo"]
        _api("PUT", f"{API_BASE}/issues/{issue['number']}/labels", token, {"labels": sorted(set(new_labels))})
        active_counts[target_dev] += 1
        newly_assigned.append(f"- #{issue['number']} {issue['title']} -> @{target_dev}")

    lines = [
        f"## NPFS Daily Task Assignment — {ist_now.strftime('%Y-%m-%d %H:%M IST')}",
        "",
        "### Newly Assigned Tasks (9:00 AM IST)",
        *(newly_assigned or ["- No unassigned eligible backlog tasks needed auto-assignment."]),
        "",
        "### Developer Active Load (`To Do` + `In Progress`)",
        f"- **Developer 1 (`@ramanan-sethuraman`)**: {active_counts['ramanan-sethuraman']} / {MAX_ACTIVE_PER_DEV}",
        f"- **Developer 2 (`@rahulyadav54`)**: {active_counts['rahulyadav54']} / {MAX_ACTIVE_PER_DEV}",
        f"- **Team Leader (`@lakshmananperiyasamy72`)**: {active_counts['lakshmananperiyasamy72']} / {MAX_ACTIVE_PER_DEV}",
        "",
        f"### Overdue Tasks (>5d in progress): {len(overdue)}",
        *[f"- #{i['number']} {i['title']}" for i in overdue],
        "",
        f"### Blocked / Policy Confirmation Tasks: {len(blocked)}",
        *[f"- #{i['number']} {i['title']}" for i in blocked],
    ]
    report_md = "\n".join(lines)
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report_md + "\n")

    tracking = next((i for i in issues if any(l["name"] == "daily-report" for l in i.get("labels", []))), None)
    if tracking and os.getenv("PUBLISH_TO_GITHUB", "false").lower() == "true":
        _api("POST", f"{API_BASE}/issues/{tracking['number']}/comments", token, {"body": report_md})
    print(report_md)


if __name__ == "__main__":
    main()
