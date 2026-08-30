@echo off
rem ============================================================
rem  StockPulse autostart (login) - minimized console + log file
rem  Uses python.exe (NOT pythonw: pythonw lacks stderr and
rem  crashes uvicorn logging at startup)
rem  --no-access-log: 关闭访问日志（防 token 进 URL 时被记入日志）
rem ============================================================
cd /d "G:\workagent1\stock-tool\backend"
start "" /min cmd /c ".venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log >> G:\workagent1\stock-tool\logs\autostart.log 2>&1"
