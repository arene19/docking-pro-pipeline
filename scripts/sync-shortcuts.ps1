# Mirror every Arene Docking shortcut on the Desktop into the Start menu.
#
# The Desktop shortcuts are the source of truth (link-desktop-to-wsl.ps1 and
# the no-Docker setup write them). This copies each one, same target, icon and
# folder, into Start Menu\Programs\Arene Docking\, and removes entries there
# whose Desktop shortcut is gone. Outside that folder it only removes WSL's
# own "AreneDocking*" terminal entries (they open a shell, not the app).
# Run any time; apply-ui-everywhere.ps1 and link-desktop-to-wsl.ps1 call it.
$ErrorActionPreference = "Stop"
$desktop = [Environment]::GetFolderPath("Desktop")
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "Arene Docking"
New-Item -ItemType Directory -Force -Path $menu | Out-Null
$wsh = New-Object -ComObject WScript.Shell

$sources = Get-ChildItem -LiteralPath $desktop -Filter "Arene Docking*.lnk" -ErrorAction SilentlyContinue
$names = @()
foreach ($src in $sources) {
    $from = $wsh.CreateShortcut($src.FullName)
    $to = $wsh.CreateShortcut((Join-Path $menu $src.Name))
    $to.TargetPath = $from.TargetPath
    $to.Arguments = $from.Arguments
    $to.WorkingDirectory = $from.WorkingDirectory
    $to.IconLocation = $from.IconLocation
    $to.Description = $from.Description
    $to.WindowStyle = $from.WindowStyle
    $to.Save()
    $names += $src.Name
}
Get-ChildItem -LiteralPath $menu -Filter "*.lnk" | Where-Object { $names -notcontains $_.Name } | ForEach-Object {
    Remove-Item -LiteralPath $_.FullName -Force
    Write-Host "Removed Start menu entry with no Desktop shortcut: $($_.Name)"
}
# WSL adds its own Start menu entry per distro ("AreneDocking", "AreneDocking-spike")
# that opens a Linux command line, not the app. Remove those if WSL re-adds them.
$startMenu = Split-Path ([Environment]::GetFolderPath("Programs")) -Parent
Get-ChildItem -LiteralPath $startMenu -Filter "AreneDocking*.lnk" -ErrorAction SilentlyContinue | ForEach-Object {
    if ($wsh.CreateShortcut($_.FullName).TargetPath -like "*\wsl.exe") {
        Remove-Item -LiteralPath $_.FullName -Force
        Write-Host "Removed WSL terminal Start menu entry: $($_.Name)"
    }
}
Write-Host "Start menu: $($names.Count) Arene Docking shortcut(s) in $menu"
