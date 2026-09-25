@echo off
REM Full-A financial-factor fetch launcher (DSH 2026-09-11). ASCII ONLY:
REM cmd.exe parses this file in the OEM codepage (GBK here) -- non-ASCII comments
REM turn into mojibake and the script exits 1 (same class of bug as PS1 needing BOM).
REM
REM Why not the timer-agent command job: on 2026-09-11 03:25:36 DSH Desktop restarted
REM and killed the timer engine's child process (a 1.4h job died silently).
REM A Windows scheduled task is independent of the DSH process tree.
cd /d G:\workagent1\stock-tool\backend
.venv\Scripts\python.exe -m scripts.fetch_financial_factors_noproxy
exit /b %ERRORLEVEL%
