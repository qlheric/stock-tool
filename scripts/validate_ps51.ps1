# 用 Windows PowerShell 5.1 本体验证脚本语法（PS7 解析器会放过 PS5.1 的 here-string 坑）
$files = @('G:\workagent1\claude_poll.ps1', 'G:\workagent1\dispatch_watcher.ps1')
Write-Output ("PS 版本: " + $PSVersionTable.PSVersion.ToString())
foreach ($f in $files) {
    $err = $null
    $tok = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tok, [ref]$err)
    if ($err.Count -eq 0) {
        Write-Output ("OK   " + $f)
    } else {
        Write-Output ("FAIL " + $f)
        $err | Select-Object -First 3 | ForEach-Object { Write-Output ("     " + $_.Message) }
    }
}
