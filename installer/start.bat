@echo off
set UV_PYTHON_INSTALL_DIR=C:\StimmwechselDaten\python
set UV_CACHE_DIR=C:\StimmwechselDaten\uvcache
if not exist C:\StimmwechselDaten\logs mkdir C:\StimmwechselDaten\logs
cd /d "%~dp0"
"%~dp0uv.exe" run --python 3.12 --no-project --no-config "%~dp0app\bootstrap.py" > C:\StimmwechselDaten\logs\start.log 2>&1
if errorlevel 1 (
  echo Fehler beim Start. Siehe C:\StimmwechselDaten\logs\start.log >> C:\StimmwechselDaten\logs\start.log
  mshta "javascript:alert('Stimmwechsel konnte nicht starten. Details: C:\\StimmwechselDaten\\logs\\start.log');close()"
)
