# 3DPrintAccess

*English version below.*

Eine Windows-App, mit der blinde Menschen Drucker von Bambu Lab mit dem Screenreader bedienen können.

**Inoffizielle Community-App.** Sie stammt nicht von Bambu Lab und wird von Bambu Lab nicht unterstützt.
Bambu Lab und Bambu Studio sind Marken ihrer Inhaber.

Ein freiwilliges Projekt nach bestem Bemühen, ohne Gewähr. Vor kritischen Schritten warnt die App. Entscheiden tust du.

## Stand

Frühe Entwicklung. Das geht schon:

- Status des Druckers lesen und Änderungen ansagen: Zustand, Schicht, Restzeit, Temperaturen, Filament
- Meldungen des Druckers als Klartext (Texte aus deinem installierten Bambu Studio)
- Druck pausieren, fortsetzen und abbrechen, Rückfragen zum Filament beantworten. Das braucht den Entwicklermodus am Drucker.
- Filament auf der externen Spule laden und entladen
- STL und 3MF mit den Profilen von Bambu Studio slicen. Schichthöhe, Füllung, Wände, Stützen und Rand kannst du ändern, bei STL auch Anzahl und Größe.
- Geslicte Dateien an den Drucker senden und drucken
- Auf Wunsch das Kamerabild von einem KI-Modell beschreiben lassen, über OpenRouter, OpenAI, Google Gemini, Anthropic, lokal mit Ollama oder über einen anderen OpenAI-kompatiblen Dienst
- Übungsdrucker zum Ausprobieren ohne echtes Gerät
- Test, welche Ansagen dein Screenreader vorliest

Geplant: automatische Prüfung des Kamerabilds, AMS, eigene Profile bearbeiten.

Am echten Drucker erprobt ist bisher nur das Lesen des Status am A1 mini. Steuern, Filamentwechsel und Drucken liefen mit dieser App erst am Übungsdrucker.
Andere Modelle kannst du ausprobieren, die App warnt dich vorher. Als Screenreader ist nur NVDA getestet.

## Starten

Du brauchst Windows 10 oder 11 (64 Bit) und Bambu Studio, das schon einmal mit dem Drucker verbunden war.

1. Lade auf der Seite „Releases“ die Datei `3DPrintAccess-…-windows-x64.zip` herunter und entpacke sie ganz.
2. Starte im Ordner `3DPrintAccess` die Datei `3DPrintAccess.exe`.
3. Windows kann beim ersten Start warnen, weil das Programm nicht signiert ist. Wähle „Weitere Informationen“, dann „Trotzdem ausführen“, wenn du der Quelle vertraust.
4. Übe zuerst mit dem Übungsdrucker: Strg+U.

Zum Steuern muss am Drucker der Entwicklermodus an sein: Einstellungen, LAN-Modus, Entwicklermodus. Danach funktioniert die Bambu-App mit diesem Drucker nicht mehr. Status lesen geht auch ohne.

### Aus dem Quellcode

Dafür brauchst du Python 3.11 oder neuer.

```
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python -m printaccess
```

### Tasten

Strg+D verbinden, Strg+U Übungsdrucker, F5 Status ansagen, Strg+P pausieren, Strg+R fortsetzen,
Strg+M Meldung beantworten, Strg+Umschalt+A abbrechen,
Strg+L Filament laden, Strg+E Filament entladen, Strg+O Modell slicen, Strg+G geslicte Datei drucken,
Strg+B Kamerabild beschreiben, Strg+T Ansagen testen.

## Datenschutz

Zugangscode und Seriennummer liest die App aus Bambu Studio und speichert sie nicht. Der API-Schlüssel liegt im Anmeldeinformationsspeicher von Windows.
Ein Kamerabild verlässt deinen Rechner nur, wenn du eine Beschreibung anforderst und dem Dienst einmal zugestimmt hast.

## Lizenz

[PolyForm Noncommercial 1.0.0](LICENSE.md): Private und andere nicht gewerbliche Nutzung ist frei, auch das nicht gewerbliche Weitergeben.
Gewerbliche Nutzung braucht eine eigene Lizenz. Der Quellcode ist offen, das Projekt ist aber kein Open Source im üblichen Sinn.

---

# English

A Windows app that lets blind people use Bambu Lab printers with a screen reader.

**Unofficial community app.** It is not made or supported by Bambu Lab.
Bambu Lab and Bambu Studio are trademarks of their owners.

A best-effort volunteer project without any warranty. The app warns before critical steps. You decide.

## Status

Early development. This already works:

- Read the printer status and announce changes: state, layer, time left, temperatures, filament
- Printer messages in plain language (texts come from your installed Bambu Studio)
- Pause, resume and cancel a print, answer questions about filament. This needs developer mode on the printer.
- Load and unload filament on the external spool
- Slice STL and 3MF with the profiles of Bambu Studio. You can change layer height, infill, walls, supports and brim, for STL also count and size.
- Send sliced files to the printer and print them
- On request, have an AI model describe the camera picture, through OpenRouter, OpenAI, Google Gemini, Anthropic, locally with Ollama, or another OpenAI compatible service
- Practice printer to try the app without real hardware
- A test that shows which announcements your screen reader speaks

Planned: automatic check of the camera picture, AMS, editing own profiles.

So far only reading the status of an A1 mini has been tried on a real printer. Controlling, changing filament and printing have only been tried on the practice printer.
You are welcome to try other models, the app warns you first. NVDA is the only screen reader tested.

## Start

You need Windows 10 or 11 (64 bit) and Bambu Studio that has been connected to the printer once.

1. Download `3DPrintAccess-…-windows-x64.zip` from the "Releases" page and unpack all of it.
2. Start `3DPrintAccess.exe` in the folder `3DPrintAccess`.
3. Windows may warn you at the first start, because the program is not signed. Choose "More info", then "Run anyway", if you trust the source.
4. Practise with the practice printer first: Ctrl+U.

To control the printer, developer mode must be on: Settings, LAN Only Mode, Developer Mode. After that the Bambu app no longer works with this printer. Reading the status also works without it.

### From the source code

You need Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python -m printaccess
```

### Keys

Ctrl+D connect, Ctrl+U practice printer, F5 speak status, Ctrl+P pause, Ctrl+R resume,
Ctrl+M answer message, Ctrl+Shift+A cancel,
Ctrl+L load filament, Ctrl+E unload filament, Ctrl+O slice a model, Ctrl+G print a sliced file,
Ctrl+B describe the camera picture, Ctrl+T test announcements.

## Privacy

The app reads access code and serial number from Bambu Studio and does not store them. The API key is kept in the Windows Credential Manager.
A camera picture only leaves your computer when you ask for a description and have agreed to the service once.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): private and other noncommercial use is free, including noncommercial sharing.
Commercial use needs a separate license. The source is available, but this is not open source in the usual sense.
