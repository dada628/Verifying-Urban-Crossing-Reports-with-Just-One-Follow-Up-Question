# Local contract, UI and evidence tests. Requires the existing locked workbench and Playwright environments.
param([switch]$BrowserOnly, [string]$Output = ("artifacts/r33/run-" + (Get-Date -Format 'yyyyMMdd-HHmmss')))
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (Test-Path -LiteralPath $Output) { throw "Choose a new output directory: $Output" }
    $folder = (New-Item -ItemType Directory -Path $Output).FullName
    function Invoke-CrossingUiCheck([string]$Name, [string]$Program, [string[]]$Arguments) {
        & $Program @Arguments 2>&1 | Tee-Object -FilePath (Join-Path $folder "$Name.log")
        if ($LASTEXITCODE -ne 0) { throw "$Name failed ($LASTEXITCODE)" }
    }
    if (-not $BrowserOnly) {
        $backend = 'backend/.venv/Scripts/python.exe'
        Invoke-CrossingUiCheck 'contracts' $backend @('-m','scripts.sync_contracts','--check')
        Invoke-CrossingUiCheck 'replay' $backend @('scripts/verify_replay.py')
        Invoke-CrossingUiCheck 'backend' $backend @('-m','pytest','backend/tests','-q','--tb=short')
        Push-Location frontend
        try {
            Invoke-CrossingUiCheck 'types' 'npm.cmd' @('run','typecheck')
            Invoke-CrossingUiCheck 'build' 'npm.cmd' @('run','build')
        } finally { Pop-Location }
    }
    Invoke-CrossingUiCheck 'browser' '.venv/Scripts/python.exe' @('scripts/verify_r33.py','--out', (Join-Path $folder 'browser'))
    Write-Output "R33 PASS $folder (browser only = $BrowserOnly)"
} finally { Pop-Location }
