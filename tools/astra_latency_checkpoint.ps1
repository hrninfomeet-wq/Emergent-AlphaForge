# Passive evidence only. The session owner closes at 15:31 IST.
[CmdletBinding()]
param([ValidateSet("2026-12-28")][string]$Session="2026-12-28", [switch]$DryRun)
$ErrorActionPreference="Stop"
$now = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromMinutes(330))
if (!$DryRun -and $now.ToString("yyyy-MM-dd") -ne $Session) {throw "Outside the booked latency session."}
$monitor = Join-Path $PSScriptRoot "astra_latency_monitor.ps1"
$monitorCode = 0
if (!$DryRun -and $now.TimeOfDay -lt [TimeSpan]::FromMinutes(931)) {
    $browser = & powershell.exe -NoProfile -File $monitor -Session $Session
    $monitorCode = $LASTEXITCODE
    Write-Output $browser
}
$lines = & docker exec alphaforge_backend python -B -m scripts.astra_latency_status --session $Session
if ($LASTEXITCODE -ne 0) {throw "Latency reader unavailable."}
$raw = $lines -join [Environment]::NewLine
$data = $raw | ConvertFrom-Json
if ($data.session -ne $Session -or !$data.symbols.NIFTY.panes -or !$data.symbols.SENSEX.panes) {throw "Incomplete latency response."}
if (!$DryRun) {
    $target = Join-Path $env:LOCALAPPDATA "AlphaForge/astra-checkpoints/$Session/latency"
    [void][IO.Directory]::CreateDirectory($target)
    $file = Join-Path $target ("{0}.json" -f [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ'))
    [IO.File]::WriteAllText($file,$raw,[Text.UTF8Encoding]::new($false))
    Write-Output "Evidence saved to $file"
}
Write-Output $raw
if ($monitorCode -ne 0) {throw "The browser monitor requires review. Server evidence is reported separately."}
