# Elevated: restart the stock-tool service by killing its uvicorn process; the watchdog brings it back.
#
# Why this shape (three iterations, 2026-10-08/09):
#   1) Matching on the command line failed: the service process AND its parent expose an EMPTY
#      CommandLine (the signature of a process in another account). So the primary criterion is
#      "the owner of port 8765" plus "its python parent", neither of which needs a readable cmdline.
#   2) Killing only the owner may be undone by a surviving parent, so the parent is handled too.
#   3) The live process was created 2026-10-08 05:13:19 and never changed, so the earlier restart
#      attempts never took effect -- most likely the UAC prompt was never accepted. This script
#      MUST run elevated to kill a process owned by another account.
#
# Usage (in an elevated PowerShell):
#   powershell -ExecutionPolicy Bypass -File "<this file>"           # kill
#   powershell -ExecutionPolicy Bypass -File "<this file>" -DryRun   # preview only
param([switch]$DryRun)
$ErrorActionPreference = "Stop"

$targets = New-Object System.Collections.Generic.HashSet[int]
$port = 8765

$owners = @()
try {
    $owners = (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
               Select-Object -ExpandProperty OwningProcess -Unique)
} catch { }
foreach ($o in $owners) { [void]$targets.Add([int]$o) }

foreach ($o in $owners) {
    $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $o) -ErrorAction SilentlyContinue
    if ($p -and $p.ParentProcessId) {
        $par = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $p.ParentProcessId) -ErrorAction SilentlyContinue
        if ($par -and $par.Name -match '^python') { [void]$targets.Add([int]$par.ProcessId) }
    }
}

Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^python' -and $_.CommandLine -and
    $_.CommandLine -match 'app\.main:app' -and $_.CommandLine -match 'uvicorn'
} | ForEach-Object { [void]$targets.Add([int]$_.ProcessId) }

if ($targets.Count -eq 0) {
    Write-Output "killed: "
    Write-Output "(no target: port $port has no listener and no matching python process)"
    exit 0
}

Write-Output ("will handle pids: " + ($targets -join ','))
foreach ($id in $targets) {
    $p = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $id) -ErrorAction SilentlyContinue
    if ($p) { Write-Output ("  - pid=$id name=" + $p.Name + " parent=" + $p.ParentProcessId + " created=" + $p.CreationDate) }
}
if ($DryRun) { Write-Output "(-DryRun: look only, nothing killed)"; exit 0 }

$killed = @()
foreach ($id in $targets) {
    if ($id -le 4) { continue }
    try { Stop-Process -Id $id -Force -ErrorAction Stop; $killed += $id }
    catch { Write-Output ("  ! pid=$id could not be killed: " + $_.Exception.Message.Substring(0, [Math]::Min(80, $_.Exception.Message.Length))) }
}
Write-Output ("killed: " + ($killed -join ','))
if ($killed.Count -eq 0) { Write-Output "(nothing killed -- if this is a permission failure, the shell was not elevated)" }