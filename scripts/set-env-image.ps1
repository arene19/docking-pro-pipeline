# Keep DOCKING_PRO_IMAGE in an install's .env in step with the install's VERSION.
#
# Usage: powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\set-env-image.ps1 <install-dir> [--check]
#
# Rule (same table and wording as scripts/set-env-image.sh):
#   missing / empty                     -> docking-pro:<VERSION> (line added)
#   docking-pro:<X>,     X < VERSION    -> docking-pro:<VERSION>
#   docking-pro-gpu:<X>, X < VERSION    -> docking-pro-gpu:<VERSION>
#   X == VERSION                        -> unchanged
#   X >  VERSION                        -> unchanged (never downgrade), warning
#   anything else (registry, latest,
#   digest, non-numeric tag)            -> unchanged, warning
#   DOCKING_PRO_IMAGE_PIN=1 in .env     -> unchanged (explicit pin, for rollback)
#
# When the value changes: .env is backed up to
# .env.pre-upgrade.<old tag>.<YYYYMMDD-HHMMSS>, then only the DOCKING_PRO_IMAGE
# line is replaced (or appended) through a temp file + rename in the same
# folder. The file is handled as raw bytes: no BOM is added and line endings
# (CRLF/LF) and every other byte are kept. No other .env value is ever printed:
# the file holds the API and license keys.
#
# --check prints what would change and writes nothing.
# Exit: 0 changed or unchanged; 2 on a real error (bad args, unreadable .env).
#
# Windows PowerShell 5.1 compatible; no Python needed on the host.

$ErrorActionPreference = 'Stop'
$Tag = '[set-env-image]'

function Write-Line([string]$msg) { [Console]::Out.WriteLine("$Tag $msg") }
function Stop-WithError([string]$msg) {
    [Console]::Error.WriteLine("$Tag ERROR: $msg")
    exit 2
}

$Dir = $null
$Check = $false
foreach ($a in $args) {
    $s = [string]$a
    if ($s -eq '--check' -or $s -eq '-check') { $Check = $true; continue }
    if ($s.StartsWith('-')) { Stop-WithError "unknown option: $s" }
    if ($null -ne $Dir) { Stop-WithError 'only one install directory may be given' }
    $Dir = $s
}
if (-not $Dir) { Stop-WithError 'usage: set-env-image.ps1 <install-dir> [--check]' }
if (-not (Test-Path -LiteralPath $Dir -PathType Container)) {
    Stop-WithError "install directory not found: $Dir"
}
$Dir = (Resolve-Path -LiteralPath $Dir).ProviderPath

$EnvFile = Join-Path $Dir '.env'
$VersionFile = Join-Path $Dir 'VERSION'
# ISO-8859-1 maps every byte to one char and back: a byte-exact round trip.
$Latin1 = [Text.Encoding]::GetEncoding(28591)
$NumericRe = '^[0-9]+(\.[0-9]+)*$'

if (-not (Test-Path -LiteralPath $VersionFile -PathType Leaf)) {
    Write-Line "WARNING: no VERSION file in $Dir; DOCKING_PRO_IMAGE left unchanged."
    exit 0
}
try {
    $AppVersion = ($Latin1.GetString([IO.File]::ReadAllBytes($VersionFile))) -replace '[\s]', ''
} catch {
    Stop-WithError "cannot read $VersionFile"
}
if ($AppVersion -notmatch $NumericRe) {
    Write-Line "WARNING: VERSION '$AppVersion' is not a numeric version; DOCKING_PRO_IMAGE left unchanged."
    exit 0
}

if (-not (Test-Path -LiteralPath $EnvFile)) {
    Write-Line "No .env in $Dir; nothing to update."
    exit 0
}
try {
    $Bytes = [IO.File]::ReadAllBytes($EnvFile)
} catch {
    Stop-WithError "cannot read $EnvFile"
}
$Text = $Latin1.GetString($Bytes)

function Get-CleanValue([string]$v) {
    $v = $v -replace "`r$", ''
    $v = $v -replace '[ \t]+#.*$', ''
    $v = $v.Trim(" `t".ToCharArray())
    if ($v.Length -ge 2 -and (($v[0] -eq '"' -and $v[-1] -eq '"') -or ($v[0] -eq "'" -and $v[-1] -eq "'"))) {
        $v = $v.Substring(1, $v.Length - 2)
    }
    return $v
}

# Split on LF only; each piece keeps its CR. A trailing LF leaves a final "".
$Lines = $Text.Split([char]10)
$HasNl = $Text.EndsWith("`n")
$Count = if ($HasNl) { $Lines.Length - 1 } else { $Lines.Length }
if ($Text.Length -eq 0) { $Count = 0 }

