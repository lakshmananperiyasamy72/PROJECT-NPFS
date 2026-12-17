param(
    [ValidateSet("all", "m1", "m2", "m3", "m4", "m5", "m6")]
    [string]$Milestone = "all",
    [switch]$SkipPlaywright,
    [switch]$Sonar,
    [string]$QaPython = "",
    [string]$BaseUrl = "http://localhost:5174",
    [string]$BackendHealthUrl = "http://localhost:8000/health",
    [string]$DatabaseUrl = "postgresql+asyncpg://nitinventory:nitinventory_secret@127.0.0.1:5432/sp_test_qa_test",
    [string]$StoragePath = "/tmp/npfs_local_qa_storage"
)

$ErrorActionPreference = "Stop"
if (-not $QaPython) {
    $QaPython = (wsl bash -lc 'echo "$HOME/.venvs/npfs-qa/bin/python"').Trim()
}
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$wslRoot = "/mnt/" + $RepoRoot.Path.Substring(0, 1).ToLower() + $RepoRoot.Path.Substring(2).Replace("\", "/")

function Fail-Step {
    param([string]$StepName, [int]$Code)
    Write-Host "ERROR: Step '$StepName' failed with exit code $Code." -ForegroundColor Red
    exit $Code
}

function Invoke-NativeStep {
    param([string]$StepName, [scriptblock]$Action)
    & $Action
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        Fail-Step -StepName $StepName -Code $code
    }
}

Write-Host "=== NPFS Local QA Pipeline (Milestone: $Milestone) ===" -ForegroundColor Cyan

# 0. Early Preflight: WSL QA interpreter + pytest-cov + pytest-playwright + service/DB checks
Write-Host "[0/5] Running QA interpreter & plugin preflight ($QaPython)..." -ForegroundColor Yellow
Invoke-NativeStep -StepName "QA Interpreter Preflight" -Action {
    wsl bash -c "test -x '$QaPython' && '$QaPython' -m pytest --help | grep -q -- '--cov' && '$QaPython' -m pytest --help | grep -q -- '--browser' && '$QaPython' -c 'import pytest_asyncio, playwright'"
}

if (-not $SkipPlaywright) {
    Write-Host "[0/5] Checking isolated QA service URLs ($BackendHealthUrl, $BaseUrl)..." -ForegroundColor Yellow
    try {
        $health = Invoke-WebRequest -Uri $BackendHealthUrl -UseBasicParsing -TimeoutSec 5
        if ($health.StatusCode -ne 200) {
            throw "Backend health returned status $($health.StatusCode)"
        }
        $ui = Invoke-WebRequest -Uri $BaseUrl -UseBasicParsing -TimeoutSec 5
        if ($ui.StatusCode -ge 400) {
            throw "Frontend URL returned status $($ui.StatusCode)"
        }
    } catch {
        Write-Host "ERROR: QA services are not reachable ($BackendHealthUrl / $BaseUrl). Start isolated QA backend+frontend or pass -SkipPlaywright." -ForegroundColor Red
        exit 1
    }
}

# 1. Alembic migration graph validation
Write-Host "[1/5] Checking Alembic migration graph..." -ForegroundColor Yellow
Invoke-NativeStep -StepName "Alembic Migration Graph Validation" -Action {
    wsl bash -c "cd '$wslRoot' && '$QaPython' scripts/devops/check_alembic_graph.py"
}

# 2. Frontend production build
Write-Host "[2/5] Running Frontend TypeScript + Vite build..." -ForegroundColor Yellow
Push-Location "$RepoRoot\frontend"
try {
    Invoke-NativeStep -StepName "Frontend Production Build" -Action {
        npm run build
    }
} finally {
    Pop-Location
}

