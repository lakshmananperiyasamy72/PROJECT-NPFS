"""Idempotent GitHub Milestones, Labels, Backlog Issues, and Projects v2 bootstrap for PROJECT-NPFS."""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from typing import Any

OWNER = os.getenv("GITHUB_OWNER", "lakshmananperiyasamy72")
REPO = os.getenv("GITHUB_REPO", "PROJECT-NPFS")
API_BASE = f"https://api.github.com/repos/{OWNER}/{REPO}"

MILESTONES = [
    ("M1: Budget Allocation to Administrative Approval Granted", "Budget Allocation, Reallocation, Dean/Registrar Routing, Supporting Approvals, and Administrative Approval Granted."),
    ("M2: Purchase Indent to Tendering", "Purchase Indent creation, Stores Received Orders, DA Assignment, and Tendering workflows."),
    ("M3: Technical Evaluation to Financial Sanction", "Technical Evaluation committee signatures, Commercial Evaluation, and Financial Sanction workflows."),
    ("M4: Purchase Order to Delivery and GRN", "Purchase Order generation, Vendor Delivery, and three-tier GRN verification."),
    ("M5: Asset Registration and Bill Passing", "Asset Registration, Stock Ledger updates, and Bill Passing workflows."),
    ("M6: Security, Performance, Documentation and Final Deployment", "Security hardening, DevOps automation, SonarQube Quality Gate, Playwright regression, documentation, and final deployment."),
]

LABELS = [
    ("module:budget", "1d76db", "Budget Allocation & Reallocation"),
    ("module:aa", "0e8a16", "Administrative Approvals & Rules"),
    ("module:supporting-approvals", "5319e7", "Supporting Approvals (LPC/PAC/Nomination/GTE)"),
    ("module:pr-tendering", "fbca04", "Purchase Indent, Stores & Tendering"),
    ("module:te-fs", "d93f0b", "Technical Evaluation & Financial Sanction"),
    ("module:po-grn", "006b75", "Purchase Order, Delivery & GRN"),
    ("module:assets-bills", "c2e0c6", "Asset Registration & Bill Passing"),
    ("module:devops-security", "0052cc", "CI/CD, Security, Performance & DevOps"),
    ("priority:p0-critical", "b60205", "Critical priority"),
    ("priority:p1-high", "d93f0b", "High priority"),
    ("priority:p2-medium", "fbca04", "Medium priority"),
    ("priority:p3-low", "0e8a16", "Low priority"),
    ("status:backlog", "ededed", "Approved backlog task"),
    ("status:todo", "c5def5", "Assigned and ready to start"),
    ("status:in-progress", "1d76db", "Active development"),
    ("status:code-review", "5319e7", "Under PR / CodeRabbit / Leader review"),
    ("status:testing", "fbca04", "Running CI / Playwright / Pytest"),
    ("status:blocked", "b60205", "Blocked by CI failure or policy"),
    ("status:ready-to-merge", "0e8a16", "Approved and checks green"),
    ("status:done", "0e8a16", "Merged and verified"),
    ("ci-failure", "b60205", "Automated CI / test failure"),
    ("overdue", "d93f0b", "Task exceeded due date"),
    ("policy-confirmation", "5319e7", "Requires Team Leader / Sir confirmation"),
    ("daily-report", "0075ca", "Daily & Weekly status tracking report"),
]

