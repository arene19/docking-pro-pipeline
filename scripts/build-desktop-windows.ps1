# Build Arene Docking desktop .exe on Windows and add a Desktop shortcut.
# Double-click build-desktop-windows.bat from Windows Explorer.
param(
    [switch]$SkipInstall,
    [switch]$NoDesktopShortcut,
    [switch]$NoLink
)

$ErrorActionPreference = "Stop"
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourceRoot = Split-Path -Parent $ScriptRoot

# Windows cannot build reliably from \\wsl$ paths - mirror to local disk first.
$BuildRoot = $SourceRoot
if ($SourceRoot -match '^\\\\wsl\.') {
    $BuildRoot = Join-Path $env:LOCALAPPDATA "DockingProBuild\repo"
    Write-Host "Copying project to local Windows folder (first run: 5-15 min over WSL)..." -ForegroundColor Yellow
    Write-Host "  From: $SourceRoot"
    Write-Host "  To:   $BuildRoot"
    New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
    # Exclude heavy dirs: target (1.8GB), node_modules, git, venv, runtime data
    $robocopyArgs = @(
        $SourceRoot, $BuildRoot, '/MIR',
        '/XD', 'node_modules', 'target', '.git', '.venv',
        'workspaces', 'results', 'runs', 'legacy',
        # WSL runtime paths may be symlinks into /mnt/c; exclude both directory
        # and file/link forms so robocopy does not report code 11 on them.
        '/XF', 'workspaces', 'results', 'runs',
        'docking-pro-image.tar', 'docking-pro-gpu-image.tar',
        '/MT:8', '/R:2', '/W:2'
    )
    & robocopy @robocopyArgs
    # robocopy: 0-7 = success; 8+ = failure
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed with exit code $LASTEXITCODE"
    }
    Write-Host "Mirror complete (robocopy exit $LASTEXITCODE)." -ForegroundColor Green
    # Ensure desktop-critical scripts are present after mirror (compose resolver, launchers).
    $required = @(
        "scripts\resolve-compose-file.py",
        "scripts\lib\compose-file.sh",
        "scripts\generate-tier-launchers.sh",
        "start-desktop-dev.vbs",
        "start-desktop-academic-dev.vbs",
        "start-desktop-pro-dev.vbs",
        "start-desktop-enterprise-dev.vbs",
        "docker-compose.customer.yml"
    )
    foreach ($rel in $required) {
        $src = Join-Path $SourceRoot $rel
        $dst = Join-Path $BuildRoot $rel
        if (Test-Path $src) {
            $parent = Split-Path $dst -Parent
            if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
            Copy-Item -Force $src $dst
        }
    }
}

$Root = $BuildRoot
$DesktopDir = Join-Path $Root "desktop"
$BinDir = Join-Path $Root "bin"
$BinExe = Join-Path $BinDir "Arene Docking.exe"

function Ensure-Command($Name, $InstallHint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Missing '$Name'. $InstallHint"
    }
}

Write-Host "=== Arene Docking Windows desktop build ===" -ForegroundColor Cyan
Write-Host "Building in: $Root"

if (-not $SkipInstall) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "Installing build tools if missing..." -ForegroundColor Yellow
        winget install --id OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements 2>$null
        winget install --id Rustlang.Rustup -e --accept-package-agreements --accept-source-agreements 2>$null
        winget install --id Microsoft.EdgeWebView2Runtime -e --accept-package-agreements --accept-source-agreements 2>$null
        winget install --id Microsoft.VisualStudio.2022.BuildTools -e --accept-package-agreements --accept-source-agreements --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools" 2>$null
        Write-Host "If tools were just installed, open a NEW PowerShell and run with -SkipInstall"
    }
}

$machinePath = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
$userPath = [System.Environment]::GetEnvironmentVariable("Path", "User")
$env:Path = "$machinePath;$userPath"
$cargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
if (Test-Path $cargoBin) {
    $env:Path = "$cargoBin;$env:Path"
}

Ensure-Command "node" "Install Node.js LTS from https://nodejs.org/"
Ensure-Command "npm" "Install Node.js LTS from https://nodejs.org/"
Ensure-Command "cargo" "Install Rust from https://rustup.rs/ then reopen PowerShell"

Push-Location $DesktopDir
try {
    Write-Host "npm install..." -ForegroundColor Green
    npm install
    Write-Host "Regenerating icons from source artwork..." -ForegroundColor Green
    $iconScript = Join-Path $DesktopDir "scripts\generate-icons.py"
    $iconSource = Join-Path $Root "design\icon.png"
    if (-not (Test-Path $iconSource)) {
        throw "Missing icon source: $iconSource"
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3 $iconScript
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        python $iconScript
    } else {
        throw "Python required to generate icons before build."
    }
    # Cargo does not notice changed icons or desktop/ui pages: both are embedded
    # by the app crate's build script and generate_context!, which only re-run
    # when Rust sources change. Without this, a rebuild silently keeps the old
    # icon and old splash/settings/quit pages. Only the app crate is cleaned;
    # dependencies stay cached, so this adds about a minute.
    Write-Host "Cleaning the app crate so icons and shell pages are re-embedded..." -ForegroundColor Green
    cargo clean --release -p docking-pro-desktop --manifest-path (Join-Path $DesktopDir "src-tauri\Cargo.toml")
    Write-Host "Building Tauri (first run may take 10-20 min)..." -ForegroundColor Green
    npm run tauri build
} finally {
    Pop-Location
}

