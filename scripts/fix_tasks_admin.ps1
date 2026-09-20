# -*- coding: utf-8 -*-
# 提权脚本：StockPulseWatchdog 增加「开机触发」+ 自愈频率 1 分钟
# 1. AtStartup 触发器：开机立即运行 watchdog（不等 5 分钟）
# 2. 每 1 分钟时间触发器：服务死亡后最快 1 分钟内自愈
# 3. SYSTEM 账户 + 后台运行（无需登录）
$ErrorActionPreference = "Stop"

Write-Output "=== 重建 StockPulseWatchdog（开机触发 + 每1分钟）==="
$action = New-ScheduledTaskAction `
  -Execute "G:\workagent1\stock-tool\backend\.venv\Scripts\pythonw.exe" `
  -Argument "G:\workagent1\stock-tool\scripts\watchdog.py"

# 触发器 1：系统启动时
$t1 = New-ScheduledTaskTrigger -AtStartup

# 触发器 2：每 1 分钟（无限重复，约 10 年兜底）
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
  -RepetitionInterval (New-TimeSpan -Minutes 1) `
  -RepetitionDuration (New-TimeSpan -Days 3650)

$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

$settings = New-ScheduledTaskSettingsSet `
  -StartWhenAvailable `
  -RestartCount 3 `
  -RestartInterval (New-TimeSpan -Minutes 1) `
  -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName "StockPulseWatchdog" `
  -Action $action -Trigger $t1, $t2 `
  -Principal $principal -Settings $settings -Force | Out-Null

Write-Output "=== 完成 ==="
