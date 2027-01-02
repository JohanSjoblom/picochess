# PicoChess Android: Original-Port
Dieses Projekt ist die eigenständige Android-Portierung von **Johans PicoChess**, nicht der ältere Brett-/Engine-Technikprototyp 0.3.8. Basis ist der echte GitHub-Commit **22952c90f9c893bbf44c055992be5ee399e2a23b**. Die Android-Hülle enthält kein eigenes Schachbrett und keine eigene Spieloberfläche.

[Aktueller Android-Stand und Geräteprüfung](Android%20–%20Änderungen%20und%20Wartung.md) · [Kurzanleitung zum Aktualisieren und Zurückgehen](Android%20–%20Update-Kurzanleitung.md).

## Start und Aufbau
Die App hat keinen Boot-Autostart. Beim Öffnen der App startet Johans Python/Tornado-Server in einem internen Android-Dienst, ohne zusätzlichen Startknopf. Johans vollständiger Webclient öffnet sich anschließend in der App. Der Webserver bindet nur an 127.0.0.1 und akzeptiert nur die zufällige private Browsersitzung. Raspberry Pi, Heimserver und Browser auf einem anderen Gerät sind keine Voraussetzung.

Der Originalkern besitzt Spiel, Uhr, Menü, Einstellungen, PGN, Analyse und die Ausgabe der Originalstimmen. Android startet Stockfish nativ und verbindet dessen Ein- und Ausgabe mit Johans UCI-Pfad. Eröffnungsbuchdaten kommen aus dem lokalen Paket; es startet kein separater OBook-Dienst.

## Android vor dem Weitergeben testen

Doppelklick auf **Android-Prüfsuite starten.command** prüft Programmteile und die
neueste gebaute APK. Ein Gerätetest kann über den Testbefehl zusätzlich gestartet
werden; er installiert nichts. Die Anleitung im Tests-Ordner trennt automatische
Prüfungen von Handtests. Der Johan-Updater verwendet die Prüfsuite ebenfalls,
bevor er einen neu gebauten Kandidaten veröffentlicht.

## Retro mit dem eingebauten MAME (ab Android 0.1.37)
**Menü → Engine → Retro** öffnet die Retro-Einrichtung. Wähle den Ordner mit deinen ROMs, nicht eine einzelne ZIP-Datei. Der Artwork-Ordner ist optional. PicoChess liest beide Ordner, nimmt keine Änderungen darin vor und bringt weder ROMs noch private Artworks mit. Android muss die Ordner im Dateidialog zur Freigabe anbieten; einen gesperrten „Android/data“-Ordner kann man nicht auswählen. Eine separate MAME4droid-Installation ist **nicht erforderlich**. Falls sie bereits installiert ist, wird sie für diese Anbindung nicht gestartet.

Der interne Emulator verwendet seine eigene Konfiguration (INI, CFG, NVRAM, Speicherstände usw.). Pro Sitzung übernimmt PicoChess nur das benötigte ROM und Artwork in einen privaten Arbeitsordner. Die Artwork-Taste blendet die Ansicht ein oder aus, ohne den Emulator für den laufenden Zug zu pausieren. Ab 0.1.42 wird das Artwork ohne Verzerrung oder Beschnitt so groß wie möglich zentriert; übriger Platz bleibt schwarz. Die Version der eingebauten MAME-Bibliotheken ist separat im Ordner **Aktuelle MAME-Installation** dokumentiert.

**Warum diese Installations- und Auslieferungsarchitektur?** Bei der früheren Anbindung an die unabhängig installierte MAME4droid-App pausierte der Emulator beim Wechsel in den Hintergrund; damit waren kontinuierliche Zugberechnung und nahtloser Artwork-Wechsel nicht zuverlässig möglich. Außerdem sind die privaten Datenordner einer fremden Android-App nicht ohne explizite Freigabe zugänglich. Deshalb liefern wir den separat entwickelten MAME-Kern und die benötigten Lua-Plugins gemeinsam mit der Android-APK aus. Dies ist eine Entscheidung über Installation, Auslieferung und Android-Lebenszyklus, keine Verschmelzung der Softwarearchitektur: MAME bleibt eine eigenständige Emulator-Komponente mit Retro-/UCI-Adapter; der allgemeine PicoChess-Kern bleibt davon getrennt. ROMs und Artworks werden weiterhin separat vom Nutzer bereitgestellt. Neue MAME-Versionen werden vor gemeinsamer Auslieferung mit der Brücke geprüft.

