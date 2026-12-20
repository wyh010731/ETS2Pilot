param([string]$GameDirectory = 'D:\software\Steam\steamapps\common\Euro Truck Simulator 2',
      [ValidateSet('telemetry','control','perception','render')][string]$Component='telemetry',
      [switch]$UpdateOwned,[switch]$WaitForExit)
$ErrorActionPreference='Stop'
function Get-PluginHash([string]$Path) {
    $stream=[IO.File]::OpenRead($Path)
    $sha=[Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-','') }
    finally { $stream.Dispose(); $sha.Dispose() }
}
$projectRoot=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$artifactDirectory=if ($Component -eq 'render') { 'output/render/' } elseif ($Component -eq 'perception') { 'output/perception/' } else { 'output/telemetry/' }
$source=Join-Path $projectRoot ($artifactDirectory+'ets2pilot_'+$Component+'.dll')
if (-not (Test-Path -LiteralPath $source)) { throw 'Build the DLL first: tools/telemetry/plugin/build.ps1' }
$gameRoot=(Resolve-Path -LiteralPath $GameDirectory).Path
if (-not (Test-Path -LiteralPath (Join-Path $gameRoot 'bin/win_x64/eurotrucks2.exe'))) { throw 'Not an ETS2 x64 game directory' }
$gameRunning=[bool](Get-Process eurotrucks2 -ErrorAction SilentlyContinue)
if ($WaitForExit -and $gameRunning) {
    Get-Process eurotrucks2 -ErrorAction SilentlyContinue | Wait-Process -ErrorAction SilentlyContinue
    $gameRunning=[bool](Get-Process eurotrucks2 -ErrorAction SilentlyContinue)
}
$plugins=Join-Path $gameRoot 'bin/win_x64/plugins'
$target=Join-Path $plugins ('ets2pilot_'+$Component+'.dll')
$sourceHash=(Get-PluginHash $source)
$recordPath=Join-Path $projectRoot $(if ($Component -eq 'telemetry') { 'output/telemetry/deployment.json' } elseif ($Component -eq 'render') { 'output/render/deployment.json' } elseif ($Component -eq 'perception') { 'output/perception/deployment.json' } else { 'output/telemetry/control-deployment.json' })
if (Test-Path -LiteralPath $target) {
    if ((Get-PluginHash $target) -eq $sourceHash) {
        Write-Output 'The same plugin is already installed.'
        exit 0
    }
    if (-not $UpdateOwned) { throw "A different $target already exists. Use -UpdateOwned only for a recorded project deployment." }
    if ($gameRunning) { throw 'Close ETS2 before updating an installed plugin.' }
    if (-not (Test-Path -LiteralPath $recordPath)) { throw 'No ownership record; refusing to overwrite plugin.' }
    $previous=Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json
    if ($previous.path -ne $target -or $previous.sha256 -ne (Get-PluginHash $target)) {
        throw 'Installed plugin does not match ownership record; refusing to overwrite.'
    }
}
New-Item -ItemType Directory -Force -Path $plugins | Out-Null
Copy-Item -LiteralPath $source -Destination $target
if ((Get-PluginHash $target) -ne $sourceHash) { throw 'Installed DLL hash mismatch' }
[pscustomobject]@{path=$target;sha256=$sourceHash;installedUtc=[DateTime]::UtcNow.ToString('o')} |
    ConvertTo-Json | Set-Content -LiteralPath $recordPath -Encoding utf8
Write-Output "Installed: $target"
if ($gameRunning) { Write-Output 'ETS2 is running; restart the game to load the newly installed plugin.' }
