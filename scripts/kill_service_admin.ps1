# 提权：杀掉 stock-tool 自己的 uvicorn 服务进程（SYSTEM 身份，普通用户无法杀）
#
# 🔴 2026-10-08 DSH 收紧判据：原来只匹配 `uvicorn`，属于**命令行模糊匹配** —— 本机
# 还有别的 python/uvicorn 类进程，模糊匹配有误杀风险（DSH 当日就用同类写法差点误杀
# `DeepSeek Harness.exe`）。现在**必须同时**命中服务自己的启动标识 `app.main:app`，
# 且只杀 `python` 系进程名。宁可漏杀（手工再跑一次），不可误杀。
$ErrorActionPreference = "Stop"
$killed = @()
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^python' -and
    $_.CommandLine -match 'app\.main:app' -and
    $_.CommandLine -match 'uvicorn'
} | ForEach-Object {
    $killed += $_.ProcessId
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Write-Output "killed: $($killed -join ',')"
if ($killed.Count -eq 0) {
    Write-Output "（没杀到任何进程 —— 可能是服务已在重启中，或判据未命中；不做别的动作）"
}
