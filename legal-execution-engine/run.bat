@echo off
rem Launch the Legal Execution Engine (terminal UI by default, or a subcommand:
rem e2e, io, gate, selftest, demo, engine, help) with the Python launcher or python.
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 run.py %*
) else (
  python run.py %*
)
endlocal & exit /b %errorlevel%
