"""Gemeinsame Pfade und Hilfsfunktionen fuer Stimmwechsel (nur Standardbibliothek)."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA = Path(r"C:\StimmwechselDaten")
ENV = DATA / "env"
VENV_PY = ENV / "Scripts" / "python.exe"
VENV_PYW = ENV / "Scripts" / "pythonw.exe"
APPLIO = DATA / "vendor" / "Applio"
VOICES = DATA / "models" / "voices"
DATASETS = DATA / "datasets"
TMP = DATA / "tmp"
LOGS = DATA / "logs"
BIN = DATA / "bin"
STATE = DATA / "state.json"
CONFIG = DATA / "config.json"
OUT_DIR = Path.home() / "Documents" / "Stimmwechsel" / "Ausgabe"

# Applio-Stand, mit dem die AMD-Windows-Kombination nachweislich funktioniert
APPLIO_SHA = "59c113106c0dfff647324ab1a80c286f17b51929"

CREATE_NO_WINDOW = 0x08000000


def ensure_dirs():
    for d in (DATA, VOICES, DATASETS, TMP, LOGS, BIN, OUT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def log(msg: str):
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "app.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except OSError:
        pass


def load_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if default is None else default


def save_json(path: Path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def tool_env() -> dict:
    """Umgebung fuer alle Unterprozesse (ffmpeg im Pfad, ROCm-Einstellungen)."""
    env = dict(os.environ)
    extra = [str(APPLIO), str(BIN), str(ENV / "Scripts")]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["MIOPEN_FIND_MODE"] = "FAST"
    env["UV_PYTHON_INSTALL_DIR"] = str(DATA / "python")
    env["UV_CACHE_DIR"] = str(DATA / "uvcache")
    return env


def ffmpeg_exe(name="ffmpeg") -> str:
    for d in (APPLIO, BIN):
        p = d / f"{name}.exe"
        if p.exists():
            return str(p)
    return name


class StepFailed(RuntimeError):
    pass


_running: list = []
_cancelled = threading.Event()


def reset_cancel():
    _cancelled.clear()


def cancel_all():
    """Bricht alle laufenden Unterprozesse samt Kindprozessen ab."""
    _cancelled.set()
    for proc in list(_running):
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        except OSError:
            pass


def run(step: str, cmd, cwd=None, on_line=None, env=None) -> str:
    """Startet einen Unterprozess, gibt Zeilen laufend weiter, wirft StepFailed bei Fehler."""
    if _cancelled.is_set():
        raise StepFailed("Abgebrochen")
    cmd = [str(c) for c in cmd]
    log(f"[{step}] {' '.join(cmd)}")
    proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, env=env or tool_env(),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
    _running.append(proc)
    lines = []
    try:
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            lines.append(line)
            if len(lines) > 400:
                del lines[:200]
            if on_line:
                on_line(line)
        proc.wait()
    finally:
        if proc in _running:
            _running.remove(proc)
    tail = "\n".join(lines[-25:])
    log(f"[{step}] Ende, Code {proc.returncode}\n{tail}")
    if _cancelled.is_set():
        raise StepFailed("Abgebrochen")
    if proc.returncode != 0:
        raise StepFailed(f"{step} ist fehlgeschlagen (Code {proc.returncode}).\n\n{tail}")
    return "\n".join(lines)


def prevent_sleep(on: bool):
    """Haelt den PC waehrend langer Aufgaben wach (gilt fuer den aufrufenden Thread)."""
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED if on else ES_CONTINUOUS)
    except Exception:
        pass


def open_in_explorer(path: Path):
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        log(f"Explorer: {e}")
