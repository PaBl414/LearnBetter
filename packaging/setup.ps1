[CmdletBinding()]
param(
    [string]$Python = "py",
    [string]$Wheelhouse = (Join-Path $PSScriptRoot "wheelhouse"),
    [switch]$FromPyPI
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root ".venv"
$runtimePython = Join-Path $runtime "Scripts/python.exe"
$requirements = Join-Path $PSScriptRoot "requirements-win.lock"
$pythonArgs = @()
if ($Python -eq "py") { $pythonArgs = @("-3.12") }

& $Python @pythonArgs -c "import sys, sysconfig, tkinter; assert sys.version_info[:2] == (3, 12) and sysconfig.get_platform() == 'win-amd64'; assert tkinter.Tcl().eval('info patchlevel')"
if ($LASTEXITCODE -ne 0) { throw "Użyj pełnej instalacji Python 3.12 x64 dla Windows z Tcl/Tk." }
$packageSource = @("--no-index", "--find-links", $Wheelhouse)
if ($FromPyPI) {
    $packageSource = @("--index-url", "https://pypi.org/simple", "--only-binary=:all:")
} elseif (!(Test-Path -LiteralPath $Wheelhouse -PathType Container)) {
    throw "Brak katalogu pakietów: $Wheelhouse. Po świeżym pobraniu źródeł użyj -FromPyPI."
}
& $Python @pythonArgs -m venv $runtime
if ($LASTEXITCODE -ne 0) { throw "Nie udało się utworzyć środowiska." }
& $runtimePython -m pip --isolated --disable-pip-version-check install @packageSource --require-hashes -r $requirements
if ($LASTEXITCODE -ne 0) { throw "Instalacja przypiętych pakietów nie powiodła się." }
& $runtimePython -m pip --disable-pip-version-check check
if ($LASTEXITCODE -ne 0) { throw "Zainstalowane pakiety mają niezgodne zależności." }
Write-Output "Gotowe. Uruchom .\packaging\start.ps1."
