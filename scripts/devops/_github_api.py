"""Shared GitHub REST, pagination, and GraphQL helpers for NPFS DevOps scripts."""
from __future__ import annotations

import json
import urllib.request
from typing import Any


def api_request(method: str, url: str, token: str, payload: Any = None) -> tuple[Any, dict[str, str]]:
    """Execute a GitHub REST/GraphQL request and return (decoded_json, lowercased_headers)."""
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
        headers = {k.lower(): v for k, v in resp.headers.items()}
        return (json.loads(raw) if raw else {}), headers


def api_json(method: str, url: str, token: str, payload: Any = None) -> Any:
    """Execute a GitHub REST request and return the parsed JSON body."""
    body, _ = api_request(method, url, token, payload)
    return body


def api_paginated(url: str, token: str) -> list[Any]:
    """Fetch every page of a GitHub REST list endpoint following Link rel='next' headers."""
    items: list[Any] = []
    next_url: str | None = url
    while next_url:
        batch, headers = api_request("GET", next_url, token)
        if not isinstance(batch, list):
            break
        items.extend(batch)
        link = headers.get("link", "")
        next_url = None
        for part in link.split(","):
            if 'rel="next"' in part:
                next_url = part.split(";")[0].strip().strip("<>")
                break
    return items


def graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    """Execute a GitHub GraphQL query or mutation and raise on errors."""
    res = api_json("POST", "https://api.github.com/graphql", token, {"query": query, "variables": variables})
    if "errors" in res:
        raise RuntimeError(f"GraphQL error: {res['errors']}")
    return res["data"]
