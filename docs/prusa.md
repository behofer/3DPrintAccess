# Prusa-Drucker: Was wir wissen und wie es gehen kann

Stand: 30. Dezember 2026. Das ist reine Recherche aus Quellcode, Anleitungen und Foren. **Nichts davon ist an einem Prusa-Drucker erprobt.**

## Ergebnis

Ja, das ist machbar, und an manchen Stellen einfacher als bei Bambu Lab. Prusa-Drucker haben mit **PrusaLink** eine offene, dokumentierte Schnittstelle im eigenen Netzwerk. Einen Entwicklermodus gibt es nicht.

Schwierig sind zwei Dinge:

- **Kamera:** Die Schnittstelle des Druckers liefert bei den meisten Modellen kein Bild. Ohne Bild gibt es keine Beschreibung mit Strg+B und keine Überwachung.
- **Slicen:** Profile und Aufruf von PrusaSlicer sind anders als bei Bambu Studio. Das ist der größte Teil der Arbeit.

Mein Vorschlag: zuerst nur den Status lesen, dann steuern und Dateien senden, dann slicen. Für die ersten beiden Schritte reicht dein Tester mit dem Drucker im Netzwerk.

## Welche Drucker

| Drucker | PrusaLink |
|---|---|
| CORE One, CORE One+, CORE One L, XL, MK4, MK4S, MK3.9, MK3.9S, MK3.5, MK3.5S | eingebaut |
| SL1, SL1S (Harz) | eingebaut, für uns erst einmal nicht wichtig |
| MINI, MINI+ | eingebaut, braucht für WLAN das WLAN-Modul |
| MK3, MK3S, MK3S+, MK2.5, MK2.5S | nur mit einem zusätzlichen Raspberry Pi |

## Was über PrusaLink geht

| Aufgabe | Aufruf | Bemerkung |
|---|---|---|
| Modell und Version | `GET /api/version`, `GET /api/v1/info` | |
| Status | `GET /api/v1/status` | Zustand, Temperaturen, Fortschritt, Restzeit in Sekunden |
| Laufender Druck | `GET /api/v1/job` | Name der Datei, Vorschaubild |
| Pausieren, fortsetzen | `PUT /api/v1/job/{id}/pause` und `/resume` | |
| Abbrechen | `DELETE /api/v1/job/{id}` | |
| Datei senden | `PUT /api/v1/files/{speicher}/{pfad}` | mit `Print-After-Upload` startet der Druck gleich |
| Vorhandene Datei drucken | `POST /api/v1/files/{speicher}/{pfad}` | |
| Kamerabild | `GET /api/v1/cameras/snap` | in der Beschreibung für den Raspberry Pi; im Programm der eingebauten Variante habe ich es nicht gefunden |

Zustände: IDLE, BUSY, PRINTING, PAUSED, FINISHED, STOPPED, ERROR, ATTENTION, READY.

Unterschiede zu Bambu Lab:

- **Wir fragen, der Drucker meldet nicht selbst.** Die App muss den Status alle paar Sekunden abholen.
- **Anmeldung** mit Benutzername und Passwort (HTTP Digest). Beides steht am Display unter Einstellungen, Netzwerk, PrusaLink. Dafür ist einmal sehende Hilfe nötig. Hat PrusaSlicer den Drucker schon eingerichtet, stehen die Daten dort.
- **Suche:** Der Drucker meldet sich im Netzwerk über mDNS als `_prusalink`. Wir können ihn also finden, ohne dass ein Slicer eingerichtet ist.
- **USB-Stick:** Im Drucker muss einer stecken, sonst kann er keine Dateien annehmen.
- **ATTENTION** heißt: Der Drucker wartet auf jemanden. Was genau er wissen will, steht vielleicht nur am Display. Das muss der Tester herausfinden, denn für blinde Menschen ist genau das wichtig.
- **Filamentwechsel** habe ich in der Schnittstelle nicht gefunden. Wahrscheinlich geht er nur am Drucker.

## Kamera

- Die Buddy3D-Kamera (CORE One) kann laut Forum einen Videostrom im Netzwerk liefern: `rtsp://<Adresse der Kamera>/live`. Man muss ihn in der Prusa-App einschalten. Das ist nur eine Forenaussage.
- Die Kamera-Schnittstelle von Prusa Connect nimmt Bilder nur an. Sie gibt keine heraus.
- Ausweg: eine beliebige Netzwerkkamera, die unter einer festen Adresse ein Einzelbild liefert. Das wäre auch für Bambu-Drucker ohne brauchbare Kamera nützlich.

Für RTSP bräuchte die App einen Videodecoder, zum Beispiel ffmpeg. Das macht das Programm deutlich größer.

## Slicen

PrusaSlicer hat eine Kommandozeile. Diese Optionen stehen im Quellcode von Version 2.9.4:

