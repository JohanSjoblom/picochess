# PicoChess Android: wiederholbare Prüfsuite

**Doppelklick auf `Android-Prüfsuite starten.command`** im Ordner
`PicoChess Android/Original-Port`: Python- und Java-Fixtures, Integrität,
Signatur, Inhalt und Versionskennung der neuesten eindeutig nummerierten APK.
Der Bericht liegt in `Tests/Pruefberichte`. Diese Prüfung installiert nichts und
braucht weder Internet noch ein angeschlossenes Brett. Sie zeigt Fehler auch als
Exit-Code an.

## Bautest mit genau einer APK

```bash
./'Android-Prüfsuite starten.command' --host --apk 'Testbuilds/DATEI.apk'
```

Der Update-Befehl kann nach dem Bau vor der Veröffentlichung dieselbe Prüfung
mit `"$python" -B Tests/android_regression.py --host --apk "$apk"` verwenden.
`--host` ohne `--apk` führt nur die Fixtures aus. Angegeben werden u. a. Tests für
Chessnut-LED-Mapping, DGT-Datenstrom, UCI/Engine-Level, Stimmen, Syzygy und
Sitzungslebenszyklus. Das sind keine Tests mit echtem Brett oder Lautsprecher.

## Separater Android-Gerätetest

PicoChess auf dem eingeschalteten Testgerät öffnen. Mit berechtigtem ADB und
**genau einem** angeschlossenen oder bereits gekoppelten Gerät:

```bash
./'Android-Prüfsuite starten.command' --device --report Tests/Pruefberichte/Geraet.json
```

Bei mehreren Geräten die Seriennummer aus `adb devices` hinter `--device`
angeben. `--launch` holt PicoChess sichtbar nach vorne (optional, weckt das
gewählte Gerät); Standard nimmt die bereits geöffnete App. Der Test verwendet
nur den lokalen WebView-Debugzugang dieser App und entfernt seine ADB-Weiterleitung
danach. Es gibt keine APK-Installation, keinen Zug, keine Engine-Auswahl,
kein Löschen und keine Änderung von Einstellungen. Kataloge werden normal
abgefragt (Retro kann den verfügbaren Katalog im Speicher aktualisieren).
Getestet werden versionsabhängig sichtbares Brett/Uhr/Status, aktive Engine
und Stockfish-Katalog, Uhrenstatus, Eröffnungsbücher, echte Games-Abfrage der
Startstellung, OEX- und Retro-Kataloge. Ein leerer OEX-Katalog ist erlaubt;
er ist kein Nachweis für eine gestartete OEX-Engine. Geräte- und Datei-Version
stehen getrennt im Bericht. Die Suite bewertet abweichende Versionen
nicht als Test derselben APK.

## Manuelle Freigabe auf Hardware

Für jeden Test Modell, Android-Version, PicoChess-Version, Verbindungsart,
Ist-Zustand und reproduzierbare Schritte notieren. **Nicht getestet** ist
kein Erfolg.

- **Chessnut Go (BLE):** Ausgangsstellung lesen, einen echten Zug übermitteln
  und die LEDs für den Gegenzug prüfen. Trennen und erneut verbinden.
- **DGT (Bluetooth Classic; USB nur mit unterstütztem Gerät/Build)**,
  später Millennium und Certabo: Ausgangsstellung und einen echten Zug lesen.
  Trennen, wieder einschalten und dieselbe Sitzung weiterverwenden.
- **OEX:** bekannten installierten Gegner importieren bzw. gespeicherten
  Gegner und Level wählen, eine Partie beginnen und einen Gegenzug beobachten.
- **Retro:** vorhandenes Boris-ROM und mindestens ein zweites Gerät lokal
  starten; Ausgangsstellung, Zugwechsel und optionales Artwork visuell prüfen.
  Wieder Stockfish starten. ROMs und eigene Artworks werden nicht mitgeliefert.
- **Aufwecken und Beenden:** Gerät schlafen lassen und aufwecken. Games öffnen,
  anschließend PicoChess aus der Übersicht entfernen und überprüfen, dass
  seine Sitzung tatsächlich endet. Weder der SessionLease-Test noch diese
  lesende WebView-Prüfung simulieren das Wegwischen.
- **Stimmen und Tutor:** ein Beispiel mit bekannter Eröffnung oder absichtlichem
  Fehlzug wirklich hören; Kommentare und Hinweise visuell prüfen.

Voraussetzungen: die vorhandene Projekt-venv (Python 3.11 mit chess/configobj/Tornado),
lokale Android-SDK-Buildtools für die APK sowie Java für die Fixtures.
`PICOCHESS_TEST_PYTHON`, `ANDROID_HOME` und `JAVA_HOME` überschreiben die
Standardpfade bei Bedarf.

## Optional: isolierter Browser-Lauf auf dem Mac

```bash
./'Android-Prüfsuite starten.command' --browser eboards
```

Dieser Lauf verwendet eine isolierte PicoChess-Instanz mit Testdaten. Kein
Gerät wird verbunden und keine laufende Installation verändert. Weitere
Modi: `toolbar`, `portrait`, `dgt`, `go`, `oex`, `retro`, `level` oder
`all`. Der Schnelltest per Doppelklick startet ihn nicht. Voraussetzung sind
das gebaute Android-Quellpaket, Google Chrome und die Mac-Testumgebung.
