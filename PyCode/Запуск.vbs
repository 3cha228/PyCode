Option Explicit

' Runs PyCode with pythonw.exe — no console window.
Dim fso, shell, folder, src, localAppData, pythonRoot, subFolder, candidate, pyw, cmd

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)
src = fso.BuildPath(folder, "editor.py")

' Look for pythonw.exe in the standard per-user Python installation (%LOCALAPPDATA%\Python\...).
pyw = ""
localAppData = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%")
pythonRoot = fso.BuildPath(localAppData, "Python")
If fso.FolderExists(pythonRoot) Then
    For Each subFolder In fso.GetFolder(pythonRoot).SubFolders
        candidate = fso.BuildPath(subFolder.Path, "pythonw.exe")
        If fso.FileExists(candidate) Then pyw = candidate
    Next
End If

' Fall back to whatever pythonw.exe is on PATH.
If pyw = "" Then pyw = "pythonw.exe"

cmd = """" & pyw & """ """ & src & """"
shell.Run cmd, 0, False
