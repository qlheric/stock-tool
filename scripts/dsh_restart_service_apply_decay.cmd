@echo off
REM ============================================================================
REM stock-tool 服务重启（让 akshare_adapter 降噪 015ae3a 生效）· DSH 2026-10-08
REM 双击本文件即可：会弹一次 UAC（杀 SYSTEM 身份的 uvicorn 需要管理员），
REM 然后自动拉起看门狗、等待健康、并验证新代码是否真的生效。
REM 做完停住让你看结果，不会一闪而过。
REM ============================================================================
setlocal
set ST=G:\workagent1\stock-tool
set PY=%ST%\backend\.venv\Scripts\python.exe

echo === [1/4] 提权杀掉旧服务进程（判据：python + uvicorn + app.main:app）===
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','%ST%\scripts\kill_service_admin.ps1'"
if errorlevel 1 echo    （提权那步返回非零，通常是你在 UAC 弹窗点了“否”）

echo.
echo === [2/4] 触发看门狗拉起服务 ===
schtasks /run /tn "StockPulseWatchdog"
echo    已触发，等待 45 秒让它起来…
timeout /t 45 /nobreak >nul

echo.
echo === [3/4] 验证健康（期望 200）===
"%PY%" -X utf8 -c "import urllib.request,json; d=json.loads(urllib.request.urlopen('http://127.0.0.1:8765/api/v1/health',timeout=8).read().decode('utf-8','replace')); print('   health 200 =>', d.get('data',{}).get('status'), '| db:', d.get('data',{}).get('db'))"
if errorlevel 1 echo    [X] 健康检查没过 —— 别慌，再跑一次本文件；仍不行就喊 DSH

echo.
echo === [4/4] 验证降噪是否真的生效 ===
echo    判据：新日志里「主源(新浪)失败 => 备用源(腾讯)承接」应为 INFO 级（不再刷 WARNING）；
echo          而「全部源返空 => 源缺」仍应是 WARNING。
"%PY%" -X utf8 -c "import io,glob,os,datetime as dt,re; fs=sorted(glob.glob(r'%ST%\logs\data-*.log')); p=fs[-1]; t=io.open(p,encoding='utf-8',errors='replace').read().splitlines(); n=len(t); warn=sum(1 for l in t if '| WARNING |' in l and '承接' in l); info=sum(1 for l in t if '| INFO' in l and '承接' in l); miss=sum(1 for l in t if '全部源返空' in l and '| WARNING |' in l); print('   日志:', os.path.basename(p), '| 行数', n); print('   承接-INFO 行 =', info, '| 承接-WARNING 行 =', warn, '(应为 0)', '| 全部源返空-WARNING =', miss); print('   结论:', '降噪已生效 OK' if warn==0 else '仍有 WARNING 承接行 => 可能服务仍是旧码，请再跑一次本文件')"

echo.
echo === 完成。结果留在本窗口，看完按任意键关闭 ===
pause >nul
endlocal
