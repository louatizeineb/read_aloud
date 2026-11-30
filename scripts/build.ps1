<#
.SYNOPSIS
  Build a standalone PointRead folder with PyInstaller: dist\PointRead\PointRead.exe

.DESCRIPTION
  Uses the project's .venv (run scripts\setup.ps1 first). The voice model is not
  bundled: it is downloaded on first run, with progress in the tray icon.
  The PyTorch build in .venv decides the size: CUDA is about 4 GB, CPU about 1 GB.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build.ps1
#>
param([string]$Venv = ".venv")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$vpy = "$Venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { throw "No $Venv found. Run scripts\setup.ps1 first." }

& $vpy -m pip install pyinstaller --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install pyinstaller failed" }

$collectAll = @(
    "kokoro", "misaki",          # TTS and English/French G2P (dictionaries)
    "espeakng_loader",           # espeak-ng DLL + data (French, unknown English words)
    "en_core_web_sm", "spacy",   # spaCy model and its registered components
    "lingua",                    # language models
    "num2words", "language_tags", "phonemizer", "segments", "csvw",
    "uiautomation",              # UIAutomationClient DLLs
    "hf_xet"                     # fast model download (else plain HTTP)
)
$piArgs = @("-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "PointRead",
          "--distpath", "dist", "--workpath", "build",
          "--collect-submodules", "winrt", "--collect-submodules", "comtypes")
foreach ($p in $collectAll) { $piArgs += @("--collect-all", $p) }
$piArgs += "scripts\launcher.py"

Write-Host "Building (this takes a few minutes)..." -ForegroundColor Cyan
& $vpy @args
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$size = (Get-ChildItem dist\PointRead -Recurse | Measure-Object Length -Sum).Sum / 1GB
Write-Host ("`nBuilt dist\PointRead\PointRead.exe ({0:N1} GB)" -f $size) -ForegroundColor Green
