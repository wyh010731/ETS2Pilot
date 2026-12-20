$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$output=Join-Path $root 'output/camera/offscreen-research'
New-Item -ItemType Directory -Force -Path $output | Out-Null
$zig=Join-Path $root '.runtime/toolchains/zig-x86_64-windows-0.14.1/zig.exe'
$target=Join-Path $output 'split_probe.exe'
& $zig c++ (Join-Path $PSScriptRoot 'split_probe.cpp') -target x86_64-windows-gnu -std=c++17 -O2 -ld3d11 -ld3dcompiler_47 -o $target
if ($LASTEXITCODE -ne 0) { throw 'GPU split prototype build failed.' }
$result=& $target
if ($LASTEXITCODE -ne 0) { throw 'GPU split prototype verification failed.' }
$result | Set-Content -LiteralPath (Join-Path $output 'split-probe-result.txt') -Encoding utf8
Write-Output $result
