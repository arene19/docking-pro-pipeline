' Silent dev launcher — no Command Prompt window (used by start-desktop-dev.bat).
Option Explicit

Dim sh, env, fso, devRootFile, devRoot, exe, appDataExe

Set sh = CreateObject("WScript.Shell")
Set env = sh.Environment("Process")
Set fso = CreateObject("Scripting.FileSystemObject")

env("DOCKING_PRO_DEV") = "1"
env("DOCKING_PRO_DESKTOP") = "1"

devRootFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\dev-root.txt"
If fso.FileExists(devRootFile) Then
  devRoot = Trim(ReadAllText(devRootFile))
Else
  MsgBox "WSL dev root not configured." & vbCrLf & vbCrLf & _
    "Run once from PowerShell:" & vbCrLf & _
    "  .\scripts\link-desktop-to-wsl.ps1", vbCritical, "Arene Docking"
  WScript.Quit 1
End If
env("DOCKING_PRO_ROOT") = devRoot

appDataExe = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\DockingProBuild\repo\bin\Arene Docking.exe"
exe = devRoot & "\bin\Arene Docking.exe"

' Prefer local AppData exe — avoids Windows security warning for \\wsl paths.
If fso.FileExists(appDataExe) Then
  sh.Run Quote(appDataExe), 1, False
ElseIf fso.FileExists(exe) Then
  sh.Run Quote(exe), 1, False
Else
  MsgBox "Arene Docking desktop app not found." & vbCrLf & vbCrLf & _
    "Build once: build-desktop-windows.bat", vbCritical, "Arene Docking"
End If

Function ReadAllText(path)
  Dim f
  Set f = fso.OpenTextFile(path, 1)
  ReadAllText = f.ReadAll()
  f.Close
End Function

Function Quote(s)
  Quote = """" & s & """"
End Function
