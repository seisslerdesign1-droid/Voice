"""Stimmwechsel - Hauptprogramm: Stimme umwandeln, Stimmen klonen (trainieren), Stimmen verwalten."""
import datetime
import math
import os
import queue
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tkinter as tk  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

import common  # noqa: E402
from common import (APP_DIR, APPLIO, CONFIG, DATASETS, LOGS, OUT_DIR, TMP, VENV_PY, VOICES, StepFailed,  # noqa: E402
                    cancel_all, ffmpeg_exe, load_json, log, open_in_explorer, prevent_sleep, reset_cancel,
                    run, save_json)

AUDIO_EXT = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma", ".mp4", ".mkv", ".webm")
SAMPLE_RATE = 40000
EPOCH_LINE = re.compile(r"epoch=(\d+) \| step=(\d+)")
PRESETS = {
    "Schnelltest (30 Epochen, schnell)": (30, 30),
    "Normal (150 Epochen, empfohlen)": (150, 50),
    "Beste Qualität (300 Epochen, lange)": (300, 100),
}


# ---------------------------------------------------------------- Stimmen & Audio

def list_voices():
    out = []
    if VOICES.exists():
        for d in sorted(VOICES.iterdir()):
            if (d / "model.pth").exists():
                meta = load_json(d / "voice.json")
                idx = d / "model.index"
                out.append({"name": d.name, "dir": d, "pth": d / "model.pth",
                            "index": idx if idx.exists() else None, "median": meta.get("median_hz")})
    return out


