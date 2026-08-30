# 提权：杀掉所有 uvicorn 服务进程（SYSTEM 身份，普通用户无法杀）
$ErrorActionPreference = "Stop"
$killed = @()
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^python' -and $_.CommandLine -match 'uvicorn'
} | ForEach-Object {
    $killed += $_.ProcessId
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Write-Output "killed: $($killed -join ',')"
