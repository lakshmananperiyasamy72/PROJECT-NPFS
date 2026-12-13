"""Sync GitHub Issue/PR status labels, Projects v2 Status field (when PROJECT_PAT is set), and deduplicated failure alerts."""
from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any


OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"
PROJECT_NUMBER = int(os.getenv("NPFS_PROJECT_NUMBER", "1") or "1")
PROJECT_TITLE = os.getenv("NPFS_PROJECT_TITLE", "NPFS - Development and QA Management")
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


def _graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    res = _api("POST", "https://api.github.com/graphql", token, {"query": query, "variables": variables})
    if "errors" in res:
        raise RuntimeError(f"GraphQL error: {res['errors']}")
    return res["data"]


def _sync_project_v2_status(content_node_id: str, target_status_label: str, project_pat: str) -> None:
    """Update the actual GitHub Projects v2 Status single-select field via GraphQL."""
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
    data = _graphql(q, {"owner": OWNER, "number": PROJECT_NUMBER}, project_pat)
    proj = (data.get("user") or {}).get("projectV2")
    if not proj:
        print(f"Project #{PROJECT_NUMBER} ('{PROJECT_TITLE}') not found for {OWNER}; skipping Projects v2 field update.")
        return
    status_field = next((f for f in proj["fields"]["nodes"] if f.get("name") == "Status"), None)
    if not status_field:
        print("Status field not found on Project v2.")
        return
    option = next(
        (
            o
            for o in status_field.get("options", [])
            if o["name"].lower().replace(" ", "") == target_name.lower().replace(" ", "")
        ),
        None,
    )
    if not option:
        existing_opts = status_field.get("options", [])
        print(f"Status option '{target_name}' missing on Project #{proj['number']} (current: {[o['name'] for o in existing_opts]}); configuring NPFS Status options...")
        desired_options = [
            {"name": "Backlog", "color": "GRAY", "description": "Queued in milestone backlog"},
            {"name": "To Do", "color": "BLUE", "description": "Assigned and ready to start"},
            {"name": "In Progress", "color": "YELLOW", "description": "Active development"},
            {"name": "Code Review", "color": "PURPLE", "description": "PR open for Team Leader / CodeRabbit review"},
            {"name": "Testing", "color": "ORANGE", "description": "CI / Playwright / Pytest running"},
            {"name": "Blocked", "color": "RED", "description": "Blocked by CI failure or policy confirmation"},
            {"name": "Ready to Merge", "color": "GREEN", "description": "CI green and Team Leader approved"},
            {"name": "Done", "color": "GREEN", "description": "Merged and acceptance criteria met"},
        ]
        upd_field_mut = """
        mutation($fieldId: ID!, $opts: [ProjectV2SingleSelectFieldOptionInput!]!) {
          updateProjectV2Field(input: {fieldId: $fieldId, singleSelectOptions: $opts}) {
            projectV2Field {
              ... on ProjectV2SingleSelectField {
                id
                options { id name }
              }
            }
          }
        }
        """
        field_res = _graphql(upd_field_mut, {"fieldId": status_field["id"], "opts": desired_options}, project_pat)
        updated_opts = field_res["updateProjectV2Field"]["projectV2Field"]["options"]
        print(f"Configured Project #{proj['number']} Status options: {[o['name'] for o in updated_opts]}")
        option = next(
            (o for o in updated_opts if o["name"].lower().replace(" ", "") == target_name.lower().replace(" ", "")),
            None,
        )
        if not option:
            print(f"Status option '{target_name}' still not found on Project v2.")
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
    item_node = _graphql(add_mut, {"projectId": proj["id"], "contentId": content_node_id}, project_pat)["addProjectV2ItemById"]["item"]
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
    upd_res = _graphql(upd_mut, {"projectId": proj["id"], "itemId": item_id, "fieldId": status_field["id"], "optionId": option["id"]}, project_pat)
    after_status = ((upd_res["updateProjectV2ItemFieldValue"]["projectV2Item"].get("fieldValueByName") or {}).get("name")) or target_name
    item_url = f"{proj['url']}?pane=issue&itemId={item_db_id}" if item_db_id else proj["url"]
    print(f"Project #{proj['number']} ({proj['title']}): {proj['url']}")
    print(f"Board item {item_id} ({item_url}) Status: {before_status} -> {after_status}")


def _set_status_label(issue_num: int, new_status: str, token: str, project_pat: str = "") -> None:
    issue = _api("GET", f"{API_BASE}/issues/{issue_num}", token)
    current = {lbl["name"] for lbl in issue.get("labels", [])}
    if "policy-confirmation" in current:
        return  # Keep human-managed policy blocks intact
    updated = sorted((current - STATUS_LABELS) | {new_status})
    if updated != sorted(current):
        _api("PUT", f"{API_BASE}/issues/{issue_num}/labels", token, {"labels": updated})
    if project_pat and issue.get("node_id"):
        _sync_project_v2_status(issue["node_id"], new_status, project_pat)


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
        if issue.get("assignees") and action in {"assigned", "opened"}:
            _set_status_label(issue["number"], "status:todo", token, project_pat)
        elif action == "labeled":
            added_label = (event.get("label") or {}).get("name", "")
            if added_label in STATUS_LABELS:
                _set_status_label(issue["number"], added_label, token, project_pat)
    elif event_name in {"pull_request", "pull_request_target"}:
        pr = event["pull_request"]
        action = event.get("action")
        linked = _linked_issues_from_pr(pr)
        if action in {"opened", "reopened", "ready_for_review", "synchronize"}:
            target_status = "status:in-progress" if pr.get("draft") else "status:code-review"
            for num in linked:
                _set_status_label(num, target_status, token, project_pat)
            if project_pat and pr.get("node_id"):
                _sync_project_v2_status(pr["node_id"], target_status, project_pat)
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
                _set_status_label(num, "status:done", token, project_pat)
            if project_pat and pr.get("node_id"):
                _sync_project_v2_status(pr["node_id"], "status:done", project_pat)
    elif event_name == "workflow_run":
        run = event["workflow_run"]
        if event.get("action") == "requested":
            for pr in run.get("pull_requests", []):
                pr_full = _api("GET", f"{API_BASE}/pulls/{pr['number']}", token)
                for num in _linked_issues_from_pr(pr_full):
                    _set_status_label(num, "status:testing", token, project_pat)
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
                        _set_status_label(num, next_status, token, project_pat)
                elif conclusion in {"failure", "timed_out"}:
                    for num in linked:
                        _set_status_label(num, "status:blocked", token, project_pat)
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
