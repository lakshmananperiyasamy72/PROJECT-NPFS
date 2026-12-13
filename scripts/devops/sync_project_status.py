"""Sync GitHub Issue/PR status labels, Projects v2 Status field (when PROJECT_PAT is set), intake metadata, and deduplicated failure alerts."""
from __future__ import annotations

import os
import re
from typing import Any

from _github_api import api_json, api_paginated, graphql


REPO_OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{REPO_OWNER}/{REPO}"
PROJECT_OWNER = os.getenv("NPFS_PROJECT_OWNER", REPO_OWNER)
PROJECT_NUMBER = int(os.getenv("NPFS_PROJECT_NUMBER", "1") or "1")
PROJECT_TITLE = os.getenv("NPFS_PROJECT_TITLE", "NPFS - Development and QA Management")
TEAM_LEADER = os.getenv("NPFS_TEAM_LEADER", "lakshmananperiyasamy72")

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
ACTIVE_STATUS_LABELS = STATUS_LABELS - {"status:backlog"}
LABEL_TO_PROJECT_STATUS = {
    "status:backlog": "Backlog",
    "status:todo": "To Do",
    "status:in-progress": "In Progress",
    "status:code-review": "Code Review",
    "status:testing": "Testing",
    "status:blocked": "Blocked",
    "status:ready-to-merge": "Ready to Merge",
    "status:done": "Done",
}
MODULE_FORM_TO_LABEL = {
    "budget": "module:budget",
    "administrative approval": "module:aa",
    "supporting approval": "module:supporting-approvals",
    "m1": "module:aa",
    "purchase indent": "module:pr-tendering",
    "stores received": "module:pr-tendering",
    "tendering": "module:pr-tendering",
    "m2": "module:pr-tendering",
    "technical evaluation": "module:te-fs",
    "financial sanction": "module:te-fs",
    "m3": "module:te-fs",
    "purchase order": "module:po-grn",
    "delivery": "module:po-grn",
    "grn": "module:po-grn",
    "m4": "module:po-grn",
    "asset": "module:assets-bills",
    "bill passing": "module:assets-bills",
    "m5": "module:assets-bills",
    "authentication": "module:devops-security",
    "authorization": "module:devops-security",
    "ci": "module:devops-security",
    "sonarqube": "module:devops-security",
    "security": "module:devops-security",
    "m6": "module:devops-security",
    "devops": "module:devops-security",
}
PRIORITY_FORM_TO_LABEL = {
    "p0": "priority:p0-critical",
    "critical": "priority:p0-critical",
    "p1": "priority:p1-high",
    "high": "priority:p1-high",
    "p2": "priority:p2-medium",
    "medium": "priority:p2-medium",
    "p3": "priority:p3-low",
    "low": "priority:p3-low",
}
DEV1_MODULES = {"module:budget", "module:aa", "module:supporting-approvals"}
DEV2_MODULES = {"module:pr-tendering", "module:te-fs", "module:po-grn", "module:assets-bills"}
VALID_DEVS = {"ramanan-sethuraman", "rahulyadav54", "lakshmananperiyasamy72"}


