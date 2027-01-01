$ErrorActionPreference = 'Stop'

# The release pack copies this file to <pack>\scripts. Resolve that pack instead
# of assuming a user name, drive letter, tier, or WSL path.
$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $root 'launch-silent.vbs'
$exe = Join-Path $root 'bin\Arene Docking.exe'

if (-not (Test-Path -LiteralPath $launcher)) {
    # A browser-mode pack ships no launch-silent.vbs, because it ships no
    # bin/Arene Docking.exe for the shortcut to open. Nothing is wrong: say
    # so and succeed, or open.bat logs "Desktop shortcut could not be
    # created" over a pack that was never meant to have one. An install
    # upgraded from such a pack can still hold this script from its
    # predecessor, so this branch stays reachable.
    Write-Host "This pack has no Windows desktop app, so there is no shortcut to create. Start with open.bat."
    exit 0
}

$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop 'Arene Docking.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
# nologo only. Batch mode would swallow the Docker and port-conflict MsgBox dialogs.
$shortcut.Arguments = "//nologo `"$launcher`""
$shortcut.WorkingDirectory = $root
if (Test-Path -LiteralPath $exe) {
    $shortcut.IconLocation = "$exe,0"
}
$shortcut.Description = 'Open Arene Docking'
$shortcut.WindowStyle = 7
$shortcut.Save()

Write-Host "Desktop shortcut ready: $shortcutPath"