# Non-duplicating initial backlog tasks aligned to team ownership
INITIAL_ISSUES = [
    {
        "title": "[M1] Finalize Dean-wise Budget Allocation & Administrative Approval Demo Readiness",
        "milestone": "M1: Budget Allocation to Administrative Approval Granted",
        "assignees": ["ramanan-sethuraman"],
        "labels": ["module:aa", "priority:p0-critical", "status:code-review"],
        "body": (
            "### Module\nAdministrative Approvals & Budget Allocation\n\n"
            "### Problem Description\nFinalize Milestone 1 PRs (#11, #12) covering Dean-wise routing, institutional file number standardization, and Administrative Section workflow.\n\n"
            "### Acceptance Criteria\n- [ ] PR #11 / #12 reviewed and merged after Team Leader approval\n- [ ] All 4 authority routes and administrative section workflow verified in sp_test\n"
            "- [ ] Playwright M1 smoke & full pytest pass\n\n"
            "### Dependencies\nPR #11, PR #12"
        ),
    },
    {
        "title": "[M1] Confirm Pending Institutional Policy Decisions with Sir",
        "milestone": "M1: Budget Allocation to Administrative Approval Granted",
        "assignees": ["lakshmananperiyasamy72"],
        "labels": ["module:aa", "priority:p1-high", "policy-confirmation", "status:blocked"],
        "body": (
            "### Module\nInstitutional Policy & Governance\n\n"
            "### Items Requiring Confirmation\n"
            "1. Hostel Fund ownership (Dean SW vs Dean P&D)\n"
            "2. Project code precedence on Institute funds\n"
            "3. Low-value Administrative section sanction authority (<= 1L/2L)\n"
            "4. GTE eligibility & external supporting approval acceptance\n\n"
            "### Acceptance Criteria\n- [ ] Policy decisions documented and confirmed\n- [ ] Corresponding institutional_rules.py tests updated"
        ),
    },
    {
        "title": "[M2] Validate Purchase Indent, Stores Received Orders, DA Assignment & Tendering E2E",
        "milestone": "M2: Purchase Indent to Tendering",
        "assignees": ["rahulyadav54"],
        "labels": ["module:pr-tendering", "priority:p1-high", "status:todo"],
        "body": (
            "### Module\nPurchase Indent, Stores Received Orders & Tendering\n\n"
            "### Acceptance Criteria\n- [ ] Purchase Indent inherits persisted BudgetMaster.file_no\n"
            "- [ ] Stores Superintendent -> DA assignment permissions enforced\n"
            "- [ ] Tendering Playwright E2E spec passing in CI"
        ),
    },
    {
        "title": "[M3] Verify Technical Evaluation & Financial Sanction Committee Signatures",
        "milestone": "M3: Technical Evaluation to Financial Sanction",
        "assignees": ["rahulyadav54"],
        "labels": ["module:te-fs", "priority:p1-high", "status:backlog"],
        "body": (
            "### Module\nTechnical Evaluation & Financial Sanction\n\n"
            "### Acceptance Criteria\n- [ ] Committee nominee sign-offs & auto-advance verified\n"
            "- [ ] Financial Sanction IA / Director thresholds verified against Forms1.zip\n"
            "- [ ] Pytest and Playwright M3 tests green"
        ),
    },
    {
        "title": "[M4] Verify Purchase Order Generation, Delivery & Three-Tier GRN Workflow",
        "milestone": "M4: Purchase Order to Delivery and GRN",
        "assignees": ["rahulyadav54"],
        "labels": ["module:po-grn", "priority:p2-medium", "status:backlog"],
        "body": (
            "### Module\nPurchase Order, Delivery & GRN\n\n"
            "### Acceptance Criteria\n- [ ] PO generation retains budget file number and commitment\n"
            "- [ ] Initiator, HoD, and Stores Superintendent GRN verification passes"
        ),
    },
    {
        "title": "[M5] Verify Asset Registration & Bill Passing Budget Utilization Reconciliation",
        "milestone": "M5: Asset Registration and Bill Passing",
        "assignees": ["rahulyadav54"],
        "labels": ["module:assets-bills", "priority:p2-medium", "status:backlog"],
        "body": (
            "### Module\nAsset Registration & Bill Passing\n\n"
            "### Acceptance Criteria\n- [ ] Asset registration links back to budget_file_no\n"
            "- [ ] Bill passing converts committed amount to utilized amount cleanly without double deduction"
        ),
    },
    {
        "title": "[M6] Complete DevOps Automation: GitHub Project, SonarQube, CodeRabbit & Playwright CI",
        "milestone": "M6: Security, Performance, Documentation and Final Deployment",
        "assignees": ["lakshmananperiyasamy72"],
        "labels": ["module:devops-security", "priority:p0-critical", "status:in-progress"],
        "body": (
            "### Module\nDevOps, QA Automation & Security\n\n"
            "### Acceptance Criteria\n- [ ] GitHub Project, Milestones, Issue/PR Templates, CODEOWNERS configured\n"
            "- [ ] Pytest + Coverage + Alembic graph check + Playwright smoke & regression active\n"
            "- [ ] SonarQube Quality Gate & CodeRabbit configured"
        ),
    },
    {
        "title": "[NPFS] Daily & Weekly Status Reports",
        "milestone": "M6: Security, Performance, Documentation and Final Deployment",
        "assignees": ["lakshmananperiyasamy72"],
        "labels": ["daily-report", "module:devops-security", "priority:p2-medium"],
        "body": (
            "Automated tracking issue where GitHub Actions posts:\n"
            "- **9:00 AM IST**: Daily task assignment & developer summary\n"
            "- **5:30 PM IST**: Daily progress, CI, Pytest, Playwright & SonarQube report\n"
            "- **Friday 5:30 PM IST**: Weekly milestone & quality report"
        ),
    },
]


