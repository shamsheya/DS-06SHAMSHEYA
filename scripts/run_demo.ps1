# Windows equivalent of run_demo.sh, without Docker.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:MPLCONFIGDIR = Join-Path $PWD ".cache\mpl"
$py = ".venv\Scripts\python.exe"
function Assert-Ok { if ($LASTEXITCODE -ne 0) { throw "Last command failed with exit code $LASTEXITCODE" } }

Write-Host "[info] Generating synthetic data"
& $py -m src.data_generator --out data; Assert-Ok
Write-Host "[info] Training initial model"
& $py -m src.cli init-model --config config.yaml; Assert-Ok
Write-Host "[info] Running drift monitor"
& $py -m src.cli run-monitor --config config.yaml; Assert-Ok
Write-Host "[done] Charts at .\outputs\charts, models at .\models"
