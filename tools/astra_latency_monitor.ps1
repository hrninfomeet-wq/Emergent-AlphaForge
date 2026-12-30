# Windows PowerShell 5.1. A checkpoint reuses the session's single hidden helper.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidateSet('2026-12-28')][string]$Session,
    [ValidateRange(0,45)][int]$SmokeSeconds = 0
)
$ErrorActionPreference = 'Stop'
$now = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromMinutes(330))
$active = $now.ToString('yyyy-MM-dd') -eq $Session -and $now.TimeOfDay -lt [TimeSpan]::FromMinutes(931)
if (-not $active -and -not $SmokeSeconds) {
    [pscustomobject]@{state='outside-session'; session=$Session; ist=$now.ToString('o')} | ConvertTo-Json -Compress
    exit 0
}
$node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
$scriptPath = Join-Path $PSScriptRoot 'astra_latency_monitor.cjs'
if ($SmokeSeconds) {
    if ($active -or $SmokeSeconds -lt 5) { throw 'Use a 5-45 second smoke test outside the live session only.' }
    & $node $scriptPath smoke $Session $SmokeSeconds
    exit $LASTEXITCODE
}
& $node $scriptPath check $Session
# Only an absent pipe may start a new helper. A failed check on a live process
# is evidence of a fault, not permission to launch a competing browser.
if ($LASTEXITCODE -ne 3) { exit $LASTEXITCODE }
$dir = Join-Path $env:LOCALAPPDATA "AlphaForge\astra-checkpoints\$Session"
[System.IO.Directory]::CreateDirectory($dir) | Out-Null
$helper = Start-Process -FilePath $node -ArgumentList @(('"'+$scriptPath+'"'), 'run', $Session) -WindowStyle Hidden -PassThru
& $node $scriptPath wait $Session
$code = $LASTEXITCODE
if ($code -ne 0 -and $helper.HasExited) {
    $log = Join-Path $dir 'monitor.ndjson'
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 1 }
}
exit $code
