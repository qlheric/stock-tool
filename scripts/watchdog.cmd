@echo off
rem stock-tool self-healing watchdog (run by task scheduler every 5 min)
set LOG=G:\workagent1\stock-tool\logs\watchdog.log
if not exist "G:\workagent1\stock-tool\logs" mkdir "G:\workagent1\stock-tool\logs"
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 exit /b 0
echo %date% %time% [watchdog] port 8000 down, starting uvicorn... >> %LOG%
cd /d G:\workagent1\stock-tool\backend
start "" /b .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >> %LOG% 2>&1
exit /b 0
