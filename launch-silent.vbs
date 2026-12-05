Option Explicit
' Desktop shortcut: attach to the newest live API, never a leftover old port.
' Vite on :5173 is optional live-reload. Never block double-click on it.
Dim sh, fso, env, root, bat, exe, rc, logPath, logText, serverUrl
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Set env = sh.Environment("Process")
root = fso.GetParentFolderName(WScript.ScriptFullName)
bat = root & "\open.bat"
exe = root & "\bin\Arene Docking.exe"
logPath = root & "\launch.log"

If fso.FileExists(exe) Then
  serverUrl = FirstHealthyUi()
  If serverUrl <> "" Then
    AttachAndRun serverUrl
    WScript.Quit 0
  End If
End If

If Not fso.FileExists(bat) Then
  MsgBox "open.bat missing:" & vbCrLf & root, vbCritical, "Arene Docking"
  WScript.Quit 1
End If
sh.CurrentDirectory = root
env("ARENE_SILENT") = "1"
' Wait for open.bat so Docker/health finish before we exit; surface failures.
rc = sh.Run("cmd.exe /c """ & bat & """", 0, True)
If rc <> 0 Then
  logText = ""
  If fso.FileExists(logPath) Then
    On Error Resume Next
    logText = Trim(fso.OpenTextFile(logPath, 1).ReadAll)
    On Error GoTo 0
  End If
  If InStr(1, logText, "DOCKER_NOT_RUNNING", vbTextCompare) > 0 Then
    MsgBox "Docker Desktop did not become ready." & vbCrLf & vbCrLf & _
           "Open Docker Desktop from the Start menu, wait until it says Running," & vbCrLf & _
           "then open Arene Docking again.", _
           vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "DOCKER_MISSING", vbTextCompare) > 0 Then
    MsgBox "Docker is not installed (or not on PATH)." & vbCrLf & _
           "Install Docker Desktop, then try again.", vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "PORT_8000_IN_USE", vbTextCompare) > 0 Then
    MsgBox "Another container or program is already using port 8000." & vbCrLf & vbCrLf & _
           "Nothing was stopped automatically. See launch.log in:" & vbCrLf & root, _
           vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "HEALTH_TIMEOUT", vbTextCompare) > 0 Or _
         InStr(1, logText, "COMPOSE_FAILED", vbTextCompare) > 0 Then
    MsgBox "Could not start the local API on port 8000." & vbCrLf & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "MISSING_EXE", vbTextCompare) > 0 Or _
         InStr(1, logText, "MISSING_IMAGE_TAR", vbTextCompare) > 0 Or _
         InStr(1, logText, "MISSING_COMPOSE", vbTextCompare) > 0 Then
    MsgBox "The Arene Docking installation is incomplete." & vbCrLf & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "DISK_FULL", vbTextCompare) > 0 Then
    MsgBox "The system drive does not have enough free space for Docker." & vbCrLf & vbCrLf & _
           "Free at least 5 GB on the Windows system drive, then open Arene Docking again.", _
           vbCritical, "Arene Docking"
  Else
    MsgBox "Arene Docking failed to start (exit " & rc & ")." & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  End If
  WScript.Quit rc
End If
serverUrl = FirstHealthyUi()
If serverUrl = "" Then
  MsgBox "Arene Docking services started, but no healthy app URL was found." & vbCrLf & vbCrLf & _
         "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  WScript.Quit 1
End If
AttachAndRun serverUrl
WScript.Quit 0

Function FirstHealthyUi()
  Dim picked, stamped
  picked = PickNewestViaWsl()
  If picked <> "" Then
    FirstHealthyUi = picked
    Exit Function
  End If
  stamped = ReadStampedUi()
  If stamped <> "" And HealthOk(HealthUrlFor(stamped)) Then
    FirstHealthyUi = stamped
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:8001/health") Then
    FirstHealthyUi = "http://127.0.0.1:8001/app"
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:5173/app/") Then
    FirstHealthyUi = "http://127.0.0.1:5173/app/"
    Exit Function
  End If
  If HealthOk("http://127.0.0.1:8000/health") Or HealthOk("http://127.0.0.1:8000/app") Then
    FirstHealthyUi = "http://127.0.0.1:8000/app"
    Exit Function
  End If
  FirstHealthyUi = ""
End Function

Function PickNewestViaWsl()
  Dim linuxRoot, distro, cmd, proc, started, elapsed, tries, line, stampFile, pid
  PickNewestViaWsl = ""
  stampFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-linux.txt"
  ' Lab PCs do not have this stamp. Return before any Linux helper starts.
  If Not fso.FileExists(stampFile) Then Exit Function
  linuxRoot = ""
  On Error Resume Next
  linuxRoot = Trim(ReadAllText(stampFile))
  If Err.Number <> 0 Or linuxRoot = "" Then
    On Error GoTo 0
    Exit Function
  End If
  On Error GoTo 0
  distro = "Ubuntu"
  stampFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-distro.txt"
  If fso.FileExists(stampFile) Then
    On Error Resume Next
    distro = Trim(ReadAllText(stampFile))
    On Error GoTo 0
    If distro = "" Then distro = "Ubuntu"
  End If
  cmd = "wsl.exe -d " & distro & " --cd " & Quote(linuxRoot) & " -e bash -lc " & _
        Quote("PYTHONPATH=src ./.venv/bin/python -m docking_pro.desktop_launch pick")
  On Error Resume Next
  Set proc = sh.Exec(cmd)
  If Err.Number <> 0 Then
    On Error GoTo 0
    Exit Function
  End If
  On Error GoTo 0
  ' Give up after a few seconds. StdOut.ReadAll waits until the process
  ' exits, so a still-running wsl.exe is terminated below and not read.
  started = Timer
  tries = 0
  Do While proc.Status = 0
    tries = tries + 1
    elapsed = Timer - started
    If elapsed < 0 Then elapsed = elapsed + 86400
    If elapsed >= 5 Or tries > 50 Then Exit Do
    WScript.Sleep 100
  Loop
  If proc.Status = 0 Then
    On Error Resume Next
    pid = proc.ProcessID
    proc.Terminate
    If pid > 0 Then
      sh.Run "taskkill.exe /PID " & pid & " /T /F", 0, False
    End If
    On Error GoTo 0
    Exit Function
  End If
  On Error Resume Next
  line = ""
  line = Trim(proc.StdOut.ReadAll)
  On Error GoTo 0
  If InStr(1, line, "http://", vbTextCompare) = 1 Or InStr(1, line, "https://", vbTextCompare) = 1 Then
    PickNewestViaWsl = Split(line, vbCrLf)(0)
    PickNewestViaWsl = Trim(Split(PickNewestViaWsl, vbLf)(0))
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
  Set http = CreateObject("MSXML2.XMLHTTP")
  http.Open "GET", healthUrl, False
  http.setRequestHeader "Cache-Control", "no-cache"
  http.Send
  HealthOk = (Err.Number = 0 And http.Status >= 200 And http.Status < 500)
  On Error GoTo 0
End Function

Sub AttachAndRun(serverUrl)
  sh.CurrentDirectory = root
  env("DOCKING_PRO_ROOT") = root
  env("DOCKING_PRO_DESKTOP") = "1"
  env("DOCKING_PRO_DESKTOP_ATTACH_ONLY") = "1"
  env("DOCKING_PRO_DESKTOP_SERVER_URL") = serverUrl
  env("DOCKING_PRO_REACT_URL") = serverUrl
  env("DOCKING_PRO_UI") = "react"
  If Not fso.FileExists(exe) Then
    MsgBox "Arene Docking desktop app is missing:" & vbCrLf & exe & vbCrLf & vbCrLf & _
           "Reinstall or update this Arene Docking pack.", vbCritical, "Arene Docking"
    WScript.Quit 1
  End If
  UnblockDesktopExe
  If Not WebView2Installed() Then
    MsgBox "Install the WebView2 runtime from https://developer.microsoft.com/microsoft-edge/webview2/ and then open Arene Docking again.", _
           vbCritical, "Arene Docking"
    WScript.Quit 1
  End If
  sh.Run Quote(exe), 0, False
End Sub

Sub UnblockDesktopExe()
  Dim ps1
  ps1 = root & "\scripts\unblock-desktop-exe.ps1"
  If Not fso.FileExists(ps1) Then Exit Sub
  On Error Resume Next
  ' Same Unblock-File / Zone.Identifier removal as unblock-desktop-exe.ps1.
  sh.Run "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File " & _
    Quote(ps1) & " -ExePath " & Quote(exe), 0, True
  On Error GoTo 0
End Sub

Function WebView2Installed()
  Dim keys, i, j, ver, roots, leafs, path
  WebView2Installed = False
  keys = Array( _
    "HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv", _
    "HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv", _
    "HKCU\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv")
  On Error Resume Next
  For i = 0 To UBound(keys)
    Err.Clear
    ver = sh.RegRead(keys(i))
    If Err.Number = 0 Then
      ver = Trim(CStr(ver))
      If Len(ver) > 0 And ver <> "0.0.0.0" Then
        WebView2Installed = True
        Exit For
      End If
    End If
  Next
  On Error GoTo 0
  If WebView2Installed Then Exit Function
  roots = Array( _
    sh.ExpandEnvironmentStrings("%ProgramFiles%"), _
    sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%"))
  ' Evergreen setup creates Microsoft\EdgeWebView. Also accept EdgeWebView2.
  leafs = Array("EdgeWebView2", "EdgeWebView")
  For i = 0 To UBound(roots)
    path = roots(i)
    If Len(path) > 0 And InStr(path, "%") = 0 Then
      For j = 0 To UBound(leafs)
        If fso.FolderExists(path & "\Microsoft\" & leafs(j)) Then
          WebView2Installed = True
          Exit Function
        End If
      Next
    End If
  Next
End Function

Function ReadAllText(path)
  Dim f
  Set f = fso.OpenTextFile(path, 1)
  ReadAllText = f.ReadAll()
  f.Close
End Function

Function Quote(s)
  Quote = """" & s & """"
End Function
