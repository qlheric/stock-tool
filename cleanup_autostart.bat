@echo off
rem ============================================================
rem  Cleanup redundant autostart paths (keep scheduled task only)
rem  Deletes: Startup folder autostart.bat + HKCU Run key
rem  Run once by double-click, then this file can be deleted too
rem ============================================================
del /f /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\autostart.bat" 2>nul
if exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\autostart.bat" (
  echo [FAIL] startup folder file still exists
) else (
  echo [OK] startup folder autostart.bat removed
)
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v StockPulse /f >nul 2>&1
if %errorlevel%==0 (
  echo [OK] HKCU Run key removed
) else (
  echo [WARN] Run key not found or delete failed
)
echo.
echo Scheduled task "StockPulse" remains as the only autostart.
pause
