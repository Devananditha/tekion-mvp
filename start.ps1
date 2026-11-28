param(
    [switch]$Reinstall
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
}
if (-not (Test-Path "frontend\.env") -and (Test-Path "frontend\.env.example")) {
    Copy-Item "frontend\.env.example" "frontend\.env"
}

if (-not (Test-Path ".venv")) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3.11 -m venv .venv
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        python -m venv .venv
    } else {
        throw "Python 3.11+ is required to create .venv."
    }
}

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$BackendReady = $false
if (-not $Reinstall) {
    try {
        & $VenvPython -c "import fastapi, uvicorn, pydantic, ortools, pytest, httpx, setuptools, wheel, app.main" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $BackendReady = $true }
    } catch {
        $BackendReady = $false
    }
}

if (-not $BackendReady) {
    & $VenvPython -m pip install -r backend\requirements.txt
    & $VenvPython -m pip install --no-build-isolation --no-deps -e backend
}

if ($Reinstall -or -not (Test-Path "frontend\node_modules")) {
    Push-Location frontend
    if (Test-Path "package-lock.json") {
        npm ci
    } else {
        npm install
    }
    Pop-Location
}

Write-Host "Starting PRAVEX Frontend (http://localhost:5173) and Backend API (http://localhost:8000/docs)..."
$FrontendProc = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory "$PSScriptRoot\frontend" -NoNewWindow -PassThru
try {
    & $VenvPython -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload --reload-dir backend\app
} finally {
    if ($FrontendProc -and -not $FrontendProc.HasExited) {
        cmd /c "taskkill /PID $($FrontendProc.Id) /T /F >nul 2>&1"
    }
}
