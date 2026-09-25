<#
.SYNOPSIS
    起 E2E 隔离栈（8766 + 测试库 + 关调度器 + 固定 token），并**断言「生产 data/ 零新件」**。

.DESCRIPTION
    常驻运维脚本（v1.8.12 例外：允许落 repo，本文件即该例外件）。

    【它解决什么问题】
    E2E 隔离实例过去只隔离了「端口 + 数据库 + 调度器开关」——**文件落点没隔离**。
    于是测试跑出来的业务 JSON 会写进**生产** data/：2026-09-18 18:03:18 实测有 3 只
    被写进 data/microdragon/microdragon_2026-09-18.json。该洞**无归属方**
    （backstop.py 只管浏览器侧），靠「人记住」= 迟早复发。

    【本脚本的两道防线】
      1) 文件落点隔离：把 STOCKTOOL_DATA_DIR / STOCKTOOL_LOG_DIR 指到 logs_e2e\ 下，
         依赖 backend/app/core/config.py 的隔离入口（派单 20260919-1142 ⓐ）。
      2) **写后断言**：起栈前后各对**生产 data/** 取一次快照（相对路径 + mtime + 字节），
         出现「新增 / 修改」即**报警、杀掉刚起的进程、拒绝继续**（exit 1）。
         —— 把「记得别写生产」从**人的记忆**变成**机器的断言**（v1.8.19③ 同源）。

    【反例测试】（证明断言有区分力，v1.8.19①；不写生产盘、零副作用）
        # 反例 A：把快照里删掉一个条目 ⇒ 等价于「生产盘凭空多出一个件」⇒ 断言必须报红
        .\start_isolated_backend.ps1 -AssertOnly -TamperDropEntry
        # 反例 B：把快照里一个条目的字节数改掉 ⇒ 等价于「生产盘某件被改过」⇒ 断言必须报红
        .\start_isolated_backend.ps1 -AssertOnly -TamperAlterEntry
        # 阳性对照（什么都不篡改）⇒ 断言必须 PASS 并打印件数
        .\start_isolated_backend.ps1 -AssertOnly
        # 反例 D：豁免边界两侧 —— 注入「非豁免」假件须拦、注入「豁免」假件须放
        #   （反例 A/B 证的是「快照↔盘」比对逻辑；D 直接证「豁免集只吃自己那条」，
        #    即豁免一旦过宽导致断言静默失效时 D 会报红 —— v1.8.19③ 同源）
        .\start_isolated_backend.ps1 -AssertOnly -TamperBoundary
     两条反例都是对**真实生产 data/ 路径**做比对、只是把「快照」这一个输入弄成已知必假，
     因此**不需要往生产盘写任何东西**——本脚本绝不对生产 data/ 做写操作。

.PARAMETER Port
    隔离后端端口，默认 8766。

.PARAMETER Token
    固定访问口令，默认 e2e-token（须与跑冒烟时的 E2E_TOKEN 同值）。

.PARAMETER DataDir / LogDir
    隔离落点，默认 <repo>\logs_e2e\data 与 <repo>\logs_e2e\logs。

.PARAMETER ProdDataDir
    被保护的生产目录，默认 <repo>\data。

.PARAMETER TestDb
    E2E 测试库路径，默认 <repo>\data\stock_tool_test.db（沿用本仓库 E2E 既有约定）。
    ⚠ 该路径**本身就在生产 data\ 下**，且是 WAL 模式 —— 「打开连接」即刻在同目录生成
      `-wal` / `-shm`。断言会**自动豁免**这个库自身及其 sidecar（豁免集由本参数推导，
      不是手写白名单），否则断言恒红。这是本脚本唯一「文件落点仍未隔离」的口子，
      已在派单 20260919-1142 回执中报 DSH 裁。若把本参数指到隔离目录，豁免自动失效。

.PARAMETER FrozenDb
    起「冻结数据态」栈（派单 20260919-1758 第二段 · 甲案）：`DATABASE_URL` 改指
    `logs_e2e\work\e2e-work.db`（冻结母本 `logs_e2e\frozen\e6-frozen.db` 的工作副本）。
    前置：先跑 `python frontend\e2e\freeze_e2e_db.py`（无母本则顺带冻结）。
    跑回归前须把打印出的 `E2E_FROZEN_STATE` 导出到同一终端，否则 backstop 判「冻结态不符」报红。
    ⚠ 工作副本不在生产 `data\` 下 ⇒ 豁免集为空，断言反而更严（data\ 任何改动都拦）。

.PARAMETER AssertOnly
    只跑「生产 data 零新件」断言，不起后端。

.PARAMETER TamperDropEntry / TamperAlterEntry / TamperBoundary
    反例开关，仅与 -AssertOnly 连用。
    -TamperBoundary 为反例 D：豁免边界两侧各证一次（非豁免件须拦、豁免件须放），
    走「合成 Now」通道，全程不读、不写生产 data/。

.EXAMPLE
    # 常规用法：起隔离栈（前台占住一个终端）
    cd G:\workagent1\stock-tool\frontend\e2e
    .\start_isolated_backend.ps1
    # 起完按提示另开终端跑 smoke_test.py；收工 Ctrl+C，脚本会再断言一次并打印结果。
#>
[CmdletBinding()]
param(
    [int]$Port = 8766,
    [string]$Token = 'e2e-token',
    [string]$DataDir,
    [string]$LogDir,
    [string]$ProdDataDir,
    [string]$TestDb,
    [switch]$FrozenDb,
    [switch]$AssertOnly,
    [switch]$TamperDropEntry,
    [switch]$TamperAlterEntry,
    [switch]$TamperBoundary
)

$ErrorActionPreference = 'Stop'

# ── 路径解析（本文件在 <repo>\frontend\e2e\）────────────────────────────────
$E2EDir     = $PSScriptRoot
$RepoRoot   = (Resolve-Path (Join-Path $E2EDir '..\..')).Path
if (-not $DataDir)    { $DataDir    = Join-Path $RepoRoot 'logs_e2e\data' }
if (-not $LogDir)     { $LogDir     = Join-Path $RepoRoot 'logs_e2e\logs' }
if (-not $ProdDataDir) { $ProdDataDir = Join-Path $RepoRoot 'data' }

$PyExe   = Join-Path $RepoRoot 'backend\.venv\Scripts\python.exe'
if (-not $TestDb) { $TestDb = Join-Path $RepoRoot 'data\stock_tool_test.db' }
# 快照临时件落 %TEMP%（v1.8.21④：临时件禁落权威内容目录）
$SnapPath = Join-Path $env:TEMP 'stocktool-e2e-prod-snapshot.json'

<#
   豁免集 = 测试库自身及其 sidecar，**由 -TestDb 推导**（不是手写白名单）。
   理由：测试库按设计就落在 data\ 下且是 WAL 模式 ⇒「打开连接」即生成 -wal / -shm；
        不豁免的话断言**恒红**，而恒红的断言 = 没人看的断言（比没有更糟）。
   ⚠ 这是本脚本唯一的残余口子，已在派单回执里报 DSH 裁。
#>
function Get-ExcludedRel([string]$ProdDir, [string]$DbPath) {
    $rel = @()
    if (-not (Test-Path -LiteralPath $ProdDir)) { return $rel }
    $root = (Resolve-Path -LiteralPath $ProdDir).Path
    foreach ($sfx in @('', '-wal', '-shm', '-journal')) {
        $p = $DbPath + $sfx
        if ($p.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
            $rel += $p.Substring($root.Length).TrimStart('\').ToLowerInvariant()
        }
    }
    return $rel
}
# ── 冻结数据态（-FrozenDb · 派单 `20260919-1758` 第二段 · 甲案）──────────────
# 把隔离栈的 `DATABASE_URL` 从「每天都在变的 data\stock_tool_test.db」改指
# 「冻结母本的工作副本」⇒ 基线绑在一个不变的数据态上，像素读数 `sameDims` 恢复诊断力。
# 母本只读；工作副本每轮由 `freeze_e2e_db.py` 从母本整份复制（跑脏了不影响冻结态）。
$FrozenStateFile = Join-Path $RepoRoot 'logs_e2e\frozen\state.json'
$WorkDb          = Join-Path $RepoRoot 'logs_e2e\work\e2e-work.db'
$FrozenState     = $null
if ($FrozenDb) {
    if (-not (Test-Path -LiteralPath $FrozenStateFile)) {
        Write-Host "[e2e] FAIL -FrozenDb：尚未冻结（缺 $FrozenStateFile）" -ForegroundColor Red
        Write-Host "[e2e]      先跑：python frontend\e2e\freeze_e2e_db.py" -ForegroundColor Yellow
        exit 2
    }
    if (-not (Test-Path -LiteralPath $WorkDb)) {
        Write-Host "[e2e] FAIL -FrozenDb：工作副本缺失（$WorkDb）" -ForegroundColor Red
        Write-Host "[e2e]      先跑：python frontend\e2e\freeze_e2e_db.py（刷新工作副本）" -ForegroundColor Yellow
        exit 2
    }
    # ⚠ 必须用 `$PSBoundParameters` 判「是否显式传入」：`:100` 已先把默认值填进 `$TestDb`
    # ⇒ `-not $TestDb` **恒为假**（2026-09-19 R263 实测踩中：冻结态打印正常、库却仍是生产库）
    if (-not $PSBoundParameters.ContainsKey('TestDb')) { $TestDb = $WorkDb }
    $FrozenState = (Get-Content -LiteralPath $FrozenStateFile -Raw | ConvertFrom-Json).frozenState
}

$ExcludedRel = Get-ExcludedRel $ProdDataDir $TestDb

function Write-Step($msg) { Write-Host "[e2e] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[e2e] OK   $msg" -ForegroundColor Green }
function Write-Bad($msg)  { Write-Host "[e2e] FAIL $msg" -ForegroundColor Red }

# ── 快照：相对路径(normcase) -> "mtimeTicks|字节数" ──────────────────────────
function Get-DirSnapshot([string]$Dir) {
    $snap = @{}
    if (-not (Test-Path -LiteralPath $Dir)) { return $snap }
    $root = (Resolve-Path -LiteralPath $Dir).Path
    Get-ChildItem -LiteralPath $root -Recurse -File -Force | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length).TrimStart('\').ToLowerInvariant()
        $snap[$rel] = "$($_.LastWriteTimeUtc.Ticks)|$($_.Length)"
    }
    return $snap
}

function Save-Snapshot($Snap, [string]$Path) {
    $obj = @{}
    foreach ($k in $Snap.Keys) { $obj[$k] = $Snap[$k] }
    ($obj | ConvertTo-Json -Compress) | Set-Content -LiteralPath $Path -Encoding UTF8
}

function Load-Snapshot([string]$Path) {
    $snap = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $snap }
    $raw = Get-Content -LiteralPath $Path -Raw -Encoding UTF8
    if ([string]::IsNullOrWhiteSpace($raw)) { return $snap }
    $obj = $raw | ConvertFrom-Json
    foreach ($p in $obj.PSObject.Properties) { $snap[$p.Name] = [string]$p.Value }
    return $snap
}

<#
   对账：逐项由「写入动作清单」求和（v1.8.19② —— 禁手写加法项）
   动作集合 = { 比对生产盘现状 vs 快照 }  ->  { 新增, 修改, 删除, 未变 }
#>
function Compare-Snapshot($Old, $Now) {
    $added = @(); $changed = @(); $removed = @()
    foreach ($k in $Now.Keys) {
        if (-not $Old.ContainsKey($k))      { $added   += $k }
        elseif ($Old[$k] -ne $Now[$k])      { $changed += $k }
    }
    foreach ($k in $Old.Keys) { if (-not $Now.ContainsKey($k)) { $removed += $k } }
    return [pscustomobject]@{
        Added = $added; Changed = $changed; Removed = $removed
        Total = $Now.Count
    }
}

<#
   「生产 data/ 零新件」断言本体。
   返回 $true = 通过；$false = 有新增/修改（调用方须拒绝继续）。
   删除只告警不拦截（本单只禁「写」，见派单判据）。
#>
function Assert-ProdDataUnchanged($Old, [string]$ProdDir, [hashtable]$NowOverride = $null) {
    if ($null -ne $NowOverride) {
        # 反例 D 专用：用「合成 Now」代替真实读盘 ⇒ 反例本身不接触生产 data/
        $now = $NowOverride
        Write-Host "[e2e] （合成 Now：反例 D 输入，本行未读生产盘）" -ForegroundColor DarkGray
    } else {
        $now = Get-DirSnapshot $ProdDir
    }
    $d   = Compare-Snapshot $Old $now
    # 豁免测试库自身及其 sidecar（见 $ExcludedRel 说明）
    $keptAdded   = @($d.Added   | Where-Object { $ExcludedRel -notcontains $_ })
    $keptChanged = @($d.Changed | Where-Object { $ExcludedRel -notcontains $_ })
    $skipped     = ($d.Added.Count - $keptAdded.Count) + ($d.Changed.Count - $keptChanged.Count)
    $d.Added = $keptAdded; $d.Changed = $keptChanged
    Write-Host ("[e2e] 生产 data/ 快照对账：快照 {0} 件 / 当前 {1} 件 / 新增 {2} / 修改 {3} / 删除 {4}" -f `
        $Old.Count, $d.Total, $d.Added.Count, $d.Changed.Count, $d.Removed.Count)
    if ($skipped -gt 0) { Write-Host "[e2e] 已豁免（测试库自身及 sidecar）：$skipped 件" -ForegroundColor DarkGray }
    if ($d.Added.Count   -gt 0) { Write-Bad ("新增：`n    "   + ($d.Added   -join "`n    ")) }
    if ($d.Changed.Count -gt 0) { Write-Bad ("已修改：`n    " + ($d.Changed -join "`n    ")) }
    if ($d.Removed.Count -gt 0) { Write-Host ("[e2e] 注意（不拦截）：有件消失`n    " + ($d.Removed -join "`n    ")) -ForegroundColor Yellow }
    if ($d.Added.Count -gt 0 -or $d.Changed.Count -gt 0) {
        Write-Bad "生产 data/ 出现新增/修改 —— E2E 隔离已破，拒绝继续。"
        return $false
    }
    Write-Ok "生产 data/ 零新件（未变 $($d.Total) 件）。"
    return $true
}

# ── -AssertOnly：只跑断言（含反例测试入口）──────────────────────────────────
if ($AssertOnly) {
    Write-Step "只跑断言模式（ProdDataDir = $ProdDataDir）"
    $snap = Get-DirSnapshot $ProdDataDir
    Write-Step "当前生产 data/ 实测 $($snap.Count) 件，已存快照 $SnapPath"

    if ($TamperBoundary) {
        <#
            【反例 D】豁免边界不越界（DSH 主会话对派单 20260919-1142 的追加要求）
            两侧各证一次，缺一即判边界有缺陷：
              D1 注入「非豁免」假件 ⇒ 断言必须**仍报红**（豁免不得吞掉非豁免件）
              D2 注入「豁免」假件   ⇒ 断言必须**不报红**（豁免确实生效，不是死代码）
            输入走 -NowOverride「合成 Now」，全程不读、不写生产 data/（零副作用）。
            D1 打出红字 FAIL 属**预期行为**，判定以本段末的汇总行为准。
        #>
        Write-Step "【反例 D】豁免边界测试（合成 Now，不读不写生产盘）"
        Write-Step "当前豁免集 = [$($ExcludedRel -join ', ')]"

        # D1：非豁免假件 ⇒ 预期报红
        $probe1 = '__tamper-boundary-probe-nonexcluded__.json'
        $fakeNow1 = @{}
        foreach ($k in $snap.Keys) { $fakeNow1[$k] = $snap[$k] }
        $fakeNow1[$probe1] = "0|1"
        Write-Step "D1 注入非豁免假件「$probe1」⇒ 预期报红（下面那行 FAIL 是预期的）"
        $d1pass = Assert-ProdDataUnchanged $snap $ProdDataDir -NowOverride $fakeNow1
        if ($d1pass) {
            Write-Bad "D1 判负：非豁免假件未被拦截 ⇒ 豁免边界过宽、断言已静默失效"
        } else {
            Write-Ok "D1 判正：非豁免假件被拦截（预期报红已复现）"
        }

        # D2：豁免假件 ⇒ 预期不报红（豁免集为空则明示 SKIP，不判 PASS）
        $d2ok = $null
        if (@($ExcludedRel).Count -eq 0) {
            Write-Host "[e2e] D2 SKIP：豁免集为空（-TestDb 不在生产 data/ 下）⇒ 该侧无可测项，不判 PASS" -ForegroundColor Yellow
        } else {
            $probe2 = @($ExcludedRel)[0]
            $fakeNow2 = @{}
            foreach ($k in $snap.Keys) { $fakeNow2[$k] = $snap[$k] }
            $fakeNow2[$probe2] = "0|1"
            Write-Step "D2 注入豁免件「$probe2」⇒ 预期不报红（被正确豁免）"
            $d2ok = Assert-ProdDataUnchanged $snap $ProdDataDir -NowOverride $fakeNow2
            if ($d2ok) { Write-Ok "D2 判正：豁免件被正确豁免" }
            else       { Write-Bad "D2 判负：豁免件仍被拦 ⇒ 豁免逻辑未生效（断言恒红）" }
        }

        $boundaryOk = (-not $d1pass) -and ($d2ok -ne $false)
        Write-Host ""
        if ($boundaryOk) {
            Write-Ok "反例 D 汇总：豁免边界两侧正确（非豁免拦 / 豁免放）"
            exit 0
        }
        Write-Bad "反例 D 汇总：豁免边界有缺陷 —— 见上方 D1/D2 判定"
        exit 1
    }

    if ($TamperDropEntry) {
        if ($snap.Count -eq 0) { Write-Bad "生产 data/ 为空，无法构造反例"; exit 2 }
        $cands = @($snap.Keys | Where-Object { $ExcludedRel -notcontains $_ })
        if ($cands.Count -eq 0) { Write-Bad "无未被豁免的条目，无法构造反例"; exit 2 }
        $victim = $cands[0]
        $snap.Remove($victim)
        Write-Step "【反例 A】已从快照删掉条目「$victim」⇒ 等价于生产盘凭空多出一件"
    }
    if ($TamperAlterEntry) {
        if ($snap.Count -eq 0) { Write-Bad "生产 data/ 为空，无法构造反例"; exit 2 }
        $cands = @($snap.Keys | Where-Object { $ExcludedRel -notcontains $_ })
        if ($cands.Count -eq 0) { Write-Bad "无未被豁免的条目，无法构造反例"; exit 2 }
        $victim = $cands[0]
        $snap[$victim] = "0|0"
        Write-Step "【反例 B】已把快照条目「$victim」的 mtime/字节改为 0|0 ⇒ 等价于生产盘该件被改过"
    }

    $pass = Assert-ProdDataUnchanged $snap $ProdDataDir
    if ($pass) { exit 0 } else { exit 1 }
}

# ── 常规模式：起隔离栈 ──────────────────────────────────────────────────────
if (-not (Test-Path -LiteralPath $PyExe)) { Write-Bad "找不到 $PyExe"; exit 2 }
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
New-Item -ItemType Directory -Force -Path $LogDir  | Out-Null

Write-Step "起栈前：对生产 data/ 取快照"
$prodSnap = Get-DirSnapshot $ProdDataDir
Save-Snapshot $prodSnap $SnapPath
Write-Step "生产 data/ 实测 $($prodSnap.Count) 件，快照已存 $SnapPath"

$env:STOCKTOOL_DATA_DIR = $DataDir
$env:STOCKTOOL_LOG_DIR  = $LogDir
$env:DATABASE_URL       = "sqlite:///$($TestDb -replace '\\','/')"
$env:SCHEDULER_ENABLED  = 'false'
$env:ACCESS_TOKEN       = $Token
$env:STOCKTOOL_CONSOLE  = '1'

Write-Step "隔离落点：STOCKTOOL_DATA_DIR=$DataDir"
Write-Step "隔离落点：STOCKTOOL_LOG_DIR =$LogDir"
Write-Step "测试库   ：$TestDb"
if ($FrozenState) {
    Write-Step "冻结态   ：$FrozenState（-FrozenDb）"
    Write-Host "[e2e] 跑回归前先导出同一标识，否则 backstop 侧按「冻结态不符」报红：" -ForegroundColor Yellow
    Write-Host "[e2e]   `$env:E2E_FROZEN_STATE = '$FrozenState'" -ForegroundColor Yellow
} else {
    Write-Step "冻结态   ：未启用（frozenState = unfrozen；基线将绑在会漂的库上）"
}
Write-Step "起后端   ：127.0.0.1:$Port（后台）"

$proc = Start-Process -FilePath $PyExe `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--port', "$Port", '--host', '127.0.0.1') `
    -WorkingDirectory (Join-Path $RepoRoot 'backend') -PassThru -NoNewWindow

$health = "http://127.0.0.1:$Port/api/v1/health"
$up = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    if ($proc.HasExited) { break }
    try { $r = Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2
          if ($r.StatusCode -eq 200) { $up = $true; break } } catch { }
}
if (-not $up) {
    Write-Bad "隔离后端未在 30s 内就绪（health=$health）"
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    exit 2
}
Write-Ok "隔离后端已就绪：$health"

Start-Sleep -Seconds 3   # 让 lifespan / 调度器标记文件等启动期写入落定，再做断言

Write-Step "起栈后：断言「生产 data/ 零新件」"
$ok = Assert-ProdDataUnchanged $prodSnap $ProdDataDir
if (-not $ok) {
    Write-Bad "已杀掉刚起的隔离进程（PID $($proc.Id)），请先修隔离落点再重试。"
    Stop-Process -Id $proc.Id -Force
    exit 1
}

Write-Host ""
Write-Ok "隔离栈就绪，可以跑冒烟了（另开一个终端）："
Write-Host "    cd $RepoRoot"
Write-Host "    `$env:E2E_TOKEN='$Token'; `$env:BASE='http://localhost:5175'; python frontend\e2e\smoke_test.py"
Write-Host "  收工：Ctrl+C 结束本脚本（会再断言一次），或 Stop-Process -Id $($proc.Id)"
Write-Host ""

try {
    Wait-Process -Id $proc.Id
} finally {
    Write-Step "收工：再断言一次「生产 data/ 零新件」"
    [void](Assert-ProdDataUnchanged $prodSnap $ProdDataDir)
}
