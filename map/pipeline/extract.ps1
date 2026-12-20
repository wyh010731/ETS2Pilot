param(
    [string]$GameDirectory = 'D:\software\Steam\steamapps\common\Euro Truck Simulator 2'
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$packerPath = Join-Path $projectRoot 'scs_packer.exe'
foreach ($archiveName in @('version', 'base_map', 'def', 'base', 'base_share')) {
    $archivePath = Join-Path $GameDirectory "$archiveName.scs"
    if (-not (Test-Path -LiteralPath $archivePath)) { throw "Missing archive: $archivePath" }
    $destination = Join-Path $projectRoot "data/extracted/$archiveName"
    New-Item -ItemType Directory -Force -Path $destination | Out-Null
    & $packerPath extract $archivePath -root $destination
    if ($LASTEXITCODE -ne 0) { throw "Extraction failed: $archivePath" }
}
Push-Location $projectRoot
try {
    & node map/pipeline/decode.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Map decoding failed' }
} finally { Pop-Location }
