@echo off
rem Start the Newsfeed backend using the project's virtual environment.
rem Usage:  run.bat   (extra options are passed through, e.g. run.bat --reload --port 9000)
rem First run creates the virtual environment and installs dependencies automatically.

cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment ^(.venv^) with Python 3.12...
    py -3.12 -m venv .venv || exit /b 1
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -e ".[dev]" || exit /b 1
)
".venv\Scripts\python.exe" -m app %*
