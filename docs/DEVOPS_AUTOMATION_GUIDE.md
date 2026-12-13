# NPFS DevOps, QA Automation & Project Management Guide

## 1. Architecture Overview
- **GitHub Milestones (`M1`–`M6`) & Issues**: Track module deliverables for Developer 1 (`@ramanan-sethuraman`: Budget, AA, Supporting Approvals, Institutional Rules), Developer 2 (`@rahulyadav54`: PR, Stores, Tendering, TE, FS, PO, GRN, Assets, Bill Passing), and Team Leader (`@lakshmananperiyasamy72`: Policy, Integration, Security, Final Acceptance).
- **Automated Daily Task Allocation (`9:00 AM IST` / `03:30 UTC`)**: `.github/workflows/daily-task-and-reports.yml` runs `scripts/devops/daily_task_allocator.py` to assign eligible backlog issues by module ownership, priority, and capacity, flag overdue tasks (`>5d`), and post developer workload summaries to `[NPFS] Daily & Weekly Status Reports`.
- **Daily (`5:30 PM IST`) & Weekly (`Friday 5:30 PM IST`) Reports**: `scripts/devops/generate_status_report.py` publishes factual issue, PR, conflict, milestone, and CI summaries.
- **CI/CD Pipeline (`.github/workflows/ci.yml`)**:
  1. `Alembic Migration Graph Validation` (`scripts/devops/check_alembic_graph.py`)
  2. `Backend Tests & Migrations` (fresh DB `seed.py` + `alembic upgrade head` × 2 + `pytest` JUnit XML & Coverage XML)
  3. `Frontend Lockfile Install & Build` (`npm ci && npm run build`)
  4. `Docker Compose & Image Build Check`
  5. `Playwright Smoke Tests` (on PRs) & `Playwright Milestone / Nightly Regression` (`2:00 AM IST` / manual dispatch)
  6. `SonarQube Analysis & Quality Gate` (when `SONAR_TOKEN` secret is configured)
- **Automated Code Review**: `.coderabbit.yaml` + `.github/CODEOWNERS` + `.github/PULL_REQUEST_TEMPLATE.md` + 7 `.github/ISSUE_TEMPLATE/*.yml` forms.

---

## 2. Windows PowerShell QA Commands
Run from `D:\Internship\NITT\New folder (2)\SP`:

- **One-Time WSL QA Virtual Environment Setup** *(preserves `/opt/sp_venv312`)*:
  ```powershell
  wsl bash "/mnt/d/Internship/NITT/New folder (2)/SP/scripts/devops/setup_wsl_qa_venv.sh"
  ```
  Creates `$HOME/.venvs/npfs-qa/bin/python` (writable for both root and non-root WSL users) with `backend/requirements.txt`, `backend/requirements-dev.txt` (`pytest-cov`, `pytest-playwright`, `playwright`), and Chromium + Linux browser deps.

- **One-Time Isolated QA PostgreSQL Database Setup** *(never use the shared app DB; `backend/tests` resets test tables)*:
  ```powershell
  # Start/reuse an isolated PostgreSQL 16 instance on 127.0.0.1:5432 (e.g., sp_test Docker DB) and create sp_test_qa_test:
  docker exec sp_test-db-test-1 psql -U nitinventory -d postgres -c "CREATE DATABASE sp_test_qa_test;"
  # Or pass a custom isolated DB via -DatabaseUrl:
  .\scripts\local_qa.ps1 -Milestone all -DatabaseUrl "postgresql+asyncpg://nitinventory:nitinventory_secret@127.0.0.1:5432/sp_test_qa_test"
  ```

- **Check Alembic Migration Heads & Graph**:
  ```powershell
  wsl --cd "/mnt/d/Internship/NITT/New folder (2)/SP" bash -lc '$HOME/.venvs/npfs-qa/bin/python scripts/devops/check_alembic_graph.py'
  ```
- **Run Complete Local QA Pipeline**:
  ```powershell
  .\scripts\local_qa.ps1 -Milestone all
  # Or without live browser servers:
  .\scripts\local_qa.ps1 -Milestone all -SkipPlaywright
  ```
- **Run Milestone-Specific Tests (`m1`..`m6`)**:
  ```powershell
  .\scripts\local_qa.ps1 -Milestone m1
  ```