## Chessnut Go per Bluetooth
**Menü → System → E-Board → Chessnut Go**. Beim Wechsel der Brettart startet nur PicoChess neu. Beim ersten Verbinden das eingeschaltete Brett in der Bluetooth-Liste auswählen und die Android-Berechtigung während der Nutzung erlauben. Auf Android 11 muss zusätzlich Standort an sein, damit die Bluetooth-Suche startet. PicoChess verwendet dafür keine Standortdaten.
Die App merkt sich das erfolgreich verbundene Brett, verbindet sich beim nächsten Öffnen wieder und trennt Bluetooth beim normalen Verlassen der App. **No E-Board** schaltet zurück auf das Bildschirmbrett. Für das eingebaute Evo-Brett gibt es eine direkte, lokale Anbindung über **Chessnut Evo**. Chessnut Vision im No-E-Board-Modus bleibt ein separater Ersatzweg. Ab 0.1.13 wird die LED-Reihenfolge wie im originalen Chessnut-Treiber kodiert. `Tests/ChessnutLedProbe.java` prüft alle 64 Felder einschließlich b8–c6.
 
## DGT Bluetooth Classic
DGT Classic zuerst in den Android-Bluetooth-Einstellungen koppeln. Danach **Menu → System → E-Board → DGT Bluetooth** wählen und das gekoppelte Brett auswählen. PicoChess übernimmt die Auswahl für spätere Starts erst nach gültigen DGT-Brettdaten. DGT Classic verwendet Bluetooth Classic, nicht BLE. USB, Pegasus und DGT-Uhr sind nicht Teil dieses Testbuilds. Der Schachzug wird über die PicoChess-Sprachausgabe angesagt.

## Eröffnungsbücher und Syzygy
Der Build enthält Johans vollständigen offiziellen Eröffnungsbuchkatalog, einschließlich des leeren Eintrags **No Book**. Das Spielbuch ist unabhängig vom **Book**-Tab mit **OBookSrv**. Eine vorhandene Spieleinstellung wird bei Updates nicht übernommen oder verändert, sondern bleibt im bestehenden App-Profil gespeichert.

Syzygy-Dateien sind optional und nicht in der APK. Die für den Evo separat kopierten Dateien decken Endspiele bis fünf Figuren ab. Das mitgelieferte Stockfish erhält ihren Pfad automatisch, wenn das verifizierte Paket vorhanden ist. OEX- und MAME-Engines werden dafür nicht umkonfiguriert.

## PicoTutor und Stockfish 16 Classic
Unter **Menu → PicoTutor** schalten **Watcher** und **Coach** die originalen PicoChess-Funktionen ein. Der Watcher meldet bewertete Patzer; **Game → Take Back** nimmt Züge über die Originalfunktion zurück. **Stockfish 16 Classic** ohne eingebettetes NNUE ist die Tutor-Engine und separat unter **Engine → Modern** auswählbar. Normales Stockfish 18 und die vorhandenen Tutor-Suchtiefen bleiben unverändert. [Bau und Quellcode](backend/stockfish16-classical/README.md).

## Ton am Android-Gerät
Ab 0.1.14 startet die Android-App mit eingeschaltetem PicoChess-Ton. Der Lautsprecherknopf kann ihn für die aktuelle Sitzung stummschalten. Androids Systemlautstärke und die Einstellungen externer Browser werden dabei nicht verändert.

## Zusätzliche Stimmen
Ab 0.1.15 können lokale Zusatzstimmen separat von der APK gespeichert werden. PicoChess ergänzt beim Start den bestehenden Stimmenkatalog; bereits vorhandene Clips und Katalogeinträge bleiben unverändert. Normale Updates behalten die Zusatzstimmen. Sie sind nicht in der APK enthalten; Deinstallation oder Löschen der App-Daten entfernt sie. Auf dem Evo wurde die private Sicherung mit 14.492 zusätzlichen OGG-Clips installiert.

Die Original-Ansage „PicoChess“, gefolgt von „Engine Setup“, wird auf Android einmal abgespielt, sobald sich die Oberfläche beim Start verbunden hat. Im normalen Spiel und beim Engine-Wechsel bleiben die Original-Ansagen unverändert.

