@echo off
REM ============================================================================
REM 修复系统 PATH（2026-11-26 DSH 诊断：HKLM 的 Path 被清到只剩 conda，25 字符）
REM 症状：双击任何调 powershell 的 .cmd -> 一闪消失（9009 not found）
REM 用法：右键本文件 -> 以管理员身份运行（双击=非管理员，会提示后退出）
REM 注意：本脚本内所有系统命令都走绝对路径（%SYS%），因为 PATH 本身就是坏的
REM ============================================================================
setlocal EnableExtensions
set "SYS=%SystemRoot%\System32"
set "LOG=G:\workagent1\stock-tool\logs\fix_machine_path.log"
if not exist "G:\workagent1\stock-tool\logs" "%SYS%\cmd.exe" /c mkdir "G:\workagent1\stock-tool\logs" >nul 2>&1

"%SYS%\net.exe" session >nul 2>&1
if errorlevel 1 (
  echo.
  echo [NEED ADMIN] Run this file with RIGHT-CLICK - "Run as administrator"
  echo   需要管理员权限：请【右键】本文件 -^> 【以管理员身份运行】
  echo.
  pause
  exit /b 1
)

echo [%DATE% %TIME%] ==== PATH repair start ==== >> "%LOG%"
echo [%DATE% %TIME%] old value: >> "%LOG%"
"%SYS%\reg.exe" query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path >> "%LOG%" 2>&1

if not exist "%LOG%.bak.reg" (
  "%SYS%\reg.exe" export "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" "%LOG%.bak.reg" /y >> "%LOG%" 2>&1
  echo [%DATE% %TIME%] backup -^> %LOG%.bak.reg >> "%LOG%"
) else (
  echo [%DATE% %TIME%] backup exists, skip >> "%LOG%"
)

set "NP=C:\Windows\system32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0\;C:\Windows\System32\OpenSSH\;G:\develop\conda\condabin"

"%SYS%\reg.exe" add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path /t REG_EXPAND_SZ /d "%NP%" /f >> "%LOG%" 2>&1
echo [%DATE% %TIME%] reg add exitcode=%ERRORLEVEL% >> "%LOG%"

echo [%DATE% %TIME%] new value: >> "%LOG%"
"%SYS%\reg.exe" query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path >> "%LOG%" 2>&1
echo [%DATE% %TIME%] ==== PATH repair done ==== >> "%LOG%"

echo.
echo ============================================================
echo  DONE. New Machine PATH:
echo  %NP%
echo.
echo  Next:
echo   1^) Close ALL open windows (they keep the old environment)
echo   2^) Right-click scripts\dsh_restart_service_apply_decay.cmd -> Run as administrator
echo   3^) Log: %LOG%
echo ============================================================
echo.
pause
endlocal
