# margin retry launcher (hidden). DSH 2026-10-08.
# ASCII only + UTF-8 BOM: powershell 5.1 decodes .ps1 as GBK without a BOM.
$cmd = "G:\workagent1\stock-tool\scripts\dsh_retry_margin_1008.cmd"
if (Test-Path -LiteralPath $cmd) { & $cmd; exit $LASTEXITCODE } else { exit 9 }