def to_wav(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    run("Audio lesen", [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vn",
                        "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", dst])


def duration_of(path: Path) -> float:
    try:
        out = run("Dauer", [ffmpeg_exe("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", path])
        return float(out.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return 0.0


def median_pitch(wav: Path) -> float:
    out = run("Tonhöhe messen", [VENV_PY, APP_DIR / "median_pitch.py", wav])
    for line in out.splitlines():
        if line.startswith("MEDIAN:"):
            return float(line[7:])
    return 0.0


def auto_semitones(input_hz: float, voice_hz: float) -> int:
    return max(-24, min(24, round(12 * math.log2(voice_hz / input_hz))))


def convert(wav_in: Path, voice: dict, pitch: int, out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    run("Umwandlung", [VENV_PY, "core.py", "infer", "--input-path", wav_in.resolve(), "--output-path", out.resolve(),
                       "--pth-path", voice["pth"], "--index-path", voice["index"] or "", "--pitch", pitch,
                       "--index-rate", 0.75 if voice["index"] else 0, "--protect", 0.33,
                       "--f0-method", "rmvpe", "--export-format", "WAV"], cwd=APPLIO)


def fmt_time(sec: float) -> str:
    sec = int(max(0, sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------- Training

def train_voice(name, files, epochs, save_every, batch, on_stage, on_epoch):
    cfg = load_json(CONFIG)
    gpu = cfg.get("gpu")
    if gpu is None:
        raise StepFailed("Es wurde keine nutzbare AMD-Grafikkarte erkannt. Training ist ohne Grafikkarte nicht "
                         "sinnvoll. Aktualisiere den AMD-Treiber, starte den PC neu und starte Stimmwechsel erneut.")
    cores = str(max(2, min(8, os.cpu_count() or 4)))
    ds = DATASETS / name
    shutil.rmtree(ds, ignore_errors=True)
    on_stage("Aufnahmen vorbereiten")
    for i, f in enumerate(files):
        to_wav(Path(f), ds / f"teil_{i:03d}.wav")
    shutil.rmtree(APPLIO / "logs" / name, ignore_errors=True)

    on_stage("Aufnahmen aufbereiten")
    run("Preprocess", [VENV_PY, "core.py", "preprocess", "--model-name", name, "--dataset-path", ds.resolve(),
                       "--sample-rate", SAMPLE_RATE, "--cpu-cores", cores, "--normalization-mode", "pre"], cwd=APPLIO)
    on_stage("Stimmmerkmale auslesen")
    run("Extract", [VENV_PY, "core.py", "extract", "--model-name", name, "--f0-method", "rmvpe", "--gpu", gpu,
                    "--sample-rate", SAMPLE_RATE, "--embedder-model", "contentvec", "--cpu-cores", cores], cwd=APPLIO)
    on_stage("Suchindex erstellen")
    run("Index", [VENV_PY, "core.py", "index", "--model-name", name, "--index-algorithm", "Auto"], cwd=APPLIO)

    on_stage("Training läuft")
    # Wichtig: kein --save-every-weights (Standard ist an, das Flag würde es ausschalten)
    cmd = [VENV_PY, "core.py", "train", "--model-name", name, "--vocoder", "HiFi-GAN", "--total-epoch", epochs,
           "--save-every-epoch", save_every, "--save-only-latest", "--sample-rate", SAMPLE_RATE,
           "--batch-size", batch, "--gpu", gpu, "--pretrained", "--index-algorithm", "Auto"]

    def on_line(line):
        m = EPOCH_LINE.search(line)
        if m:
            on_epoch(int(m.group(1)), epochs)

    run("Training", cmd, cwd=APPLIO, on_line=on_line)
    on_stage("Stimme speichern")
    return export_models(name, epochs)


def export_models(name: str, total_epochs: int):
    import numpy as np

    logs = APPLIO / "logs" / name
    index = logs / f"{name}.index"
    arrays = [np.load(p) for p in (logs / "f0_voiced").glob("*.npy")]
    median = None
    if arrays:
        f0 = np.concatenate(arrays)
        if (f0 > 0).any():
            median = round(float(np.median(f0[f0 > 0])), 1)
    pat = re.compile(rf"{re.escape(name)}_(\d+)e_\d+s\.pth")
    weights = sorted((int(m.group(1)), p) for p in logs.glob("*.pth") if (m := pat.fullmatch(p.name)))
    if not weights:
        raise StepFailed(f"Es wurden keine Stimmdateien gefunden in {logs}")
    final = max(e for e, _ in weights)
    for epoch, pth in weights:
        folder = VOICES / (name if epoch == final else f"{name}-{epoch}e")
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pth, folder / "model.pth")
        if index.exists():
            shutil.copy2(index, folder / "model.index")
        save_json(folder / "voice.json", {"median_hz": median, "epochen": epoch, "einwilligung_bestaetigt": True,
                                           "erstellt": datetime.datetime.now().isoformat(timespec="seconds")})
    return name


# ---------------------------------------------------------------- Oberfläche

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Stimmwechsel")
        self.geometry("820x700")
        self.minsize(720, 620)
        self.q: "queue.Queue" = queue.Queue()
        self.busy = False
        self.src_path: Path | None = None
        self.result_path: Path | None = None
        self.rec_stream = None
        self.rec_frames = []
        self.rec_start = 0.0
        self.rec_peak = 0.0
        self.train_files: list[Path] = []
        self.train_durations: dict[Path, float] = {}

        st = ttk.Style(self)
        try:
            st.theme_use("vista")
        except tk.TclError:
            pass
        self.option_add("*Font", "{Segoe UI} 10")
        st.configure("Big.TButton", font=("Segoe UI", 12, "bold"), padding=10)
        st.configure("H.TLabel", font=("Segoe UI", 11, "bold"))

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.tab_conv = ttk.Frame(self.nb, padding=12)
        self.tab_train = ttk.Frame(self.nb, padding=12)
        self.tab_voices = ttk.Frame(self.nb, padding=12)
        self.nb.add(self.tab_conv, text="  Stimme umwandeln  ")
        self.nb.add(self.tab_train, text="  Stimme klonen  ")
        self.nb.add(self.tab_voices, text="  Meine Stimmen  ")
        self.build_conv()
        self.build_train()
        self.build_voices()
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.refresh_voices())

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        self.status = ttk.Label(bar, text="Bereit.")
        self.status.pack(side="left")
        ttk.Button(bar, text="Protokoll öffnen", command=lambda: open_in_explorer(LOGS)).pack(side="right")
        gpu = load_json(CONFIG).get("gpu_name")
        ttk.Label(bar, text=f"Grafikkarte: {gpu}" if gpu else "Keine Grafikkarte erkannt (Training nicht möglich)",
                  foreground="#555").pack(side="right", padx=12)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_voices()
        self.after(100, self.poll)

    # ---- Hilfen
    def ui(self, fn, *a):
        self.q.put((fn, a))

    def poll(self):
        try:
            while True:
                fn, a = self.q.get_nowait()
                fn(*a)
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def set_status(self, text):
        self.status.configure(text=text)

    def bg(self, job, done, busy_text):
        if self.busy:
            messagebox.showinfo("Bitte warten", "Es läuft gerade noch eine Aufgabe.")
            return
        self.busy = True
        self.set_status(busy_text)
        reset_cancel()

        def worker():
            prevent_sleep(True)
            try:
                res = job()
                self.ui(self.finish, done, res, None)
            except StepFailed as e:
                log(str(e))
                self.ui(self.finish, done, None, str(e))
            except Exception as e:  # noqa: BLE001
                log(traceback.format_exc())
                self.ui(self.finish, done, None, f"Unerwarteter Fehler: {e}")
            finally:
                prevent_sleep(False)

        threading.Thread(target=worker, daemon=True).start()

    def finish(self, done, res, err):
        self.busy = False
        self.set_status("Bereit.")
        done(res, err)

    def on_close(self):
        if self.busy and not messagebox.askyesno("Beenden", "Es läuft noch eine Aufgabe. Wirklich beenden und abbrechen?"):
            return
        cancel_all()
        self.destroy()

    def show_error(self, err):
        if err == "Abgebrochen":
            self.set_status("Abgebrochen.")
            return
        messagebox.showerror("Das hat nicht geklappt", err[-1800:] + "\n\nDetails stehen im Protokoll.")

    # ---- Tab 1: Umwandeln
    def build_conv(self):
        f = self.tab_conv
        ttk.Label(f, text="1. Deine Stimme", style="H.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=4)
        self.btn_rec = ttk.Button(row, text="● Aufnehmen", command=self.toggle_rec)
        self.btn_rec.pack(side="left")
        ttk.Button(row, text="Datei wählen …", command=self.pick_source).pack(side="left", padx=6)
        self.btn_play_src = ttk.Button(row, text="▶ Anhören", command=lambda: self.play(self.src_path))
        self.btn_play_src.pack(side="left")
        row2 = ttk.Frame(f)
        row2.pack(fill="x", pady=2)
        ttk.Label(row2, text="Mikrofon:").pack(side="left")
        self.mic_var = tk.StringVar()
        self.mic_box = ttk.Combobox(row2, textvariable=self.mic_var, state="readonly", width=55)
        self.mic_box.pack(side="left", padx=6)
        self.mics = self.load_mics()
        self.mic_box["values"] = [m[1] for m in self.mics]
        if self.mics:
            self.mic_box.current(0)
        self.rec_lbl = ttk.Label(f, text="Noch nichts ausgewählt.")
        self.rec_lbl.pack(anchor="w", pady=2)
        self.level = ttk.Progressbar(f, maximum=100)
        self.level.pack(fill="x", pady=2)

        ttk.Label(f, text="2. Zielstimme", style="H.TLabel").pack(anchor="w", pady=(14, 0))
        self.voice_var = tk.StringVar()
        self.voice_box = ttk.Combobox(f, textvariable=self.voice_var, state="readonly", width=50)
        self.voice_box.pack(anchor="w", pady=4)
        ttk.Label(f, foreground="#555", text="Noch keine Stimme? Im Reiter „Stimme klonen“ eine trainieren.").pack(anchor="w")

        ttk.Label(f, text="3. Tonhöhe", style="H.TLabel").pack(anchor="w", pady=(14, 0))
        self.pitch_mode = tk.StringVar(value="auto")
        ttk.Radiobutton(f, text="Automatisch (empfohlen)", variable=self.pitch_mode, value="auto").pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(anchor="w")
        ttk.Radiobutton(r, text="Selbst einstellen (Halbtöne, z. B. +12 = eine Oktave höher):",
                        variable=self.pitch_mode, value="manual").pack(side="left")
        self.pitch_spin = ttk.Spinbox(r, from_=-24, to=24, width=5)
        self.pitch_spin.set(0)
        self.pitch_spin.pack(side="left", padx=6)

        self.btn_convert = ttk.Button(f, text="Stimme umwandeln", style="Big.TButton", command=self.do_convert)
        self.btn_convert.pack(pady=(18, 6))
        self.conv_bar = ttk.Progressbar(f, mode="indeterminate")
        self.conv_bar.pack(fill="x")
        self.conv_lbl = ttk.Label(f, text="")
        self.conv_lbl.pack(anchor="w", pady=4)
        rr = ttk.Frame(f)
        rr.pack(anchor="w")
        self.btn_play_res = ttk.Button(rr, text="▶ Ergebnis anhören", command=lambda: self.play(self.result_path))
        self.btn_play_res.pack(side="left")
        ttk.Button(rr, text="■ Stopp", command=self.stop_play).pack(side="left", padx=6)
        ttk.Button(rr, text="Speichern unter …", command=self.save_result).pack(side="left")
        ttk.Button(rr, text="Ordner öffnen", command=lambda: open_in_explorer(OUT_DIR)).pack(side="left", padx=6)

    @staticmethod
    def load_mics():
        try:
            import sounddevice as sd
            devices = sd.query_devices()
            default_in = sd.default.device[0]
            api = devices[default_in]["hostapi"] if isinstance(default_in, int) and default_in >= 0 else None
            res = []
            for i, d in enumerate(devices):
                if d["max_input_channels"] > 0 and (api is None or d["hostapi"] == api):
                    res.append((i, d["name"]))
            # Standardgerät nach vorn
            res.sort(key=lambda m: m[0] != default_in)
            return res
        except Exception as e:  # noqa: BLE001
            log(f"Mikrofone: {e}")
            return []

    def toggle_rec(self):
        if self.rec_stream is None:
            self.start_rec()
        else:
            self.stop_rec()

    def start_rec(self):
        if self.busy:
            return
        try:
            import sounddevice as sd
            idx = self.mics[self.mic_box.current()][0] if self.mics else None
            self.rec_frames = []
            self.rec_peak = 0.0

            def cb(indata, frames, t, status):
                self.rec_frames.append(indata.copy())
                self.rec_peak = float(abs(indata).max())

            self.rec_stream = sd.InputStream(samplerate=44100, channels=1, dtype="float32", device=idx, callback=cb)
            self.rec_stream.start()
        except Exception as e:  # noqa: BLE001
            self.rec_stream = None
            log(f"Aufnahme: {e}")
            messagebox.showerror("Mikrofon", f"Das Mikrofon konnte nicht gestartet werden:\n{e}")
            return
        self.rec_start = time.time()
        self.btn_rec.configure(text="■ Aufnahme beenden")
        self.tick_rec()

    def tick_rec(self):
        if self.rec_stream is None:
            self.level["value"] = 0
            return
        self.rec_lbl.configure(text=f"Aufnahme läuft … {fmt_time(time.time() - self.rec_start)}")
        self.level["value"] = min(100, self.rec_peak * 140)
        self.after(100, self.tick_rec)

    def stop_rec(self):
        import numpy as np
        import soundfile as sf
        s, self.rec_stream = self.rec_stream, None
        try:
            s.stop()
            s.close()
        except Exception:  # noqa: BLE001
            pass
        self.btn_rec.configure(text="● Aufnehmen")
        if not self.rec_frames:
            self.rec_lbl.configure(text="Es wurde nichts aufgenommen.")
            return
        data = np.concatenate(self.rec_frames)
        TMP.mkdir(parents=True, exist_ok=True)
        p = TMP / f"aufnahme_{datetime.datetime.now():%Y%m%d_%H%M%S}.wav"
        sf.write(str(p), data, 44100, subtype="PCM_16")
        self.set_source(p, f"Aufnahme ({fmt_time(len(data) / 44100)})")

    def pick_source(self):
        p = filedialog.askopenfilename(title="Aufnahme wählen", filetypes=[("Audio", " ".join("*" + e for e in AUDIO_EXT)),
                                                                           ("Alle Dateien", "*.*")])
        if p:
            self.set_source(Path(p), Path(p).name)

    def set_source(self, path: Path, label: str):
        self.src_path = path
        self.rec_lbl.configure(text=f"Ausgewählt: {label}")

    def play(self, path):
        if not path or not Path(path).exists():
            messagebox.showinfo("Anhören", "Es gibt noch nichts zum Anhören.")
            return
        try:
            import sounddevice as sd
            import soundfile as sf
            data, sr = sf.read(str(path), dtype="float32")
            sd.stop()
            sd.play(data, sr)
        except Exception as e:  # noqa: BLE001
            log(f"Wiedergabe: {e}")
            messagebox.showerror("Anhören", f"Wiedergabe nicht möglich:\n{e}")

    def stop_play(self):
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    def save_result(self):
        if not self.result_path or not self.result_path.exists():
            messagebox.showinfo("Speichern", "Es gibt noch kein Ergebnis.")
            return
        p = filedialog.asksaveasfilename(defaultextension=".wav", initialfile=self.result_path.name,
                                         filetypes=[("WAV", "*.wav"), ("MP3", "*.mp3")])
        if not p:
            return
        if p.lower().endswith(".mp3"):
            try:
                run("MP3", [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", self.result_path,
                            "-b:a", "320k", p])
            except StepFailed as e:
                self.show_error(str(e))
        else:
            shutil.copy2(self.result_path, p)

    def do_convert(self):
        if self.rec_stream is not None:
            self.stop_rec()
        if not self.src_path or not Path(self.src_path).exists():
            messagebox.showinfo("Umwandeln", "Bitte zuerst etwas aufnehmen oder eine Datei wählen.")
            return
        name = self.voice_var.get()
        voice = next((v for v in list_voices() if v["name"] == name), None)
        if not voice:
            messagebox.showinfo("Umwandeln", "Bitte eine Zielstimme wählen. Noch keine? Trainiere im Reiter „Stimme klonen“ eine.")
            return
        mode = self.pitch_mode.get()
        try:
            manual = int(float(self.pitch_spin.get()))
        except ValueError:
            manual = 0
        src = Path(self.src_path)
        self.conv_bar.start(12)
        self.conv_lbl.configure(text="Wird umgewandelt … das kann ein paar Minuten dauern.")

        def job():
            wav = TMP / "eingabe.wav"
            to_wav(src, wav)
            if mode == "auto":
                if not voice["median"]:
                    raise StepFailed("Diese Stimme hat keine Tonhöhen-Angabe. Bitte die Tonhöhe selbst einstellen.")
                hz = median_pitch(wav)
                if hz <= 0:
                    raise StepFailed("In der Aufnahme wurde keine Stimme erkannt. Bitte lauter oder näher am Mikrofon aufnehmen.")
                pitch = auto_semitones(hz, voice["median"])
            else:
                pitch = manual
            out = OUT_DIR / f"{src.stem}_{voice['name']}_{datetime.datetime.now():%H%M%S}.wav"
            convert(wav, voice, pitch, out)
            return out, pitch

        def done(res, err):
            self.conv_bar.stop()
            if err:
                self.conv_lbl.configure(text="")
                self.show_error(err)
                return
            self.result_path, pitch = res
            self.conv_lbl.configure(text=f"Fertig! (Tonhöhe {pitch:+d} Halbtöne) Gespeichert in: {self.result_path}")
            self.play(self.result_path)

        self.bg(job, done, "Stimme wird umgewandelt …")

    # ---- Tab 2: Klonen
    def build_train(self):
        f = self.tab_train
        ttk.Label(f, text="1. Name der neuen Stimme", style="H.TLabel").pack(anchor="w")
        self.name_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.name_var, width=30).pack(anchor="w", pady=4)
        ttk.Label(f, foreground="#555", text="Nur Buchstaben, Zahlen, - und _ (z. B. Anna oder Frauenstimme-1)").pack(anchor="w")

        ttk.Label(f, text="2. Aufnahmen der Stimme (10 bis 30 Minuten, nur diese eine Person, ohne Musik)",
                  style="H.TLabel").pack(anchor="w", pady=(12, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=4)
        ttk.Button(row, text="Dateien hinzufügen …", command=self.add_files).pack(side="left")
        ttk.Button(row, text="Ordner hinzufügen …", command=self.add_folder).pack(side="left", padx=6)
        ttk.Button(row, text="Entfernen", command=self.remove_files).pack(side="left")
        self.file_list = tk.Listbox(f, height=6, selectmode="extended")
        self.file_list.pack(fill="x")
        self.total_lbl = ttk.Label(f, text="Noch keine Aufnahmen.")
        self.total_lbl.pack(anchor="w", pady=2)

        ttk.Label(f, text="3. Qualität", style="H.TLabel").pack(anchor="w", pady=(10, 0))
        self.preset_var = tk.StringVar(value="Normal (150 Epochen, empfohlen)")
        ttk.Combobox(f, textvariable=self.preset_var, values=list(PRESETS), state="readonly", width=40).pack(anchor="w", pady=4)

        self.consent = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, variable=self.consent, onvalue=True, offvalue=False,
                        text="Ich bestätige: Die Stimme ist meine eigene, oder die Person hat dem Klonen zugestimmt.").pack(anchor="w", pady=(10, 4))
        self.btn_train = ttk.Button(f, text="Training starten", style="Big.TButton", command=self.do_train)
        self.btn_train.pack(pady=8)
        self.train_bar = ttk.Progressbar(f, maximum=100)
        self.train_bar.pack(fill="x")
        self.train_lbl = ttk.Label(f, text="")
        self.train_lbl.pack(anchor="w", pady=4)
        ttk.Button(f, text="Training abbrechen", command=cancel_all).pack(anchor="w")
        ttk.Label(f, foreground="#555", wraplength=760, justify="left",
                  text="Das Training läuft komplett auf deinem PC und kann je nach Länge der Aufnahmen und Qualität "
                       "mehrere Stunden dauern. Der PC bleibt währenddessen wach. Das Fenster darf geöffnet bleiben.").pack(anchor="w", pady=6)

    def add_files(self):
        ps = filedialog.askopenfilenames(title="Aufnahmen wählen",
                                         filetypes=[("Audio", " ".join("*" + e for e in AUDIO_EXT)), ("Alle Dateien", "*.*")])
        self.add_paths([Path(p) for p in ps])

    def add_folder(self):
        d = filedialog.askdirectory(title="Ordner mit Aufnahmen wählen")
        if d:
            self.add_paths([p for p in sorted(Path(d).rglob("*")) if p.suffix.lower() in AUDIO_EXT])

    def add_paths(self, paths):
        new = [p for p in paths if p not in self.train_files]
        for p in new:
            self.train_files.append(p)
            self.file_list.insert("end", p.name)
        if new:
            threading.Thread(target=self.measure, args=(new,), daemon=True).start()
        self.update_total()

    def measure(self, paths):
        for p in paths:
            self.train_durations[p] = duration_of(p)
            self.ui(self.update_total)

    def remove_files(self):
        for i in reversed(self.file_list.curselection()):
            self.train_files.pop(i)
            self.file_list.delete(i)
        self.update_total()

    def update_total(self):
        total = sum(self.train_durations.get(p, 0) for p in self.train_files)
        n = len(self.train_files)
        if not n:
            self.total_lbl.configure(text="Noch keine Aufnahmen.", foreground="")
            return
        mins = total / 60
        if mins < 5:
            hint, col = "wenig – die Stimme wird nur mäßig echt (besser 10 bis 30 Minuten)", "#b45309"
        elif mins < 10:
            hint, col = "okay, mehr wäre besser", "#555"
        else:
            hint, col = "gut", "#15803d"
        self.total_lbl.configure(text=f"{n} Datei(en), zusammen {fmt_time(total)} Minuten – {hint}", foreground=col)

    def do_train(self):
        name = self.name_var.get().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
            messagebox.showinfo("Training", "Bitte einen Namen mit nur Buchstaben (ohne Umlaute), Zahlen, - und _ eingeben.")
            return
        if not self.train_files:
            messagebox.showinfo("Training", "Bitte zuerst Aufnahmen hinzufügen.")
            return
        if not self.consent.get():
            messagebox.showinfo("Training", "Bitte bestätige zuerst die Einwilligung (Haken setzen).")
            return
        if (VOICES / name).exists():
            messagebox.showinfo("Training", f"Es gibt schon eine Stimme „{name}“. Bitte einen anderen Namen wählen.")
            return
        epochs, save_every = PRESETS[self.preset_var.get()]
        files = list(self.train_files)
        t0 = {"t": time.time(), "stage": ""}
        self.train_bar["value"] = 0

        def on_stage(s):
            t0["stage"] = s
            t0["t"] = time.time()
            self.ui(self.train_lbl.configure, {"text": s + " …"})

        def on_epoch(ep, total):
            el = time.time() - t0["t"]
            eta = el / max(1, ep) * (total - ep)
            self.ui(self.set_prog, ep, total, eta)

        def job():
            for batch in (4, 2, 1):
                try:
                    return train_voice(name, files, epochs, save_every, batch, on_stage, on_epoch)
                except StepFailed as e:
                    if str(e).startswith("Abgebrochen") or "Grafikkarte" in str(e)[:200] or batch == 1:
                        raise
                    log(f"Training mit Batch {batch} fehlgeschlagen, versuche kleiner: {str(e)[-300:]}")
                    self.ui(self.train_lbl.configure, {"text": "Fehlgeschlagen – neuer Versuch mit weniger Speicherbedarf …"})
            return name

        def done(res, err):
            self.train_bar["value"] = 100 if not err else 0
            if err:
                self.train_lbl.configure(text="Training nicht abgeschlossen.")
                self.show_error(err)
                return
            self.train_lbl.configure(text=f"Fertig! Die Stimme „{res}“ ist jetzt unter „Stimme umwandeln“ wählbar.")
            self.refresh_voices()
            messagebox.showinfo("Fertig", f"Die Stimme „{res}“ ist fertig und kann jetzt benutzt werden.")

        self.bg(job, done, "Training läuft …")

    def set_prog(self, ep, total, eta):
        self.train_bar["value"] = ep / total * 100
        self.train_lbl.configure(text=f"Training: Epoche {ep} von {total} – noch etwa {fmt_time(eta)}")

    # ---- Tab 3: Stimmen
    def build_voices(self):
        f = self.tab_voices
        ttk.Label(f, text="Deine Stimmen", style="H.TLabel").pack(anchor="w")
        self.voice_list = tk.Listbox(f, height=14)
        self.voice_list.pack(fill="both", expand=True, pady=6)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Button(row, text="Löschen", command=self.delete_voice).pack(side="left")
        ttk.Button(row, text="Stimme importieren …", command=self.import_voice).pack(side="left", padx=6)
        ttk.Button(row, text="Ordner öffnen", command=lambda: open_in_explorer(VOICES)).pack(side="left")
        ttk.Label(f, foreground="#555", wraplength=760, justify="left",
                  text="Die Stimme ohne Zahl im Namen ist die fertig trainierte. Stimmen mit „-50e“ o. Ä. sind frühere "
                       "Zwischenstände; manchmal klingt einer davon natürlicher.").pack(anchor="w", pady=8)

    def refresh_voices(self):
        names = [v["name"] for v in list_voices()]
        self.voice_box["values"] = names
        if names and self.voice_var.get() not in names:
            finals = [n for n in names if not re.search(r"-\d+e$", n)]
            self.voice_var.set((finals or names)[0])
        self.voice_list.delete(0, "end")
        for n in names:
            self.voice_list.insert("end", n)

    def delete_voice(self):
        sel = self.voice_list.curselection()
        if not sel:
            return
        name = self.voice_list.get(sel[0])
        if messagebox.askyesno("Löschen", f"Stimme „{name}“ wirklich löschen?"):
            shutil.rmtree(VOICES / name, ignore_errors=True)
            self.refresh_voices()

    def import_voice(self):
        pth = filedialog.askopenfilename(title="Stimmdatei (.pth) wählen", filetypes=[("Stimmmodell", "*.pth")])
        if not pth:
            return
        pth = Path(pth)
        idx = pth.with_suffix(".index")
        if not idx.exists():
            cand = list(pth.parent.glob("*.index"))
            idx = cand[0] if len(cand) == 1 else None
        if not messagebox.askyesno("Einwilligung", "Hast du das Recht, diese Stimme zu nutzen (eigene Stimme oder Zustimmung der Person)?"):
            return
        name = re.sub(r"[^A-Za-z0-9_-]", "_", pth.stem)[:40]
        folder = VOICES / name
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pth, folder / "model.pth")
        if idx:
            shutil.copy2(idx, folder / "model.index")
        save_json(folder / "voice.json", {"median_hz": None, "importiert": True, "einwilligung_bestaetigt": True})
        self.refresh_voices()
        messagebox.showinfo("Importiert", f"Stimme „{name}“ wurde hinzugefügt. Hinweis: Bei importierten Stimmen musst du die Tonhöhe selbst einstellen.")


def main():
    common.ensure_dirs()
    try:
        App().mainloop()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, "Stimmwechsel hat einen Fehler. Siehe " + str(LOGS / "app.log"), "Stimmwechsel", 0x10)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
