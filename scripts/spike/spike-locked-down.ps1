<#
.SYNOPSIS
  Route B spike, locked-down corporate PC: can Arene Docking's installer and WSL distro
  run here at all? Read-only probe.

.DESCRIPTION
  Copy this one file to the managed PC and run it as the NORMAL user who would use the
  app, from PowerShell:

      .\spike-locked-down.ps1

  It CHANGES NOTHING. It only reads: Windows edition and policy, WSL state and policy,
  AppLocker/WDAC rules for wsl.exe, the antivirus in use and whether ext4.vhdx is
  excluded, proxy settings, virtualization, and whether a per-user install directory is
  writable. It prints a RESULTS block at the end; paste that block back.

  Pass -TryImport with a rootfs to go one step further and actually import a small test
  distro. That one step DOES create a distro named AreneDocking-spike-locked and a
  folder under %LOCALAPPDATA%; remove both with -Cleanup. Do not pass -TryImport on a
  machine where you are not allowed to create a WSL distro.

.PARAMETER TryImport
  Path to a rootfs tarball. Optional, and the only part of the script that writes.

.PARAMETER Cleanup
  Remove the test distro and folder created by -TryImport.
#>
[CmdletBinding()]
param(
    [string]$TryImport,
    [string]$WorkDir = "$env:LOCALAPPDATA\AreneSpikeLocked",
    [switch]$Cleanup
)

$ErrorActionPreference = 'Continue'
$DistroName = 'AreneDocking-spike-locked'
$script:Results = [ordered]@{}
function Note($k, $v) { $script:Results[$k] = "$v"; Write-Host ("  {0,-30} {1}" -f $k, $v) }
function Section($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Reg($path, $name) {
    try { (Get-ItemProperty -Path $path -Name $name -ErrorAction Stop).$name } catch { $null }
}
function Invoke-Wsl {
    param([string[]]$WslArgs)
    $prev = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
        & wsl.exe @WslArgs 2>&1 | Out-String
    } finally { [Console]::OutputEncoding = $prev }
}

if ($Cleanup) {
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    & wsl.exe --unregister $DistroName 2>&1 | Out-Null
    if (Test-Path $WorkDir) { Remove-Item -Recurse -Force $WorkDir -ErrorAction SilentlyContinue }
    Write-Host "Removed $DistroName and $WorkDir (if they existed)."
    exit 0
}

Write-Host "Arene Docking - route B spike on a managed PC (read-only)" -ForegroundColor Green

# ---------------------------------------------------------------- 1. who and what
Section "1. Machine and account"
$os = Get-CimInstance Win32_OperatingSystem
Note 'windows'            ("{0} build {1}" -f $os.Caption, $os.BuildNumber)
$id = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
Note 'running_as_admin'   $id.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$cs = Get-CimInstance Win32_ComputerSystem
Note 'domain_joined'      $cs.PartOfDomain
Note 'ram_gb'             ([math]::Round($cs.TotalPhysicalMemory / 1GB, 1))
try {
    $aad = (dsregcmd /status 2>&1 | Out-String)
    Note 'entra_joined'   ($aad -match 'AzureAdJoined\s*:\s*YES')
    Note 'mdm_enrolled'   ($aad -match 'MDMUrl\s*:\s*\S')
} catch { Note 'entra_joined' 'unknown' }
Note 'localappdata_writable' (
    $(try {
        New-Item -ItemType Directory -Force -Path $WorkDir -ErrorAction Stop | Out-Null
        $t = Join-Path $WorkDir '.probe'; 'x' | Set-Content -Path $t -ErrorAction Stop
        Remove-Item $t -Force; $true
    } catch { $false })
)
$free = (Get-PSDrive -Name 'C' -ErrorAction SilentlyContinue).Free
Note 'free_disk_gb'       ([math]::Round($free / 1GB, 1))

# ---------------------------------------------------------------- 2. virtualization
Section "2. Virtualization"
try {
    $fw = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
    Note 'hypervisor_present' $fw
} catch { Note 'hypervisor_present' 'unknown' }
try {
    $dg = Get-CimInstance -ClassName Win32_DeviceGuard -Namespace root\Microsoft\Windows\DeviceGuard -ErrorAction Stop
    Note 'vbs_running'            ($dg.VirtualizationBasedSecurityStatus -eq 2)
    Note 'credential_guard'       (($dg.SecurityServicesRunning -contains 1))
    Note 'wdac_codeintegrity'     (($dg.CodeIntegrityPolicyEnforcementStatus))
} catch { Note 'wdac_codeintegrity' 'unreadable (needs admin or not present)' }

