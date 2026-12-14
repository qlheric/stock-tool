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
# 🔴 2026-11-20 补：主链脚本目录 `G:\work1\scoreboard` 曾整体消失，而 `Push-Location` 失败**无人检查**
#    ⇒ 脚本退到调用方目录（stock-tool）里找 scoreboard.py ⇒ 每天 22:05 都 `can't open file` 失败，
#    告警文案却写「python/scoreboard.py 环境或数据源」，把真因（脚本没了）藏了 10 天（11-11~11-20）。
#    现加**前置存在性检查**：脚本不在就明确报「主链脚本缺失」并退出，不再误导排查方向。
# 🔴 2026-11-21 老大拍板「重新生成」：原 `G:\work1\scoreboard\scoreboard.py` 已不可能找回（全盘搜无），
#    主链改为**本仓重建版** `stock-tool\scripts\scoreboard_rebuild.py`（从生产库直接生成，不依赖 work1）。
#    副产物：重建版团队评分段标「待恢复」，不编分数（原 v2.4.19 六维评分规则已随旧脚本丢失）。
$scriptDir = "G:\workagent1\stock-tool\scripts"
$scorePy = Join-Path $scriptDir "scoreboard_rebuild.py"
$pyExe = "G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe"
if (-not (Test-Path $scorePy)) {
    Log "🔴 主链脚本缺失：$scorePy（目录存在=$(Test-Path $scriptDir)）⇒ 战报无法生成。请恢复脚本或修正本脚本路径。"
    Log "   真因提示：不是 python/数据源问题，是 scoreboard_rebuild.py 不在该路径。"
    exit 2
}
# 🔴 2026-12-01（老大拍板「加」）：扫最近 7 天缺口并补。
#    起因：11-29 战报凭空缺失——failsafe 日志当天没有任何记录，而 stock-tool 服务全程在跑
#    （data-20261129.log 00:00→23:55 心跳正常）⇒ 是 dsh-cron 那天没触发，不是服务故障。
#    旧逻辑只生成「今天」，缺的那天就永久空着，只能人工比对目录才发现。
#    本段只补「不存在的」，已存在的一律不动；补缺失败只记日志，不阻断今天的主流程。
$dailyDir = "G:\Obsidian\AI_Project_Memory\05-Scoreboard\daily"
$gapFilled = 0
for ($i = 1; $i -le 7; $i++) {
    $d = (Get-Date).AddDays(-$i)
    $df = $d.ToString('yyyy-MM-dd')
    $dp = Join-Path $dailyDir ("score-" + $d.ToString('yyyyMMdd') + ".md")
    if (Test-Path $dp) { continue }
    Log "🔧 战报缺口：$df 不存在，补生成"
    & $pyExe -X utf8 $scorePy --date $df --force *>> $log
    if ($LASTEXITCODE -eq 0 -and (Test-Path $dp)) {
        $gapFilled++
        Log "✅ 缺口已补：$df（$((Get-Item $dp).Length) bytes）"
    } else {
        Log "❌ 缺口补生成失败：$df exit=$LASTEXITCODE"
    }
}
if ($gapFilled -eq 0) { Log "近 7 天无缺口（历史战报齐全）" } else { Log "本次共补 $gapFilled 份历史战报" }

$ok = $false
Push-Location $scriptDir
try {
    & $pyExe -X utf8 $scorePy --date $today --force *>> $log
    $rc = $LASTEXITCODE
    Log "scoreboard_rebuild.py exit=$rc"
    if ((Test-Path $score) -and ((Get-Item $score).LastWriteTime.Date -eq (Get-Date).Date)) {
        $len = (Get-Item $score).Length
        $kind = if ($existed) { "重算覆盖" } else { "兜底补算" }
        $ok = $true
        Log "✅ $kind 成功（$len bytes）"
    } else {
        Log "❌ 生成后文件仍不存在或 mtime 非今日（需人工排查：python/scoreboard.py 环境或数据源）"
    }
} catch {
    # EC-05（边界条件门）：catch 必须「显式记录 + 把异常带出去」，不能只调自定义 Log()。
    # 2026-11-21 按门要求补 Write-Error（错误流留痕），随后仍走 finally + exit 2，行为不变。
    $errMsg = $_.Exception.Message
    Log "❌ 兜底异常: $errMsg"
    Write-Error "scoreboard_failsafe 兜底异常: $errMsg" -ErrorAction Continue
} finally {
    Pop-Location
}
if ($ok) { exit 0 }
Log "🔴 退出码 = 2：战报未落地（供定时任务台账识别失败；22:15 另有独立核验会 push+ 告警）"
exit 2
