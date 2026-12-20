param([switch]$UI,[switch]$Native)
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python=Join-Path $projectRoot '.runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run apps/desktop_map/setup.ps1 first.' }
$previousQtPlatform=$env:QT_QPA_PLATFORM
Push-Location -LiteralPath $projectRoot
try {
    $env:QT_QPA_PLATFORM='offscreen'
    & node --test 'tests/map/*.test.mjs'
    if ($LASTEXITCODE -ne 0) { throw 'Map unit tests failed' }
    & $python -m unittest discover -s tests/desktop_map -t . -p 'test_*.py' -v
    if ($LASTEXITCODE -ne 0) { throw 'Desktop unit tests failed' }
    & $python -m unittest discover -s tests/map -t . -p 'test_*.py' -v
    if ($LASTEXITCODE -ne 0) { throw 'Map data unit tests failed' }
    & $python -m unittest tests.telemetry.test_telemetry.ProtocolTests tests.telemetry.test_control.ControlTests tests.telemetry.test_vehicle -v
    if ($LASTEXITCODE -ne 0) { throw 'Telemetry protocol tests failed' }
    & $python -m unittest tests.perception.test_receiver tests.perception.test_camera tests.perception.test_route -v
    if ($LASTEXITCODE -ne 0) { throw 'Perception protocol tests failed' }
    & $python -m unittest discover -s tests/control -t . -p 'test_*.py' -v
    if ($LASTEXITCODE -ne 0) { throw 'Lateral tracking tests failed' }
    if ($Native) {
        & $python -m unittest tests.telemetry.test_telemetry.NativeBridgeTests tests.telemetry.test_control.NativeControlTests -v
        if ($LASTEXITCODE -ne 0) { throw 'Native bridge tests failed' }
    }
    if ($UI) {
        & $python -m tests.desktop_map.check_viewer
        if ($LASTEXITCODE -ne 0) { throw 'Map UI checks failed' }
        & $python -m tests.desktop_map.check_ego
        if ($LASTEXITCODE -ne 0) { throw 'Ego UI checks failed' }
    }
    Write-Output 'Verification passed. Live game alignment is a separate manual check.'
} finally {
    $env:QT_QPA_PLATFORM=$previousQtPlatform
    Pop-Location
}

