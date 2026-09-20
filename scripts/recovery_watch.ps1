# SUPERSEDED 2026-09-14: use scripts\dsh_offline_alert.py instead (it adds push+ alerts
# and gap/offline reporting; this script only logged transitions and did not bypass the proxy).
﻿# recovery_watch.ps1 - network recovery sentinel for stock-tool (ASCII only, PS5.1 safe)
# Fired by dsh timer-agent every 10 minutes. Logs NET UP/DOWN transitions only.
$ErrorActionPreference = 'SilentlyContinue'
$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$logs = 'G:\workagent1\stock-tool\logs'
$stateFile = Join-Path $logs '.net_state'
$log = Join-Path $logs 'recovery_watch.log'

$prev = ''
if (Test-Path $stateFile) { $prev = ((Get-Content $stateFile -Raw) -join '').Trim() }

$net = 'DOWN'
try {
    $r = Invoke-WebRequest -Uri 'https://qt.gtimg.cn/q=sh000001' -UseBasicParsing -TimeoutSec 10
    if ($r.StatusCode -eq 200) { $net = 'UP' }
} catch { $net = 'DOWN' }

$srv = 'DOWN'
try {
    $r2 = Invoke-WebRequest -Uri 'http://127.0.0.1:8765/api/v1/health' -UseBasicParsing -TimeoutSec 6
    if ($r2.StatusCode -eq 200) { $srv = 'UP' }
} catch { $srv = 'DOWN' }

if ($net -ne $prev) {
    $line = "$ts | NET: $prev -> $net | SERVICE: $srv"
    Add-Content -Path $log -Value $line
}
Set-Content -Path $stateFile -Value $net
exit 0
