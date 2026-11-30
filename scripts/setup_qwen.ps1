<#
.SYNOPSIS
  Install the Qwen3-TTS voice engine (speaking styles, your own voice) in its own
  environment: %LOCALAPPDATA%\PointRead\engines\qwen

.DESCRIPTION
  Qwen3-TTS can't share PointRead's environment (it needs other versions of
  transformers / huggingface_hub), so it gets its own. PointRead finds it there
  automatically and shows "Qwen3-TTS" on the Voice page. Needs an NVIDIA GPU
  (about 4.5 GB of GPU memory while loaded) and about 8 GB of disk.

  Version pins, each one learned the hard way (see issue #2):
  - pip 25.2: pip 26.x can't read PyTorch's index metadata for some wheels
  - torch 2.11.0 + torchaudio 2.11.0 from the cu128 index, reinstalled at the end:
    installing faster-qwen3-tts otherwise swaps in a CPU-only torch
  - transformers 5.15.1: 5.24 breaks Qwen's audio tokenizer ("property 'upsample'
    ... has no setter")

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup_qwen.ps1
#>
param(
    [string]$Target = "$env:LOCALAPPDATA\PointRead\engines\qwen",
    [switch]$SkipModels
)
$ErrorActionPreference = "Stop"
function Step($t) { Write-Host "`n==> $t" -ForegroundColor Cyan }
function Run($exe, [string[]]$a) { & $exe @a; if ($LASTEXITCODE -ne 0) { throw "failed ($LASTEXITCODE): $exe $($a -join ' ')" } }

if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    throw "Qwen3-TTS needs an NVIDIA GPU (nvidia-smi not found)."
}

Step "Looking for Python 3.10-3.12"
$python = $null
foreach ($v in "3.11", "3.12", "3.10") {
    try { $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { $python = $p.Trim(); break } } catch { }
}
if (-not $python) { throw "Python 3.10-3.12 not found (install Python 3.11 with the py launcher)." }

Step "Creating the environment in $Target"
if (-not (Test-Path "$Target\Scripts\python.exe")) { Run $python @("-m", "venv", $Target) }
$vpy = "$Target\Scripts\python.exe"
Run $vpy @("-m", "pip", "install", "--quiet", "pip==25.2")

$cu = "https://download.pytorch.org/whl/cu128"
Step "Installing PyTorch with CUDA (about 2.5 GB, once)"
Run $vpy @("-m", "pip", "install", "torch==2.11.0", "torchaudio==2.11.0", "--index-url", $cu, "--extra-index-url", "https://pypi.org/simple")

Step "Installing faster-qwen3-tts"
Run $vpy @("-m", "pip", "install", "faster-qwen3-tts", "soundfile", "hf_xet")

Step "Fixing versions (CUDA torch, transformers 5.15.1)"
Run $vpy @("-m", "pip", "install", "--force-reinstall", "--no-deps", "torch==2.11.0", "torchaudio==2.11.0", "--index-url", $cu)
Run $vpy @("-m", "pip", "install", "transformers==5.15.1")

Step "Checking"
Run $vpy @("-c", "import torch, faster_qwen3_tts, transformers; assert torch.cuda.is_available(), 'CUDA not available'; print('torch', torch.__version__, '| transformers', transformers.__version__, '| GPU', torch.cuda.get_device_name(0))")

if (-not $SkipModels) {
    Step "Downloading the models (about 6 GB, once)"
    Run $vpy @("-c", "from huggingface_hub import snapshot_download as d; [d(m) for m in ('Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice', 'Qwen/Qwen3-TTS-12Hz-0.6B-Base', 'Qwen/Qwen3-TTS-Tokenizer-12Hz')]; print('models ready')")
}

Write-Host "`nDone. In PointRead, open Voice and choose Qwen3-TTS." -ForegroundColor Green
