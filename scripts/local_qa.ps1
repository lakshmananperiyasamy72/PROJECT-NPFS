param(
    [ValidateSet("all", "m1", "m2", "m3", "m4", "m5", "m6")]
    [string]$Milestone = "all",
    [switch]$SkipPlaywright,
    [switch]$Sonar
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Write-Host "=== NPFS Local QA Pipeline (Milestone: $Milestone) ===" -ForegroundColor Cyan

# 1. Alembic migration graph validation
Write-Host "[1/5] Checking Alembic migration graph..." -ForegroundColor Yellow
python "$RepoRoot\scripts\devops\check_alembic_graph.py"

# 2. Frontend production build
Write-Host "[2/5] Running Frontend TypeScript + Vite build..." -ForegroundColor Yellow
Push-Location "$RepoRoot\frontend"
npm run build
Pop-Location

# 3. Backend pytest + coverage
Write-Host "[3/5] Running Backend pytest suite in WSL (sp_test_qa_test)..." -ForegroundColor Yellow
$wslRoot = "/mnt/" + $RepoRoot.Path.Substring(0,1).ToLower() + $RepoRoot.Path.Substring(2).Replace("\", "/")
$markerArg = if ($Milestone -ne "all") { "-m $Milestone" } else { "" }
wsl bash -c "cd '$wslRoot/backend' && /opt/sp_venv312/bin/python -m pytest -v --tb=short $markerArg --junitxml=reports/junit-backend.xml --cov=app --cov-report=xml:reports/coverage.xml --cov-report=term-missing"

# 4. Playwright (optional)
if (-not $SkipPlaywright) {
    Write-Host "[4/5] Running Playwright Chromium tests..." -ForegroundColor Yellow
    $pwMarker = if ($Milestone -ne "all") { "-m $Milestone" } else { "-m smoke" }
    wsl bash -c "cd '$wslRoot' && /opt/sp_venv312/bin/python -m pytest -c e2e/pytest.ini $pwMarker"
} else {
    Write-Host "[4/5] Skipping Playwright (-SkipPlaywright)." -ForegroundColor DarkGray
}

# 5. SonarQube (optional)
if ($Sonar) {
    Write-Host "[5/5] Running SonarQube scanner..." -ForegroundColor Yellow
    if (-not $env:SONAR_TOKEN) {
        throw "Set `$env:SONAR_TOKEN before running with -Sonar."
    }
    sonar-scanner "-Dsonar.token=$env:SONAR_TOKEN"
} else {
    Write-Host "[5/5] Skipping SonarQube (pass -Sonar to run)." -ForegroundColor DarkGray
}

Write-Host "=== NPFS Local QA Pipeline Completed ===" -ForegroundColor Green
