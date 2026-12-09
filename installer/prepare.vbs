' Laedt Python 3.12 bereit (einmalig bei der Installation)
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
Set env = sh.Environment("Process")
env("UV_PYTHON_INSTALL_DIR") = "C:\StimmwechselDaten\python"
env("UV_CACHE_DIR") = "C:\StimmwechselDaten\uvcache"
sh.Run """" & base & "\uv.exe"" python install 3.12", 0, True
