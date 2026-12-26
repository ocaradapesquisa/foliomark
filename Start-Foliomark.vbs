Option Explicit
Dim shell, fso, base, py, target, localPy, markerPy
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
target = fso.BuildPath(base, "launch.pyw")
localPy = fso.BuildPath(base, ".venv\Scripts\pythonw.exe")
markerPy = "C:\Marker\.venv\Scripts\pythonw.exe"
shell.CurrentDirectory = base
If fso.FileExists(localPy) Then
  py = """" & localPy & """"
ElseIf fso.FileExists(markerPy) Then
  py = """" & markerPy & """"
Else
  py = "pyw -3"
End If
On Error Resume Next
shell.Run py & " """ & target & """", 1, False
If Err.Number <> 0 Then
  MsgBox "Unable to start Foliomark. Install Python or check the Marker virtual environment." & vbCrLf & Err.Description, vbOKOnly + vbExclamation, "Foliomark"
End If
