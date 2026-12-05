# Remove Windows "Open File - Security Warning" for Arene Docking.exe (Zone.Identifier).
param(
    [string]$ExePath = ""
)

$ErrorActionPreference = "SilentlyContinue"

function Clear-WindowsFileBlock {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    Unblock-File -LiteralPath $Path -ErrorAction SilentlyContinue
    $zone = "${Path}:Zone.Identifier"
    if (Test-Path -LiteralPath $zone) {
        Remove-Item -LiteralPath $zone -Force
    }
    return $true
}

$targets = @()
if ($ExePath) {
    $targets += $ExePath
}
$targets += @(
    (Join-Path $env:LOCALAPPDATA "DockingProBuild\repo\bin\Arene Docking.exe"),
    (Join-Path $PSScriptRoot "..\bin\Arene Docking.exe")
)

$cleared = 0
foreach ($t in $targets) {
    $resolved = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $t))
    if (Clear-WindowsFileBlock -Path $t) { $cleared++ }
}

if ($cleared -gt 0) {
    Write-Host "Unblocked $cleared Arene Docking executable(s)." -ForegroundColor Green
} else {
    Write-Host "No Arene Docking.exe found to unblock." -ForegroundColor Yellow
}
