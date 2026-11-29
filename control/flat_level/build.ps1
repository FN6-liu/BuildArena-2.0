param(
    [Parameter(Mandatory=$true)][string]$BesiegeData,
    [string]$Output = (Join-Path $PSScriptRoot '../../datacache/flat-level-mod/BuildArenaFlatLevel')
)

$ErrorActionPreference = 'Stop'
$managed = Join-Path (Resolve-Path -LiteralPath $BesiegeData) 'Managed'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$outputPath = [IO.Path]::GetFullPath($Output)
New-Item -ItemType Directory -Path $outputPath -Force | Out-Null
$references = @('mscorlib.dll', 'System.dll', 'Assembly-CSharp.dll', 'UnityEngine.dll') |
    ForEach-Object { '/reference:' + (Join-Path $managed $_) }
$assemblyPath = Join-Path $outputPath 'BuildArenaFlatLevel.dll'
$sources = @('BuildArenaFlatLevel.cs', 'NativeLevelRunner.cs') | ForEach-Object { Join-Path $PSScriptRoot $_ }
& $compiler /nologo /noconfig /nostdlib+ /target:library "/out:$assemblyPath" @references @sources
if ($LASTEXITCODE -ne 0) { throw "BuildArenaFlatLevel compilation exited with $LASTEXITCODE" }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Mod.xml') -Destination $outputPath
Write-Output $outputPath
