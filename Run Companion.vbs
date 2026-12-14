Option Explicit
Dim folder, shell, files, exe
Set files = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = files.GetParentFolderName(WScript.ScriptFullName)
exe = folder & "\dist\SC2Companion\SC2Companion.exe"
If files.FileExists(exe) Then
  shell.Run Chr(34) & exe & Chr(34), 1, False
ElseIf files.FileExists(folder & "\.venv\Scripts\pythonw.exe") Then
  shell.Run Chr(34) & folder & "\.venv\Scripts\pythonw.exe" & Chr(34) & " " & Chr(34) & folder & "\launch.pyw" & Chr(34), 1, False
Else
  MsgBox "Build the portable application or run uv sync --locked first."
End If