## Beenden und Hintergrund
Die signierten Android-APKs liegen in `Testbuilds`. Die höchste Versionsnummer ist der neueste **Kandidat**, nicht automatisch ein am Gerät freigegebener Build. Der Build-Befehl installiert nichts automatisch.
Bis einschließlich 0.1.124 beendeten auch Home und Bildschirm-Standby den Core. Im Kandidaten ab 0.1.125 wird zwischen Beenden und vorübergehendem App-Wechsel unterschieden:
- Home, andere App, Display-Standby: lokale Partie und Board-Verbindung bleiben erhalten; Uhr und Berechnungen pausieren. Währenddessen läuft ein Android-Sitzungsdienst mit Rückkehr-Benachrichtigung.
- Interner Artwork-Wechsel: keinerlei Pausenanforderung, Spiel läuft wie bisher.
- Beenden/Wegwischen: Core, Engine-Kinder und Board-Verbindungen aufräumen. Kein unbemerkter automatischer Neustart nach einem Prozessabsturz.
- Eine während Pause geänderte oder getrennte physische Stellung muss vor Fortsetzung wiederhergestellt werden. Android kann Prozesse bei extremem Speicherdruck dennoch beenden; Wiederherstellung nach erzwungenem Prozessverlust ist nicht Teil dieser Live-Sitzungs-Pause.

Geräteabnahme ist noch offen. Tests: [Pause und Fortsetzen](Android%20%E2%80%93%20Pause%20und%20Fortsetzen.md).

## Funktionsabgleich
[Bisher geprüfte Funktionen und offene Unterschiede](Android-Funktionsabgleich.md).

## Abnahme vor einer Freigabe
1. APK auf einem Android-ARM64-Gerät starten; Server und Oberfläche müssen ohne Pi funktionieren.
2. Tatsächliches Zahnrad, Settings, beide Uhrzeiten und ein Spiel gegen Stockfish prüfen.
3. Am Gerät Original-Sprachclips hören. Sprachwahl, Zeit und Thema ändern, App schließen und gespeicherte Einstellungen kontrollieren.
4. Zugliste, New Game, Rücknahme, PGN/Analyse, Books und die Anzeige im langen Evo-Hochformat separat prüfen. Games benutzt Johans echte Scid-Suche über den vorhandenen App-Webserver; kein zweiter HTTP-Port.
5. Grundbetrieb, OEX-Import, DGT Classic und Chessnut Go wurden am Gerät geprüft. Für aktuelle Versionen, modellabhängige Grenzen und noch offene Tests siehe den [technischen Stand](Android%20–%20Änderungen%20und%20Wartung.md).
6. Bei jeder Aussage trennen: Desktop-Referenz, Android-Paketprüfung und tatsächlich auf Android getestet.

**Desktop-Referenz bestanden:** Originales Menü bis zur echten Konfigurationsseite, Uhr und Brett bei 400×1200, legaler Zug über den Original-Webclient und Stockfish-Gegenzug samt Original-OGG-Nachricht des Servers. Der Chrome-Test ist aus Rücksicht auf die Umgebung stumm; keine Aussage über Lautsprecher oder Android-Bluetooth.

## Reproduzieren
- Desktop-Referenz: `"$HOME/PicoChess Mac Test/venv/bin/python" -B Tests/mac_reference.py`.
- Offiziellen Originalkern stagen: `python3 backend/stage_core.py "$HOME/PicoChess Mac Test" --resource-dir "$HOME/PicoChess Mac Test"`. Der Ein-Klick-Build übernimmt das komplette Bücherpaket automatisch aus Johans Installer-Definition und prüft dessen Prüfsumme. Keine privaten INI- oder Partiedateien.
- Android-Studio oder Gradle 8.13 mit Android SDK 35, JDK ab 17 und Python 3.11. Build-Task: `:app:assembleDebug`.
- Original-Port: ARM64, ab Android 7. Alte Technikprototypen haben eine andere Paketkennung und werden hier nicht weitergeführt.

## Updates von Johan
Feste Vorgabe: [Originalcode zuerst, Android-Änderungen klein halten](AGENTS.md).
Heute kann der Originalkern bereits aus einem expliziten Git-Commit neu gepackt werden. Die Android-Anpassungen liegen separat; die Mac-Installation wird nicht geändert. Einen neuen Commit bewusst ins Original-Paket übernehmen, Staging und die Original-Browser-/UCI-Tests ausführen, erst dann die APK bauen. Die vorhandenen Anpassungen brechen bei unerwarteten Quelltextänderungen ab. Doppelklick auf **Johan-Update prüfen und bauen.command** lädt nach deiner Aufforderung den offiziellen master-Stand, prüft ihn getrennt und erstellt bei Erfolg eine signierte Test-APK. Der Evo wird dabei nicht verändert. Fehler und Prüfschritte stehen in `Johan-Update.log`. Mit `--check-only` lässt sich der festgelegte Stand prüfen; `--check-latest` testet stattdessen den neuen GitHub-Stand. Beide Prüfmodi übernehmen nichts.
