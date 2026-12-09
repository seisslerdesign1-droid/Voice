# Stimmwechsel

Windows-Programm zum Umwandeln und Klonen von Stimmen, komplett lokal auf dem eigenen PC (AMD Radeon RX 7000/9000, native ROCm-Unterstuetzung unter Windows). Nutzt Applio (RVC) im Hintergrund.

- **Stimme umwandeln:** aufnehmen oder Datei waehlen, Zielstimme waehlen, fertig.
- **Stimme klonen:** 10-30 Minuten Aufnahmen einer Person (mit Einwilligung) hineinziehen, Training startet lokal.
- **Meine Stimmen:** Stimmen verwalten.

Installation: `Stimmwechsel-Setup.exe` aus den Releases starten. Beim ersten Start werden mehrere GB (AMD-ROCm, PyTorch, Stimm-Engine) geladen. Daten liegen in `C:\StimmwechselDaten`, Ergebnisse in `Dokumente\Stimmwechsel\Ausgabe`.

Voraussetzungen: Windows 11, aktueller AMD-Treiber (Adrenalin 26.2.2 oder neuer), ca. 20 GB freier Platz.