- `--slice` oder `--export-gcode` zum Slicen
- `--printer-profile`, `--print-profile`, `--material-profile` wählen Profile nach Namen
- `--query-printer-models` und `--query-print-filament-profiles` listen Profile auf
- `--load datei.ini` lädt eigene Werte. Damit ließe sich „Erweitert“ umsetzen.

Die Einstellungen heißen zum Teil anders als bei Bambu Studio. Die Liste unter „Erweitert“ braucht deshalb eine eigene Fassung für Prusa. PrusaSlicer steht unter der AGPL: aufrufen dürfen wir ihn, Code oder Texte übernehmen nicht.

## Barrierefreie Programme, die es schon gibt

- **AccessSlice**: aktiv entwickelt, Oberfläche mit NVDA getestet, laut Projekt vollständig am Prusa CORE One erprobt, mit Status, Pause und Abbruch. Lizenz GPL-3.0.
- **A3DS (AccessibleSlicer)**: einfache Oberfläche um PrusaSlicer herum. Das passt am besten zu dem „rudimentären“ Slicer, den du kennst. Eine Lizenz habe ich nicht gefunden.
- PrusaSlicer selbst: Eine Meldung über unbeschriftete Bedienelemente (Nummer 10708) ist geschlossen. Ob das Problem gelöst ist, weiß ich nicht.

**Wichtig:** Code aus AccessSlice (GPL) und A3DS (keine Lizenz) dürfen wir nicht in dieses Projekt übernehmen, weil unsere Lizenz nicht dazu passt. Ansehen, was sie können, und mit den Leuten reden ist erlaubt und sinnvoll. Vielleicht ist für Prusa-Nutzer eine Zusammenarbeit mit AccessSlice besser als eine zweite App.

## Was sich in 3DPrintAccess ändern muss

Schon jetzt gut getrennt: Die Oberfläche spricht mit einer Verbindung (`start`, `close`, `send`, `upload`, `snapshot`, `preview`), und der Übungsdrucker ist bereits eine zweite Umsetzung davon.

1. **Verbindung:** eine neue Klasse für PrusaLink, die regelmäßig den Status holt.
2. **Status:** `printer/status.py` liest heute das Format von Bambu Lab. Prusa braucht eine eigene Funktion mit demselben Ergebnis.
3. **Befehle:** `printer/control.py` und `start.py` enthalten Bambu-Befehle. Jede Verbindung muss sagen, was sie kann, und die Oberfläche fragt danach.
4. **Zugang:** ein Fenster für Adresse und Passwort. Das Passwort gehört in den Anmeldeinformationsspeicher von Windows, wie der KI-Schlüssel.
5. **Profile und Slicen:** eine zweite Umsetzung für PrusaSlicer.
6. **Unabhängig vom Hersteller:** Ansagen, Bilder des Objekts und die Regeln der Überwachung können fast unverändert bleiben. Das Lesen des G-Codes braucht Anpassungen, weil PrusaSlicer andere Kommentare schreibt (`;TYPE:`, `;LAYER_CHANGE`).

## Reihenfolge

1. Drucker finden, anmelden, Status lesen und ansagen
2. Pausieren, fortsetzen, abbrechen
3. Fertige G-Code-Dateien senden und drucken
4. Slicen mit PrusaSlicer
5. Kamera, falls es einen verlässlichen Weg gibt

## Fragen an den Tester

1. Welches Modell und welche Firmware?
2. Ist PrusaLink eingeschaltet? Kommt im Browser unter der Adresse des Druckers eine Anmeldung?
3. Was antwortet `/api/v1/status` im Leerlauf, beim Druck, in der Pause und wenn der Drucker eine Frage stellt? Vor dem Verschicken Seriennummer, Adresse und Passwort entfernen.
4. Steht bei einer Frage des Druckers irgendwo im Netzwerk, was er wissen will?
5. Gibt es eine Kamera, und welche?
6. Welche Programme benutzt der Tester heute, und was fehlt dort?

## Quellen

- PrusaLink, Beschreibung der Schnittstelle: https://github.com/prusa3d/Prusa-Link-Web (`spec/openapi.yaml`)
- Firmware der aktuellen Drucker: https://github.com/prusa3d/Prusa-Firmware-Buddy (`prusa_link_api_v1.cpp`, `mdns.c`, `req_parser.cpp`)
- Prusa Connect und PrusaLink erklärt: https://help.prusa3d.com/article/prusa-connect-and-prusalink-explained_302608
- Kamera-Schnittstelle von Prusa Connect: https://help.prusa3d.com/article/prusa-connect-camera-api_569012
- Forum zur Buddy3D-Kamera: https://forum.prusa3d.com/forum/buddy3d/buddycam-no-livestream/
- PrusaSlicer: https://github.com/prusa3d/PrusaSlicer, Meldung zur Barrierefreiheit: https://github.com/prusa3d/PrusaSlicer/issues/10708
- AccessSlice: https://github.com/Accessible3D-Edis/AccessSlice
- A3DS: https://github.com/edr-xix/AccessibleSlicer
