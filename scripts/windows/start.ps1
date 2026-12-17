<#
Run Kural on Windows with only Docker Desktop (no make, uv, Node or WSL needed).
Local development only: it starts the same stack as `make up`, on this computer.

  powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1          # set up + start
  powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1 -Down    # stop

Or just double-click start.cmd / stop.cmd in this folder.
Safe to run again: existing keys and data are kept (gen_keys --add-missing).
Keep this file plain ASCII: Windows PowerShell 5.1 reads UTF-8 without a BOM as ANSI.
#>
param([switch]$Down)

# Native programs (docker) do not raise PowerShell errors; every call is checked by exit
# code in Run. Cmdlets that must stop the script say -ErrorAction Stop themselves.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..\..") -ErrorAction Stop
$Root = (Get-Location).ProviderPath

function Run([string]$What, [scriptblock]$Cmd) {
    Write-Host "==> $What" -ForegroundColor Cyan
    $global:LASTEXITCODE = 0
    & $Cmd
    if ($LASTEXITCODE -ne 0) { throw "Failed: $What (exit code $LASTEXITCODE)" }
}

# cmd /c keeps docker's stderr away from PowerShell, which would turn it into an error in 5.1.
function Quiet([string]$CmdLine) { cmd /c "$CmdLine >nul 2>&1"; return ($LASTEXITCODE -eq 0) }

function Test-PortFree([int]$Port) {
    try {
        $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Any, $Port)
        $l.Start(); $l.Stop(); return $true
    } catch { return $false }
}

# Runs one of the repo's python scripts inside the api image with this folder mounted at
# /work, so nothing has to be installed on Windows. Root is only so it can write into the
# mounted folder. Forward slashes: Docker accepts C:/path on Windows and it avoids quoting traps.
function Tool([string[]]$ToolArgs) {
    $mount = ($Root -replace '\\', '/') + ":/work"
    docker compose run --rm --no-deps -T --user root -v $mount -w /work api python @ToolArgs
}

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker is not installed. Install Docker Desktop from docker.com, open it, then run this again."
    }
    if (-not (Quiet "docker info")) {
        throw "Docker is not running. Open Docker Desktop, wait until it says it is running, then run this again."
    }
    if (-not (Quiet "docker compose version")) {
        throw "This needs Docker Desktop with Compose v2 (docker compose). Update Docker Desktop."
    }

    if (-not (Test-Path .env)) { Copy-Item .env.example .env -ErrorAction Stop }
    # docker compose reads these env files at start-up, so they must exist before the keys
    # are made (the keys step then fills them: .env.worker/.sandbox/.maint hold only what
    # that container may have, never the JWT secret or a private key; .env.redis and
    # .env.postgres hold one generated password each).
    foreach ($f in @(".env.local", ".env.worker", ".env.sandbox", ".env.maint", ".env.redis", ".env.postgres")) {
        if (-not (Test-Path $f)) { New-Item -ItemType File $f -ErrorAction Stop | Out-Null }
    }

    if ($Down) { Run "Stopping Kural" { docker compose down }; exit 0 }

    $running = (docker compose ps -q api 2>$null)
    if (-not $running) {
        foreach ($p in 5173, 5174, 8000) {
            if (-not (Test-PortFree $p)) { throw "Port $p is already used by another program. Close it, then run this again." }
        }
    }

    Run "Building the Kural image (first time takes several minutes)" { docker compose build api }
    Run "Creating development keys (.env.local, never committed)" { Tool @("scripts/gen_keys.py", "--add-missing") }
    Run "Signing the practice skills" { Tool @("scripts/sign_skill.py") }
    Run "Building the proxy allow-list" { Tool @("scripts/gen_proxy_acl.py") }

    Run "Starting the stack" { docker compose up -d --build --wait }
    Run "Creating the database tables" { docker compose exec -T api alembic upgrade head }
    Run "Creating the restricted database roles" { docker compose exec -T api python scripts/db_roles.py }
    Run "Adding the practice user and skills" { docker compose exec -T api python scripts/seed.py }

    Write-Host ""
    Write-Host "Kural is running." -ForegroundColor Green
    Write-Host "  App:   http://localhost:5173   (type: my bill)"
    Write-Host "  Admin: http://localhost:5174"
    Write-Host "Stop it with stop.cmd (or: scripts\windows\start.ps1 -Down)."
    Start-Process "http://localhost:5173"
}
catch {
    Write-Host ""
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "If you are stuck, copy everything above and send it to whoever is helping you." -ForegroundColor Yellow
    Write-Host "If it says 'password authentication failed': the practice database was made by an older" -ForegroundColor Yellow
    Write-Host "Kural that used a fixed password. Run  docker compose down -v  (this deletes only the" -ForegroundColor Yellow
    Write-Host "practice data), then run this script again." -ForegroundColor Yellow
    if (Quiet "docker info") {
        Write-Host "--- container status ---"
        docker compose ps 2>&1 | Out-Host
        Write-Host "--- last log lines ---"
        docker compose logs --tail 25 2>&1 | Out-Host
    }
    exit 1
}
