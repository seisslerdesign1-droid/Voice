' Startet Stimmwechsel ohne sichtbares Konsolenfenster (Ausgabe geht in C:\StimmwechselDaten\logs\start.log)
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base
sh.Run "cmd /c """ & base & "\start.bat""", 0, False
