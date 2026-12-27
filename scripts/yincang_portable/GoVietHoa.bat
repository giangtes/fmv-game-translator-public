@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0viethoa.ps1" -Action uninstall %*
pause