def _sync_project_v2_status(content_node_id: str, target_status_label: str, project_pat: str) -> None:
    """Update the existing GitHub Projects v2 Status single-select field via GraphQL without mutating field schema."""
    target_name = LABEL_TO_PROJECT_STATUS.get(target_status_label)
    if not target_name:
        return
    q = """
    query($owner: String!, $number: Int!) {
      user(login: $owner) {
        projectV2(number: $number) {
          id
          number
          title
          url
          fields(first: 30) {
            nodes {
              ... on ProjectV2SingleSelectField {
                id
                name
                options { id name }
              }
            }
          }
        }
      }
    }
    """
    data = graphql(q, {"owner": PROJECT_OWNER, "number": PROJECT_NUMBER}, project_pat)
    proj = (data.get("user") or {}).get("projectV2")
    if not proj:
        print(f"Project #{PROJECT_NUMBER} ('{PROJECT_TITLE}') not found for {PROJECT_OWNER}; skipping Projects v2 field update.")
        return
    status_field = next((f for f in proj["fields"]["nodes"] if f.get("name") == "Status"), None)
    if not status_field:
        print("Status field not found on Project v2.")
        return
    existing_opts = status_field.get("options", [])
    option = next(
        (
            o
            for o in existing_opts
            if o["name"].lower().replace(" ", "") == target_name.lower().replace(" ", "")
        ),
        None,
    )
    if not option:
        print(
            f"Missing Status option '{target_name}' on Project #{proj['number']} ({proj['url']}); "
            f"available options: {[o['name'] for o in existing_opts]}. "
            "Owner setup required in Project Settings -> Status (field options preserved untouched)."
        )
        return

    add_mut = """
    mutation($projectId: ID!, $contentId: ID!) {
      addProjectV2ItemById(input: {projectId: $projectId, contentId: $contentId}) {
        item {
          id
          databaseId
          fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue {
              name
            }
          }
        }
      }
    }
    """
    item_node = graphql(add_mut, {"projectId": proj["id"], "contentId": content_node_id}, project_pat)["addProjectV2ItemById"]["item"]
    item_id = item_node["id"]
    item_db_id = item_node.get("databaseId")
    before_status = (item_node.get("fieldValueByName") or {}).get("name") or "<unset>"

    upd_mut = """
    mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
      updateProjectV2ItemFieldValue(
        input: {projectId: $projectId, itemId: $itemId, fieldId: $fieldId, value: {singleSelectOptionId: $optionId}}
      ) {
        projectV2Item {
          id
          fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue {
              name
            }
          }
        }
      }
    }
    """
    upd_res = graphql(upd_mut, {"projectId": proj["id"], "itemId": item_id, "fieldId": status_field["id"], "optionId": option["id"]}, project_pat)
    after_status = ((upd_res["updateProjectV2ItemFieldValue"]["projectV2Item"].get("fieldValueByName") or {}).get("name")) or target_name
    item_url = f"{proj['url']}?pane=issue&itemId={item_db_id}" if item_db_id else proj["url"]
    print(f"Project #{proj['number']} ({proj['title']}): {proj['url']}")
    print(f"Board item {item_id} ({item_url}) Status: {before_status} -> {after_status}")


def _set_status_label(issue_num: int, new_status: str, token: str, project_pat: str = "") -> None:
    issue = api_json("GET", f"{API_BASE}/issues/{issue_num}", token)
    current = {lbl["name"] for lbl in issue.get("labels", [])}
    if "policy-confirmation" in current:
        return  # Keep human-managed policy blocks intact
    updated = sorted((current - STATUS_LABELS) | {new_status})
    if updated != sorted(current):
        api_json("PUT", f"{API_BASE}/issues/{issue_num}/labels", token, {"labels": updated})
    if project_pat and issue.get("node_id"):
        _sync_project_v2_status(issue["node_id"], new_status, project_pat)


def _linked_issues_from_pr(pr: dict[str, Any], closing_only: bool = False) -> list[int]:
    text = f"{pr.get('title', '')}\n{pr.get('body', '') or ''}"
    keywords = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)" if closing_only else r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)"
    pattern = rf"(?<![A-Za-z0-9_]){keywords}\s+#(\d+)\b"
    return sorted({int(m) for m in re.findall(pattern, text, re.I)})


def _comment_once(issue_or_pr_num: int, marker: str, body: str, token: str) -> None:
    comments = api_paginated(f"{API_BASE}/issues/{issue_or_pr_num}/comments?per_page=100", token)
    if any(marker in (c.get("body") or "") for c in comments):
        return
    api_json("POST", f"{API_BASE}/issues/{issue_or_pr_num}/comments", token, {"body": f"{body}\n\n<!-- {marker} -->"})


def _latest_tl_decision(pr_num: int, token: str) -> bool:
    """Return True iff the Team Leader's latest decisive review state is APPROVED (COMMENTED does not override)."""
    reviews = api_paginated(f"{API_BASE}/pulls/{pr_num}/reviews?per_page=100", token)
    latest_state: str | None = None
    for rev in reviews:
        if (rev.get("user") or {}).get("login") != TEAM_LEADER:
            continue
        state = rev.get("state")
        if state in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest_state = state
    return latest_state == "APPROVED"


