# Rebuild OmnissiahHymn.exe from this folder (Windows PowerShell 5.1 compatible).
# Usage:  powershell -ExecutionPolicy Bypass -File .\build.ps1
# The project's build dependencies live in .\.deps (see README.md).
param(
    [string]$Python = ""
)
$ErrorActionPreference = 'Stop'
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Python) {
    $candidates = @(
        (Join-Path $Project '.venv\Scripts\python.exe'),
        'C:\Users\forse\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
    )
    foreach ($c in $candidates) { if (Test-Path -LiteralPath $c) { $Python = $c; break } }
}
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) { throw 'Build Python not found; pass -Python with a Python that has the dependencies installed.' }

$src = Join-Path $Project 'src'
$deps = Join-Path $Project '.deps'
$assets = Join-Path $Project 'assets'
$vendor = Join-Path $assets 'vendor'
$tmpRoot = Join-Path (Split-Path -Parent $Project) '.tmp'
$env:PYTHONPATH = "$src;$deps"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYGAME_HIDE_SUPPORT_PROMPT = '1'
$env:TMP = Join-Path $tmpRoot 'pyi-tmp'
$env:TEMP = $env:TMP
$env:PYINSTALLER_CONFIG_DIR = Join-Path $tmpRoot 'pyi-cache'
New-Item -ItemType Directory -Force -Path $env:TMP, $env:PYINSTALLER_CONFIG_DIR | Out-Null

$argsList = @(
    '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed',
    '--name', 'OmnissiahHymn',
    '--icon', (Join-Path $assets 'icon.ico'),
    '--add-data', ((Join-Path $assets 'hymn.ogg') + ';assets'),
    '--add-data', ((Join-Path $assets 'emblem.png') + ';assets'),
    '--add-data', ((Join-Path $assets 'icon.ico') + ';assets'),
    '--add-data', ((Join-Path $assets 'icon.png') + ';assets'),
    '--add-data', ((Join-Path $vendor 'lorc_cog.png') + ';assets\vendor'),
    '--add-data', ((Join-Path $vendor 'lorc_omega.png') + ';assets\vendor'),
    '--add-data', ((Join-Path $Project 'THIRD_PARTY_NOTICES.md') + ';.'),
    '--distpath', (Join-Path $Project 'dist'),
    '--workpath', (Join-Path $Project 'build\pyinstaller'),
    '--specpath', (Join-Path $Project 'build'),
    (Join-Path $Project 'main.py')
)
Push-Location $Project
try {
    & $Python @argsList
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
$exe = Join-Path $Project 'dist\OmnissiahHymn.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw 'Build finished but dist\OmnissiahHymn.exe is missing.' }
Write-Host ("OK  {0}  ({1:N1} MB)" -f $exe, ((Get-Item -LiteralPath $exe).Length / 1MB))
Write-Host 'NOTE: the workspace folder has a Low integrity label; executables built here inherit it and will not see all processes.'
Write-Host '      Copy the built exe to the Desktop or another normal folder before running it.'
