#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
QA_VENV="${NPFS_QA_VENV:-$HOME/.venvs/npfs-qa}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if command -v uv >/dev/null 2>&1; then
  UV_BIN="$(command -v uv)"
elif [ -x /root/.local/bin/uv ]; then
  UV_BIN="/root/.local/bin/uv"
else
  echo "uv not found; falling back to python3.12 -m venv"
  UV_BIN=""
fi

if [ -n "$UV_BIN" ]; then
  "$UV_BIN" venv --python 3.12 --seed "$QA_VENV"
  "$UV_BIN" pip install --python "$QA_VENV/bin/python" -r "$REPO_ROOT/backend/requirements.txt" -r "$REPO_ROOT/backend/requirements-dev.txt"
else
  PY312="$(command -v python3.12 || true)"
  if [ -z "$PY312" ]; then
    echo "ERROR: python3.12 not found on PATH and uv is unavailable. Install Python 3.12 or uv." >&2
    exit 1
  fi
  "$PY312" -m venv "$QA_VENV"
  "$QA_VENV/bin/python" -m pip install --upgrade pip
  "$QA_VENV/bin/python" -m pip install -r "$REPO_ROOT/backend/requirements.txt" -r "$REPO_ROOT/backend/requirements-dev.txt"
fi

export PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT="${PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT:-120000}"
"$QA_VENV/bin/python" -m playwright install chromium
"$QA_VENV/bin/python" -m playwright install-deps chromium

echo "=== QA Interpreter Ready ==="
echo "Path: $QA_VENV/bin/python"
"$QA_VENV/bin/python" -m pytest --help | grep -E -- "--cov\b|--browser\b" | head -n 10
