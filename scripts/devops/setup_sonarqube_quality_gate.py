"""Configure the 'NPFS Quality Gate' in SonarQube Server or SonarCloud via REST API."""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request


SONAR_HOST = os.getenv("SONAR_HOST_URL", "http://127.0.0.1:9000").rstrip("/")
SONAR_TOKEN = os.getenv("SONAR_TOKEN", "").strip()
PROJECT_KEY = os.getenv("SONAR_PROJECT_KEY", "PROJECT-NPFS")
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

    gates = _sonar_req("GET", "/api/qualitygates/list").get("qualitygates", [])
    existing = next((g for g in gates if g["name"] == GATE_NAME), None)
    if existing:
        gate_id = existing["id"]
        print(f"Found existing Quality Gate '{GATE_NAME}' (id={gate_id})")
    else:
        created = _sonar_req("POST", "/api/qualitygates/create", {"name": GATE_NAME})
        gate_id = created["id"]
        print(f"Created Quality Gate '{GATE_NAME}' (id={gate_id})")

    detail = _sonar_req("GET", "/api/qualitygates/show", {"name": GATE_NAME})
    current_metrics = {c["metric"]: c for c in detail.get("conditions", [])}
    for metric, op, error in CONDITIONS:
        if metric in current_metrics:
            _sonar_req("POST", "/api/qualitygates/update_condition", {"id": current_metrics[metric]["id"], "metric": metric, "op": op, "error": error})
        else:
            _sonar_req("POST", "/api/qualitygates/create_condition", {"gateName": GATE_NAME, "metric": metric, "op": op, "error": error})
        print(f"Configured condition: {metric} {op} {error}")

    _sonar_req("POST", "/api/qualitygates/select", {"projectKey": PROJECT_KEY, "gateName": GATE_NAME})
    print(f"Bound '{GATE_NAME}' to project '{PROJECT_KEY}'")


if __name__ == "__main__":
    main()
