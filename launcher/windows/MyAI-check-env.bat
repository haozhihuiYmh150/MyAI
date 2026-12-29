@echo off
setlocal
if not exist "%~dp0MyAI-check-env.ps1" (
    echo MyAI-check-env.ps1 not found next to this script.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0MyAI-check-env.ps1"
exit /b %ERRORLEVEL%
