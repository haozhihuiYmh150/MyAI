@echo off
setlocal
set "MYAI_PICK_WORKSPACE=1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0MyAI.ps1"
set "rc=%ERRORLEVEL%"
if not "%rc%"=="0" if not defined MYAI_CHECK if not defined CI (
    echo MyAI failed with exit code %rc%. Check the launcher log in logs.
    pause
)
exit /b %rc%
