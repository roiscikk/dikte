Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = scriptDir & "\.venv\Scripts\pythonw.exe"
mainPy = scriptDir & "\main.py"
WshShell.Run """" & pythonw & """ """ & mainPy & """", 0, False
