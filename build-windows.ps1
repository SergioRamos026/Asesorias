# Ejecutar en Windows con Python 3.12 de 64 bits.
param([switch]$SkipInstall, [switch]$SkipTests)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Run-Checked {
    param([Parameter(Mandatory = $true)][string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program terminó con código $LASTEXITCODE" }
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (!(Test-Path $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        Run-Checked py @("-3.12", "-m", "venv", ".venv")
    } else {
        Run-Checked python @("-m", "venv", ".venv")
    }
}
if (!$SkipInstall) {
    Run-Checked $python @("-m", "pip", "install", "-r", "requirements-build.txt")
}
if (!$SkipTests) {
    $env:QT_QPA_PLATFORM = "offscreen"
    Run-Checked $python @("-m", "unittest", "discover", "-s", "tests", "-v")
    Remove-Item Env:\QT_QPA_PLATFORM
}
Run-Checked $python @("-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
    "--name", "Asesorias", "--add-data", "$PSScriptRoot\asesorias\*.sql;asesorias", "main.py")
$env:QT_QPA_PLATFORM = "offscreen"
try {
    $check = Start-Process -FilePath (Join-Path $PSScriptRoot "dist\Asesorias\Asesorias.exe") `
        -ArgumentList "--check-startup" -Wait -PassThru
    if ($check.ExitCode -ne 0) { throw "La comprobación del ejecutable terminó con código $($check.ExitCode)" }
} finally {
    Remove-Item Env:\QT_QPA_PLATFORM
}
Write-Host "Ejecutable generado en dist\Asesorias\Asesorias.exe"
