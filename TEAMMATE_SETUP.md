# Teammate Setup & Reproducible Workflow Guide

This guide ensures every teammate runs the exact same frontend, backend, database schema, and Admin-configured GeM AA workflow rules.

## 1. Pull the Tested Branch
```bash
git fetch origin
git checkout main
git pull origin main
```

## 2. Docker Compose Setup (Recommended)
Start PostgreSQL, Backend, and Frontend (which runs `python seed.py` and `alembic upgrade head` automatically):
```bash
docker compose up -d --build
```
Wait for `nitinventory-backend` to become healthy, then apply the sanitized, idempotent Academic GeM AA workflow configuration:
```bash
docker exec nitinventory-backend python seed_reproducible_workflows.py
```
Open the app at: **http://localhost:5174** (API: **http://localhost:8000**).

## 3. Manual / Local Non-Docker Setup
### Backend
```bash
cd backend
pip install -r requirements.txt
python seed.py
alembic upgrade head
python seed_reproducible_workflows.py
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend
```bash
cd frontend
npm ci
npm run build
npm run dev -- --host 0.0.0.0 --port 5173
```
Open **http://localhost:5173** (proxies `/api` to `http://localhost:8000` via `frontend/vite.config.ts`).

## 4. What `scripts/seed_reproducible_workflows.py` Configures
- **GeM: Upto Rs. 2,00,000**: `HOD` only.
- **GeM: Rs. 2,00,001 to Rs. 10,00,000 (`CAPEX (OH-35)` & default `others`)**: `HOD → Associate Dean P&D → Dean P&D → Director` (Internal Auditor removed).
- **Fund Ownership**: Ensures `CAPEX (OH-35)` ownership for `dean_pd` / `dean_budget`.
