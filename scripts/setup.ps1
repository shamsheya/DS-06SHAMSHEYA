# Windows setup: private Python 3.11 + virtual environment, all inside the project folder.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$cache = Join-Path $PWD ".cache"
New-Item -ItemType Directory -Force "$cache\tmp" | Out-Null
$env:TEMP = "$cache\tmp"; $env:TMP = "$cache\tmp"
$env:PIP_CACHE_DIR = "$cache\pip"; $env:UV_CACHE_DIR = "$cache\uv"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PWD ".python"
function Assert-Ok { if ($LASTEXITCODE -ne 0) { throw "Last command failed with exit code $LASTEXITCODE" } }

$uv = "$cache\uvenv\Scripts\uv.exe"
if (-not (Test-Path $uv)) {
    python -m venv "$cache\uvenv"; Assert-Ok
    & "$cache\uvenv\Scripts\python.exe" -m pip install -q uv; Assert-Ok
}
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $uv python install --no-bin --no-registry 3.11; Assert-Ok
    & $uv venv --seed --managed-python --python 3.11 .venv; Assert-Ok
}
& $uv pip install --python .venv\Scripts\python.exe -r requirements.txt -r requirements-dev.txt; Assert-Ok
Write-Host "[done] Next: .\scripts\run_demo.ps1 or .\scripts\run_dashboard.ps1"
