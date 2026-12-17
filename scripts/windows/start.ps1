<#
Run Kural on Windows with only Docker Desktop (no make, uv, Node or WSL needed).
Local development only: it starts the same stack as `make up`, on this computer.

  powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1          # set up + start
  powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1 -Down    # stop

Safe to run again: existing keys and data are kept (gen_keys --add-missing).
#>
param([switch]$Down)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

# PowerShell does not stop on a failing program, so check every call ourselves.
function Run([string]$What, [scriptblock]$Cmd) {
    Write-Host "==> $What" -ForegroundColor Cyan
    & $Cmd
    if ($LASTEXITCODE -ne 0) { throw "Failed: $What (exit code $LASTEXITCODE)" }
}

if ($Down) { Run "Stopping Kural" { docker compose down }; exit 0 }

docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is not running. Open Docker Desktop, wait until it says it is running, then try again." }

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# docker-compose reads .env.local at start-up, so it must exist before the keys are made.
if (-not (Test-Path .env.local)) { New-Item -ItemType File .env.local | Out-Null }

Run "Building the Kural image (first time takes several minutes)" { docker compose build api }

# The key/sign/ACL scripts run inside the image with this folder mounted at /work, so
# nothing has to be installed on Windows. Root is only for writing into the mounted folder.
function Tool([string[]]$ToolArgs) {
    docker run --rm --user root -v "${PWD}:/work" -w /work kural-api python @ToolArgs
}
Run "Creating development keys (.env.local, never committed)" { Tool @("scripts/gen_keys.py", "--add-missing") }
Run "Signing the practice skills" { Tool @("scripts/sign_skill.py") }
Run "Building the proxy allow-list" { Tool @("scripts/gen_proxy_acl.py") }

Run "Starting the stack" { docker compose up -d --build --wait }
Run "Creating the database tables" { docker compose exec -T api alembic upgrade head }
Run "Adding the practice user and skills" { docker compose exec -T api python scripts/seed.py }

Write-Host ""
Write-Host "Kural is running." -ForegroundColor Green
Write-Host "  App:   http://localhost:5173   (type: my bill)"
Write-Host "  Admin: http://localhost:5174"
Write-Host "Stop it with: powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1 -Down"
