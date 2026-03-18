param(
    [switch]$SkipIndex,
    [switch]$SkipClassify
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot "bidding-env\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Khong tim thay Python trong venv tai: $python"
}

Push-Location $repoRoot
try {
    Write-Host "==> Icecat step 1/3: crawl raw" -ForegroundColor Cyan
    & $python -m src.main --crawl-icecat-raw
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    if (-not $SkipClassify) {
        Write-Host "==> Icecat step 2/3: classify" -ForegroundColor Cyan
        & $python -m src.main --classify-icecat
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }

    if (-not $SkipIndex) {
        Write-Host "==> Icecat step 3/3: index incremental" -ForegroundColor Cyan
        & $python -m src.main --index-icecat --icecat-incremental
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
}
finally {
    Pop-Location
}
