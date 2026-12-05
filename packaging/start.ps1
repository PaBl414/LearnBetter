[CmdletBinding()]
param([string]$DataDir)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv/Scripts/python.exe"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Najpierw uruchom .\packaging\setup.ps1." }
if ($DataDir) { $DataDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir) }
Push-Location -LiteralPath $root
try {
    if ($DataDir) { & $python -X utf8 -m desktop.panel --data-dir $DataDir }
    else { & $python -X utf8 -m desktop.panel }
    if ($LASTEXITCODE -ne 0) { throw "Panel LernBetter zakończył pracę z błędem." }
}
finally { Pop-Location }
