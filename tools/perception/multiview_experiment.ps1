param([ValidateSet('Prepare','Install','Restore')][string]$Action='Prepare',
      [string]$GameHome='C:\Users\80462\Documents\Euro Truck Simulator 2')
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$experiment=Join-Path $root 'output/camera/multiview-experiment'
New-Item -ItemType Directory -Force -Path $experiment | Out-Null
$candidate=Join-Path $experiment 'multimon_config.sii'
$statePath=Join-Path $experiment 'state.json'
$config=Join-Path $GameHome 'config.cfg'
$multimon=Join-Path $GameHome 'multimon_config.sii'
function Hash([string]$path) {
    $stream=[IO.File]::OpenRead($path);$sha=[Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose();$sha.Dispose() }
}
if ($Action -eq 'Prepare') {
    $text="SiiNunit`n{`nmultimon_config : _nameless.ets2pilot.config {`n normalized_ui_x: 0`n normalized_ui_width: 0.5`n monitors: 2`n monitors[0]: _nameless.ets2pilot.main`n monitors[1]: _nameless.ets2pilot.probe`n}`n"
    foreach ($view in @(@('main','0','true'),@('probe','0.5','false'))) {
        $text+="monitor_config : _nameless.ets2pilot.$($view[0]) {`n name: pilot_$($view[0])`n normalized_x: $($view[1])`n normalized_y: 0`n normalized_width: 0.5`n normalized_height: 1`n horizontal_fov_relative_offset: 0`n vertical_fov_relative_offset: 0`n heading_offset: 0`n pitch_offset: 0`n roll_offset: 0`n camera_space_offset: (0, 0, 0)`n horizontal_fov_override: 70`n vertical_fov_override: 0`n frustum_subrect_x: 0`n frustum_subrect_y: 0`n frustum_subrect_width: 1`n frustum_subrect_height: 1`n render_interior: $($view[2])`n render_exterior: true`n}`n"
    }
    [IO.File]::WriteAllText($candidate,$text+"}`n",[Text.UTF8Encoding]::new($false))
    Write-Output "Prepared two simultaneous views: $candidate"
    exit 0
}
if (Get-Process eurotrucks2 -ErrorAction SilentlyContinue) { throw 'Exit ETS2 normally before installing or restoring the experiment.' }
if ($Action -eq 'Install') {
    if (-not (Test-Path -LiteralPath $candidate)) { throw 'Run -Action Prepare first.' }
    if (Test-Path -LiteralPath $statePath) {
        $old=Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        if ($old.active) { throw 'Experiment already installed; restore it first.' }
    }
    $text=[IO.File]::ReadAllText($config)
    $match=[regex]::Match($text,'(?m)^uset r_multimon_mode "\d+"\r?$')
    if (-not $match.Success) { throw 'Expected one r_multimon_mode setting.' }
    Copy-Item -LiteralPath $config -Destination (Join-Path $experiment 'config-before.cfg')
    $hadMultimon=Test-Path -LiteralPath $multimon
    if ($hadMultimon) { Copy-Item -LiteralPath $multimon -Destination (Join-Path $experiment 'multimon-before.sii') }
    # Record restoration information before touching game configuration.
    $state=[pscustomobject]@{active=$true;gameHome=$GameHome;originalLine=$match.Value.TrimEnd("`r");hadMultimon=$hadMultimon;candidateHash=(Hash $candidate);installedUtc=[DateTime]::UtcNow.ToString('o')}
    $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
    Copy-Item -LiteralPath $candidate -Destination $multimon
    $changed=[regex]::Replace($text,'(?m)^uset r_multimon_mode "\d+"','uset r_multimon_mode "4"')
    [IO.File]::WriteAllText($config,$changed,[Text.UTF8Encoding]::new($false))
    Write-Output 'Installed temporary two-view experiment. Start ETS2 and compare both views while switching camera.'
} else {
    if (-not (Test-Path -LiteralPath $statePath)) { throw 'No experiment restoration record.' }
    $state=Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if (-not $state.active) { Write-Output 'Experiment already restored.'; exit 0 }
    if ($state.gameHome -ne $GameHome) { throw 'Game home differs from recorded experiment.' }
    $text=[IO.File]::ReadAllText($config)
    if (-not [regex]::IsMatch($text,'(?m)^uset r_multimon_mode "4"\r?$')) { throw 'Multimon mode changed externally; refusing automatic restore.' }
    if ((Test-Path -LiteralPath $multimon) -and (Hash $multimon) -ne $state.candidateHash) { throw 'Multimon configuration changed externally; review before restore.' }
    $changed=[regex]::Replace($text,'(?m)^uset r_multimon_mode "4"',[string]$state.originalLine)
    [IO.File]::WriteAllText($config,$changed,[Text.UTF8Encoding]::new($false))
    if ($state.hadMultimon) { Copy-Item -LiteralPath (Join-Path $experiment 'multimon-before.sii') -Destination $multimon }
    elseif (Test-Path -LiteralPath $multimon) { Remove-Item -LiteralPath $multimon }
    $state.active=$false;$state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
    Write-Output 'Restored original multimon mode and configuration; other current game settings preserved.'
}

