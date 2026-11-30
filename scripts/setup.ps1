<#
.SYNOPSIS
  One-command setup for PointRead: venv, PyTorch (CUDA or CPU), dependencies,
  the spaCy English model, the voice model, then starts the app.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

.PARAMETER Venv      Where to create the virtual environment (default: .venv)
.PARAMETER Cpu       Install the CPU build of PyTorch even if an NVIDIA GPU is present
.PARAMETER NoLaunch  Don't start PointRead at the end
#>
param(
    [string]$Venv = ".venv",
    [switch]$Cpu,
    [switch]$NoLaunch
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Run($exe, [string[]]$argList) {
    & $exe @argList
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $exe $($argList -join ' ')" }
}

# 1. Python 3.10-3.12 (Kokoro and PyTorch wheels don't cover newer versions yet)
Step "Looking for Python 3.10-3.12"
$python = $null
foreach ($v in "3.11", "3.12", "3.10") {
    try {
        $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $p) { $python = $p.Trim(); break }
    } catch { }
}
if (-not $python) {
    throw "Python 3.10-3.12 not found. Install Python 3.11 from https://www.python.org/downloads/ (tick 'py launcher'), then run this again."
}
Write-Host "Using $python"

# 2. Virtual environment
Step "Creating the virtual environment in $Venv"
$full = [System.IO.Path]::GetFullPath((Join-Path $root $Venv))
if ($full.Length -gt 80) {
    Write-Host "Warning: '$full' is long. PyQt6 has deeply nested files and Windows limits paths to 260 characters; if the install fails, use a shorter folder (e.g. C:\pointread)." -ForegroundColor Yellow
}
if (-not (Test-Path "$Venv\Scripts\python.exe")) { Run $python @("-m", "venv", $Venv) }
$vpy = (Resolve-Path "$Venv\Scripts\python.exe").Path
Run $vpy @("-m", "pip", "install", "--upgrade", "pip", "--quiet")

# 3. PyTorch: CUDA build for NVIDIA GPUs, CPU build otherwise
$gpu = $null
if (-not $Cpu -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    $gpu = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
}
if ($gpu) {
    Step "Installing PyTorch with CUDA for $gpu (about 2.5 GB, once)"
    $index = "https://download.pytorch.org/whl/cu128"
} else {
    Step "Installing PyTorch for CPU (no NVIDIA GPU found, or -Cpu)"
    $index = "https://download.pytorch.org/whl/cpu"
}
Run $vpy @("-m", "pip", "install", "torch", "--index-url", $index)

# 4. PointRead and its dependencies
Step "Installing PointRead and its dependencies"
Run $vpy @("-m", "pip", "install", "-e", ".[dev]")

# 5. spaCy English model (misaki uses it for English pronunciation; it would
#    otherwise be downloaded silently on the first English sentence)
Step "Installing the spaCy English model"
& $vpy -c "import spacy.util, sys; sys.exit(0 if spacy.util.is_package('en_core_web_sm') else 1)" 2>$null
if ($LASTEXITCODE -ne 0) { Run $vpy @("-m", "spacy", "download", "en_core_web_sm") }

# 6. Voice model (~330 MB), so the first launch is ready straight away
Step "Downloading the voice model (about 330 MB, once)"
Run $vpy @("-c", "from pointread import tts; m = tts.missing_files(['af_heart', 'ff_siwis']); tts.download(m, print) if m else print('already downloaded')")

# 7. Check
Step "Checking"
$device = & $vpy -c "import torch; print('cuda' if torch.cuda.is_available() else 'cpu')"
Write-Host "Voice will run on: $device"

if ($NoLaunch) {
    Write-Host "`nDone. Start it with:  $Venv\Scripts\pythonw.exe -m pointread" -ForegroundColor Green
} else {
    Step "Starting PointRead (look for the icon in the system tray)"
    Start-Process -FilePath (Join-Path (Split-Path $vpy) "pythonw.exe") -ArgumentList "-m", "pointread" -WorkingDirectory $root
    Write-Host "Hold Ctrl, point at a paragraph, release to hear it. Double-tap Ctrl to stop." -ForegroundColor Green
}
