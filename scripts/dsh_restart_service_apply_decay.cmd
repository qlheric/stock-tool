@echo off
REM ============================================================================
REM stock-tool 重启服务（应用 .env 改动 / 新代码）· DSH 2026-10-09 重写
REM
REM 为什么要重写：旧版第 1 步用 `powershell -Command "Start-Process -Verb RunAs ..."`
REM   把提权塞在字符串里，双击时窗口会「一闪就没了」且**不留任何证据**。
REM   新版：① 自己判断有没有管理员权限 ② 没有就以管理员重启自己（一次 UAC）
REM        ③ **每一步都写进日志文件** ? 再出问题可直接看日志，不靠肉眼。
REM 你现在只需要：双击本文件，然后在 UAC 弹窗点「是」。
REM ============================================================================
setlocal EnableExtensions
REM 2026-11-26 DSH：系统 PATH 曾被清空导致 `powershell` 命令找不到（9009）? 一律用绝对路径
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=pwsh"
set "ST=G:\workagent1\stock-tool"
set "PY=%ST%\backend\.venv\Scripts\python.exe"
set "LOG=%ST%\logs\restart_service.log"
set "KILL=%ST%\scripts\kill_service_admin.ps1"

REM ---- 自提权：无管理员权限则以管理员重启自己，然后退出本窗口 ----
net session >nul 2>&1
if errorlevel 1 (
  echo [%DATE% %TIME%] 需要提权；正在弹出 UAC（若你没看到弹窗，就是这里失败）>> "%LOG%"
  echo 需要管理员权限，正在请求提权（请在 UAC 弹窗点「是」）...
  "%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs" >> "%LOG%" 2>&1
  echo [%DATE% %TIME%] 提权调用返回，退出码=%ERRORLEVEL%（0=已拉起管理员窗口）>> "%LOG%"
  exit /b 0
)

echo ============================================================> "%LOG%"
echo [%DATE% %TIME%] ==== 重启开始（已获得管理员权限）====>> "%LOG%"

echo [1/4] 杀掉 8765 端口的服务进程（证据：端口占用者 + 其 python 父进程）...
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%KILL%" >>"%LOG%" 2>&1
echo     [1/4] 退出码=%ERRORLEVEL% >>"%LOG%"
echo     [1/4] done（详见日志）
echo [1/4] done

echo [2/4] 拉起看门狗（它会以 SYSTEM 身份启动 uvicorn，无窗口）...
schtasks /run /tn "StockPulseWatchdog" >>"%LOG%" 2>&1
echo     [2/4] 退出码=%ERRORLEVEL%，等待 45 秒 >>"%LOG%"
echo     [2/4] 等待 45 秒...
timeout /t 45 /nobreak >nul

echo [3/4] 验证服务（期望 HTTP 200 + db ok）...
"%PY%" -X utf8 -c "import urllib.request,json;d=json.loads(urllib.request.urlopen('http://127.0.0.1:8765/api/v1/health',timeout=8).read().decode('utf-8','replace'));print('   health =>',d.get('data',{}).get('status'),'| db:',d.get('data',{}).get('db'))" >>"%LOG%" 2>&1
echo     [3/4] 退出码=%ERRORLEVEL% >>"%LOG%"
echo [3/4] done

echo [4/4] 验证降噪是否生效（承接应为 INFO，WARNING 应为 0）...
"%PY%" -X utf8 -c "import io,glob,os;fs=sorted(glob.glob(r'%ST%\logs\data-*.log'));p=fs[-1];t=io.open(p,encoding='utf-8',errors='replace').read().splitlines();w=sum(1 for l in t if '| WARNING |' in l and '承接' in l);i=sum(1 for l in t if '| INFO' in l and '承接' in l);print('   日志',os.path.basename(p),'| 承接-INFO',i,'| 承接-WARNING',w,'(应为 0)')" >>"%LOG%" 2>&1
echo     [4/4] 退出码=%ERRORLEVEL% >>"%LOG%"
echo [4/4] done

echo [%DATE% %TIME%] ==== 重启结束 ====>> "%LOG%"
echo.
echo 全部完成。日志：%LOG%
echo 服务地址：http://127.0.0.1:8765/api/v1/health
echo.
pause
endlocal
