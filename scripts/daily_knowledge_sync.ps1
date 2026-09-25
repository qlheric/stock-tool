# daily_knowledge_sync.ps1 -- daily close-out self-check for the knowledge mirror.
# 2026-09-14 DSH (dispatch 20260914-1610-dsh-knowledge-mirror-root-gap):
#   wired as a zero-cost command job (timer_agent) so root-layer drift (schedule.md / INDEX.md)
#   cannot come back silently.
#   1) sync_knowledge_mirror.py : subdirs bidirectional; knowledge root one-way repo -> vault
#      (allowlist: schedule.md). Other root .md files are REPORT-ONLY on purpose (INDEX.md is
#      maintained on both sides; blind copy would lose content).
#   2) dsh_schedule_sync_check.py : A) _DUE_ITEMS vs schedule.md == 0 issue
#                                   B) repo/vault schedule.md SHA256 identical
#   3) sync_agent_skills.py : employee skills mirror, LIVE -> VAULT one-way only
#      (live loader dir = runtime truth: ~/.claude/skills, ~/.codebuddy/skills, ~/.dsh/skills;
#       vault 02-Agents/<agent>/skills = read-only mirror; old file archived before overwrite).
#       Added 2026-09-14 (boss ruled "A"; M2 register item).
$ErrorActionPreference = 'Continue'
$py = 'G:\workagent1\stock-tool\backend\.venv\Scripts\python.exe'
$root = 'G:\workagent1\stock-tool\scripts'

Write-Output '=== 1) sync knowledge mirror ==='
& $py -X utf8 (Join-Path $root 'sync_knowledge_mirror.py')
$s1 = $LASTEXITCODE

Write-Output '=== 2) schedule authority check ==='
& $py -X utf8 (Join-Path $root 'dsh_schedule_sync_check.py')
$s2 = $LASTEXITCODE

Write-Output '=== 3) sync agent skills (live -> vault) ==='
& $py -X utf8 (Join-Path $root 'sync_agent_skills.py')
$s3 = $LASTEXITCODE

Write-Output '=== 4) vector index incremental sync (Ollama local, zero AI quota) ==='
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'vector_index_sync.ps1')
$s4 = $LASTEXITCODE

Write-Output ('=== exit codes: sync={0} check={1} skills={2} vector={3} | check 0 = PASS; vector 2 = index not updated (non-blocking) ===' -f $s1, $s2, $s3, $s4)
exit $s2
