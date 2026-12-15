# Offline only. No --collect, --seal, model or provider setup.
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8='1'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $python = 'backend/.venv/Scripts/python.exe'
    & $python -m pytest -q backend/tests/test_r26.py --tb=short
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic regression failed' }
    & $python -m scripts.sync_contracts --check
    if ($LASTEXITCODE -ne 0) { throw 'Contract mismatch' }
    & $python scripts/verify_holdout_fresh.py
    $gate = $LASTEXITCODE
    if ($gate -notin @(0,2)) { throw 'Preflight failed' }
    if (Test-Path -LiteralPath 'fixtures/.r26-private/capture-anchor.json') {
        & $python scripts/check_fresh_capture.py
        if ($LASTEXITCODE -ne $gate) { throw 'Independent capture check disagrees' }
    } else {
        Write-Output 'No local R26 capture. Only offline synthetic tests can be reproduced.'
        if ($gate -eq 0) { throw 'Unanchored pass' }
    }
    exit $gate
} finally {
    Pop-Location
}
