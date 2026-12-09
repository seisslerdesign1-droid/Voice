"""Startprogramm: richtet beim ersten Start alles ein (AMD-ROCm, PyTorch, Applio) und startet danach die App.

Laeuft mit dem von uv bereitgestellten Python 3.12, nur Standardbibliothek.
"""
import ctypes
import json
import queue
import shutil
import subprocess
import sys
import threading
import traceback
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tkinter as tk  # noqa: E402
from tkinter import messagebox, ttk  # noqa: E402

import common  # noqa: E402
from common import (APP_DIR, APPLIO, APPLIO_SHA, BIN, CONFIG, DATA, ENV, LOGS, STATE, VENV_PY,  # noqa: E402
                    VENV_PYW, StepFailed, cancel_all, ffmpeg_exe, load_json, log, reset_cancel, run,
                    save_json, tool_env)

ROCM = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"
SDK_URLS = [ROCM + "rocm_sdk_core-7.2.1-py3-none-win_amd64.whl",
            ROCM + "rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl",
            ROCM + "rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl",
            ROCM + "rocm-7.2.1.tar.gz"]
TORCH_URLS = [ROCM + "torch-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl",
              ROCM + "torchaudio-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl",
              ROCM + "torchvision-0.24.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl"]
FFMPEG_ZIP = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
UV = APP_DIR.parent / "uv.exe"

STEPS = [
    ("gpu", "Grafikkarte pruefen"),
    ("venv", "Python-Umgebung anlegen"),
    ("rocm", "AMD-ROCm installieren (gross, dauert etwas)"),
    ("torch", "PyTorch fuer AMD installieren (gross)"),
    ("libs", "Weitere Programmteile installieren"),
    ("applio", "Stimm-Engine (Applio) laden"),
    ("models", "Sprachmodelle laden"),
    ("ffmpeg", "Audio-Werkzeug (ffmpeg) pruefen"),
    ("test", "Grafikkarte testen"),
]


def download(url: str, dest: Path, on_line):
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Stimmwechsel"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        last = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if done - last > 20 * (1 << 20):
                last = done
                on_line(f"  {done // (1 << 20)} MB" + (f" von {total // (1 << 20)} MB" if total else ""))


def do_step(key: str, on_line):
    state = load_json(STATE)
    py = str(VENV_PY)
    if key == "gpu":
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion | ConvertTo-Json"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL,
                             creationflags=common.CREATE_NO_WINDOW).stdout
        on_line("Gefundene Grafikkarten: " + " ".join(out.split()))
        names = out.lower()
        state["has_amd"] = "radeon" in names or "amd" in names
        if not state["has_amd"]:
            on_line("Hinweis: Keine AMD-Radeon-Karte gefunden. Das Programm braucht eine AMD Radeon RX 7000/9000.")
    elif key == "venv":
        if not VENV_PY.exists():
            if ENV.exists():
                shutil.rmtree(ENV, ignore_errors=True)
            run("Umgebung", [UV, "venv", "--seed", "--python", "3.12", ENV], on_line=on_line)
    elif key == "rocm":
        run("ROCm", [py, "-m", "pip", "install", "--no-cache-dir", *SDK_URLS], on_line=on_line)
    elif key == "torch":
        run("PyTorch", [py, "-m", "pip", "install", "--no-cache-dir", *TORCH_URLS], on_line=on_line)
    elif key == "libs":
        run("Programmteile", [UV, "pip", "install", "--python", py, "-c", APP_DIR / "constraints-rocm.txt",
                              "-r", APP_DIR / "requirements-applio.txt"], on_line=on_line)
    elif key == "applio":
        if not (APPLIO / "core.py").exists():
            zp = DATA / "tmp" / "applio.zip"
            on_line("Lade Applio ...")
            download(f"https://github.com/IAHispano/Applio/archive/{APPLIO_SHA}.zip", zp, on_line)
            tmp = DATA / "tmp" / "applio_x"
            shutil.rmtree(tmp, ignore_errors=True)
            with zipfile.ZipFile(zp) as z:
                z.extractall(tmp)
            inner = next(tmp.iterdir())
            APPLIO.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(APPLIO, ignore_errors=True)
            shutil.move(str(inner), str(APPLIO))
            shutil.rmtree(tmp, ignore_errors=True)
            zp.unlink(missing_ok=True)
    elif key == "models":
        run("Sprachmodelle", [py, "core.py", "prerequisites", "--pretraineds-hifigan", "--models"],
            cwd=APPLIO, on_line=on_line)
    elif key == "ffmpeg":
        if ffmpeg_exe() == "ffmpeg" and not shutil.which("ffmpeg"):
            on_line("Lade ffmpeg ...")
            zp = DATA / "tmp" / "ffmpeg.zip"
            download(FFMPEG_ZIP, zp, on_line)
            BIN.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zp) as z:
                for n in z.namelist():
                    if n.endswith(("/ffmpeg.exe", "/ffprobe.exe")):
                        (BIN / Path(n).name).write_bytes(z.read(n))
            zp.unlink(missing_ok=True)
        if ffmpeg_exe() == "ffmpeg" and not shutil.which("ffmpeg"):
            raise StepFailed("ffmpeg konnte nicht eingerichtet werden.")
    elif key == "test":
        out = run("GPU-Test", [py, APP_DIR / "check_gpu.py"], on_line=on_line)
        res = {}
        for line in out.splitlines():
            if line.startswith("RESULT:"):
                res = json.loads(line[7:])
        state["gpu_result"] = res
        cfg = load_json(CONFIG)
        if res.get("ok"):
            cfg["gpu"] = str(res.get("best", 0))
            cfg["gpu_name"] = next((d["name"] for d in res["devices"] if d["index"] == res.get("best", 0)), "")
            on_line(f"Grafikkarte bereit: {cfg['gpu_name']}")
        else:
            cfg["gpu"] = None
            on_line("WARNUNG: PyTorch kann die Grafikkarte nicht nutzen. " + str(res.get("error", "")))
        save_json(CONFIG, cfg)
    state.setdefault("done", [])
    if key not in state["done"]:
        state["done"].append(key)
    save_json(STATE, state)


