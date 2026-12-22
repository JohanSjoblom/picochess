# PicoChess Android: Updates und Rückweg

Die Android-Builds liegen auf dem Mac unter **Schreibtisch → PicoChess Android → Original-Port → Testbuilds**. Dateien sind nach Android-Version benannt. Mac-PicoChess und Android werden getrennt aktualisiert.

| Ziel | Befehl im Ordner Original-Port |
| --- | --- |
| Johans offiziellen Master laden, separat testen und bei Erfolg neue Android-Test-APK ablegen | Doppelklick **Johan-Update prüfen und bauen.command** |
| Nur den aktuell festgelegten Commit testen | `./'Johan-Update prüfen und bauen.command' --check-only` |
| Aktuellen Stand auf Johans GitHub testen, aber nichts übernehmen | `./'Johan-Update prüfen und bauen.command' --check-latest` |
| Nur aktuelle lokale Android-Version neu bauen, ohne Upstream-Update | Doppelklick **Original-APK bauen.command** |
| Vorliegende APK/Programmteile prüfen, ohne Gerät zu ändern | Doppelklick **Android-Prüfsuite starten.command**; weitere Modi in der [Prüfsuite](Tests/Android-Prüfsuite.md) |

Der Updater arbeitet in einem temporären Projekt, lädt nur die offizielle Referenz und schaltet den Mac-Checkout nicht um. Bei identischem Pin gibt der Standardlauf nur Entwarnung; für einen vollständigen Prüf-Lauf dann `--check-only` oder `--check-latest` verwenden. Bei abweichendem Commit: Paket mit Android-Anpassungen vorbereiten, eingebetteten Commit vergleichen, Browser-Funktionstests (Toolbar, Hochformat, DGT, Go, Brettmenü, OEX/Optionen, Retro-Start/Ansage/Fehler; Games zusätzlich, wenn Scid-Mac-Referenz vorhanden), APK bauen, signieren und Host-Suite ausführen. Erst danach veröffentlicht der normale Aufruf neuen Pin, Versionsnummer, Payload und APK; Prüfmodi veröffentlichen nichts. Abbruchdetails stehen in `Johan-Update.log`. Keine Variante installiert automatisch auf Evo oder BOOX. Echte Hardware-/Touchtests bleiben eine getrennte Abnahme.

**Voraussetzungen:** ARM64-Android-Gerät (App ab Android 7; einzelne Brettfunktionen sind geräteabhängig). Auf dem Mac: Python 3.11, Gradle 8.13, Android SDK/Build Tools 35 und JDK (vorhandene Installation nutzt JDK 20). Die Buildskripte erwarten standardmäßig das Upstream-Checkout unter `~/PicoChess Mac Test`. `PICOCHESS_UPSTREAM_REPO` und `PICOCHESS_RESOURCE_DIR` sind optionale Pfade. `JAVA_HOME`, `ANDROID_HOME` und `GRADLE_USER_HOME` werden vom Build respektiert; SDK und Gradle werden dauerhaft unter `~/Library/Android/picochess-buildtools` gehalten; der frühere temporäre Pfad bleibt Fallback.

## APK übertragen oder zurückgehen

1. Die versionierte APK auswählen und die funktionierende Vorgänger-APK liegen lassen. Installation als **Update** über die vorhandene App mit derselben Signatur. Bei autorisiertem ADB mit mehreren Geräten immer das Ziel explizit wählen: `adb devices -l`, dann `adb -s SERIAL install -r "Testbuilds/DATEI.apk"`. Alternativ die APK über OneDrive kopieren und am Gerät öffnen. Evo und BOOX gesondert prüfen; die Version unten in PicoChess kontrollieren.
2. **Nicht deinstallieren und keine App-Daten löschen**, wenn eine Installation scheitert. Ein normales Update behält das Geräteprofil. APK-Kopien sind keine Datensicherung: persönliche Dateien, separat freigegebene MAME-Ordner und den privaten App-Bestand (Konfiguration, Stimmen, Partien, Engines) vor relevanten Tests separat sichern; nur vorhandene/exportierbare Sicherungen als solche betrachten.
3. **Rückweg ohne Datenlöschung:** Android blockiert ältere Versionsnummern meist beim normalen Überinstallieren. Dann ist der bevorzugte Weg, den letzten funktionierenden Stand mit unveränderter Paketkennung und Signatur, aber **höherem `versionCode`** neu zu bauen und überzuinstallieren. Bei einer tatsächlich inkompatiblen Datenmigration ist eine separate Sicherung und Wiederherstellung nötig. Vorherigen Pin/Android-Quellstand mit der APK aufheben; eine ältere APK allein reproduziert keinen Quellstand.
4. App starten, Menü/Uhr und Boardstatus prüfen; für die gerade geänderte Funktion am echten Gerät nachtesten. Bei Retro bleiben die ursprünglichen ROM-/Artwork-Ordner unverändert.

[Technischer Android-Stand](Android%20–%20Änderungen%20und%20Wartung.md) · [Projektstart](START%20HIER.md)
