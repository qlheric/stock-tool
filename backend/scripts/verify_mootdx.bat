@echo off
rem mootdx TDX connectivity verify - double click to run
cd /d "%~dp0"
"%~dp0..\.venv\Scripts\python.exe" "%~dp0verify_mootdx.py"
echo.
pause
