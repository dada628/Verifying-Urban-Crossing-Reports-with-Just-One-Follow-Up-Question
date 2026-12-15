# No provider, acquisition or sealing command. Read-only unless -Development is explicit.
param([switch]$Development,[string]$Python='backend/.venv/Scripts/python.exe')
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $blocked=$false
    foreach ($scope in @('m5','formal')) {
        & $Python -m scripts.r27_gate $scope
        if ($LASTEXITCODE -eq 2) { $blocked=$true }
        elseif ($LASTEXITCODE -ne 0) { throw 'Preflight error' }
    }
    if ($Development) {
        $root="artifacts/r27-dev-$([guid]::NewGuid().ToString('N'))"
        & $Python -m scripts.verify_r22 --out "$root/raw"
        if ($LASTEXITCODE) { throw 'Development execution failed' }
        & $Python -m scripts.r27_dev "$root/raw" "$root/view"
        if ($LASTEXITCODE) { throw 'Projection failed' }
        & $Python -m scripts.check_r27 "$root/view" --source "$root/raw"
        if ($LASTEXITCODE) { throw 'Independent check failed' }
        Write-Output "Development output $root"
    } else {
        $archive='docs/开发记录/国一冲刺8轮/第27轮/开发验证'
        & $Python -m scripts.check_r27 $archive --source "$archive/原始开发复跑"
        if ($LASTEXITCODE) { throw 'Archive check failed' }
    }
    if ($blocked) { exit 2 }
    exit 0
} finally {
    Pop-Location
}