def _get_token() -> str:
    env_tok = os.getenv("GITHUB_TOKEN") or os.getenv("PROJECT_PAT")
    if env_tok:
        return env_tok.strip()
    creds = subprocess.check_output(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
    )
    for line in creds.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("No GitHub token found")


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


def main() -> None:
    token = _get_token()

    # 1. Milestones
    existing_ms = {
        m["title"]: m["number"]
        for m in _api("GET", f"{API_BASE}/milestones?state=all&per_page=100", token)
    }
    for title, desc in MILESTONES:
        if title not in existing_ms:
            created = _api("POST", f"{API_BASE}/milestones", token, {"title": title, "description": desc, "state": "open"})
            existing_ms[title] = created["number"]
            print(f"Created milestone #{created['number']}: {title}")
        else:
            print(f"Milestone exists #{existing_ms[title]}: {title}")

    # 2. Labels
    existing_labels = {
        lbl["name"].lower(): lbl["name"]
        for lbl in _api("GET", f"{API_BASE}/labels?per_page=100", token)
    }
    for name, color, desc in LABELS:
        if name.lower() not in existing_labels:
            _api("POST", f"{API_BASE}/labels", token, {"name": name, "color": color, "description": desc})
            print(f"Created label: {name}")

    # 3. Issues (no duplicates)
    existing_issues = _api("GET", f"{API_BASE}/issues?state=all&per_page=100", token)
    existing_titles = {i["title"].strip().lower(): i["number"] for i in existing_issues if "pull_request" not in i}
    for spec in INITIAL_ISSUES:
        t_low = spec["title"].strip().lower()
        if t_low in existing_titles:
            print(f"Issue exists #{existing_titles[t_low]}: {spec['title']}")
            continue
        payload = {
            "title": spec["title"],
            "body": spec["body"],
            "milestone": existing_ms[spec["milestone"]],
            "labels": spec["labels"],
            "assignees": spec["assignees"],
        }
        created = _api("POST", f"{API_BASE}/issues", token, payload)
        print(f"Created issue #{created['number']}: {spec['title']}")

    # 4. Check GraphQL Project v2 capability
    gql = {"query": "query { viewer { login projectsV2(first: 10) { nodes { id title number url } } } }"}
    try:
        res = _api("POST", "https://api.github.com/graphql", token, gql)
        if "errors" in res:
            print("PROJECT_V2_STATUS: BLOCKED_INSUFFICIENT_SCOPES", res["errors"][0]["message"])
        else:
            print("PROJECT_V2_STATUS: OK", res["data"]["viewer"]["projectsV2"]["nodes"])
    except urllib.error.HTTPError as exc:
        print(f"PROJECT_V2_STATUS: HTTP_{exc.code}")


if __name__ == "__main__":
    main()
