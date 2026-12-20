[CmdletBinding(SupportsShouldProcess=$true)]
param([switch]$IncludeIntermediateOutput)
$ErrorActionPreference='Stop'
$workspaceRoot=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path.TrimEnd('\')
$outputRoot=Join-Path $workspaceRoot 'output'
$paths=[Collections.Generic.List[string]]::new()
@('output/road-boundaries','output/maintenance','output/desktop-map/dpi-2',
  'output/desktop-map/tests','output/telemetry/ets2pilot_telemetry.pdb','output/telemetry/telemetry.lib',
  'output/telemetry/ets2pilot_control.pdb','output/telemetry/control.lib',
  'output/telemetry/background-action-verification.json',
  'output/perception/ets2pilot_perception.pdb','output/perception/core.lib') |
    ForEach-Object { $paths.Add($_) }
if ($IncludeIntermediateOutput) {
    $paths.Add('output/map')
    $paths.Add('output/lanes-full')
}
if (Test-Path -LiteralPath (Join-Path $outputRoot 'desktop-map')) {
    Get-ChildItem -LiteralPath (Join-Path $outputRoot 'desktop-map') -File |
        Where-Object { $_.Extension -eq '.png' -or $_.Name -eq 'viewer-check.json' } |
        ForEach-Object { $paths.Add('output/desktop-map/'+$_.Name) }
}
if (Test-Path -LiteralPath $outputRoot) {
    Get-ChildItem -LiteralPath $outputRoot -Directory |
        Where-Object { $_.Name -match '^chrome-check-\d+$|^chrome-profile$|^chrome-detail-profile$|^reconstruction-chrome$|^delivery-test-[A-Za-z0-9]+$' } |
        ForEach-Object { $paths.Add('output/'+$_.Name) }
}
$toolsRoot=Join-Path $workspaceRoot 'tools'
Get-ChildItem -LiteralPath $toolsRoot -Directory -Recurse -Filter '__pycache__' |
    ForEach-Object { $paths.Add($_.FullName.Substring($workspaceRoot.Length+1)) }
$records=[Collections.Generic.List[object]]::new()
foreach ($relative in $paths) {
    $target=[IO.Path]::GetFullPath((Join-Path $workspaceRoot $relative))
    $isOutput=$target.StartsWith($outputRoot+'\',[StringComparison]::OrdinalIgnoreCase)
    $isPythonCache=$target.StartsWith($toolsRoot+'\',[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetFileName($target) -eq '__pycache__'
    if (-not ($isOutput -or $isPythonCache)) {
        throw "Target escapes allowed cleanup directories: $target"
    }
    if (-not (Test-Path -LiteralPath $target)) { continue }
    $resolved=(Resolve-Path -LiteralPath $target).Path
    if (-not $resolved.Equals($target,[StringComparison]::OrdinalIgnoreCase)) { throw "Unexpected resolved path: $resolved" }
    $item=Get-Item -LiteralPath $resolved -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Refusing reparse point: $resolved" }
    if ($item.PSIsContainer) {
        $entries=@(Get-ChildItem -LiteralPath $resolved -Recurse -Force)
        if (@($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
            throw "Refusing directory containing reparse points: $resolved"
        }
        $files=@($entries | Where-Object { -not $_.PSIsContainer })
    } else { $files=@($item) }
    $bytes=[long](($files | Measure-Object Length -Sum).Sum)
    if ($PSCmdlet.ShouldProcess($resolved,'Remove reproducible output')) {
        Remove-Item -LiteralPath $resolved -Recurse -Force
        $records.Add([pscustomobject]@{path=$relative;files=$files.Count;bytes=$bytes})
    }
}
$summary=[pscustomobject]@{
    cleanedUtc=[DateTime]::UtcNow.ToString('o')
    removedFiles=($records | Measure-Object files -Sum).Sum
    removedBytes=($records | Measure-Object bytes -Sum).Sum
    records=@($records.ToArray())
}
if (-not $WhatIfPreference) {
    New-Item -ItemType Directory -Force -Path $outputRoot | Out-Null
    $summary | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $outputRoot 'cleanup-summary.json') -Encoding utf8
}
$summary | Select-Object removedFiles,removedBytes | ConvertTo-Json
