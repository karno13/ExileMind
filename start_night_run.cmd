@echo off
setlocal
cd /d "%~dp0"
set BUDGET=%~1
if "%BUDGET%"=="" set BUDGET=600
echo [ExileMind E03] Starting standalone offline runner (budget=%BUDGET%s) outside VS Code...
".\.venv\Scripts\python.exe" -m exilemind run --budget-seconds %BUDGET%
echo [ExileMind E03] Generating summary report...
".\.venv\Scripts\python.exe" -m exilemind report
endlocal
