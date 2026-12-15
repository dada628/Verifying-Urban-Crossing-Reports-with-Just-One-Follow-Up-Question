# Local regression by default. Optional live access is limited to OSM Note & viewport tiles.
param([switch]$Full,[switch]$LiveOsm,[string]$Photo,[switch]$ReuseBuild)
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
$env:NEXT_TELEMETRY_DISABLED='1'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $py='backend/.venv/Scripts/python.exe'
    $browser='.venv/Scripts/python.exe'
    $out='artifacts/r28-'+[guid]::NewGuid().ToString('N')
    $suite=if($Full){'backend/tests'}else{'backend/tests/test_r28.py'}
    Write-Output "R28 output $out"
    & $py -m pytest -q $suite --tb=short
    if($LASTEXITCODE){throw 'Backend regression failed'}
    & $py -m scripts.sync_contracts --check
    if($LASTEXITCODE){throw 'Contract mismatch'}
    & npm.cmd --prefix frontend run typecheck
    if($LASTEXITCODE){throw 'Typecheck failed'}
    if(!$ReuseBuild){
        & npm.cmd --prefix frontend run build
        if($LASTEXITCODE){throw 'Build failed'}
    }
    $options=@('--out',"$out/browser")
    if($LiveOsm){$options+='--live-osm'}
    if($Photo){$options+=@('--photo',$Photo)}
    if($Full){$options+='--history'}
    & $browser -X utf8 scripts/verify_r28.py @options
    if($LASTEXITCODE){throw 'Browser regression failed'}
    if($Full){
        & $browser -X utf8 -c "import sys;sys.path.insert(0,'scripts');import r20;sys.exit(r20.main())" --mode offline --reuse-build --out "$out/offline"
        if($LASTEXITCODE){throw 'Offline regression failed'}
        & $py scripts/check_r20.py "$out/offline"
        if($LASTEXITCODE){throw 'Independent receipt mismatch'}
    }
    Write-Output "PASS R28 engineering only. See $out"
} finally {Pop-Location}
