"""Configure the 'NPFS Quality Gate' in SonarQube Server or SonarCloud via REST API."""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request


SONAR_HOST = os.getenv("SONAR_HOST_URL", "http://127.0.0.1:9000").rstrip("/")
SONAR_TOKEN = os.getenv("SONAR_TOKEN", "").strip()
PROJECT_KEY = os.getenv("SONAR_PROJECT_KEY", "lakshmananperiyasamy72_PROJECT-NPFS")
ORGANIZATION = os.getenv("SONAR_ORGANIZATION", "lakshmananperiyasamy72" if "sonarcloud.io" in SONAR_HOST else "").strip()
GATE_NAME = "NPFS Quality Gate"

# Proposed new-code targets
CONDITIONS = [
    ("new_security_rating", "GT", "1"),       # No newly introduced vulnerabilities >= B (A only)
    ("new_reliability_rating", "GT", "1"),    # No new blocker/critical reliability bugs
    ("new_coverage", "LT", "80"),             # New-code coverage target: 80%
    ("new_duplicated_lines_density", "GT", "3"),  # New-code duplication <= 3%
    ("new_security_hotspots_reviewed", "LT", "100"),  # Review actionable security hotspots
]


def _sonar_req(method: str, path: str, params: dict | None = None) -> dict:
    url = f"{SONAR_HOST}{path}"
    data = urllib.parse.urlencode(params or {}).encode() if method == "POST" else None
    if method == "GET" and params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    auth = base64.b64encode(f"{SONAR_TOKEN}:".encode()).decode()
    req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if raw else {}


def main() -> None:
    if not SONAR_TOKEN:
        raise SystemExit("SONAR_TOKEN environment variable is required.")

    org_params = {"organization": ORGANIZATION} if ORGANIZATION else {}
    gates = _sonar_req("GET", "/api/qualitygates/list", org_params or None).get("qualitygates", [])
    existing = next((g for g in gates if g["name"] == GATE_NAME), None)
    gate_id: str | None = None
    if existing:
        if ORGANIZATION:
            gate_id = str(existing["id"])
        print(f"Found existing Quality Gate '{GATE_NAME}'" + (f" (id={gate_id})" if gate_id else ""))
    else:
        created = _sonar_req("POST", "/api/qualitygates/create", {"name": GATE_NAME, **org_params})
        if ORGANIZATION:
            gate_id = str(created["id"])
        print(f"Created Quality Gate '{created.get('name', GATE_NAME)}'" + (f" (id={gate_id})" if gate_id else ""))

    show_params = {"id": gate_id, **org_params} if (ORGANIZATION and gate_id) else {"name": GATE_NAME}
    detail = _sonar_req("GET", "/api/qualitygates/show", show_params)
    current_metrics = {c["metric"]: c for c in detail.get("conditions", [])}
    for metric, op, error in CONDITIONS:
        if metric in current_metrics:
            _sonar_req("POST", "/api/qualitygates/update_condition", {"id": current_metrics[metric]["id"], "metric": metric, "op": op, "error": error, **org_params})
        else:
            gate_ref = {"gateId": gate_id, **org_params} if (ORGANIZATION and gate_id) else {"gateName": GATE_NAME}
            _sonar_req("POST", "/api/qualitygates/create_condition", {**gate_ref, "metric": metric, "op": op, "error": error})
        print(f"Configured condition: {metric} {op} {error}")

    existing_proj = _sonar_req("GET", "/api/projects/search", {"projects": PROJECT_KEY, **org_params})
    if not existing_proj.get("components"):
        _sonar_req("POST", "/api/projects/create", {"project": PROJECT_KEY, "name": PROJECT_KEY, **org_params})
        print(f"Provisioned Sonar project '{PROJECT_KEY}'")

    select_ref = {"gateId": gate_id, **org_params} if (ORGANIZATION and gate_id) else {"gateName": GATE_NAME}
    _sonar_req("POST", "/api/qualitygates/select", {"projectKey": PROJECT_KEY, **select_ref})
    print(f"Bound '{GATE_NAME}' to project '{PROJECT_KEY}'")


if __name__ == "__main__":
    main()