# ---------------------------------------------------------------- 3. WSL
Section "3. WSL"
$wslExe = Get-Command wsl.exe -ErrorAction SilentlyContinue
Note 'wsl_exe_present'  ([bool]$wslExe)
if ($wslExe) {
    $v = Invoke-Wsl @('--version')
    if ($v -match 'WSL version:\s*([0-9.]+)') { Note 'wsl_version' $Matches[1] }
    else { Note 'wsl_version' 'inbox / pre-2.0' }
    $st = Invoke-Wsl @('--status')
    Note 'wsl_status'   (($st -split "`r?`n" | Where-Object { $_.Trim() }) -join ' | ')
    $ls = Invoke-Wsl @('--list', '--verbose')
    Note 'wsl_list_exit' $LASTEXITCODE
    Note 'wsl_distros'  (($ls -split "`r?`n" | Where-Object { $_.Trim() -and $_ -notmatch '^\s*NAME' } |
            ForEach-Object { ($_ -replace '^\*\s*', '').Trim() }) -join ' ; ')
} else {
    Note 'wsl_version' 'none'
}
# Feature state, readable without admin from the registry
$vmp = Reg 'HKLM:\SYSTEM\CurrentControlSet\Services\vmcompute' 'Start'
Note 'vmcompute_service_start' $(if ($null -eq $vmp) { 'absent' } else { $vmp })
$lxss = Reg 'HKLM:\SYSTEM\CurrentControlSet\Services\LxssManager' 'Start'
Note 'lxssmanager_start'       $(if ($null -eq $lxss) { 'absent' } else { $lxss })

# ---------------------------------------------------------------- 4. WSL policy
Section "4. Policy on WSL"
$polPaths = @(
    'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WSL',
    'HKLM:\SOFTWARE\Policies\Microsoft\Windows\LxssManager',
    'HKCU:\SOFTWARE\Policies\Microsoft\Windows\WSL'
)
$found = @()
foreach ($p in $polPaths) {
    if (Test-Path $p) {
        $props = Get-ItemProperty -Path $p
        foreach ($n in $props.PSObject.Properties.Name) {
            if ($n -like 'PS*') { continue }
            $found += "$p\$n=$($props.$n)"
        }
    }
}
Note 'wsl_policy_values' $(if ($found.Count) { $found -join ' ; ' } else { 'none set' })
$blocked = @($found | Where-Object { $_ -match 'AllowWSL=0' -or $_ -match 'AllowInboxWSL=0' })
Note 'wsl_blocked_by_policy' ($blocked.Count -gt 0)

# ---------------------------------------------------------------- 5. AppLocker / SRP
Section "5. AppLocker and software restriction"
try {
    $ap = Get-AppLockerPolicy -Effective -ErrorAction Stop
    $xml = $ap.ToXml()
    $collections = @(([xml]$xml).AppLockerPolicy.RuleCollection |
            ForEach-Object { "$($_.Type):$($_.EnforcementMode)" })
    $enforcing = @(([xml]$xml).AppLockerPolicy.RuleCollection |
            Where-Object { $_.EnforcementMode -and $_.EnforcementMode -ne 'NotConfigured' })
    Note 'applocker_present'           ($enforcing.Count -gt 0)
    Note 'applocker_rule_collections'  $(if ($collections.Count) { $collections -join ' ' } else { 'none' })
    if ($wslExe) {
        try {
            $t = Get-ChildItem $wslExe.Source | Convert-Path |
                ForEach-Object { Test-AppLockerPolicy -PolicyObject $ap -Path $_ -User $env:USERNAME -ErrorAction Stop }
            Note 'applocker_wsl_exe' ("{0}" -f $t.PolicyDecision)
        } catch { Note 'applocker_wsl_exe' "untestable: $($_.Exception.Message)" }
    }
} catch {
    Note 'applocker_present' 'no effective policy (or service not running)'
}
$srp = Reg 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Safer\CodeIdentifiers' 'DefaultLevel'
Note 'srp_default_level' $(if ($null -eq $srp) { 'not set' } else { $srp })
$smartAppControl = Reg 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' 'VerifiedAndReputablePolicyState'
Note 'smart_app_control' $(if ($null -eq $smartAppControl) { 'not set' } elseif ($smartAppControl -eq 1) { 'ON (enforced)' } elseif ($smartAppControl -eq 2) { 'evaluation' } else { 'off' })

# ---------------------------------------------------------------- 6. antivirus
Section "6. Antivirus"
try {
    $av = Get-CimInstance -Namespace root\SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop
    Note 'av_products' (($av | ForEach-Object { $_.displayName }) -join ', ')
} catch { Note 'av_products' 'unreadable' }
try {
    $mp = Get-MpComputerStatus -ErrorAction Stop
    Note 'defender_realtime'  $mp.RealTimeProtectionEnabled
    Note 'defender_mode'      $mp.AMRunningMode
    Note 'defender_tamper'    $mp.IsTamperProtected
} catch { Note 'defender_realtime' 'unreadable' }
try {
    $pref = Get-MpPreference -ErrorAction Stop
    $ex = @($pref.ExclusionPath)
    if ($ex.Count -eq 1 -and "$($ex[0])" -like 'N/A*') {
        Note 'defender_exclusions' 'needs admin to read'
    } else {
        Note 'defender_exclusions' $(if ($ex.Count) { $ex -join ' ; ' } else { 'none' })
        Note 'vhdx_excluded' ([bool]($ex | Where-Object { $_ -like '*vhdx*' -or $_ -like '*LOCALAPPDATA*' }))
    }
} catch { Note 'defender_exclusions' 'unreadable' }

