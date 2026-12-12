"""Generate factual Daily (5:30 PM IST) and Weekly (Friday 5:30 PM IST) NPFS status reports."""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from typing import Any


OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"


def _api(url: str, token: str, method: str = "GET", payload: Any = None) -> Any:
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


def main() -> None:
    token = os.environ["GITHUB_TOKEN"]
    mode = os.getenv("REPORT_MODE", "daily")
    ist_now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)

    issues_all = _api(f"{API_BASE}/issues?state=all&per_page=100", token)
    issues = [i for i in issues_all if "pull_request" not in i and not any(l["name"] == "daily-report" for l in i.get("labels", []))]
    open_prs = _api(f"{API_BASE}/pulls?state=open&per_page=50", token)
    milestones = _api(f"{API_BASE}/milestones?state=all&per_page=50", token)
    runs = _api(f"{API_BASE}/actions/runs?per_page=10", token).get("workflow_runs", [])

    dev_tasks: dict[str, list[str]] = {"ramanan-sethuraman": [], "rahulyadav54": [], "lakshmananperiyasamy72": [], "unassigned": []}
    completed, pending, blocked = [], [], []
    for i in issues:
        labels = {l["name"] for l in i.get("labels", [])}
        if i["state"] == "closed" or "status:done" in labels:
            completed.append(i)
        else:
            pending.append(i)
            if "status:blocked" in labels or "policy-confirmation" in labels:
                blocked.append(i)
            assignees = [a["login"] for a in i.get("assignees", [])] or ["unassigned"]
            for a in assignees:
                dev_tasks.setdefault(a, []).append(f"#{i['number']} {i['title']}")

    conflicts = [p for p in open_prs if p.get("mergeable_state") == "dirty"]
    ms_lines = []
    for m in sorted(milestones, key=lambda x: x["number"]):
        total_m = m["open_issues"] + m["closed_issues"]
        pct = f"{(m['closed_issues'] / total_m * 100):.0f}%" if total_m > 0 else "0% (0 linked issues)"
        ms_lines.append(f"- **{m['title']}**: {m['closed_issues']}/{total_m} closed ({pct}) — state `{m['state']}`")

    ci_lines = [
        f"- {r['name']} (`{r['head_branch']}` @ `{r['head_sha'][:7]}`): `{r['status']}` / `{r.get('conclusion') or 'pending'}`"
        for r in runs[:5]
    ]

    report_title = "Weekly Progress Report" if mode == "weekly" else "Daily Progress Report"
    lines = [
        f"## NPFS {report_title} — {ist_now.strftime('%Y-%m-%d %H:%M IST')}",
        "",
        "### Developer-Wise Open Tasks",
        *[f"- **@{dev}**: {len(tlist)} task(s) " + (f"({', '.join(tlist[:5])})" if tlist else "") for dev, tlist in dev_tasks.items()],
        "",
        f"### Task Counts (From Actual GitHub Issues)",
        f"- **Completed**: {len(completed)}",
        f"- **Pending**: {len(pending)}",
        f"- **Blocked / Policy Confirmation**: {len(blocked)}",
        "",
        f"### Open Pull Requests ({len(open_prs)}) & Merge Conflicts ({len(conflicts)})",
        *[f"- PR #{p['number']} `{p['head']['ref']}` -> `{p['base']['ref']}`: {p['title']}" for p in open_prs],
        "",
        "### Recent GitHub Actions CI Runs",
        *(ci_lines or ["- No recent workflow runs found."]),
        "",
        "### Milestone Progress",
        *(ms_lines or ["- No milestones configured."]),
        "",
        "### Team Leader Decisions Required",
        *([f"- #{i['number']} {i['title']}" for i in blocked] or ["- None currently flagged."]),
    ]
    report_md = "\n".join(lines)
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report_md + "\n")

    tracking = next((i for i in issues_all if "pull_request" not in i and any(l["name"] == "daily-report" for l in i.get("labels", []))), None)
    if tracking and os.getenv("PUBLISH_TO_GITHUB", "false").lower() == "true":
        _api(f"{API_BASE}/issues/{tracking['number']}/comments", token, method="POST", payload={"body": report_md})
    print(report_md)


if __name__ == "__main__":
    main()
