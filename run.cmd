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

rem The page check needs OpenCV; any build (headless or not) will do. Without it the app
rem still runs, so a failed install (for example offline) does not stop startup.
".venv\Scripts\python.exe" -c "import cv2, numpy" >nul 2>&1
if errorlevel 1 (
    echo Installing page-check dependencies...
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 echo Page check disabled ^(could not install OpenCV^).
)

".venv\Scripts\python.exe" -m accessible_ai %*
exit /b %errorlevel%
