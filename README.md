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
- STL und 3MF mit den Profilen von Bambu Studio slicen. Schichthöhe, Füllung, Wände, Stützen, Rand, Anzahl und Größe kannst du direkt ändern. Unter „Erweitert“ findest du alle übrigen Einstellungen für Prozess und Filament, mit Suche.
- Teile automatisch auf der Platte anordnen, die Platte mit Kopien füllen und bei Bedarf auf mehrere Platten verteilen
- Deutliche Warnung, wenn etwas über die Platte oder die Druckhöhe hinausragt, auch bei fertigen Dateien für einen anderen Drucker
- Geslicte Dateien an den Drucker senden und drucken, bei mehreren Platten die gewünschte
- Auf Wunsch das Kamerabild oder das 3D-Objekt vor dem Drucken von einem KI-Modell beschreiben lassen, über OpenRouter, OpenAI, Google Gemini, Anthropic, lokal mit Ollama oder über einen anderen OpenAI-kompatiblen Dienst
- Laufende Drucke automatisch überwachen: Alle 3 bis 15 Minuten prüft die KI ein Kamerabild. Wenn du es erlaubst, pausiert die App bei einem Problem. Sie bricht nie selbst ab.
- Hinweise, wenn die App keinen Drucker findet oder der Entwicklermodus aus ist
- Übungsdrucker zum Ausprobieren ohne echtes Gerät

Geplant: AMS, eigene Profile bearbeiten. Zu Prusa-Druckern gibt es eine [Recherche](docs/prusa.md).

Die Überwachung ersetzt dich nicht. Die KI kann Fehler übersehen oder falsch Alarm schlagen. Lass den Drucker nicht unbeaufsichtigt.

Am echten Drucker erprobt ist bisher nur das Lesen des Status am A1 mini. Steuern, Filamentwechsel, Drucken und das Pausieren durch die Überwachung liefen mit dieser App erst am Übungsdrucker.
Andere Modelle kannst du ausprobieren, die App warnt dich vorher. Als Screenreader ist nur NVDA getestet.

## Starten

Du brauchst Windows 10 oder 11 (64 Bit) und Bambu Studio, das schon einmal mit dem Drucker verbunden war.

1. Lade auf der Seite „Releases“ die Datei `3DPrintAccess-…-windows-x64.zip` herunter und entpacke sie ganz.
2. Starte im Ordner `3DPrintAccess` die Datei `3DPrintAccess.exe`.
3. Windows kann beim ersten Start warnen, weil das Programm nicht signiert ist. Wähle „Weitere Informationen“, dann „Trotzdem ausführen“, wenn du der Quelle vertraust.
4. Übe zuerst mit dem Übungsdrucker: Strg+U.
5. Verbinde deinen Drucker mit Strg+D. Fragt Windows nach dem Netzwerkzugriff, wähle „Zulassen“. Sonst findet die App den Drucker nicht.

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
Strg+B Kamerabild beschreiben, in den Fenstern zum Slicen und Drucken das Objekt beschreiben, F6 automatisch überwachen.

## Datenschutz

Zugangscode und Seriennummer liest die App aus Bambu Studio und speichert sie nicht. Der API-Schlüssel liegt im Anmeldeinformationsspeicher von Windows.
Bilder verlassen deinen Rechner nur, wenn du eine Beschreibung anforderst oder die Überwachung einschaltest. Für beides fragt die App je Dienst einmal nach deiner Zustimmung.
Gesendet werden Kamerabild, Bilder des Objekts, Druckstatus, Dateiname und Einstellungen.
Die zuletzt gedruckte Datei bleibt auf deinem Rechner gespeichert, damit die KI das Objekt zum Vergleich bekommt.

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
- Slice STL and 3MF with the profiles of Bambu Studio. You can change layer height, infill, walls, supports, brim, count and size directly. "Advanced" has all other process and filament settings, with a search.
- Arrange parts on the plate automatically, fill the plate with copies, and use several plates if needed
- A clear warning when something goes beyond the plate or the printing height, also for finished files made for another printer
- Send sliced files to the printer and print them, with several plates the one you choose
- On request, have an AI model describe the camera picture, or the 3D object before printing, through OpenRouter, OpenAI, Google Gemini, Anthropic, locally with Ollama, or another OpenAI compatible service
- Monitor running prints automatically: every 3 to 15 minutes the AI checks a camera picture. If you allow it, the app pauses when there is a problem. It never cancels by itself.
- Hints when the app finds no printer or developer mode is off
- Practice printer to try the app without real hardware

Planned: AMS, editing own profiles. There is [research about Prusa printers](docs/prusa.md) (in German).

The monitoring does not replace you. The AI can miss failures or raise false alarms. Do not leave the printer unattended.

So far only reading the status of an A1 mini has been tried on a real printer. Controlling, changing filament, printing and pausing by the monitoring have only been tried on the practice printer.
You are welcome to try other models, the app warns you first. NVDA is the only screen reader tested.

## Start

You need Windows 10 or 11 (64 bit) and Bambu Studio that has been connected to the printer once.

1. Download `3DPrintAccess-…-windows-x64.zip` from the "Releases" page and unpack all of it.
2. Start `3DPrintAccess.exe` in the folder `3DPrintAccess`.
3. Windows may warn you at the first start, because the program is not signed. Choose "More info", then "Run anyway", if you trust the source.
4. Practise with the practice printer first: Ctrl+U.
5. Connect your printer with Ctrl+D. If Windows asks about network access, choose "Allow". Otherwise the app cannot find the printer.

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
Ctrl+B describe the camera picture, or the object in the windows for slicing and printing, F6 monitor automatically.

## Privacy

The app reads access code and serial number from Bambu Studio and does not store them. The API key is kept in the Windows Credential Manager.
Pictures only leave your computer when you ask for a description or switch on the monitoring. The app asks for your consent to both once per service.
It sends the camera picture, pictures of the object, print status, file name and settings.
The file printed last stays on your computer, so that the AI can get the object for comparison.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): private and other noncommercial use is free, including noncommercial sharing.
Commercial use needs a separate license. The source is available, but this is not open source in the usual sense.
