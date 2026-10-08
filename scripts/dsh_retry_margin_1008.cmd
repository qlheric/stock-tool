@echo off
REM 2026-10-08 两融补拉重试（夜间/次日重试直到交易所出数）· DSH
setlocal
set PY=G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe
"%PY%" -X utf8 "G:\workagent1\stock-tool\scripts\dsh_retry_margin_1008.py" >> "G:\workagent1\logs\retry_margin_1008.log" 2>&1
exit /b %ERRORLEVEL%