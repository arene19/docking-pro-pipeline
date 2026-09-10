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
    MsgBox "Docker is not installed (or not on PATH)." & vbCrLf & vbCrLf & _
           "Install Docker Desktop, wait until it says Running," & vbCrLf & _
           "restart Windows, then try again.", vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "DISK_FULL", vbTextCompare) > 0 Then
    MsgBox "The system drive has less than 5 GB free." & vbCrLf & vbCrLf & _
           "Docker stores its disk image there. Free space, then try again." & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "PORT_8000_IN_USE", vbTextCompare) > 0 Then
    MsgBox "Another program is already using port 8000." & vbCrLf & vbCrLf & _
           "Common fixes:" & vbCrLf & _
           "1. Close an old Arene Docking window." & vbCrLf & _
           "2. Close Jupyter or another lab tool on port 8000." & vbCrLf & _
           "3. Restart the PC if you are not sure what is using it." & vbCrLf & vbCrLf & _
           "Nothing was stopped automatically. See launch.log in:" & vbCrLf & root, _
           vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "SMARTSCREEN", vbTextCompare) > 0 Or _
         InStr(1, logText, "IMAGE_LOAD_FAILED", vbTextCompare) > 0 Then
    MsgBox "Windows may have blocked the first launch (SmartScreen)." & vbCrLf & vbCrLf & _
           "Right-click bin\Arene Docking.exe, choose Properties," & vbCrLf & _
           "tick Unblock, then open Arene Docking again." & vbCrLf & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "HEALTH_TIMEOUT", vbTextCompare) > 0 Or _
         InStr(1, logText, "COMPOSE_FAILED", vbTextCompare) > 0 Then
    MsgBox "Could not start the local app on port 8000." & vbCrLf & vbCrLf & _
           "Wait until Docker Desktop says Running, then try again." & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  ElseIf InStr(1, logText, "MISSING_EXE", vbTextCompare) > 0 Or _
         InStr(1, logText, "MISSING_IMAGE_TAR", vbTextCompare) > 0 Or _
         InStr(1, logText, "MISSING_COMPOSE", vbTextCompare) > 0 Or _
         InStr(1, logText, "IMAGE_TAG_MISMATCH", vbTextCompare) > 0 Then
    MsgBox "The Arene Docking installation looks incomplete." & vbCrLf & vbCrLf & _
           "Extract the full folder so open.bat sits next to docker-compose.customer.yml." & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  Else
    MsgBox "Arene Docking failed to start (exit " & rc & ")." & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
  End If
  WScript.Quit rc
End If
serverUrl = FirstHealthyUi()
If serverUrl = "" Then
  If fso.FileExists(exe) Then
    MsgBox "Arene Docking services started, but no healthy app URL was found." & vbCrLf & vbCrLf & _
           "See launch.log in:" & vbCrLf & root, vbCritical, "Arene Docking"
    WScript.Quit 1
  End If
  WScript.Quit 0
End If
If fso.FileExists(exe) Then
  AttachAndRun serverUrl
End If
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
  Dim linuxRoot, distro, cmd, proc, started, line, stampFile
  PickNewestViaWsl = ""
  stampFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-linux.txt"
  If Not fso.FileExists(stampFile) Then Exit Function
  linuxRoot = Trim(ReadAllText(stampFile))
  distro = "Ubuntu"
  stampFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root-distro.txt"
  If fso.FileExists(stampFile) Then distro = Trim(ReadAllText(stampFile))
  If linuxRoot = "" Then Exit Function
  cmd = "wsl.exe -d " & distro & " --cd " & Quote(linuxRoot) & " -e bash -lc " & _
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
  sh.Run Quote(exe), 0, False
End Sub

Function ReadAllText(path)
  Dim f
  Set f = fso.OpenTextFile(path, 1)
  ReadAllText = f.ReadAll()
  f.Close
End Function

Function Quote(s)
  Quote = """" & s & """"
End Function