# ---------------------------------------------------------------- 7. network
Section "7. Network and proxy"
$ieProxy = Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' 'ProxyServer'
$ieOn = Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' 'ProxyEnable'
Note 'user_proxy'      $(if ($ieOn -eq 1) { $ieProxy } else { 'off' })
$pac = Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' 'AutoConfigURL'
Note 'pac_url'         $(if ($pac) { $pac } else { 'none' })
try {
    $wh = (netsh winhttp show proxy) -join ' '
    Note 'winhttp_proxy' ($wh -replace '\s+', ' ')
} catch { Note 'winhttp_proxy' 'unreadable' }
foreach ($h in @('https://github.com', 'https://files.rcsb.org')) {
    try {
        $r = Invoke-WebRequest -Uri $h -Method Head -TimeoutSec 10 -UseBasicParsing
        Note ("reach_" + ([uri]$h).Host) $r.StatusCode
    } catch { Note ("reach_" + ([uri]$h).Host) "blocked: $($_.Exception.Message.Split([char]10)[0])" }
}
try {
    $vpn = Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' } |
        Select-Object -ExpandProperty InterfaceDescription
    Note 'up_adapters' ($vpn -join ' ; ')
} catch { Note 'up_adapters' 'unreadable' }
$wslcfg = "$env:USERPROFILE\.wslconfig"
Note 'wslconfig_present' (Test-Path $wslcfg)
if (Test-Path $wslcfg) { Note 'wslconfig' ((Get-Content $wslcfg) -join ' | ') }
# In mirrored networking mode a Hyper-V firewall sits in front of WSL. Windows reaching
# the app's own 127.0.0.1 service depends on LoopbackEnabled being true (spike 14); with
# it off the app cannot reach its own API and reports E1025.
try {
    $hv = Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore -ErrorAction Stop |
        Select-Object -First 1
    Note 'hyperv_fw_loopback'  $hv.LoopbackEnabled
    Note 'hyperv_fw_inbound'   $hv.DefaultInboundAction
} catch { Note 'hyperv_fw_loopback' "unreadable: $($_.Exception.Message.Split([char]10)[0])" }
try {
    $prof = Get-NetFirewallHyperVProfile -PolicyStore ActiveStore -ErrorAction Stop
    Note 'hyperv_fw_profiles' (($prof | ForEach-Object {
        "$($_.Profile):enabled=$($_.Enabled),inbound=$($_.DefaultInboundAction)" }) -join ' ; ')
} catch { Note 'hyperv_fw_profiles' 'unreadable' }

# ---------------------------------------------------------------- 8. optional import
if ($TryImport) {
    Section "8. Import test (this step writes)"
    if (-not (Test-Path $TryImport)) {
        Note 'import_ok' "rootfs not found: $TryImport"
    } else {
        $distroDir = Join-Path $WorkDir 'distro'
        New-Item -ItemType Directory -Force -Path $distroDir | Out-Null
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $out = Invoke-Wsl @('--import', $DistroName, $distroDir, (Resolve-Path $TryImport).Path, '--version', '2')
        $sw.Stop()
        $ok = (Invoke-Wsl @('--list', '--quiet')) -match [regex]::Escape($DistroName)
        Note 'import_ok'      ([bool]$ok)
        Note 'import_seconds' ([math]::Round($sw.Elapsed.TotalSeconds, 1))
        if (-not $ok) { Note 'import_error' (($out -split "`r?`n" | Where-Object { $_.Trim() }) -join ' | ') }
        else {
            $v = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/bin/cat', '/app/VERSION')
            Note 'distro_app_version' $v.Trim()
            $vhdx = Get-ChildItem $distroDir -Filter *.vhdx -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if ($vhdx) { Note 'vhdx_gb' ([math]::Round($vhdx.Length / 1GB, 2)) }
        }
        Write-Host "  Remove it again with:  .\spike-locked-down.ps1 -Cleanup" -ForegroundColor Yellow
    }
} else {
    Note 'import_test' 'not run (pass -TryImport <rootfs> to try)'
}

Section "RESULTS (paste this back)"
Write-Host "----8<---- ARENE LOCKED-DOWN RESULTS ----8<----"
foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
Write-Host "----8<---- END ----8<----"
