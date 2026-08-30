@echo off
rem =============================================
rem  StockPulse auto-start register (run as admin once)
rem  Uninstall: schtasks /delete /tn "StockPulse" /f
rem =============================================
schtasks /create /tn "StockPulse" /tr "cmd /c cd /d G:\workagent1\stock-tool\backend && .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >> G:\workagent1\stock-tool\logs\autostart.log 2>&1" /sc onlogon /rl limited /f
if %errorlevel%==0 (
  echo [OK] autostart task registered (StockPulse starts on logon)
) else (
  echo [FAIL] registration failed, run this script as Administrator
)
pause