# Local read-only wrapper for the observer in alphaforge_backend. Use a dated session in IST.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$Session,
    [string]$OutputRoot = (Join-Path $env:LOCALAPPDATA 'AlphaForge/astra-checkpoints')
)
$ErrorActionPreference = 'Stop'
$target = Join-Path $OutputRoot $Session
[void][IO.Directory]::CreateDirectory($target)
$stamp = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
$path = Join-Path $target "$stamp.json"
$utf8 = [Text.UTF8Encoding]::new($false)
try {
    $lines = & docker exec alphaforge_backend python -B -m scripts.astra_master_check --session $Session
    if ($LASTEXITCODE -ne 0) { throw 'Observer unavailable or session invalid.' }
    $raw = ($lines -join [Environment]::NewLine).Trim()
    $data = $raw | ConvertFrom-Json
    if ($data.session -ne $Session -or $data.phase -notin @('PENDING','PREOPEN','OPEN','CLOSED')) {
        throw 'Unexpected session or phase.'
    }
    foreach ($symbol in 'NIFTY','SENSEX') {
        if ($data.symbols.$symbol.symbol -ne $symbol) { throw 'Observer scope incomplete.' }
    }
    [IO.File]::WriteAllText("$path.tmp", $raw + [Environment]::NewLine, $utf8)
    [IO.File]::Move("$path.tmp",$path)
} catch {
    $failure = @{session=$Session;checked_utc=$stamp;error='CHECKPOINT_FAILED'} | ConvertTo-Json -Compress
    [IO.File]::WriteAllText("$path.failed", $failure, $utf8)
    throw
}
$flags = @($data.flags.PSObject.Properties | Where-Object { $_.Value -ne $true } | ForEach-Object { $_.Name })
$rows = foreach ($symbol in 'NIFTY','SENSEX') {
    $record = $data.symbols.$symbol
    $states = foreach ($arm in 'S1','S2','S3','S4','S5','S6') {
        $modes = $record.strategies.$arm
        if (-not $modes.strict.state) { "$arm=MISSING"; continue }
        $value = "$arm=" + $modes.strict.state
        if ($modes.local_ws_v1) { $value += '/' + $modes.local_ws_v1.state }
        $value
    }
    [ordered]@{symbol=$symbol;expiry=$record.expiry;errors=$record.errors;view=$record.view;
        support=$record.support.state;strict_then_local=$states;master=$record.master}
}
[ordered]@{path=$path;session=$Session;phase=$data.phase;checked=$data.checked_ist;feed=$data.feed;
    inactive_flags=$flags;symbols=$rows} | ConvertTo-Json -Depth 8 -Compress
