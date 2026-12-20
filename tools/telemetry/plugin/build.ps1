param([string]$ZigPath = '', [switch]$IsolatedTests)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
if (-not $ZigPath) { $ZigPath = Join-Path $projectRoot '.runtime/toolchains/zig-x86_64-windows-0.14.1/zig.exe' }
if (-not (Test-Path -LiteralPath $ZigPath)) { throw 'Portable Zig compiler missing; see docs/project.zh-CN.md' }
$outputDirectory = Join-Path $projectRoot $(if ($IsolatedTests) { '.runtime/toolchains/control-test-dlls' } else { 'output/telemetry' })
New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null
$env:ZIG_GLOBAL_CACHE_DIR = Join-Path $projectRoot '.runtime/toolchains/zig-cache'
$temporaryDirectory = Join-Path $projectRoot '.runtime/toolchains/tmp'
New-Item -ItemType Directory -Force -Path $temporaryDirectory | Out-Null
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
try {
    $env:TEMP = $temporaryDirectory
    $env:TMP = $temporaryDirectory
    foreach ($component in @('telemetry','control')) {
        $sourcePath=Join-Path $PSScriptRoot ($component + '.cpp')
        if ($IsolatedTests) {
            (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'vehicle_parameters.hpp') -Raw).Replace('ETS2Pilot.','ETS2Pilot.Test.') | Set-Content -LiteralPath (Join-Path $outputDirectory 'vehicle_parameters.hpp') -Encoding utf8
            $testSource=Join-Path $outputDirectory ($component + '.cpp')
            (Get-Content -LiteralPath $sourcePath -Raw).Replace('ETS2Pilot.','ETS2Pilot.Test.') | Set-Content -LiteralPath $testSource -Encoding utf8
            $sourcePath=$testSource
        }
        & $ZigPath cc $sourcePath -target x86_64-windows-gnu -shared -O2 -std=c++17 -fno-exceptions -fno-rtti -luser32 -Wall -Wextra -Werror -Wno-dll-attribute-on-redeclaration '-I' (Join-Path $projectRoot 'scs_sdk_1_14/include') '-I' $PSScriptRoot -o (Join-Path $outputDirectory ('ets2pilot_' + $component + '.dll'))
        if ($LASTEXITCODE -ne 0) { throw "$component DLL compilation failed (exit $LASTEXITCODE)" }
    }
} finally {
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
}
Get-FileHash -LiteralPath (Join-Path $outputDirectory 'ets2pilot_telemetry.dll'),(Join-Path $outputDirectory 'ets2pilot_control.dll') -Algorithm SHA256
