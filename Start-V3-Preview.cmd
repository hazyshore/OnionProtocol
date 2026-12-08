@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start_v3_preview.ps1" %*
set "previewExitCode=%ERRORLEVEL%"
if not "%previewExitCode%"=="0" pause
exit /b %previewExitCode%
