#!/usr/bin/env bash
# Generate per-tier desktop/browser launchers (Academic / Pro / Enterprise).
# Called by sync-desktop.sh, rebuild-all-tiers.sh, and update-customer.sh so
# shortcuts stay in sync after every build or sync.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.2")"
ROOT="$(pwd)"
BIN_DIR="${ROOT}/bin"
DESKTOP_DIR="${ROOT}/desktop"

info() { echo "[generate-tier-launchers] $*"; }

write_tier_shell_launcher() {
  local tier="$1"
  local name="start-desktop-${tier}.sh"
  cat > "${ROOT}/${name}" <<EOF
#!/usr/bin/env bash
# Launch Arene Docking desktop - ${tier} tier (auto-generated; do not edit).
set -euo pipefail
cd "\$(dirname "\$0")"
# Windows Desktop is the supported WSL vendor path. Linux WebKitGTK often
# dies on WSLg (libEGL/libsoup) and looks like a dead icon.
if [[ -f /proc/version ]] && grep -qi microsoft /proc/version \\
    && command -v cmd.exe >/dev/null 2>&1; then
  exec cmd.exe /c 'start "" wscript.exe //nologo "%LOCALAPPDATA%\\DockingProBuild\\repo\\start-desktop-${tier}-dev.vbs"'
fi
./scripts/switch-tier.sh ${tier} --no-restart
export DOCKING_PRO_DEV=1
export DOCKING_PRO_DESKTOP=1
exec ./start-desktop-dev.sh
EOF
  chmod +x "${ROOT}/${name}"
  cp -f "${ROOT}/${name}" "${BIN_DIR}/Arene Docking (${tier^}).sh"
  chmod +x "${BIN_DIR}/Arene Docking (${tier^}).sh"

  # Convenience wrapper when cwd is desktop/
  cat > "${DESKTOP_DIR}/${name}" <<EOF
#!/usr/bin/env bash
exec "\$(dirname "\$0")/../${name}"
EOF
  chmod +x "${DESKTOP_DIR}/${name}"
}

write_tier_browser_shell_launcher() {
  local tier="$1"
  local name="start-${tier}.sh"
  cat > "${ROOT}/${name}" <<EOF
#!/usr/bin/env bash
# Launch Arene Docking in browser - ${tier} tier (auto-generated).
set -euo pipefail
cd "\$(dirname "\$0")"
./scripts/switch-tier.sh ${tier}
exec ./start.sh
EOF
  chmod +x "${ROOT}/${name}"

  cat > "${DESKTOP_DIR}/${name}" <<EOF
#!/usr/bin/env bash
exec "\$(dirname "\$0")/../${name}"
EOF
  chmod +x "${DESKTOP_DIR}/${name}"
}

write_tier_bat_launcher() {
  local tier="$1"
  local title
  title="$(echo "${tier}" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')"
  cat > "${ROOT}/start-desktop-${tier}.bat" <<EOF
@echo off
REM Arene Docking - ${title} tier (auto-generated)
cd /d "%~dp0"
wscript.exe //nologo "%~dp0start-desktop-${tier}-dev.vbs"
EOF

  cat > "${DESKTOP_DIR}/start-desktop-${tier}.bat" <<EOF
@echo off
cd /d "%~dp0\.."
call start-desktop-${tier}.bat
EOF
}

write_linux_desktop_entry() {
  local tier="$1"
  local title icon dest
  title="$(echo "${tier}" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')"
  icon="${ROOT}/desktop/src-tauri/icons/128x128.png"
  if [[ ! -f "${icon}" ]]; then
    icon="${ROOT}/desktop/src-tauri/icons/icon.png"
  fi
  cat > "${DESKTOP_DIR}/arene-docking-${tier}.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Arene Docking (${title})
Comment=Arene Docking ${title} — native desktop app (React UI)
Exec=${ROOT}/start-desktop-${tier}.sh
Path=${ROOT}
Icon=${icon}
Terminal=false
Categories=Science;Education;
StartupWMClass=arene-docking
EOF
  if [[ -d "${HOME}/Desktop" ]]; then
    dest="${HOME}/Desktop/Arene Docking (${title}).desktop"
    cp -f "${DESKTOP_DIR}/arene-docking-${tier}.desktop" "${dest}"
    chmod +x "${dest}" 2>/dev/null || true
  fi
}

