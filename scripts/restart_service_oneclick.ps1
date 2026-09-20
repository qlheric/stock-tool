# 一键重启 stock-tool 服务（自提权）：杀 uvicorn -> watchdog 拉起 -> 验证 health
# 用法：右键"使用 PowerShell 运行"或双击；弹 UAC 点"是"。
# 日志：G:\workagent1\stock-tool\logs\restart_oneclick.log
$ErrorActionPreference = "Continue"
$myDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = "G:\workagent1\stock-tool\logs\restart_oneclick.log"
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

# --- 自提权（非管理员则重启自身为管理员，UAC 一次）---
$princ = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $princ.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    try {
        Start-Process powershell -Verb RunAs -ArgumentList (
            "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", "`"$PSCommandPath`"") | Out-Null
    } catch {
        Add-Content $log "$ts | 提权失败/被取消: $($_.Exception.Message)"
        exit 1
    }
    exit 0
}

Add-Content $log "$ts | === 一键重启开始 ==="
# 1) 杀 uvicorn 服务进程（SYSTEM 身份）
& (Join-Path $myDir "kill_service_admin.ps1")
Add-Content $log "$ts | kill_service_admin 已执行"
# 2) 触发 watchdog 拉起（1 分钟内）
schtasks /run /tn "StockPulseWatchdog" | Out-Null
Add-Content $log "$ts | StockPulseWatchdog 已触发"
# 3) 轮询等待 health（最长 90s）
$ok = $false
$waited = 0
for ($i = 0; $i -lt 18; $i++) {
    Start-Sleep -Seconds 5
    $waited = ($i + 1) * 5
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8765/api/v1/health" -UseBasicParsing -TimeoutSec 4
        if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch {}
}
if ($ok) {
    Add-Content $log "$ts | 重启成功，health 200（等待 ${waited}s）"
    Write-Output "OK: health 200"
} else {
    Add-Content $log "$ts | 未达 health 200（等待 ${waited}s），请查 watchdog"
    Write-Output "FAIL: health 未恢复，请看 logs/watchdog.log"
}
Add-Content $log "$ts | === 一键重启结束 ==="
