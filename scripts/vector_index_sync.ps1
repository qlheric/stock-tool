# vector_index_sync.ps1 -- 向量索引增量同步（DSH 2026-09-15 立，老大拍板「先做 1+3」）
#   挂载点：daily_knowledge_sync.ps1 第 4 步（timer 命令任务 754f969b，每日 22:30，零 AI 额度）
#   做什么：① 确保 Ollama 在线（模型在 G:\models，必须带 OLLAMA_MODELS 才看得见）
#           ② 增量建库（只嵌新增/改动过的片段；全量 21.8k 段约 14 分钟，增量通常几秒）
#           ③ 打 stats + 一行 recall 评测（作为每日检索质量的趋势账）
#           ④ 状态写 logs\vector_index_sync.log（便于巡检/人工一眼看新鲜度）
#   退出码：0 = 成功；2 = 失败（索引没更新成功）—— 本步**不阻断**知识库自检的主判据（$s2）
$ErrorActionPreference = 'Continue'

$py      = 'G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe'
$cli     = 'G:\workagent1\vector_index\cli.py'
$log     = 'G:\workagent1\stock-tool\logs\vector_index_sync.log'
$stamp   = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

function Write-Log([string]$msg) {
    Write-Output $msg
    Add-Content -Path $log -Value ("{0} | {1}" -f $stamp, $msg) -Encoding UTF8
}

# ---- ① 探活；不在就带 OLLAMA_MODELS 拉起（隐藏窗口，常驻）
$alive = $false
try {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5 -UseBasicParsing
    if ($r.StatusCode -eq 200) { $alive = $true }
} catch { $alive = $false }

if (-not $alive) {
    Write-Log 'Ollama 未在线 -> 带 OLLAMA_MODELS=G:\models 拉起'
    $env:OLLAMA_MODELS = 'G:\models'
    Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
    for ($i = 1; $i -le 15; $i++) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 4 -UseBasicParsing
            if ($r.StatusCode -eq 200) { $alive = $true; break }
        } catch { }
    }
}
if (-not $alive) {
    Write-Log 'WARN Ollama 起不来 -> 本轮跳过向量索引（索引保持上一版，不影响其它自检）'
    exit 2
}

# ---- ② 增量建库
$out = & $py -X utf8 $cli build 2>&1
$code = $LASTEXITCODE
$tail = ($out | Select-Object -Last 3) -join ' / '
Write-Log ("build exit={0} :: {1}" -f $code, $tail)

if ($code -ne 0) {
    Write-Log 'WARN 向量索引增量更新失败（详见上一条输出）'
    exit 2
}

# ---- ③ stats + 一行召回评测（每日趋势账）
$st = (& $py -X utf8 $cli stats 2>&1 | Select-Object -Last 6) -join ' / '
Write-Log ("stats :: {0}" -f $st)
$ev = (& $py -X utf8 $cli eval -k 10 --hybrid 2>&1 | Select-String -Pattern 'recall@' | Select-Object -Last 1)
Write-Log ("eval :: {0}" -f ($ev -replace '\s+', ' '))
exit 0