write_vbs_launcher() {
  local dest_name="$1"
  local title="$2"
  local switch_cmd="$3"
  cat > "${ROOT}/${dest_name}" <<EOF
' Arene Docking - ${title} (auto-generated)
' Windows Desktop shortcut target: live WSL code + React Vite HMR
' Must be launched as wscript.exe //nologo "this.vbs" (never leftover silent host switches).
Option Explicit

Dim sh, env, fso, devRootFile, devRootLinuxFile, devRootDistroFile
Dim devRoot, devRootLinux, wslDistro
Dim wslCmd, attachUrl, desktopExe

devRoot = ""
devRootLinux = ""
wslDistro = "Ubuntu"
attachUrl = ""
Set sh = CreateObject("WScript.Shell")
Set env = sh.Environment("Process")
Set fso = CreateObject("Scripting.FileSystemObject")
desktopExe = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\repo\bin\Arene Docking.exe"

env("DOCKING_PRO_DEV") = "1"
env("DOCKING_PRO_DESKTOP") = "1"
env("DOCKING_PRO_UI") = "react"
env("DOCKING_PRO_DESKTOP_ATTACH_ONLY") = "1"
env("DOCKING_PRO_USE_PREBUILT") = "false"

devRootFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\\DockingProBuild\\dev-root.txt"
devRootLinuxFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\\DockingProBuild\\dev-root-linux.txt"
devRootDistroFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\\DockingProBuild\\dev-root-distro.txt"

If fso.FileExists(devRootLinuxFile) Then
  devRootLinux = Trim(ReadAllText(devRootLinuxFile))
End If
If fso.FileExists(devRootFile) Then
  devRoot = Trim(ReadAllText(devRootFile))
  env("DOCKING_PRO_ROOT") = devRoot
End If
If fso.FileExists(devRootDistroFile) Then
  wslDistro = Trim(ReadAllText(devRootDistroFile))
End If
If devRootLinux = "" And devRoot = "" Then
  MsgBox "WSL dev root not configured." & vbCrLf & vbCrLf & _
    "Run once from PowerShell:" & vbCrLf & _
    "  .\\scripts\\link-desktop-to-wsl.ps1", vbCritical, "Arene Docking (${title})"
  WScript.Quit 1
End If

If devRootLinux <> "" And Not NewestUiIsReady() Then
  ' /health alone is not "UI ready". Rebuild React when /app is missing.
  wslCmd = "${switch_cmd}./scripts/ensure-live-ui.sh && ./scripts/ensure-react-dev.sh"
  sh.Run "wsl.exe -d " & wslDistro & " --cd " & Quote(devRootLinux) & " -e bash -lc " & Quote(wslCmd), 0, True
End If
' WSL curl can succeed on :8001 while Windows still hits a stale Cursor forward.
If Not HealthOk("http://127.0.0.1:8001/health") Then
  RepairWindowsLoopback
End If
attachUrl = NewestUiUrl()
If attachUrl = "" Then
  MsgBox "Cannot reach the live API from Windows." & vbCrLf & vbCrLf & _
    "If Cursor shows a port-forward warning, open the Ports panel and unforward 8000 and 8001." & vbCrLf & _
    "Then click this shortcut again. Do not launch Arene from inside Cursor.", _
    vbCritical, "Arene Docking (${title})"
  WScript.Quit 1
End If
env("DOCKING_PRO_DESKTOP_SERVER_URL") = attachUrl
env("DOCKING_PRO_REACT_URL") = attachUrl
' The native shell receives the newest healthy URL through the process environment.
' Web/Python updates stay live without rebuilding the shell.
LaunchDesktopApp desktopExe

Function ReadAllText(path)
  Dim f
  Set f = fso.OpenTextFile(path, 1)
  ReadAllText = f.ReadAll()
  f.Close
End Function

Function Quote(s)
  Quote = """" & s & """"
End Function

Function NewestUiIsReady()
  Dim url
  url = NewestUiUrl()
  NewestUiIsReady = (url <> "")
End Function

Function NewestUiUrl()
  Dim picked, stamped
  picked = PickNewestViaWsl()
  If picked <> "" Then
    NewestUiUrl = picked
    Exit Function
  End If
  stamped = ReadStampedUi()
  If stamped <> "" And AppServesCurrent(stamped) Then
    NewestUiUrl = stamped
    Exit Function
  End If
  If AppServesCurrent("http://127.0.0.1:8001/app") Then
    NewestUiUrl = "http://127.0.0.1:8001/app"
    Exit Function
  End If
  If AppServesCurrent("http://127.0.0.1:8002/app") Then
    NewestUiUrl = "http://127.0.0.1:8002/app"
    Exit Function
  End If
  If HttpLooksLikeSpa("http://127.0.0.1:5173/app/") Then
    NewestUiUrl = "http://127.0.0.1:5173/app/"
    Exit Function
  End If
  If AppServesCurrent("http://127.0.0.1:8000/app") Then
    NewestUiUrl = "http://127.0.0.1:8000/app"
    Exit Function
  End If
  NewestUiUrl = ""
End Function

Function PickNewestViaWsl()
  Dim cmd, proc, started, line
  PickNewestViaWsl = ""
  If devRootLinux = "" Then Exit Function
  cmd = "wsl.exe -d " & wslDistro & " --cd " & Quote(devRootLinux) & " -e bash -lc " & _
        Quote("PYTHONPATH=src ./.venv/bin/python -m docking_pro.desktop_launch pick")
  On Error Resume Next
  Set proc = sh.Exec(cmd)
  If Err.Number <> 0 Then
    On Error GoTo 0
    Exit Function
  End If
  On Error GoTo 0
  started = Timer
  Do While proc.Status = 0
    If Timer - started > 8 Then Exit Do
    WScript.Sleep 100
  Loop
  On Error Resume Next
  line = Trim(proc.StdOut.ReadAll)
  On Error GoTo 0
  If InStr(1, line, "http://", vbTextCompare) = 1 Or InStr(1, line, "https://", vbTextCompare) = 1 Then
    PickNewestViaWsl = Trim(Split(Split(line, vbCrLf)(0), vbLf)(0))
  End If
End Function

Function ReadStampedUi()
  Dim path, line
  ReadStampedUi = ""
  path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\\DockingProBuild\\active-ui.txt"
  If Not fso.FileExists(path) Then
    path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\\DockingProBuild\\dev-url.txt"
  End If
  If Not fso.FileExists(path) Then Exit Function
  line = Trim(ReadAllText(path))
  line = Trim(Split(Split(line, vbCrLf)(0), vbLf)(0))
  If InStr(1, line, "http://", vbTextCompare) = 1 Or InStr(1, line, "https://", vbTextCompare) = 1 Then
    ReadStampedUi = line
  End If
End Function

Function HealthUrlFor(appUrl)
  Dim raw
  raw = Trim(appUrl)
  If Right(raw, 1) = "/" Then raw = Left(raw, Len(raw) - 1)
  If Right(raw, 4) = "/app" Then
    HealthUrlFor = Left(raw, Len(raw) - 4) & "/health"
  Else
    HealthUrlFor = raw & "/health"
  End If
End Function

Function HealthOk(healthUrl)
  Dim http
  On Error Resume Next
  Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  If Err.Number <> 0 Then
    Err.Clear
    Set http = CreateObject("MSXML2.XMLHTTP")
  Else
    http.setTimeouts 1000, 1000, 2500, 2500
  End If
  http.Open "GET", healthUrl, False
  http.setRequestHeader "Cache-Control", "no-cache"
  http.Send
  HealthOk = (Err.Number = 0 And http.Status >= 200 And http.Status < 500)
  On Error GoTo 0
End Function

Sub RepairWindowsLoopback
  Dim ps1, cmd, wslRepair
  ps1 = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\repo\scripts\ensure-windows-loopback.ps1"
  If Not fso.FileExists(ps1) And devRoot <> "" Then
    ps1 = devRoot & "\scripts\ensure-windows-loopback.ps1"
  End If
  If fso.FileExists(ps1) Then
    cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File " & Quote(ps1) & _
          " -WslDistro " & Quote(wslDistro) & " -LinuxRoot " & Quote(devRootLinux)
    sh.Run cmd, 0, True
  ElseIf devRootLinux <> "" Then
    wslRepair = "./scripts/ensure-live-ui.sh --rebind"
    sh.Run "wsl.exe -d " & wslDistro & " --cd " & Quote(devRootLinux) & " -e bash -lc " & Quote(wslRepair), 0, True
  End If
End Sub

Function CurrentBundleId()
  Dim path, html, startAt, token
  CurrentBundleId = ""
  path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\repo\web\dist\index.html"
  If Not fso.FileExists(path) Then Exit Function
  html = ReadAllText(path)
  startAt = InStr(1, html, "index-", vbTextCompare)
  If startAt < 1 Then Exit Function
  token = Mid(html, startAt, 80)
  If InStr(token, ".js") < 1 Then Exit Function
  CurrentBundleId = Left(token, InStr(token, ".js") + 2)
End Function

Function HttpGet(url)
  Dim http
  HttpGet = ""
  On Error Resume Next
  Set http = CreateObject("MSXML2.XMLHTTP")
  http.Open "GET", url, False
  http.setRequestHeader "Cache-Control", "no-cache"
  http.Send
  If Err.Number = 0 And http.Status = 200 Then
    HttpGet = CStr(http.responseText)
  End If
  On Error GoTo 0
End Function

Function HttpLooksLikeSpa(url)
  Dim body
  HttpLooksLikeSpa = False
  body = HttpGet(url)
  If body = "" Then Exit Function
  If InStr(1, body, "<html", vbTextCompare) > 0 Then
    HttpLooksLikeSpa = True
    Exit Function
  End If
  If InStr(1, body, "<!doctype", vbTextCompare) > 0 Then
    HttpLooksLikeSpa = True
    Exit Function
  End If
  If InStr(1, body, "index-", vbTextCompare) > 0 And InStr(1, body, ".js", vbTextCompare) > 0 Then
    HttpLooksLikeSpa = True
  End If
End Function

Function AppServesCurrent(appUrl)
  Dim current, body, url
  current = CurrentBundleId()
  url = Trim(appUrl)
  If Right(url, 1) = "/" Then url = Left(url, Len(url) - 1)
  If Not HttpLooksLikeSpa(url & "/") Then
    AppServesCurrent = False
    Exit Function
  End If
  If current = "" Then
    AppServesCurrent = True
    Exit Function
  End If
  body = HttpGet(url & "/")
  AppServesCurrent = (InStr(1, body, current, vbTextCompare) > 0)
End Function

Sub LaunchDesktopApp(exePath)
  If Not fso.FileExists(exePath) Then
    MsgBox "Arene Docking desktop app is missing:" & vbCrLf & exePath & vbCrLf & vbCrLf & _
      "Run build-desktop-windows.bat once, then try again.", _
      vbCritical, "Arene Docking"
    WScript.Quit 1
  End If
  sh.CurrentDirectory = fso.GetParentFolderName(fso.GetParentFolderName(exePath))
  sh.Run Quote(exePath), 1, False
End Sub
EOF

  if [[ "${dest_name}" == start-desktop-*-dev.vbs ]]; then
    cp -f "${ROOT}/${dest_name}" "${DESKTOP_DIR}/${dest_name}"
  fi
}

