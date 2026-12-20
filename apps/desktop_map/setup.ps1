$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$pythonPath = Join-Path $projectRoot '.runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    $runtimeTarget = Join-Path $projectRoot '.runtime/python'
    py install "--target=$runtimeTarget" 3.13
    if ($LASTEXITCODE -ne 0) { throw 'Python runtime installation failed' }
}
& $pythonPath -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Python package installation failed' }
