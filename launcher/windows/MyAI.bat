@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0MyAI.ps1"
exit /b %ERRORLEVEL%