write_desktop_redirects() {
  cat > "${DESKTOP_DIR}/start.sh" <<'EOF'
#!/usr/bin/env bash
exec "$(dirname "$0")/../start.sh" "$@"
EOF
  chmod +x "${DESKTOP_DIR}/start.sh"

  cat > "${DESKTOP_DIR}/start-desktop.sh" <<'EOF'
#!/usr/bin/env bash
exec "$(dirname "$0")/../start-desktop.sh" "$@"
EOF
  chmod +x "${DESKTOP_DIR}/start-desktop.sh"

  cat > "${DESKTOP_DIR}/start-desktop-dev.sh" <<'EOF'
#!/usr/bin/env bash
exec "$(dirname "$0")/../start-desktop-dev.sh" "$@"
EOF
  chmod +x "${DESKTOP_DIR}/start-desktop-dev.sh"

  cat > "${DESKTOP_DIR}/README.md" <<EOF
# Arene Docking desktop folder

Run launchers from the **repo root** (\`../\`) or use the wrappers here.

The desktop shell (Tauri) loads the **newest live React** UI (usually
\`http://127.0.0.1:8001/app\`; leftover \`http://127.0.0.1:8000/app\` is never preferred).
See \`docs/LIVE_DESKTOP.md\`. License keys, Google/SSO, and tier features stay on the
API — unchanged.

## Tier shortcuts (v${VERSION})

| Tier | Desktop (WSL) | Browser |
|------|-----------------|---------|
| Academic | \`./start-desktop-academic.sh\` | \`./start-academic.sh\` |
| Pro | \`./start-desktop-pro.sh\` | \`./start-pro.sh\` |
| Enterprise | \`./start-desktop-enterprise.sh\` | \`./start-enterprise.sh\` |

From repo root:

\`\`\`bash
cd ~/docking_pro_pipeline
./start-desktop-pro.sh          # desktop shell, Pro tier + React UI
docker compose down && ./start-pro.sh   # browser, Pro tier
\`\`\`

Windows: double-click \`start-desktop-pro.bat\` on Desktop after running \`scripts/link-desktop-to-wsl.ps1\`.
EOF
}

mkdir -p "${BIN_DIR}"

info "Generating tier launchers (v${VERSION})..."
for tier in academic pro enterprise; do
  title="$(echo "${tier}" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')"
  write_tier_shell_launcher "${tier}"
  write_tier_browser_shell_launcher "${tier}"
  write_tier_bat_launcher "${tier}"
  write_vbs_launcher "start-desktop-${tier}-dev.vbs" "${title}" \
    "./scripts/switch-tier.sh ${tier} --no-restart && "
  write_linux_desktop_entry "${tier}"
done
write_vbs_launcher "start-desktop-dev.vbs" "current .env tier" ""
write_desktop_redirects

# Legacy single shortcut still works — points to whatever tier is in .env
if [[ ! -f "${ROOT}/start-desktop-dev.sh" ]]; then
  echo "warning: start-desktop-dev.sh missing" >&2
fi

info "Created launchers: start-desktop-{academic,pro,enterprise}.{sh,bat,vbs}"
info "Bin shortcuts: bin/Arene Docking (Academic|Pro|Enterprise).sh"
