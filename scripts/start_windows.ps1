# PRAVEX one-click start for Windows (PowerShell 5.1 or 7).
#   Double-click start_windows.bat, or run:  powershell -ExecutionPolicy Bypass -File scripts\start_windows.ps1
# Options:
#   -Test       run the full test suite once (no caches written) instead of starting the hub
#   -Port 8001  use a specific port (default: first free port from 8000)
#   -Clean      remove the virtual environment, node_modules and the demo database, then exit
# Low-disk friendly: pip and npm caches are not kept, and the built hub is reused when present.
param([switch]$Test, [int]$Port = 0, [switch]$Clean)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Say($msg) { Write-Host "[PRAVEX] $msg" -ForegroundColor Cyan }

if ($Clean) {
    foreach ($p in @(".venv", "frontend\node_modules", "pravex_hub.db", ".pytest_cache", ".mypy_cache", ".ruff_cache")) {
        if (Test-Path $p) { Remove-Item -Recurse -Force $p; Say "removed $p" }
    }
    exit 0
}

# ---------------------------------------------------------------- Python 3.12+
$py = $null
foreach ($cand in @("py -3.13", "py -3.12", "python")) {
    try {
        $v = & cmd /c "$cand -c ""import sys;print(sys.version_info[:2]>=(3,12))"" 2>nul"
        if ($v -eq "True") { $py = $cand; break }
    } catch { }
}
if (-not $py) { Write-Error "Python 3.12 or newer is required (https://www.python.org/downloads/). Tick 'Add python.exe to PATH'."; exit 1 }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Say "creating the virtual environment (.venv)"
    & cmd /c "$py -m venv .venv"
}
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
$env:PIP_NO_CACHE_DIR = "1"
$stamp = ".venv\.pravex-installed"
if (-not (Test-Path $stamp) -or ((Get-Item "pyproject.toml").LastWriteTime -gt (Get-Item $stamp).LastWriteTime)) {
    Say "installing Python packages (no cache kept)"
    & $venvPy -m pip install --no-cache-dir --upgrade pip | Out-Null
    & $venvPy -m pip install --no-cache-dir -e ".[test]"
    if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed"; exit 1 }
    New-Item -ItemType File -Force $stamp | Out-Null
}

if ($Test) {
    Say "running the test suite (pytest, no cache directory written)"
    $env:PYTHONDONTWRITEBYTECODE = "1"
    & $venvPy -m pytest -p no:cacheprovider -q tests
    exit $LASTEXITCODE
}

# ---------------------------------------------------------------- hub build (only when missing)
if (-not (Test-Path "frontend\dist\index.html")) {
    $node = Get-Command node -ErrorAction SilentlyContinue
    if (-not $node) { Write-Error "Node.js 20+ is needed once to build the hub (https://nodejs.org)."; exit 1 }
    Say "building the hub once (npm cache goes to a temp folder and is deleted)"
    $npmCache = Join-Path $env:TEMP "pravex-npm-cache"
    Push-Location frontend
    & npm ci --no-audit --no-fund --cache $npmCache
    if ($LASTEXITCODE -ne 0) { Pop-Location; Write-Error "npm ci failed"; exit 1 }
    & npm run build
    Pop-Location
    Remove-Item -Recurse -Force $npmCache -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------- free port
function Test-PortFree([int]$p) {
    $l = $null
    try { $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p); $l.Start(); return $true }
    catch { return $false }
    finally { if ($l) { $l.Stop() } }
}
if ($Port -eq 0) {
    foreach ($p in 8000..8020) { if (Test-PortFree $p) { $Port = $p; break } }
}
if ($Port -eq 0 -or -not (Test-PortFree $Port)) { Write-Error "No free port between 8000 and 8020. Close the other server or pass -Port."; exit 1 }

$env:PRAVEX_ENV = "dev"
$env:PRAVEX_WEB_DIST = (Join-Path $Root "frontend\dist")
$env:PRAVEX_DATABASE_URL = "sqlite:///" + ((Join-Path $Root "pravex_hub.db") -replace "\\", "/")
$env:PRAVEX_ENABLE_AI_INTAKE = "true"
$env:PYTHONDONTWRITEBYTECODE = "1"
$url = "http://127.0.0.1:$Port"
Say "starting PRAVEX on $url  (hub: /   driver view: /cabin.html)   Ctrl+C to stop"
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 4; Start-Process $u } -ArgumentList $url | Out-Null
Set-Location (Join-Path $Root "backend")
& $venvPy -m uvicorn pravex.api.app:create_app --factory --host 127.0.0.1 --port $Port
