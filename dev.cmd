@echo off
cd /d "%~dp0"
py -3 scripts/dev --open
if errorlevel 1 pause
