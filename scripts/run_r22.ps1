# Offline development data only. There is no provider dispatch in this entry.
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $target = Join-Path "artifacts" ("r22-" + [guid]::NewGuid().ToString("N"))
    & backend/.venv/Scripts/python.exe -X utf8 -m scripts.verify_r22 --out $target
    if ($LASTEXITCODE) { throw "R22 development verification failed" }
    & py -3 -X utf8 scripts/plot_r22.py $target (Join-Path $target "figures")
    if ($LASTEXITCODE) { throw "Chart creation failed. Check Pillow and CJK fonts." }
    Write-Output (Resolve-Path -LiteralPath $target).Path
} finally {
    Pop-Location
}
