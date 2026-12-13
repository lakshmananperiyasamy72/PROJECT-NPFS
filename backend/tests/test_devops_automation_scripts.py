"""Focused unit tests for PR #21 DevOps automation scripts (mocked HTTP/GraphQL, no live GitHub calls)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEVOPS_DIR = REPO_ROOT / "scripts" / "devops"
if not DEVOPS_DIR.exists():
    pytest.skip("scripts/devops not present in backend-only Docker build context", allow_module_level=True)
if str(DEVOPS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVOPS_DIR))

import daily_task_allocator as dta  # noqa: E402
import generate_status_report as gsr  # noqa: E402
import setup_sonarqube_quality_gate as ssqg  # noqa: E402
import sync_project_status as sps  # noqa: E402


def test_linked_issues_separates_refs_from_closing_keywords():
    pr = {"title": "feat: partial work Refs #42, disclose #99", "body": "Fixes #19 and closes #20."}
    assert sps._linked_issues_from_pr(pr, closing_only=True) == [19, 20]
    assert sps._linked_issues_from_pr(pr, closing_only=False) == [19, 20, 42]


def test_latest_tl_decision_ignores_commented_and_uses_latest_decisive_review():
    reviews = [
        {"user": {"login": "lakshmananperiyasamy72"}, "state": "APPROVED"},
        {"user": {"login": "lakshmananperiyasamy72"}, "state": "CHANGES_REQUESTED"},
        {"user": {"login": "lakshmananperiyasamy72"}, "state": "COMMENTED"},
    ]
    with patch.object(sps, "api_paginated", return_value=reviews):
        assert sps._latest_tl_decision(21, "tok") is False

    reviews.append({"user": {"login": "lakshmananperiyasamy72"}, "state": "APPROVED"})
    with patch.object(sps, "api_paginated", return_value=reviews):
        assert sps._latest_tl_decision(21, "tok") is True


def test_comment_once_paginates_before_posting():
    with patch.object(sps, "api_paginated", return_value=[{"body": "other"}, {"body": "<!-- npfs-ci-fail-abc -->"}]), \
         patch.object(sps, "api_json") as mock_post:
        sps._comment_once(21, "npfs-ci-fail-abc", "alert", "tok")
        mock_post.assert_not_called()


def test_sync_project_v2_missing_option_preserves_schema_without_mutation():
    gql_data = {
        "user": {
            "projectV2": {
                "id": "P1",
                "number": 1,
                "title": "NPFS",
                "url": "https://github.com/users/u/projects/1",
                "fields": {
                    "nodes": [
                        {"id": "F1", "name": "Status", "options": [{"id": "O1", "name": "Todo"}]}
                    ]
                },
            }
        }
    }
    with patch.object(sps, "graphql", return_value=gql_data) as mock_gql:
        sps._sync_project_v2_status("ITEM_NODE", "status:code-review", "pat")
        assert mock_gql.call_count == 1  # Query only; never calls updateProjectV2Field


def test_recompute_pr_readiness_ignores_closed_prs():
    with patch.object(sps, "_set_status_label") as mock_set:
        sps._recompute_pr_readiness({"number": 21, "state": "closed", "head": {"sha": "abc"}}, "tok", "")
        mock_set.assert_not_called()


def test_workflow_run_ignores_stale_sha(tmp_path, monkeypatch):
    ev = {
        "action": "completed",
        "workflow_run": {"name": "NPFS CI", "conclusion": "success", "head_sha": "oldsha", "html_url": "https://x"},
    }
    # Workflow_run payload lists PR #21, whose current head is newsha
    ev["workflow_run"]["pull_requests"] = [{"number": 21}]
    ev_file = tmp_path / "ev.json"
    ev_file.write_text(json.dumps(ev), encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev_file))

    with patch.object(sps, "api_json", return_value={"number": 21, "state": "open", "head": {"sha": "newsha"}}), \
         patch.object(sps, "_recompute_pr_readiness") as mock_recompute:
        sps.main()
        mock_recompute.assert_not_called()


def test_issue_assigned_preserves_active_status(tmp_path, monkeypatch):
    ev = {
        "action": "assigned",
        "issue": {
            "number": 19,
            "assignees": [{"login": "ramanan-sethuraman"}],
            "labels": [{"name": "status:in-progress"}],
        },
    }
    ev_file = tmp_path / "ev.json"
    ev_file.write_text(json.dumps(ev), encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issues")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev_file))

    with patch.object(sps, "_set_status_label") as mock_set:
        sps.main()
        mock_set.assert_not_called()


def test_issue_intake_normalizes_form_fields_and_preserves_explicit_assignee():
    issue = {
        "number": 55,
        "body": "### Module\n\nAdministrative Approvals\n\n### Priority\n\nP1 - High\n\n### Assigned Developer\n\nramanan-sethuraman\n",
        "labels": [{"name": "status:backlog"}],
        "assignees": [],
    }
    with patch.object(sps, "api_json") as mock_api:
        updated = sps._normalize_issue_intake(issue, "tok")
        assert "module:aa" in updated
        assert "priority:p1-high" in updated
        assert any(call.args[1].endswith("/assignees") for call in mock_api.call_args_list)


def test_daily_allocator_paginates_and_syncs_project_v2(monkeypatch):
    # 100 active tasks on page 1+2 for dev1 (5 active -> at cap), 1 unassigned backlog task for dev2 on page 2
    issues = [
        {
            "number": i,
            "title": f"Active {i}",
            "updated_at": "2026-12-13T00:00:00Z",
            "labels": [{"name": "status:in-progress"}],
            "assignees": [{"login": "ramanan-sethuraman"}],
        }
        for i in range(1, 6)
    ] + [
        {
            "number": 105,
            "node_id": "N_105",
            "title": "Backlog M2",
            "updated_at": "2026-12-13T00:00:00Z",
            "labels": [{"name": "status:backlog"}, {"name": "module:pr-tendering"}, {"name": "priority:p1-high"}],
            "assignees": [],
        }
    ]
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("PROJECT_PAT", "pat")
    monkeypatch.setenv("PUBLISH_TO_GITHUB", "false")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    with patch.object(dta, "api_paginated", return_value=issues), \
         patch.object(dta, "api_json") as mock_api, \
         patch.object(dta, "_sync_project_v2_status") as mock_proj:
        dta.main()
        mock_proj.assert_called_once_with("N_105", "status:todo", "pat")
        assert any(call.args[1].endswith("/issues/105/assignees") for call in mock_api.call_args_list)


def test_status_report_fetches_pr_details_for_conflicts_and_unknown(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("PUBLISH_TO_GITHUB", "false")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    prs = [{"number": 21, "title": "PR21", "head": {"ref": "b"}, "base": {"ref": "main"}}]
    with patch.object(gsr, "api_paginated", side_effect=[[], prs, []]), \
         patch.object(gsr, "api_json", side_effect=[
             {"number": 21, "mergeable": None, "mergeable_state": "unknown"},
             {"workflow_runs": []},
         ]):
        gsr.main()
    out = capsys.readouterr().out
    assert "0 dirty, 1 unknown" in out


def test_sonar_quality_gate_cloud_uses_org_and_gate_id(monkeypatch):
    monkeypatch.setattr(ssqg, "SONAR_TOKEN", "tok")
    monkeypatch.setattr(ssqg, "SONAR_HOST", "https://sonarcloud.io")
    monkeypatch.setattr(ssqg, "ORGANIZATION", "lakshmananperiyasamy72")
    monkeypatch.setattr(ssqg, "PROJECT_KEY", "lakshmananperiyasamy72_PROJECT-NPFS")
    calls = []

    def fake_req(method, path, params=None):
        calls.append((method, path, params))
        if path == "/api/qualitygates/list":
            return {"qualitygates": [{"id": "42", "name": ssqg.GATE_NAME}]}
        if path == "/api/qualitygates/show":
            return {"conditions": []}
        return {}

    with patch.object(ssqg, "_sonar_req", side_effect=fake_req):
        ssqg.main()
    assert any(p == "/api/qualitygates/select" and prms.get("gateId") == "42" and prms.get("organization") == "lakshmananperiyasamy72" for _, p, prms in calls)


def test_sonar_quality_gate_server_mode_without_gate_id(monkeypatch):
    monkeypatch.setattr(ssqg, "SONAR_TOKEN", "tok")
    monkeypatch.setattr(ssqg, "SONAR_HOST", "http://127.0.0.1:9000")
    monkeypatch.setattr(ssqg, "ORGANIZATION", "")
    monkeypatch.setattr(ssqg, "PROJECT_KEY", "PROJECT-NPFS")
    calls = []

    def fake_req(method, path, params=None):
        calls.append((method, path, params))
        if path == "/api/qualitygates/list":
            return {"qualitygates": [{"name": ssqg.GATE_NAME}]}
        if path == "/api/qualitygates/show":
            return {"conditions": []}
        return {}

    with patch.object(ssqg, "_sonar_req", side_effect=fake_req):
        ssqg.main()
    assert any(p == "/api/qualitygates/select" and prms.get("gateName") == ssqg.GATE_NAME for _, p, prms in calls)


def test_latest_ci_conclusion_keeps_running_run_in_testing():
    runs = {"workflow_runs": [
        {"name": "NPFS CI", "status": "in_progress", "conclusion": None},
        {"name": "NPFS CI", "status": "completed", "conclusion": "success"},
    ]}
    with patch.object(sps, "api_json", return_value=runs):
        assert sps._latest_ci_conclusion("sha1", "tok") == "in_progress"


def test_sonar_quality_gate_provisions_missing_and_preserves_existing(monkeypatch):
    monkeypatch.setattr(ssqg, "SONAR_TOKEN", "tok")
    monkeypatch.setattr(ssqg, "SONAR_HOST", "http://127.0.0.1:9000")
    monkeypatch.setattr(ssqg, "ORGANIZATION", "")
    monkeypatch.setattr(ssqg, "PROJECT_KEY", "PROJECT-NPFS")

    for existing_components, expect_create in [([], True), ([{"key": "PROJECT-NPFS"}], False)]:
        calls = []

        def fake_req(method, path, params=None):
            calls.append((method, path, params))
            if path == "/api/qualitygates/list":
                return {"qualitygates": [{"name": ssqg.GATE_NAME}]}
            if path == "/api/qualitygates/show":
                return {"conditions": []}
            if path == "/api/projects/search":
                return {"components": existing_components}
            return {}

        with patch.object(ssqg, "_sonar_req", side_effect=fake_req):
            ssqg.main()
        created = any(p == "/api/projects/create" for _, p, _ in calls)
        assert created is expect_create


def test_workflow_run_in_progress_and_delayed_completed_attempt(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.delenv("PROJECT_PAT", raising=False)
    pr_obj = {"number": 21, "state": "open", "head": {"sha": "sha1"}, "body": "Refs #19", "node_id": "PR_1"}

    for action in ("in_progress", "completed"):
        ev_file = tmp_path / f"{action}.json"
        ev_file.write_text(json.dumps({
            "action": action,
            "workflow_run": {
                "name": "NPFS CI",
                "head_sha": "sha1",
                "conclusion": "success" if action == "completed" else None,
                "pull_requests": [{"number": 21}],
                "html_url": "https://example.invalid/run/1",
            },
        }), encoding="utf-8")
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev_file))

        def fake_api(method, url, token, payload=None):
            if url.endswith("/pulls/21"):
                return pr_obj
            if "/actions/runs?" in url:
                return {"workflow_runs": [{"name": "NPFS CI", "status": "in_progress", "conclusion": None}]}
            return {}

        with patch.object(sps, "api_json", side_effect=fake_api), patch.object(sps, "_set_status_label") as set_lbl:
            sps.main()
        set_lbl.assert_called_with(19, "status:testing", "tok", "")
