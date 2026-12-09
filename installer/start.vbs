' Startet Stimmwechsel ohne Konsolenfenster
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
Set env = sh.Environment("Process")
env("UV_PYTHON_INSTALL_DIR") = "C:\StimmwechselDaten\python"
env("UV_CACHE_DIR") = "C:\StimmwechselDaten\uvcache"
sh.CurrentDirectory = base
sh.Run """" & base & "\uv.exe"" run --python 3.12 --no-project --no-config --quiet --gui-script """ & base & "\app\bootstrap.py""", 0, False
