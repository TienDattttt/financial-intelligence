<#
.SYNOPSIS
Launch FinIntel 685-issuer defense demo against data/universe_600_800 (read-only).

.DESCRIPTION
Pins FININTEL_DATA_ROOT=data/universe_600_800 so FastAPI never boots against an
empty default data root (P1-5). Performs a read-only check against PostgreSQL
`public.finintel_active_snapshot` / `pipeline_state.active_snapshot` before
starting Uvicorn (and optionally Next.js frontend). Never mutates data/ or
triggers external EOD price collection.
#>
[CmdletBinding()]
param(
    [string]$ApiHost = "127.0.0.1",
    [int]$ApiPort = 8000,
    [int]$FrontendPort = 3000,
    [switch]$BackendOnly
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ($env:FININTEL_DATA_ROOT -and $env:FININTEL_DATA_ROOT.Trim()) {
    $CandidateRoot = $env:FININTEL_DATA_ROOT.Trim()
    if ([System.IO.Path]::IsPathRooted($CandidateRoot)) {
        $DataRoot = [System.IO.Path]::GetFullPath($CandidateRoot)
    } else {
        $DataRoot = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $CandidateRoot))
    }
} else {
    $DataRoot = Join-Path $RepoRoot "data\universe_600_800"
}
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Virtual environment Python not found at '$PythonExe'. Run 'uv sync --locked --group ml --group platform --dev' first."
}
if (-not (Test-Path $DataRoot)) {
    throw "Data root not found at '$DataRoot'."
}

$env:FININTEL_DATA_ROOT = $DataRoot
if (-not $env:FININTEL_STORAGE_BACKEND) {
    $env:FININTEL_STORAGE_BACKEND = "ducklake"
}
if (-not $env:FININTEL_DUCKLAKE_CATALOG_DRIVER) {
    $env:FININTEL_DUCKLAKE_CATALOG_DRIVER = "postgres"
}
$env:PYTHONPATH = "$RepoRoot;$(Join-Path $RepoRoot 'src')"

$activeSnap = & $PythonExe -c @"
import sys
from finintel.storage.ducklake_store import DEFAULT_CATALOG_ALIAS, DEFAULT_POSTGRES_DSN_ENV, read_postgres_active_snapshot
ptr = read_postgres_active_snapshot(postgres_dsn_env=DEFAULT_POSTGRES_DSN_ENV, catalog_alias=DEFAULT_CATALOG_ALIAS)
if ptr is None or not ptr.snapshot_id:
    sys.exit(2)
print(ptr.snapshot_id)
"@

if ($LASTEXITCODE -ne 0) {
    throw "active_snapshot is empty in PostgreSQL. Refusing to start empty demo."
}

Write-Host "[FinIntel Demo] FININTEL_DATA_ROOT=$env:FININTEL_DATA_ROOT"
Write-Host "[FinIntel Demo] Active snapshot=$activeSnap"
Write-Host "[FinIntel Demo] Starting FastAPI at http://${ApiHost}:${ApiPort}"

if ($BackendOnly) {
    Push-Location $RepoRoot
    try {
        & $PythonExe -m uvicorn finintel.serving.api:app --host $ApiHost --port $ApiPort
    } finally {
        Pop-Location
    }
    exit $LASTEXITCODE
}

$env:NEXT_PUBLIC_API_BASE_URL = "http://${ApiHost}:${ApiPort}"
$backendProc = Start-Process -FilePath $PythonExe `
    -ArgumentList @("-m", "uvicorn", "finintel.serving.api:app", "--host", $ApiHost, "--port", "$ApiPort") `
    -WorkingDirectory $RepoRoot `
    -PassThru

try {
    Write-Host "[FinIntel Demo] Starting Next.js frontend at http://127.0.0.1:${FrontendPort}"
    Push-Location (Join-Path $RepoRoot "frontend")
    try {
        if (Get-Command fnm -ErrorAction SilentlyContinue) {
            fnm exec --using=default -- npm.cmd run dev -- --port $FrontendPort
        } else {
            npm run dev -- --port $FrontendPort
        }
    } finally {
        Pop-Location
    }
} finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
