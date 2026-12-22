@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m exilemind.panel
if errorlevel 1 pause