- **Run Backend Pytest Directly (WSL, isolated QA DB)**:
  ```powershell
  wsl --cd "/mnt/d/Internship/NITT/New folder (2)/SP/backend" bash -lc 'TEST_DATABASE_URL="postgresql+asyncpg://nitinventory:nitinventory_secret@127.0.0.1:5432/sp_test_qa_test" $HOME/.venvs/npfs-qa/bin/python -m pytest -v --tb=short --junitxml=reports/junit-backend.xml --cov=app --cov-report=xml:reports/coverage.xml'
  ```
- **Run Playwright Smoke / Headed Debug (against an isolated QA stack)**:
  Start an isolated backend + frontend pointed at `sp_test_qa_test` and a disposable `STORAGE_PATH` (do not point browser tests at a shared/review instance):
  ```powershell
  # Example: start isolated QA backend & frontend on dedicated ports (e.g. 18000 / 15173)
  # Then pass NPFS_BASE_URL and NPFS_API_BASE_URL explicitly:
  # Headless smoke
  wsl --cd "/mnt/d/Internship/NITT/New folder (2)/SP" bash -lc 'NPFS_BASE_URL="http://localhost:15173" NPFS_API_BASE_URL="http://localhost:18000" PYTHONPATH=. $HOME/.venvs/npfs-qa/bin/python -m pytest -c e2e/pytest.ini --rootdir=. e2e/tests -m smoke'
  # Headed local debug
  wsl --cd "/mnt/d/Internship/NITT/New folder (2)/SP" bash -lc 'PW_HEADED=1 NPFS_BASE_URL="http://localhost:15173" NPFS_API_BASE_URL="http://localhost:18000" PYTHONPATH=. $HOME/.venvs/npfs-qa/bin/python -m pytest -c e2e/pytest.ini --rootdir=. e2e/tests -m m1'
  ```
- **View Playwright Traces / Failure Artifacts**:
  ```powershell
  Get-ChildItem test-results\playwright
  ```
- **Start Local SonarQube Server & Run Analysis**:
  ```powershell
  docker compose -f docker-compose.sonarqube.yml up -d
  # Open http://127.0.0.1:9000, generate token, then:
  $env:SONAR_TOKEN="<your-token>"
  python scripts\devops\setup_sonarqube_quality_gate.py
  .\scripts\local_qa.ps1 -SkipPlaywright -Sonar
  ```

---

## 3. GitHub Project Views & Required Owner Configuration
Create/authorize the following owner-level items (cannot be provisioned with a repo-only token without `project` scope / App install):

1. **GitHub Project v2 (`NPFS - Development and QA Management`)**:
   - Grant a PAT with `repo`, `read:project`, `project` scopes and save as GitHub Actions secret `PROJECT_PAT`.
   - Status options: `Backlog`, `To Do`, `In Progress`, `Code Review`, `Testing`, `Blocked`, `Ready to Merge`, `Done`.
   - Custom fields: `Task ID`, `Module`, `Assigned Developer`, `Priority`, `Milestone`, `Estimated Effort`, `Start Date`, `Due Date`, `Review Status`, `Testing Status`, `Blocker`, `Completion Date`.
   - Views: `1. Daily Task Board`, `2. Developer-wise Tasks`, `3. Milestone Progress`, `4. Pending Reviews`, `5. Failed CI Checks`, `6. Blocked Tasks`, `7. Completed Tasks`, `8. Weekly Progress`.
2. **CodeRabbit GitHub App**:
   - Install CodeRabbit on `lakshmananperiyasamy72/PROJECT-NPFS` via GitHub Marketplace; `.coderabbit.yaml` will activate automatically on PRs.
3. **SonarQube / SonarCloud**:
   - Add `SONAR_TOKEN` in **Repository Settings → Secrets and variables → Actions** (and `SONAR_HOST_URL` variable if using a reachable SonarQube Server instead of `https://sonarcloud.io`).
4. **Branch Protection on `main`**:
   - Configure required status checks (`Alembic Migration Graph Validation`, `Backend Tests & Migrations`, `Frontend Lockfile Install & Build`, `Docker Compose & Image Build Check`, `Playwright Smoke Tests`), require 1 Team Leader / CODEOWNER approval, and disallow force-pushes.
