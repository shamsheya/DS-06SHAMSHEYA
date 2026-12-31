# Start the local dashboard. Stop it with Ctrl+C.
param([int]$Port = 8501)
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:MPLCONFIGDIR = Join-Path $PWD ".cache\mpl"
& .venv\Scripts\python.exe -m src.dashboard --port $Port