def launch_app():
    env = tool_env()
    subprocess.Popen([str(VENV_PYW), str(APP_DIR / "app.py")], cwd=str(APP_DIR), env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=common.CREATE_NO_WINDOW | 0x00000008)


class Setup(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Stimmwechsel - Ersteinrichtung")
        self.geometry("760x560")
        self.q: "queue.Queue" = queue.Queue()
        self.worker = None
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Stimmwechsel wird eingerichtet", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(f, justify="left", wraplength=720, text=(
            "Das passiert nur beim allerersten Start. Es werden mehrere Gigabyte aus dem Internet geladen "
            "(AMD-ROCm, PyTorch, Stimm-Engine). Plane 20 bis 60 Minuten und etwa 20 GB freien Platz auf "
            "Laufwerk C: ein. Du kannst den PC in der Zeit normal weiter nutzen.")).pack(anchor="w", pady=(4, 10))
        self.step_lbl = ttk.Label(f, text="", font=("Segoe UI", 11, "bold"))
        self.step_lbl.pack(anchor="w")
        self.bar = ttk.Progressbar(f, maximum=len(STEPS))
        self.bar.pack(fill="x", pady=6)
        self.text = tk.Text(f, height=18, wrap="word", state="disabled", font=("Consolas", 9))
        self.text.pack(fill="both", expand=True)
        btns = ttk.Frame(f)
        btns.pack(fill="x", pady=(8, 0))
        self.retry = ttk.Button(btns, text="Erneut versuchen", command=self.start, state="disabled")
        self.retry.pack(side="left")
        ttk.Button(btns, text="Protokoll oeffnen", command=lambda: common.open_in_explorer(LOGS)).pack(side="left", padx=6)
        ttk.Button(btns, text="Abbrechen", command=self.on_close).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.poll)
        self.start()

    def put(self, kind, payload=None):
        self.q.put((kind, payload))

    def poll(self):
        try:
            while True:
                kind, p = self.q.get_nowait()
                if kind == "line":
                    self.text.configure(state="normal")
                    self.text.insert("end", p + "\n")
                    self.text.see("end")
                    self.text.configure(state="disabled")
                elif kind == "step":
                    self.step_lbl.configure(text=p[0])
                    self.bar["value"] = p[1]
                elif kind == "fail":
                    self.retry.configure(state="normal")
                    messagebox.showerror("Einrichtung unterbrochen", p)
                elif kind == "done":
                    self.destroy()
                    launch_app()
                    return
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        reset_cancel()
        self.retry.configure(state="disabled")
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()

    def work(self):
        try:
            common.ensure_dirs()
            done = load_json(STATE).get("done", [])
            for i, (key, label) in enumerate(STEPS):
                self.put("step", (f"Schritt {i + 1} von {len(STEPS)}: {label}", i))
                if key in done and key != "test":
                    self.put("line", f"{label}: schon erledigt")
                    continue
                self.put("line", f"== {label} ==")
                do_step(key, lambda s: self.put("line", s))
            state = load_json(STATE)
            state["ready"] = True
            save_json(STATE, state)
            self.put("step", ("Fertig", len(STEPS)))
            cfg = load_json(CONFIG)
            if not cfg.get("gpu"):
                self.put("line", "Hinweis: Ohne erkannte Grafikkarte ist Training nicht moeglich.")
            self.put("done")
        except StepFailed as e:
            self.put("fail", self.explain(str(e)))
        except Exception as e:  # noqa: BLE001
            log(traceback.format_exc())
            self.put("fail", self.explain(f"{e}"))

    @staticmethod
    def explain(msg: str) -> str:
        hint = ""
        low = msg.lower()
        if "no space" in low or "1455" in low or "speicherplatz" in low:
            hint = "Es ist zu wenig Platz oder Arbeitsspeicher frei. Mach Platz auf C: frei und versuche es erneut.\n\n"
        elif "connection" in low or "urlopen" in low or "timed out" in low or "resolve" in low:
            hint = "Die Internetverbindung war unterbrochen. Pruefe das Netz und klicke auf 'Erneut versuchen'.\n\n"
        return hint + msg[-1500:] + "\n\nKlicke auf 'Erneut versuchen'. Schon erledigte Schritte werden uebersprungen."

    def on_close(self):
        if messagebox.askyesno("Abbrechen", "Einrichtung wirklich abbrechen? Beim naechsten Start geht es weiter."):
            cancel_all()
            self.destroy()


def main():
    common.ensure_dirs()
    st = load_json(STATE)
    if st.get("ready") and VENV_PYW.exists() and (APPLIO / "core.py").exists():
        launch_app()
        return
    Setup().mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
        try:
            ctypes.windll.user32.MessageBoxW(0, "Stimmwechsel konnte nicht starten. Details:\n" + str(LOGS / "app.log"),
                                             "Stimmwechsel", 0x10)
        except Exception:  # noqa: BLE001
            pass
