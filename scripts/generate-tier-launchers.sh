#!/usr/bin/env bash
# Generate per-tier desktop/browser launchers (Academic / Pro / Enterprise).
# Called by sync-desktop.sh, rebuild-all-tiers.sh, and update-customer.sh so
# shortcuts stay in sync after every build or sync.
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.4")"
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
  exec cmd.exe /c 'start "" wscript.exe //nologo "%LOCALAPPDATA%\DockingProBuild\repo\start-desktop-${tier}-dev.vbs"'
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

write_tier_vbs_launcher() {
  local tier="$1"
  local title
  title="$(echo "${tier}" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')"
  cat > "${ROOT}/start-desktop-${tier}-dev.vbs" <<EOF
' Arene Docking - ${title} tier (auto-generated)
' Windows Desktop shortcut target: live WSL code + React Vite HMR
' Must be launched as wscript.exe //nologo "this.vbs" (never leftover silent host switches).
Option Explicit

Dim sh, env, fso, devRootFile, devRootLinuxFile, devRootDistroFile
Dim devRoot, devRootLinux, wslDistro
Dim wslCmd, attachUrl, desktopExe, foreign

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

devRootFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root.txt"
devRootLinuxFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-linux.txt"
devRootDistroFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-distro.txt"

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
    "  .\scripts\link-desktop-to-wsl.ps1", vbCritical, "Arene Docking (${title})"
  WScript.Quit 1
End If

' Open the existing window when any live server answers. A web\dist bundle
' hash that the server does not serve is still a successful attach.
' Do not rebuild or restart that server because source files changed.
attachUrl = NewestUiUrl()
If attachUrl = "" And devRootLinux <> "" Then
  ' Nothing answered. Start the API without an image rebuild.
  wslCmd = "./scripts/ensure-live-ui.sh"
  sh.Run "wsl.exe -d " & wslDistro & " --cd " & Quote(devRootLinux) & " -e bash -lc " & Quote(wslCmd), 0, True
  attachUrl = NewestUiUrl()
End If
If attachUrl = "" Then
  foreign = ForeignServers()
  If foreign <> "" Then
    MsgBox "Arene Docking did not open. These servers answered, but none is this install:" & vbCrLf & vbCrLf & _
      foreign & vbCrLf & _
      "The shortcut will not attach to a server it cannot confirm (install id in config\install-id)." & vbCrLf & _
      "Stop the server above (for example a leftover test server), then click this shortcut again." & vbCrLf & vbCrLf & _
      "The failing step is ./scripts/ensure-live-ui.sh.", _
      vbCritical, "Arene Docking (${title})"
    WScript.Quit 1
  End If
  MsgBox "The failing step is ./scripts/ensure-live-ui.sh." & vbCrLf & vbCrLf & _
    "No live API answered at" & vbCrLf & _
    "http://127.0.0.1:8001/health, :8000/health, :8002/health, or :5173/app/." & vbCrLf & vbCrLf & _
    "If Cursor shows a port-forward warning, open the Ports panel and unforward 8000 and 8001." & vbCrLf & _
    "Then click this shortcut again.", _
    vbCritical, "Arene Docking (${title})"
  WScript.Quit 1
End If
env("DOCKING_PRO_DESKTOP_SERVER_URL") = attachUrl
env("DOCKING_PRO_REACT_URL") = attachUrl
' The native shell receives the healthy URL through the process environment.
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

Function NewestUiUrl()
  Dim picked
  ' Windows probes are enough when a server is already up. Do not start WSL on that path.
  NewestUiUrl = LocalHealthyUi()
  If NewestUiUrl <> "" Then Exit Function
  picked = PickNewestViaWsl()
  If picked <> "" Then NewestUiUrl = picked
End Function

Function LocalHealthyUi()
  Dim current, stamped, chosen
  LocalHealthyUi = ""
  current = CurrentBundleId()
  stamped = ReadStampedUi()
  ' Prefer a URL whose /app HTML contains the current bundle, then :8001,
  ' :5173, the stamped URL, :8000, and :8002.
  If current <> "" Then
    chosen = ServingBundle("http://127.0.0.1:8001/app", "http://127.0.0.1:8001/health", current)
    If chosen <> "" Then
      LocalHealthyUi = chosen
      Exit Function
    End If
    chosen = ServingBundle("http://127.0.0.1:5173/app/", "http://127.0.0.1:5173/app/", current)
    If chosen <> "" Then
      LocalHealthyUi = chosen
      Exit Function
    End If
    If stamped <> "" Then
      chosen = ServingBundle(stamped, HealthUrlFor(stamped), current)
      If chosen <> "" Then
        LocalHealthyUi = chosen
        Exit Function
      End If
    End If
    chosen = ServingBundle("http://127.0.0.1:8000/app", "http://127.0.0.1:8000/health", current)
    If chosen <> "" Then
      LocalHealthyUi = chosen
      Exit Function
    End If
    chosen = ServingBundle("http://127.0.0.1:8002/app", "http://127.0.0.1:8002/health", current)
    If chosen <> "" Then
      LocalHealthyUi = chosen
      Exit Function
    End If
  End If
  ' Bundle hash is optional. Any healthy server opens the window.
  If HealthOk("http://127.0.0.1:8001/health") Then
    LocalHealthyUi = "http://127.0.0.1:8001/app"
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:5173/app/") Then
    LocalHealthyUi = "http://127.0.0.1:5173/app/"
    Exit Function
  End If
  If stamped <> "" Then
    If HealthOk(HealthUrlFor(stamped)) Then
      LocalHealthyUi = stamped
      Exit Function
    End If
  End If
  If HealthOk("http://127.0.0.1:8000/health") Then
    LocalHealthyUi = "http://127.0.0.1:8000/app"
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:8000/app") Then
    LocalHealthyUi = "http://127.0.0.1:8000/app"
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:8002/health") Then
    LocalHealthyUi = "http://127.0.0.1:8002/app"
    Exit Function
  End If
End Function

Function ServingBundle(appUrl, healthUrl, bundleId)
  Dim body, page
  ServingBundle = ""
  If bundleId = "" Or healthUrl = "" Then Exit Function
  If Not HealthOk(healthUrl) Then Exit Function
  page = appUrl
  If Right(page, 1) <> "/" Then page = page & "/"
  body = HttpGet(page)
  If InStr(1, body, bundleId, vbTextCompare) > 0 Then ServingBundle = appUrl
End Function

Function PickNewestViaWsl()
  Dim cmd, proc, waited, line
  PickNewestViaWsl = ""
  If devRootLinux = "" Then Exit Function
  cmd = "wsl.exe -d " & wslDistro & " --cd " & Quote(devRootLinux) & " -e bash -lc " & _
        Quote("PYTHONPATH=src ./.venv/bin/python -m docking_pro.desktop_launch pick 2>/dev/null")
  On Error Resume Next
  Set proc = sh.Exec(cmd)
  If Err.Number <> 0 Then
    On Error GoTo 0
    Exit Function
  End If
  On Error GoTo 0
  ' 80 * 100ms = 8s. Count sleeps so wsl.exe cannot block the click.
  waited = 0
  Do While proc.Status = 0
    If waited >= 80 Then Exit Do
    WScript.Sleep 100
    waited = waited + 1
  Loop
  If proc.Status = 0 Then
    On Error Resume Next
    proc.Terminate
    On Error GoTo 0
    Exit Function
  End If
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
  path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\active-ui.txt"
  If Not fso.FileExists(path) Then
    path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-url.txt"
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
  If raw = "" Then
    HealthUrlFor = ""
    Exit Function
  End If
  If Right(raw, 1) = "/" Then raw = Left(raw, Len(raw) - 1)
  If InStr(1, raw, ":5173", vbTextCompare) > 0 Then
    If Right(raw, 4) = "/app" Then
      HealthUrlFor = raw & "/"
    Else
      HealthUrlFor = raw & "/app/"
    End If
    Exit Function
  End If
  If Right(raw, 4) = "/app" Then
    HealthUrlFor = Left(raw, Len(raw) - 4) & "/health"
  Else
    HealthUrlFor = raw & "/health"
  End If
End Function

Function CreateHttp()
  Dim http
  On Error Resume Next
  Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  If Err.Number <> 0 Or http Is Nothing Then
    Err.Clear
    Set http = CreateObject("MSXML2.XMLHTTP")
  Else
    http.setTimeouts 2000, 2000, 2000, 2000
    http.setProxy 1
  End If
  On Error GoTo 0
  Set CreateHttp = http
End Function

Function HealthOk(healthUrl)
  ' True only when the server is THIS install's Arene Docking API: its /health
  ' must report app=arene-docking and the id in this repo's config\install-id.
  ' A foreign or stale server (another folder, a /tmp test server) never counts.
  Dim body, iid
  HealthOk = False
  If healthUrl = "" Then Exit Function
  iid = LocalInstallId()
  If iid = "" Then Exit Function
  body = HttpGet(IdentityUrl(healthUrl))
  If InStr(1, body, """app"":""arene-docking""", vbBinaryCompare) = 0 Then Exit Function
  If InStr(1, body, """install_id"":""" & iid & """", vbTextCompare) = 0 Then Exit Function
  HealthOk = True
End Function

Function LocalInstallId()
  Dim path, raw
  LocalInstallId = ""
  If devRoot <> "" Then
    path = devRoot & "\config\install-id"
  Else
    path = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\repo\config\install-id"
  End If
  If Not fso.FileExists(path) Then Exit Function
  raw = ReadAllText(path)
  LocalInstallId = Trim(Replace(Replace(raw, vbCr, ""), vbLf, ""))
End Function

Function IdentityUrl(url)
  ' scheme://host:port/health (Vite on :5173 proxies /health to its API).
  Dim p, rest, slash
  IdentityUrl = ""
  p = InStr(1, url, "://")
  If p < 1 Then Exit Function
  rest = Mid(url, p + 3)
  slash = InStr(rest, "/")
  If slash > 0 Then rest = Left(rest, slash - 1)
  IdentityUrl = Left(url, p + 2) & rest & "/health"
End Function

Function ForeignServers()
  ' Ports that answer but are not this install, for a clear message.
  Dim ports, i, u, body, why, found
  found = ""
  ports = Array("8001", "5173", "8000", "8002")
  For i = 0 To UBound(ports)
    u = "http://127.0.0.1:" & ports(i) & "/health"
    body = HttpGet(u)
    If body <> "" And Not HealthOk(u) Then
      If InStr(1, body, """app"":""arene-docking""", vbBinaryCompare) > 0 Then
        why = "an Arene Docking server from a different install, folder or test run"
      ElseIf InStr(1, body, """status"":""ok""", vbBinaryCompare) > 0 Then
        why = "an older Arene Docking server that does not report its install id"
      Else
        why = "a program that is not Arene Docking"
      End If
      found = found & "  127.0.0.1:" & ports(i) & "  -  " & why & vbCrLf
    End If
  Next
  ForeignServers = found
End Function

Function HttpGet(url)
  Dim http
  HttpGet = ""
  On Error Resume Next
  Set http = CreateHttp()
  http.Open "GET", url, False
  http.setRequestHeader "Cache-Control", "no-cache"
  http.Send
  If Err.Number = 0 And http.Status >= 200 And http.Status < 500 Then
    HttpGet = CStr(http.responseText)
  End If
  On Error GoTo 0
End Function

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

  cp -f "${ROOT}/start-desktop-${tier}-dev.vbs" "${DESKTOP_DIR}/start-desktop-${tier}-dev.vbs"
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

The desktop shell (Tauri) loads the **React** UI at \`http://127.0.0.1:8000/app\`
when \`DOCKING_PRO_UI=react\` (default for tier launchers). License keys, Google/SSO,
and tier features stay on the Docker backend — unchanged.

## Bundled shell pages

\`ui/\` is the Tauri \`frontendDist\`: the static splash (\`index.html\`), Settings
window (\`settings.html\`) and quit prompt (\`quit.html\`) that get compiled into
the binary. There is no bundler and no generated \`dist/\` — the files in \`ui/\`
*are* the bundle, so \`cargo build\` and \`npm run tauri build\` work from a clean
clone with no staging step. Their colours and fonts come from \`ui/tokens.css\`,
which \`scripts/apply-design.py\` generates from \`design/tokens.json\`.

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
  write_tier_shell_launcher "${tier}"
  write_tier_browser_shell_launcher "${tier}"
  write_tier_bat_launcher "${tier}"
  write_tier_vbs_launcher "${tier}"
done
write_desktop_redirects

# Legacy single shortcut still works — points to whatever tier is in .env
if [[ ! -f "${ROOT}/start-desktop-dev.sh" ]]; then
  echo "warning: start-desktop-dev.sh missing" >&2
fi

info "Created launchers: start-desktop-{academic,pro,enterprise}.{sh,bat,vbs}"
info "Bin shortcuts: bin/Arene Docking (Academic|Pro|Enterprise).sh"
