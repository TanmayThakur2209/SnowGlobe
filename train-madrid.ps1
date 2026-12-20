# Optional repeat run for Brush v0.3.0. No downloads, credentials or AWS calls.
param([Parameter(Mandatory=$true)][string]$BrushExe)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $BrushExe).Path
$scene = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'example/brush')).Path
$helpText = (& $exe --help | Out-String)
if ($LASTEXITCODE -ne 0) { throw 'Brush could not print CLI help.' }
foreach ($flag in @('--total-steps','--max-resolution','--sh-degree','--max-splats','--growth-stop-iter','--export-every','--export-path')) {
    if (-not $helpText.Contains($flag)) { throw "Brush does not support $flag. Check the installed version." }
}
$out = Join-Path $PSScriptRoot ('runs/madrid-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $out | Out-Null
& $exe $scene --total-steps 6000 --max-resolution 960 --sh-degree 1 --max-splats 350000 --growth-stop-iter 4500 --export-every 2000 --export-path $out
if ($LASTEXITCODE -ne 0) { throw "Brush stopped. Check the last output in $out" }
$results = Get-ChildItem -Path $out -Recurse -Filter '*.ply'
if (-not $results) { throw "No PLY found in $out. Inspect the Brush log." }
$results | Select-Object FullName,Length
