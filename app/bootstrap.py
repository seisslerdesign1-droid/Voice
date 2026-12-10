"""Startpunkt: faengt jeden Fehler beim Start ab und zeigt ihn an, statt still zu scheitern."""
import ctypes
import sys
import traceback
from pathlib import Path

LOGDIR = Path(r"C:\StimmwechselDaten\logs")


def fatal(text: str):
    try:
        LOGDIR.mkdir(parents=True, exist_ok=True)
        (LOGDIR / "fehler.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(0, "Stimmwechsel konnte nicht starten:\n\n" + text[-900:], "Stimmwechsel", 0x10)
    except Exception:  # noqa: BLE001
        pass


try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import setup_gui

    setup_gui.run_setup()
except BaseException:  # noqa: BLE001
    fatal(traceback.format_exc())