# 3. Backend pytest + coverage (isolated QA DB & storage)
$milestoneBackendTargets = @{
    "m1" = "tests/test_administrative_approval.py tests/test_authority_assignment.py tests/test_budget_allocation.py tests/test_budget_category_deletion.py tests/test_budget_file_allocation_workflow.py tests/test_budget_reallocation.py tests/test_budget_role_scoping.py tests/test_budget_service.py tests/test_financial_year.py tests/test_institutional_forms_integration.py tests/test_institutional_rules.py tests/test_milestone1_workflow_e2e.py"
    "m2" = "tests/test_consultation_and_budget_initiation.py tests/test_hod_pr_initiation.py tests/test_pr_nominee_scoping.py tests/test_pr_quantity_locking.py tests/test_pr_source_of_fund.py tests/test_stores_workflow_permissions.py tests/test_multiple_superintendents.py"
    "m3" = "tests/test_committee_workflow.py tests/test_dynamic_evaluator.py tests/test_flow_engine.py tests/test_post_tender_review_defects.py tests/test_tech_committee.py"
    "m4" = "tests/test_cancellation.py tests/test_procurement_enhancements.py tests/test_strict_signing.py tests/test_documents.py"
    "m5" = "tests/test_asset_registry_features.py tests/test_asset_service.py tests/test_bill_passing_and_single_bid.py"
    "m6" = "tests/test_admin_category_restriction.py tests/test_migrations_and_smoke.py tests/test_regressions_fixes.py tests/test_user_title_and_designations.py"
}
$backendTargets = if ($Milestone -eq "all") { "tests" } else { $milestoneBackendTargets[$Milestone] }

Write-Host "[3/5] Running Backend pytest suite in WSL ($DatabaseUrl)..." -ForegroundColor Yellow
Invoke-NativeStep -StepName "Backend Pytest Regression ($Milestone)" -Action {
    wsl bash -c "cd '$wslRoot/backend' && mkdir -p reports '$StoragePath' && DATABASE_URL='$DatabaseUrl' TEST_DATABASE_URL='$DatabaseUrl' STORAGE_PATH='$StoragePath' SECRET_KEY='qa-local-secret-key' '$QaPython' -m pytest -v --tb=short $backendTargets --junitxml=reports/junit-backend.xml --cov=app --cov-report=xml:reports/coverage.xml --cov-report=term-missing"
}

# 4. Playwright E2E (explicitly targeting e2e/tests with e2e/pytest.ini)
if (-not $SkipPlaywright) {
    $pwMarkerArg = if ($Milestone -eq "all") { "" } elseif ($Milestone -eq "m6") { "-m smoke" } else { "-m $Milestone" }
    Write-Host "[4/5] Running Playwright Chromium tests (Milestone: $Milestone)..." -ForegroundColor Yellow
    Invoke-NativeStep -StepName "Playwright E2E ($Milestone)" -Action {
        wsl bash -c "cd '$wslRoot' && mkdir -p test-results/playwright && PYTHONPATH=. NPFS_BASE_URL='$BaseUrl' '$QaPython' -m pytest -c e2e/pytest.ini --rootdir=. e2e/tests $pwMarkerArg --junitxml=test-results/playwright/junit-playwright.xml"
    }
} else {
    Write-Host "[4/5] Skipping Playwright (-SkipPlaywright)." -ForegroundColor DarkGray
}

# 5. SonarQube (optional)
if ($Sonar) {
    Write-Host "[5/5] Running SonarQube scanner..." -ForegroundColor Yellow
    if (-not $env:SONAR_TOKEN) {
        Fail-Step -StepName "SonarQube Token Check" -Code 1
    }
    Invoke-NativeStep -StepName "SonarQube Scanner" -Action {
        sonar-scanner "-Dsonar.token=$env:SONAR_TOKEN"
    }
} else {
    Write-Host "[5/5] Skipping SonarQube (pass -Sonar to run)." -ForegroundColor DarkGray
}

Write-Host "=== NPFS Local QA Pipeline Completed ===" -ForegroundColor Green
