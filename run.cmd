@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -m pip show accessible-ai >nul 2>&1
if errorlevel 1 (
    echo Installing Accessible AI...
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -m pip show opencv-python-headless >nul 2>&1
if errorlevel 1 (
    echo Installing page-check dependencies...
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -m accessible_ai %*
exit /b %errorlevel%
