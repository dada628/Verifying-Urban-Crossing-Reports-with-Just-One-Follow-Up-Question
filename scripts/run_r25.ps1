param([switch]$Full)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PLAYWRIGHT_NODEJS_PATH = (Get-Command node).Source
$env:NEXT_TELEMETRY_DISABLED = '1'
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root ("artifacts/r25-" + [Guid]::NewGuid().ToString("N").Substring(0,10))
$py = Join-Path $root 'backend/.venv/Scripts/python.exe'
$browser = Join-Path $root '.venv/Scripts/python.exe'
New-Item -ItemType Directory -Path $out | Out-Null
Write-Output "R25 output $out"

function Invoke-CrossingCheck {
    param([string]$Label, [string]$Program, [string[]]$Arguments)
    Write-Output "RUN $Label"
    & $Program @Arguments 2>&1 | Tee-Object -FilePath (Join-Path $out "$Label.txt")
    if ($LASTEXITCODE -ne 0) { throw "$Label failed ($LASTEXITCODE)" }
}

Push-Location $root
try {
    Invoke-CrossingCheck 'r25' $py @('-X','utf8','scripts/verify_r25.py','--out',"$out/results")
    Invoke-CrossingCheck 'contracts' $py @('-m','scripts.sync_contracts','--check')
    Invoke-CrossingCheck 'compile' 'frontend/node_modules/.bin/tsc.cmd' @('--strict','--target','es2020','--module','commonjs','--skipLibCheck','--outDir',"$out/js",'frontend/app/ranking.ts')
    Invoke-CrossingCheck 'client' 'node' @('scripts/check_r25_ui.cjs',"$out/js","$out/results")
    if ($Full) {
        Invoke-CrossingCheck 'tests' $py @('-m','pytest','-q','backend/tests','--tb=short')
        Invoke-CrossingCheck 'replay' $py @('scripts/verify_replay.py')
        foreach ($n in @(10,11,12,21,22)) {
            Invoke-CrossingCheck "round$n" $py @('-m',"scripts.verify_r$n",'--out',"$out/r$n")
        }
        Invoke-CrossingCheck 'm3' $py @('scripts/check_m3.py',"$out/r12")
        Invoke-CrossingCheck 'historical' $py @('scripts/check_r22.py','docs/开发记录/24轮/第22轮/开发验证')
        Invoke-CrossingCheck 'types' 'npm.cmd' @('--prefix','frontend','run','typecheck')
        Invoke-CrossingCheck 'build' 'npm.cmd' @('--prefix','frontend','run','build')
        Invoke-CrossingCheck 'browser' $browser @('-X','utf8','scripts/browser_r25.py','--out',"$out/browser",'--prior')
    }
    Write-Output "PASS $out"
} finally {
    Pop-Location
}
