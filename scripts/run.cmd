@echo off
rem 计划任务入口：跑一轮采集，输出追加到 logs\run.log
setlocal
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs
echo ==== %DATE% %TIME% ==== >> logs\run.log
".venv\Scripts\python.exe" -m collector.main >> logs\run.log 2>&1
if errorlevel 1 (
  echo [exit %ERRORLEVEL%] >> logs\run.log
)
exit /b %ERRORLEVEL%
