# 提权：收紧 .env 权限（仅当前用户 + SYSTEM + Administrators，移除 Users/Authenticated Users）
$ErrorActionPreference = "Stop"
$env_file = "G:\workagent1\stock-tool\.env"
$user = "$env:USERDOMAIN\$env:USERNAME"
icacls $env_file /inheritance:r /grant "${user}:(F)" /grant "SYSTEM:(F)" /grant "Administrators:(F)"
Write-Output "=== 权限已收紧 ==="
icacls $env_file
