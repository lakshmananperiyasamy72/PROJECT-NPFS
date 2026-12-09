# Contributing to NPFS (NIT Inventory)

Guidelines for branch collaboration, Git hygiene, database migration safety, and CI verification.

## 1. Branch Workflow

Work on dedicated short-lived branches and merge into `main` through Pull Requests after all checks pass:

- `feature/<topic>` — new UI or backend capabilities
- `fix/<topic>` — bug fixes and permission/workflow patches
- `chore/<topic>` — CI, Docker, dependency, and repository maintenance
- `integration/<topic>` — combining coordinated frontend and backend feature branches

Before starting or merging work:

```bash
git status
git fetch origin
git checkout -b feature/<topic> origin/main
```

Never force-push `main`, discard another developer's uncommitted changes, or commit directly to `main` without running full regression checks.

## 2. Gitignore & Tracked Artifacts

**Never commit local secrets, uploaded files, database dumps, or build outputs:**

- `.env`, `.env.*` (keep `backend/.env.example` tracked)
- `*.db`, `*.sqlite*`, `*.sql`, `*.dump`, `*.bak`, `backups/`
- `Data_Of_Users/` (local institution CSV imports)
- `backend/storage/` (uploaded documents, PDFs, signatures)
- `node_modules/`, `dist/`, `__pycache__/`, `.pytest_cache/`, `*.tsbuildinfo`, `*.log`, IDE folders

**Always keep tracked:**

- Frontend & backend source code
- `backend/.env.example`
- `Dockerfile` files and `docker-compose.yml`
- `backend/requirements.txt`, `frontend/package.json`, and `frontend/package-lock.json`
- `backend/alembic/` migrations and `backend/alembic.ini`
- Automated tests in `backend/tests/`

Before staging files, inspect `git status` and ensure no ignored or sensitive files are force-added.

## 3. Database & Migration Safety

- Persistent PostgreSQL state lives in the named Docker volume `nitinventory_pgdata`, and uploaded files live in `./backend/storage`.
- **Never run `docker compose down -v`** on an environment whose database or records need to be preserved.
- `backend/seed.py` skips re-seeding whenever users already exist unless `RESET_DEMO_DATA=true` is explicitly provided. Keep `RESET_DEMO_DATA=false` on all persistent databases.
- Every schema change must include a backward-compatible, idempotent Alembic revision in `backend/alembic/versions/` (inspect existing tables/columns/indexes via `sa.inspect(op.get_bind())` before DDL changes) and be verified against populated test data before merging.

## 4. Dependency Stability

- Update `frontend/package-lock.json` alongside `frontend/package.json`; Docker builds and CI enforce `npm ci` against the committed lockfile.
- Keep `backend/requirements.txt` pinned cleanly; avoid unrelated package upgrades when fixing bugs or adding features.

## 5. Verification & Branch Protection

CI (`.github/workflows/ci.yml`) runs automatically on Pull Requests targeting `main` and pushes to `main`:

1. **Backend Tests & Migrations (`backend`)** — fresh PostgreSQL 16 service (`nitinventory_test`), `python seed.py`, `alembic upgrade head`, idempotency re-run, and `pytest -v`.
2. **Frontend Lockfile Install & Build (`frontend`)** — Node 20 `npm ci` and `npm run build`.
3. **Docker Compose & Image Build Check (`docker`)** — `docker compose config -q` plus `backend` and `frontend` image builds.

Recommended GitHub repository settings (`Settings -> Branches -> Branch protection rules` on `main`):

- Require a pull request before merging
- Require status checks to pass before merging:
  - `Backend Tests & Migrations`
  - `Frontend Lockfile Install & Build`
  - `Docker Compose & Image Build Check`
- Do not allow force pushes or branch deletions on `main`
