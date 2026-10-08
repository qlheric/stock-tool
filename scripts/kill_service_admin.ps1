# 提权：杀掉 stock-tool 自己的 uvicorn 服务进程（异账户/SYSTEM 身份，普通用户无法杀）
#
# 🔴 2026-10-08 DSH 第二次收紧（第一次的教训）：
#   原实现只匹配命令行 `uvicorn`；我改成「命令行须含 app.main:app」后，**一个都没杀到** ——
#   实测 8765 的属主进程与其父进程命令行**读出来是空的**（异账户/SYSTEM 进程的签名），
#   所以任何**基于命令行**的判据都可能失效。
#   ⇒ 现在以「**端口 8765 的属主 pid**」为第一判据（端口属主 = 该服务最紧的身份），
#      再补一层「命令行可读时须含 app.main:app」的护栏；不依赖命令行也能命中。
#
# 用法：默认杀；加 -DryRun 只打印将杀谁、不真杀（可先预览）。
param([switch]$DryRun)
$ErrorActionPreference = "Stop"

$targets = New-Object System.Collections.Generic.HashSet[int]

# 判据一：端口 8765 的属主（最紧，且不依赖命令行可读性）
$owners = @()
try {
    $owners = (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
               Select-Object -ExpandProperty OwningProcess -Unique)
} catch { }
foreach ($o in $owners) { [void]$targets.Add([int]$o) }

# 判据二：命令行可读的 python + uvicorn + app.main:app（护栏，防端口归属异常）
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^python' -and $_.CommandLine -and
    $_.CommandLine -match 'app\.main:app' -and $_.CommandLine -match 'uvicorn'
} | ForEach-Object { [void]$targets.Add([int]$_.ProcessId) }

if ($targets.Count -eq 0) {
    Write-Output "killed: "
    Write-Output "（没找到任何目标：8765 没有监听者、也没有匹配的 python 进程 ⇒ 服务可能已经停了，这不一定是坏事）"
    exit 0
}

Write-Output ("将处置 pid：" + ($targets -join ','))
foreach ($id in $targets) {
    $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $id) -ErrorAction SilentlyContinue
    $nm = if ($p) { $p.Name } else { '?' }
    $par = if ($p) { $p.ParentProcessId } else { '?' }
    Write-Output ("  - pid=$id name=$nm parent=$par")
}
if ($DryRun) { Write-Output "（-DryRun：只看不杀）"; exit 0 }

$killed = @()
foreach ($id in $targets) {
    if ($id -le 4) { continue }   # 保护 0/4 等系统 pid
    try {
        Stop-Process -Id $id -Force -ErrorAction Stop
        $killed += $id
    } catch {
        Write-Output ("  ! pid=$id 杀不掉：" + $_.Exception.Message.Substring(0, [Math]::Min(80, $_.Exception.Message.Length)))
    }
}
Write-Output ("killed: " + ($killed -join ','))
if ($killed.Count -eq 0) {
    Write-Output "（一个都没杀掉 —— 若是权限不足，请确认 UAC 弹窗点了“是”）"
}
