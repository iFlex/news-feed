# Start the Newsfeed backend using the project's virtual environment.
# Usage:  .\run.ps1            (extra options are passed through, e.g. .\run.ps1 --reload --port 9000)
# First run creates the virtual environment and installs dependencies automatically.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment (.venv) with Python 3.12..."
    py -3.12 -m venv .venv
    & $venvPython -m pip install --disable-pip-version-check -e ".[dev]"
}

& $venvPython -m app @args
