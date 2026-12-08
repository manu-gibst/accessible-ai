@echo off
setlocal
rem One-time login for the Codex account this project uses. The login is stored in a folder
rem outside the repository, so it never touches your global ~/.codex account.
if not defined CODEX_HOME set "CODEX_HOME=%USERPROFILE%\.codex-accessible-ai"
if not exist "%CODEX_HOME%" mkdir "%CODEX_HOME%"

echo Logging in to Codex. The login is saved in:
echo   %CODEX_HOME%
echo Sign in with the account this project should use with the code shown below.
echo.
codex login --device-auth
if errorlevel 1 exit /b %errorlevel%

echo.
codex login status
exit /b %errorlevel%
