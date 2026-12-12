"""Static and Alembic ScriptDirectory validation to prevent broken migration graphs."""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"


def _extract_rev_and_down(py_file: Path) -> tuple[str | None, list[str]]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    rev = None
    downs: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "revision":
                    rev = ast.literal_eval(node.value)
                elif isinstance(target, ast.Name) and target.id == "down_revision":
                    val = ast.literal_eval(node.value)
                    if isinstance(val, str):
                        downs = [val]
                    elif isinstance(val, (tuple, list)):
                        downs = [str(x) for x in val if x]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            if node.target.id == "revision":
                rev = ast.literal_eval(node.value)
            elif node.target.id == "down_revision":
                val = ast.literal_eval(node.value)
                if isinstance(val, str):
                    downs = [val]
                elif isinstance(val, (tuple, list)):
                    downs = [str(x) for x in val if x]
    return rev, downs


def main() -> int:
    if not VERSIONS_DIR.exists():
        print(f"::error::Missing Alembic versions directory: {VERSIONS_DIR}")
        return 1

    seen_revs: dict[str, Path] = {}
    graph: dict[str, list[str]] = {}
    for py_file in sorted(VERSIONS_DIR.glob("*.py")):
        if py_file.name == "__init__.py":
            continue
        rev, downs = _extract_rev_and_down(py_file)
        if not rev:
            print(f"::error::Migration {py_file.name} is missing a 'revision' string.")
            return 1
        if rev in seen_revs:
            print(f"::error::Duplicate Alembic revision ID '{rev}' in {py_file.name} and {seen_revs[rev].name}")
            return 1
        seen_revs[rev] = py_file
        graph[rev] = downs

    # Missing parent check
    for rev, downs in graph.items():
        for parent in downs:
            if parent not in seen_revs:
                print(f"::error::Migration {rev} ({seen_revs[rev].name}) references missing down_revision '{parent}'.")
                return 1

    # Cycle detection (DFS 3-color)
    state: dict[str, int] = {}

    def _visit(node: str) -> bool:
        st = state.get(node, 0)
        if st == 1:
            return True
        if st == 2:
            return False
        state[node] = 1
        for parent in graph.get(node, []):
            if _visit(parent):
                print(f"::error::Circular dependency detected involving Alembic revision '{node}' -> '{parent}'.")
                return True
        state[node] = 2
        return False

    for rev in graph:
        if _visit(rev):
            return 1

    # Official Alembic ScriptDirectory single-head verification
    os.chdir(BACKEND_DIR)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    print(f"Alembic revisions: {len(seen_revs)}, heads: {heads}")
    if len(heads) != 1:
        print(f"::error::Expected exactly 1 Alembic head, found {len(heads)}: {heads}")
        return 1

    print(f"OK: Single Alembic head verified -> {heads[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
