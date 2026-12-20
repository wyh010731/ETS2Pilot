$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$zig=Join-Path $root '.runtime/toolchains/zig-x86_64-windows-0.14.1/zig.exe'
$output=Join-Path $root 'output/render'
$stage=Join-Path $root '.runtime/render-build'
New-Item -ItemType Directory -Force -Path $output,$stage | Out-Null
$objects=@()
foreach ($name in @('buffer','hook','trampoline','hde/hde64')) {
    $object=Join-Path $stage ($name.Replace('/','-')+'.o')
    & $zig cc (Join-Path $root ('third_party/minhook/src/'+$name+'.c')) -target x86_64-windows-gnu -O2 -c -o $object
    if ($LASTEXITCODE -ne 0) { throw 'MinHook build failed' }
    $objects+=$object
}
& $zig c++ (Join-Path $PSScriptRoot 'plugin.cpp') @objects -target x86_64-windows-gnu -shared -std=c++17 -O2 -I (Join-Path $root 'third_party/minhook/include') -I (Join-Path $root 'scs_sdk_1_14/include') -ld3d11 -ld3dcompiler_47 -luser32 -lshell32 -o (Join-Path $output 'ets2pilot_render.dll')
if ($LASTEXITCODE -ne 0) { throw 'Render bridge build failed' }
