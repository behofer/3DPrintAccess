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
- Übungsdrucker zum Ausprobieren ohne echtes Gerät
- Test, welche Ansagen dein Screenreader vorliest

Geplant: Filament wechseln, slicen, drucken, Kamerabild durch ein KI-Modell beschreiben lassen.

Am echten Drucker erprobt ist bisher nur das Lesen des Status am A1 mini. Das Steuern lief mit dieser App erst am Übungsdrucker.
Andere Modelle kannst du ausprobieren, die App warnt dich vorher. Als Screenreader ist nur NVDA getestet.

## Starten

Du brauchst Windows, Python 3.11 oder neuer und Bambu Studio, das schon einmal mit dem Drucker verbunden war.

```
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python -m printaccess
```

Tasten: Strg+D verbinden, Strg+U Übungsdrucker, F5 Status ansagen, Strg+P pausieren, Strg+R fortsetzen,
Strg+M Meldung beantworten, Strg+Umschalt+X abbrechen, Strg+T Ansagen testen.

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
- Practice printer to try the app without real hardware
- A test that shows which announcements your screen reader speaks

Planned: change filament, slice, print, have an AI model describe the camera image.

So far only reading the status of an A1 mini has been tried on a real printer. Controlling has only been tried on the practice printer.
You are welcome to try other models, the app warns you first. NVDA is the only screen reader tested.

## Start

You need Windows, Python 3.11 or newer, and Bambu Studio that has been connected to the printer once.

```
python -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python -m printaccess
```

Keys: Ctrl+D connect, Ctrl+U practice printer, F5 speak status, Ctrl+P pause, Ctrl+R resume,
Ctrl+M answer message, Ctrl+Shift+X cancel, Ctrl+T test announcements.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): private and other noncommercial use is free, including noncommercial sharing.
Commercial use needs a separate license. The source is available, but this is not open source in the usual sense.
