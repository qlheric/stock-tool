# PS5.1 批量语法验证（全部脚本，含运维脚本）
$files = @(
  'G:\workagent1\claude_poll.ps1',
  'G:\workagent1\dispatch_watcher.ps1',
  'G:\workagent1\wb_speedup_tick.ps1',
  'G:\workagent1\restart_dsh.ps1',
  'G:\workagent1\canary_mnemon.ps1',
  'G:\workagent1\dsh_watch_guard.ps1',
  'G:\workagent1\restart-after-poll.ps1',
  'G:\workagent1\restart-after-sweeper.ps1',
  'G:\workagent1\stock-tool\scripts\restart_service_oneclick.ps1',
  'G:\workagent1\stock-tool\scripts\kill_service_admin.ps1',
  'G:\workagent1\stock-tool\scripts\recovery_watch.ps1',
  'G:\workagent1\stock-tool\scripts\scoreboard_failsafe.ps1',
  'G:\workagent1\stock-tool\scripts\fix_tasks_admin.ps1',
  'G:\workagent1\stock-tool\scripts\secure_env_admin.ps1',
  'G:\workagent1\stock-tool\scripts\validate_ps51.ps1'
)
Write-Output ("PS 版本: " + $PSVersionTable.PSVersion.ToString())
$fail = 0
foreach ($f in $files) {
    if (-not (Test-Path $f)) { Write-Output ("SKIP " + $f); continue }
    $err = $null; $tok = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tok, [ref]$err)
    if ($err.Count -eq 0) { Write-Output ("OK   " + (Split-Path $f -Leaf)) }
    else {
        $fail++
        Write-Output ("FAIL " + (Split-Path $f -Leaf) + " :: " + $err[0].Message)
    }
}
Write-Output ("=== 失败数: " + $fail + " ===")
