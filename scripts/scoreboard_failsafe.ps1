# scoreboard_failsafe.ps1 —— 22:05 战报兜底：WB automation 漏跑时自动生成当日战报
# 背景：9-09 22:00 生成 automation 未触发，战报缺失（DSH 手动兜底）。本脚本每日 22:05 运行，
#       用 scoreboard.py 生成当日战报（与 automation 同一脚本、同一产物路径），并记日志。
# v2.4.5（DSH 派单 20260911-2335 ③）：修复「存在即跳过」——19:53 提前出片后，22:05 曾直接跳过，
#       导致 20:00 之后的产出（七项必修 / 复权口径修复等）没进当日战报。
#       现口径：**总是重算覆盖**（调用 scoreboard.py --force），日志区分「补算(原缺失)」与「重算(原已存在)」。
# 幂等：可重复运行，每次都以最新数据覆盖当日战报，不重复计日（history.json 按日期键覆盖）。
param([switch]$Force)   # 显式声明强制重算（默认即强制；保留开关供定时任务显式传参）

$ErrorActionPreference = 'Continue'
$log = "G:\workagent1\stock-tool\logs\scoreboard_failsafe.log"
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$today = Get-Date -Format "yyyy-MM-dd"
$score = "G:\Obsidian\AI_Project_Memory\05-Scoreboard\daily\score-$((Get-Date).ToString('yyyyMMdd')).md"

function Log($msg) { Add-Content -Path $log -Value "$ts | $msg" -Encoding UTF8 }

$existed = Test-Path $score
if ($existed) {
    Log "战报已存在 → 按 v2.4.5 口径重算覆盖（不再跳过）；-Force=$($Force.IsPresent)：$score"
} else {
    Log "⚠️ 战报缺失，触发兜底生成：$score"
}

Log "调用: python -X utf8 scoreboard.py --date $today --force"
# 🔴 2026-09-14 DSH（老大拍板「升格」第 2 件）：原先无论成败都 `exit 0` ⇒ 定时任务台账永远 succeeded、
#    失败无声。现改为**按真实结果退出**：产物在且 mtime 是今天 ⇒ exit 0；否则 exit 2（台账可见失败）。
#    另配 22:15 独立核验 `scripts\dsh_scoreboard_verify.py`（产物缺失即 push+ 告警，双信号）。
$ok = $false
Push-Location "G:\work1\scoreboard"
try {
    & python -X utf8 scoreboard.py --date $today --force *>> $log
    $rc = $LASTEXITCODE
    Log "scoreboard.py exit=$rc"
    if ((Test-Path $score) -and ((Get-Item $score).LastWriteTime.Date -eq (Get-Date).Date)) {
        $len = (Get-Item $score).Length
        $kind = if ($existed) { "重算覆盖" } else { "兜底补算" }
        $ok = $true
        Log "✅ $kind 成功（$len bytes）"
    } else {
        Log "❌ 生成后文件仍不存在或 mtime 非今日（需人工排查：python/scoreboard.py 环境或数据源）"
    }
} catch {
    Log "❌ 兜底异常: $($_.Exception.Message)"
} finally {
    Pop-Location
}
if ($ok) { exit 0 }
Log "🔴 退出码 = 2：战报未落地（供定时任务台账识别失败；22:15 另有独立核验会 push+ 告警）"
exit 2
