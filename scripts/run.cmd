@echo off
rem Manual entry point. ASCII only: cmd.exe reads .cmd files in the OEM codepage,
rem so non-ASCII comments get mis-parsed and print "path not found" errors.
setlocal
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs
echo ==== %DATE% %TIME% ==== >> logs\run.log
".venv\Scripts\python.exe" -m collector.main >> logs\run.log 2>&1
set RC=%ERRORLEVEL%
if not "%RC%"=="0" echo [exit %RC%] >> logs\run.log
exit /b %RC%