$ReleaseExe = Join-Path $DesktopDir "src-tauri\target\release\docking-pro-desktop.exe"
if (-not (Test-Path $ReleaseExe)) {
    $bundled = Get-ChildItem -Path (Join-Path $DesktopDir "src-tauri\target\release\bundle") -Recurse -Filter "*.exe" -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch "setup|installer" } |
        Select-Object -First 1
    if ($bundled) { $ReleaseExe = $bundled.FullName }
}

if (-not (Test-Path $ReleaseExe)) {
    throw "Build failed - no .exe under desktop\src-tauri\target\release\"
}

New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
Copy-Item -Force $ReleaseExe $BinExe
# Desktop shortcuts take their picture from bin\Arene Docking.ico, not the exe.
$iconIcoBin = Join-Path $Root "desktop\src-tauri\icons\icon.ico"
if (Test-Path $iconIcoBin) { Copy-Item -Force $iconIcoBin (Join-Path $BinDir "Arene Docking.ico") }
$unblockScript = Join-Path $ScriptRoot "unblock-desktop-exe.ps1"
if (Test-Path $unblockScript) {
    & $unblockScript -ExePath $BinExe | Out-Null
}
Write-Host "Built: $BinExe" -ForegroundColor Green

# Copy back to WSL source bin if we mirrored
if ($SourceRoot -match '^\\\\wsl\.') {
    $wslBin = Join-Path $SourceRoot "bin"
    if (Test-Path $wslBin) {
        New-Item -ItemType Directory -Force -Path $wslBin | Out-Null
        Copy-Item -Force $BinExe (Join-Path $wslBin "Arene Docking.exe")
        $iconIco = Join-Path $Root "desktop\src-tauri\icons\icon.ico"
        if (Test-Path $iconIco) {
            Copy-Item -Force $iconIco (Join-Path $wslBin "Arene Docking.ico")
        }
        Write-Host "Also copied to WSL project bin folder" -ForegroundColor Green
    }
}

# Always refresh all 4 Desktop shortcuts (generic + Academic/Pro/Enterprise)
# unless explicitly skipped. Tier shortcuts share this same .exe — one rebuild
# updates every tier; linking just keeps the VBS launchers pointed at it.
if (-not $NoDesktopShortcut) {
    $LinkScript = Join-Path $ScriptRoot "link-desktop-to-wsl.ps1"
    $devRootFile = Join-Path $env:LOCALAPPDATA "DockingProBuild\dev-root.txt"
    $wslProject = $null
    if ($SourceRoot -match '^\\\\wsl\.') {
        $wslProject = $SourceRoot
    } elseif (Test-Path -LiteralPath $devRootFile) {
        $wslProject = (Get-Content -LiteralPath $devRootFile -Raw).Trim()
    }

    if ((-not $NoLink) -and (Test-Path -LiteralPath $LinkScript)) {
        Write-Host "Refreshing all Desktop shortcuts (shared exe for every tier)..." -ForegroundColor Green
        try {
            if ($wslProject) {
                & $LinkScript -ExePath $BinExe -WslProjectPath $wslProject
            } else {
                & $LinkScript -ExePath $BinExe
            }
        } catch {
            Write-Host ""
            Write-Host "Warning: shortcut linking failed (the .exe was built successfully):" -ForegroundColor Yellow
            Write-Host $_.Exception.Message -ForegroundColor Yellow
            Write-Host "Run manually from PowerShell:" -ForegroundColor Gray
            Write-Host "  .\scripts\link-desktop-to-wsl.ps1 -ExePath `"$BinExe`"" -ForegroundColor Gray
        }
    } else {
        $ShortcutPath = Join-Path $env:USERPROFILE "Desktop\Arene Docking.lnk"
        $Wsh = New-Object -ComObject WScript.Shell
        $Sc = $Wsh.CreateShortcut($ShortcutPath)
        $Sc.TargetPath = $BinExe
        $Sc.WorkingDirectory = $Root
        $Sc.Description = "Arene Docking molecular docking"
        $Sc.Save()
        Write-Host "Desktop shortcut: $ShortcutPath" -ForegroundColor Green
        Write-Host "Tip: run scripts\link-desktop-to-wsl.ps1 to refresh Academic/Pro/Enterprise shortcuts too." -ForegroundColor Gray
    }
}

Write-Host ""
Write-Host "Done. All tiers share one .exe - Academic/Pro/Enterprise shortcuts only switch .env." -ForegroundColor Cyan
Write-Host "Switch tier: click a tier shortcut, or in WSL: ./scripts/switch-tier.sh pro" -ForegroundColor Gray
Write-Host "Update app: double-click build-desktop-windows.bat (rebuilds shared exe for every shortcut)." -ForegroundColor Gray
Write-Host "Keep Docker Desktop running when you launch the app." -ForegroundColor Gray
