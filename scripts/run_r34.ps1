# Requires the two existing Python environments, frontend lockfile dependencies and Chromium.
param(
  [string]$Output = ("artifacts/r34/run-" + (Get-Date -Format 'yyyyMMdd-HHmmss')),
  [switch]$BrowserOnly,
  [switch]$LiveOsm,
  [switch]$History
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (Test-Path -LiteralPath $Output) { throw "Choose an unused output folder: $Output" }
    $base = (New-Item -ItemType Directory -Path $Output).FullName
    if (-not $BrowserOnly) {
        & "$PSScriptRoot/run_r33.ps1" -Output (Join-Path $base 'r33')
        if ($LASTEXITCODE -ne 0) { throw "R33 regression failed" }
    }
    # Windows PowerShell wraps native stderr as ErrorRecord. Preserve the full Python traceback.
    $ErrorActionPreference = 'Continue'
    $checks = @('scripts/verify_r34.py','--out',(Join-Path $base 'views'))
    if ($LiveOsm) { $checks += '--live-osm' }
    & .venv/Scripts/python.exe @checks 2>&1 | Tee-Object -FilePath (Join-Path $base 'browser.log')
    if ($LASTEXITCODE -ne 0) { throw "R34 browser checks failed" }
    if ($History) {
        & .venv/Scripts/python.exe scripts/history_r34.py (Join-Path $base 'history') 2>&1 | Tee-Object -FilePath (Join-Path $base 'history.log')
        if ($LASTEXITCODE -ne 0) { throw "Historical checks failed" }
    }
    Write-Output "R34 PASS $base"
} finally { Pop-Location }
