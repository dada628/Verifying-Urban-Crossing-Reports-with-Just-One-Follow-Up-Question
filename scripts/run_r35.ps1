# Fresh folders only. No model credentials or capture commands in the regression path.
param([switch]$Regression,[switch]$LiveOsm,[switch]$Export)
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
Push-Location (Split-Path -Parent $PSScriptRoot)
function Invoke-R35Step([string]$Name,[string]$Tool,[string[]]$Arguments) {
    Write-Output "Running $Name"
    & $Tool @Arguments *> "$root/$Name.log"
    $code=$LASTEXITCODE
    Get-Content "$root/$Name.log" -Tail 3
    if ($code) {throw "$Name failed ($code)"}
}
try {
    $python=(Resolve-Path backend/.venv/Scripts/python.exe).Path
    $docs="docs/开发记录/体验升维与国一收口/第35轮"
    & $python -m scripts.r35_gate
    $gate=$LASTEXITCODE
    if ($gate -notin 0,2) {throw "Preflight failed"}
    if (!$Regression -and !$Export) {
        & $python -m scripts.check_r27 "$docs/dev"
        if ($LASTEXITCODE) {throw 'Archived development totals differ'}
        exit $gate
    }
    $root=Join-Path (Get-Location).Path ("artifacts/r35-"+[guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $root | Out-Null
    Write-Output $root
    if ($Regression) {
        $pw=(Resolve-Path .venv/Scripts/python.exe).Path
        Invoke-R35Step tests $python @('-m','pytest','backend/tests','-q','--tb=short')
        Invoke-R35Step contracts $python @('-m','scripts.sync_contracts','--check')
        Invoke-R35Step replay $python @('scripts/verify_replay.py')
        Invoke-R35Step raw $python @('-m','scripts.verify_r22','--out',"$root/raw")
        Invoke-R35Step dev $python @('-m','scripts.r27_dev',"$root/raw","$root/view")
        Invoke-R35Step recount $python @('-m','scripts.check_r27',"$root/view",'--source',"$root/raw")
        foreach ($action in @('typecheck','build')) {
            Invoke-R35Step $action 'npm.cmd' @('--prefix','frontend','run',$action)
        }
        foreach ($i in @(33,34,35)) {
            $options=@("scripts/verify_r$i.py",'--out',"$root/ui$i")
            if ($i -eq 34 -and $LiveOsm) {$options+='--live-osm'}
            Invoke-R35Step "ui$i" $pw $options
        }
        Invoke-R35Step history $pw @('scripts/history_r34.py',"$root/history",'19','25','28')
    }
    if ($Export) {
        git rev-parse HEAD | Tee-Object -FilePath "$root/revision.txt"
        git archive --format=zip -o "$root/source.zip" HEAD
        if ($LASTEXITCODE) {throw "Cannot archive"}
        Get-FileHash "$root/source.zip" | Format-List | Out-File "$root/archive.txt"
        & $python -m zipfile -e "$root/source.zip" "$root/source"
        if ($LASTEXITCODE) {throw "Cannot extract"}
        Push-Location "$root/source"
        try {
            Invoke-R35Step independent $python @('-m','pytest','backend/tests/test_r35_custom.py','backend/tests/test_r35_strategies.py','backend/tests/test_r28.py','-q','--tb=short')
            Invoke-R35Step snapshots $python @('scripts/verify_replay.py')
            Invoke-R35Step sync $python @('-m','scripts.sync_contracts','--check')
            Invoke-R35Step fresh $python @('-m','scripts.verify_r22','--out',"$root/independent")
            Invoke-R35Step projected $python @('-m','scripts.r27_dev',"$root/independent","$root/summary")
            Invoke-R35Step recalc $python @('-m','scripts.check_r27',"$root/summary",'--source',"$root/independent")
        } finally {Pop-Location}
    }
    Write-Output "Engineering checks finished. Eligibility exit $gate."
} finally {Pop-Location}