def _latest_ci_conclusion(head_sha: str, token: str) -> str | None:
    data = api_json("GET", f"{API_BASE}/actions/runs?head_sha={head_sha}&per_page=20", token)
    for run in data.get("workflow_runs", []):
        if run.get("name") == "NPFS CI":
            if run.get("status") != "completed":
                return "in_progress"
            return run.get("conclusion")
    return None


def _recompute_pr_readiness(pr: dict[str, Any], token: str, project_pat: str, ci_conclusion: str | None = None) -> None:
    """Recompute PR + linked issue status from open state, current-head CI, and latest decisive TL review."""
    if pr.get("state") != "open":
        return
    head_sha = (pr.get("head") or {}).get("sha", "")
    conclusion = ci_conclusion if ci_conclusion is not None else _latest_ci_conclusion(head_sha, token)
    if conclusion == "in_progress":
        target = "status:testing"
    elif conclusion == "success":
        target = "status:ready-to-merge" if _latest_tl_decision(pr["number"], token) else "status:code-review"
    elif conclusion in {"failure", "timed_out"}:
        target = "status:blocked"
    else:
        target = "status:in-progress" if pr.get("draft") else "status:code-review"

    for num in _linked_issues_from_pr(pr, closing_only=False):
        _set_status_label(num, target, token, project_pat)
    if project_pat and pr.get("node_id"):
        _sync_project_v2_status(pr["node_id"], target, project_pat)


def _extract_form_field(body: str, heading: str) -> str:
    match = re.search(rf"^###\s+{re.escape(heading)}\s*\n+([^\n#]+)", body, re.I | re.M)
    return match.group(1).strip() if match else ""


def _normalize_issue_intake(issue: dict[str, Any], token: str) -> set[str]:
    """Parse GitHub issue form selections into module/priority labels and assignees without overriding explicit ones."""
    body = issue.get("body") or ""
    labels = {lbl["name"] for lbl in issue.get("labels", [])}
    updated_labels = set(labels)

    mod_val = _extract_form_field(body, "Module").lower()
    if mod_val and not any(lbl.startswith("module:") for lbl in updated_labels):
        for key, mod_lbl in MODULE_FORM_TO_LABEL.items():
            if key in mod_val:
                updated_labels.add(mod_lbl)
                break

    pri_val = _extract_form_field(body, "Priority").lower()
    if pri_val:
        for key, pri_lbl in PRIORITY_FORM_TO_LABEL.items():
            if key in pri_val:
                updated_labels = {l for l in updated_labels if not l.startswith("priority:")} | {pri_lbl}
                break

    if updated_labels != labels:
        api_json("PUT", f"{API_BASE}/issues/{issue['number']}/labels", token, {"labels": sorted(updated_labels)})

    if not issue.get("assignees"):
        dev_val = _extract_form_field(body, "Assigned Developer").lower()
        selected_dev = next((d for d in VALID_DEVS if d in dev_val), "")
        if not selected_dev and "auto" not in dev_val and (updated_labels & DEV1_MODULES):
            selected_dev = "ramanan-sethuraman"
        elif not selected_dev and "auto" not in dev_val and (updated_labels & DEV2_MODULES):
            selected_dev = "rahulyadav54"
        if selected_dev:
            api_json("POST", f"{API_BASE}/issues/{issue['number']}/assignees", token, {"assignees": [selected_dev]})
            issue["assignees"] = [{"login": selected_dev}]

    return updated_labels


