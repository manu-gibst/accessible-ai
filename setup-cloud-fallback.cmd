@echo off
setlocal
pushd "%~dp0deploy" || exit /b 1

echo Setting up cloud AI for manu.wiphk.com (no cloud photo storage)...

echo.
echo Enter a NEW, rotated OpenAI API key at the next prompt. Input will be hidden.
call npx wrangler secret put OPENAI_API_KEY
if errorlevel 1 goto fail

echo.
echo Enter the ACCESSIBLE_AI_TOKEN already used in your manu.wiphk.com URL.
echo This must match the Windows app token exactly. Input will be hidden.
call npx wrangler secret put ACCESSIBLE_AI_TOKEN
if errorlevel 1 goto fail

call npm run deploy
if errorlevel 1 goto fail
echo.
echo Cloud fallback is configured. Open https://manu.wiphk.com/?token=YOUR_EXISTING_TOKEN
popd
exit /b 0

:fail
echo Cloud fallback setup failed. Check the message above and run this script again.
popd
exit /b 1