$ImgIndex = -1
$Old = ''
$Pin = $false
$Crlf = ($Count -gt 0 -and $Lines[0].EndsWith("`r"))
for ($i = 0; $i -lt $Count; $i++) {
    $line = $Lines[$i]
    if ($i -eq 0 -and $line.StartsWith([string][char]0xEF + [char]0xBB + [char]0xBF)) { $line = $line.Substring(3) }
    if ($line -match '^[ \t]*DOCKING_PRO_IMAGE[ \t]*=') {
        $ImgIndex = $i
        $Old = Get-CleanValue ($line -replace '^[^=]*=', '')
    } elseif ($line -match '^[ \t]*DOCKING_PRO_IMAGE_PIN[ \t]*=') {
        $p = (Get-CleanValue ($line -replace '^[^=]*=', '')).ToLowerInvariant()
        $Pin = ($p -eq '1' -or $p -eq 'true' -or $p -eq 'yes')
    }
}

# Numeric dotted-version compare: -1, 0 or 1 (1.0.10 > 1.0.9).
function Compare-Version([string]$a, [string]$b) {
    $x = $a.Split('.'); $y = $b.Split('.')
    $n = [Math]::Max($x.Length, $y.Length)
    for ($k = 0; $k -lt $n; $k++) {
        $p = if ($k -lt $x.Length) { [decimal]$x[$k] } else { 0 }
        $q = if ($k -lt $y.Length) { [decimal]$y[$k] } else { 0 }
        if ($p -lt $q) { return -1 }
        if ($p -gt $q) { return 1 }
    }
    return 0
}

$Shown = if ($Old) { $Old } else { '<unset>' }
if ($Pin) {
    Write-Line "DOCKING_PRO_IMAGE_PIN=1 in .env; leaving DOCKING_PRO_IMAGE=$Shown unchanged."
    exit 0
}

$OldTag = 'none'
if (-not $Old) {
    $New = "docking-pro:$AppVersion"
} else {
    $m = [regex]::Match($Old, '^(docking-pro|docking-pro-gpu):([0-9]+(\.[0-9]+)*)$')
    if (-not $m.Success) {
        Write-Line "WARNING: DOCKING_PRO_IMAGE=$Old is not a docking-pro:<version> tag; left unchanged."
        exit 0
    }
    $Repo = $m.Groups[1].Value
    $X = $m.Groups[2].Value
    $cmp = Compare-Version $X $AppVersion
    if ($cmp -eq 0) {
        Write-Line "DOCKING_PRO_IMAGE=$Old matches VERSION $AppVersion; unchanged."
        exit 0
    }
    if ($cmp -gt 0) {
        Write-Line "WARNING: DOCKING_PRO_IMAGE=$Old is newer than VERSION $AppVersion; not downgrading."
        exit 0
    }
    $New = "${Repo}:$AppVersion"
    $OldTag = $X
}

if ($Check) {
    Write-Line "--check: would change DOCKING_PRO_IMAGE: $Shown -> $New (nothing written)."
    exit 0
}

$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BackupName = ".env.pre-upgrade.$OldTag.$Stamp"
$Backup = Join-Path $Dir $BackupName
# Two upgrades in the same second: never overwrite an earlier backup.
$n = 1
while (Test-Path -LiteralPath $Backup) {
    $BackupName = ".env.pre-upgrade.$OldTag.$Stamp.$n"
    $Backup = Join-Path $Dir $BackupName
    $n++
}

$NewLine = "DOCKING_PRO_IMAGE=$New"
$Eol = if ($Crlf) { "`r`n" } else { "`n" }
$sb = New-Object System.Text.StringBuilder
for ($i = 0; $i -lt $Count; $i++) {
    $out = $Lines[$i]
    if ($i -eq $ImgIndex) {
        $out = $NewLine
        if ($Lines[$i].EndsWith("`r")) { $out += "`r" }
    }
    [void]$sb.Append($out)
    if ($i -lt $Count - 1 -or $HasNl) { [void]$sb.Append("`n") }
}
if ($ImgIndex -lt 0) {
    if ($Count -gt 0 -and -not $HasNl) { [void]$sb.Append($Eol) }
    [void]$sb.Append($NewLine).Append($Eol)
}
$OutBytes = $Latin1.GetBytes($sb.ToString())

$Tmp = Join-Path $Dir (".env.set-env-image.{0}" -f $PID)
try {
    [IO.File]::WriteAllBytes($Backup, $Bytes)
} catch {
    Stop-WithError "could not write backup $BackupName"
}
try {
    [IO.File]::WriteAllBytes($Tmp, $OutBytes)
    try {
        # Atomic replace on the same volume.
        [IO.File]::Replace($Tmp, $EnvFile, $null)
    } catch {
        # Some shares do not support Replace: fall back to copy-over + delete.
        [IO.File]::Copy($Tmp, $EnvFile, $true)
        Remove-Item -LiteralPath $Tmp -Force
    }
} catch {
    if (Test-Path -LiteralPath $Tmp) { Remove-Item -LiteralPath $Tmp -Force -ErrorAction SilentlyContinue }
    Stop-WithError "could not replace .env (backup kept: $BackupName)"
}

if (-not $Old) {
    Write-Line "DOCKING_PRO_IMAGE was not set; added $New (backup: $BackupName)"
} else {
    Write-Line "DOCKING_PRO_IMAGE: $Old -> $New (backup: $BackupName)"
}
exit 0
