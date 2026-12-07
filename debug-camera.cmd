@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 exit /b 1
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -c "import serial, websockets" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -e . pyserial
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" scripts\camera_wifi_dashboard.py %*
exit /b %errorlevel%