def main() -> None:
    import json

    token = os.environ["GITHUB_TOKEN"]
    project_pat = os.getenv("PROJECT_PAT", "").strip()
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    event_path = os.getenv("GITHUB_EVENT_PATH", "")
    if not event_path or not os.path.exists(event_path):
        print("No GITHUB_EVENT_PATH; skipping.")
        return

    with open(event_path, encoding="utf-8") as fh:
        event = json.load(fh)

    if event_name == "workflow_dispatch":
        issue_num_raw = os.getenv("INPUT_ISSUE_NUMBER", "").strip()
        target_label = os.getenv("INPUT_STATUS_LABEL", "").strip() or "status:testing"
        if issue_num_raw.isdigit() and target_label in STATUS_LABELS:
            _set_status_label(int(issue_num_raw), target_label, token, project_pat)
    elif event_name == "issues":
        issue = event["issue"]
        action = event.get("action")
        current_labels = _normalize_issue_intake(issue, token) if action == "opened" else {l["name"] for l in issue.get("labels", [])}
        if issue.get("assignees") and action in {"assigned", "opened"}:
            if not (current_labels & ACTIVE_STATUS_LABELS):
                _set_status_label(issue["number"], "status:todo", token, project_pat)
        elif action == "labeled":
            added_label = (event.get("label") or {}).get("name", "")
            if added_label in STATUS_LABELS and project_pat and issue.get("node_id"):
                _sync_project_v2_status(issue["node_id"], added_label, project_pat)
    elif event_name in {"pull_request", "pull_request_target"}:
        pr = event["pull_request"]
        action = event.get("action")
        if action in {"opened", "reopened", "ready_for_review", "synchronize"}:
            _recompute_pr_readiness(pr, token, project_pat)
            if pr.get("mergeable_state") == "dirty":
                author = pr["user"]["login"]
                _comment_once(
                    pr["number"],
                    f"npfs-conflict-{pr['head']['sha'][:7]}",
                    f"@{author} Merge conflict detected on PR #{pr['number']} against `{pr['base']['ref']}`. Please rebase/resolve conflicts.",
                    token,
                )
        elif action == "closed" and pr.get("merged"):
            for num in _linked_issues_from_pr(pr, closing_only=True):
                _set_status_label(num, "status:done", token, project_pat)
            if project_pat and pr.get("node_id"):
                _sync_project_v2_status(pr["node_id"], "status:done", project_pat)
    elif event_name == "pull_request_review":
        pr_ref = event["pull_request"]
        if event.get("action") in {"submitted", "dismissed"}:
            pr = api_json("GET", f"{API_BASE}/pulls/{pr_ref['number']}", token)
            _recompute_pr_readiness(pr, token, project_pat)
    elif event_name == "workflow_run":
        run = event["workflow_run"]
        run_sha = run.get("head_sha")
        if event.get("action") in {"requested", "in_progress"}:
            for pr_ref in run.get("pull_requests", []):
                pr_full = api_json("GET", f"{API_BASE}/pulls/{pr_ref['number']}", token)
                if pr_full.get("state") == "open" and pr_full.get("head", {}).get("sha") == run_sha:
                    for num in _linked_issues_from_pr(pr_full, closing_only=False):
                        _set_status_label(num, "status:testing", token, project_pat)
                    if project_pat and pr_full.get("node_id"):
                        _sync_project_v2_status(pr_full["node_id"], "status:testing", project_pat)
        elif event.get("action") == "completed":
            conclusion = run.get("conclusion")
            for pr_ref in run.get("pull_requests", []):
                pr = api_json("GET", f"{API_BASE}/pulls/{pr_ref['number']}", token)
                if pr.get("state") != "open" or pr.get("head", {}).get("sha") != run_sha:
                    continue
                _recompute_pr_readiness(pr, token, project_pat)
                if conclusion in {"failure", "timed_out"} and _latest_ci_conclusion(run_sha, token) in {"failure", "timed_out"}:
                    author = pr["user"]["login"]
                    _comment_once(
                        pr["number"],
                        f"npfs-ci-fail-{run['head_sha'][:7]}",
                        f"@{author} CI workflow **{run['name']}** failed (`{conclusion}`) for commit `{run['head_sha'][:7]}`. See run: {run['html_url']}",
                        token,
                    )

    if not project_pat:
        print("Notice: PROJECT_PAT secret not configured; label/notification sync completed. Project v2 GraphQL Status sync awaits owner PROJECT_PAT with project scope.")


if __name__ == "__main__":
    main()
