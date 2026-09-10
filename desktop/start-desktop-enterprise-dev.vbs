' Arene Docking - Enterprise (auto-generated)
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
    "  .\scripts\link-desktop-to-wsl.ps1", vbCritical, "Arene Docking (Enterprise)"
  WScript.Quit 1
End If

If devRootLinux <> "" And Not NewestUiIsReady() Then
  ' /health alone is not "UI ready". Rebuild React when /app is missing.
  wslCmd = "./scripts/switch-tier.sh enterprise --no-restart && ./scripts/ensure-live-ui.sh && ./scripts/ensure-react-dev.sh"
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
    vbCritical, "Arene Docking (Enterprise)"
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
