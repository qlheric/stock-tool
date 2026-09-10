# scoreboard_failsafe.ps1 —— 22:05 战报兜底：WB automation 漏跑时自动生成当日战报
# 背景：9-09 22:00 生成 automation 未触发，战报缺失（DSH 手动兜底）。本脚本每日 22:05 检查，
#       文件不存在则用 scoreboard.py 生成（与 automation 同一脚本、同一产物路径），并记日志。
# 幂等：文件已存在（automation 正常跑过）则只记一行"已存在"直接退出。
$ErrorActionPreference = 'Continue'
$log = "G:\workagent1\stock-tool\logs\scoreboard_failsafe.log"
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$today = Get-Date -Format "yyyy-MM-dd"
$score = "G:\Obsidian\AI_Project_Memory\05-Scoreboard\daily\score-$((Get-Date).ToString('yyyyMMdd')).md"

function Log($msg) { Add-Content -Path $log -Value "$ts | $msg" -Encoding UTF8 }

if (Test-Path $score) {
    Log "战报已存在（automation 正常）：$score"
    exit 0
}

Log "⚠️ 战报缺失，触发兜底生成：$score"
Push-Location "G:\work1\scoreboard"
try {
    & python -X utf8 scoreboard.py --date $today *>> $log
    $rc = $LASTEXITCODE
    Log "scoreboard.py exit=$rc"
    if (Test-Path $score) {
        $len = (Get-Item $score).Length
        Log "✅ 兜底生成成功（$len bytes）"
    } else {
        Log "❌ 兜底生成后文件仍不存在（需人工排查：python/scoreboard.py 环境或数据源）"
    }
} catch {
    Log "❌ 兜底异常: $($_.Exception.Message)"
} finally {
    Pop-Location
}
exit 0
