# Fix Windows desktop install: switch to prebuilt Docker mode and restart stack.
# Run once if double-click shows the UI/API did not become ready within the startup timeout.
$ErrorActionPreference = 'Stop'
$Root = Join-Path $env:LOCALAPPDATA 'DockingProBuild\repo'
if (-not (Test-Path (Join-Path $Root 'docker-compose.customer.yml'))) {
    throw "Install folder not found: $Root"
}
Set-Location $Root

$envFile = Join-Path $Root '.env'
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $Root '.env.example') $envFile }
$lines = Get-Content $envFile
$out = @(); $seenPrebuilt = $false; $seenImage = $false; $seenUi = $false
foreach ($line in $lines) {
    if ($line -match '^DOCKING_PRO_USE_PREBUILT=') { $out += 'DOCKING_PRO_USE_PREBUILT=true'; $seenPrebuilt = $true }
    elseif ($line -match '^DOCKING_PRO_IMAGE=') { $out += $line; $seenImage = $true }
    elseif ($line -match '^DOCKING_PRO_UI=') { $out += $line; $seenUi = $true }
    else { $out += $line }
}
if (-not $seenPrebuilt) { $out += 'DOCKING_PRO_USE_PREBUILT=true' }
if (-not $seenImage) { $out += 'DOCKING_PRO_IMAGE=docking-pro:1.0.4' }
if (-not $seenUi) { $out += 'DOCKING_PRO_UI=react' }
Set-Content -Path $envFile -Value $out
foreach ($dir in @('workspaces', 'runs', 'results', 'data', 'config')) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root $dir) | Out-Null
}

Write-Host "Restarting with prebuilt image..."
docker compose down *> $null
docker compose -f docker-compose.customer.yml down *> $null
docker compose -f docker-compose.customer.yml up -d

$ok = $false
for ($i = 0; $i -lt 45; $i++) {
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch {}
    Start-Sleep -Seconds 2
}
docker ps --format 'table {{.Names}}\t{{.Status}}'
if ($ok) { Write-Host "Ready (API :8000). Double-click Arene Docking on your Desktop." }
else {
    Write-Host "Check logs: docker compose -f docker-compose.customer.yml logs docking-pro-api"
    exit 1
}
