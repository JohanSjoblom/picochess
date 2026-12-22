# Interner MAME-Kern: isolierter Android-Versuch
Kein Produktionsbuild. Das reguläre PicoChess und MAME4droid bleiben unverändert.

Referenz: offizielles MAME4droid Current 1.41.2, veröffentlichtes APK-Archiv,
SHA256 b2e05497f4c7b8b0d5ac84a4755569050f60a4c9c69c7e219f6783bd9c5bb2ad.
Die ARM64-Bibliotheken bleiben bei diesem Versuch unverändert. Der Java-Minimalhost
implementiert die erforderlichen JNI-Callbacks und rendert in seiner eigenen Ansicht.
Der Prüfling kennt nur das private Test-ROM Boris; keine ROMs oder APKs weitergeben.

Lokaler Wiederanlauf: Ein neues Arbeitsverzeichnis mit der geprüften APK als
`donor.apk` anlegen und den Verzeichnispfad in
`/tmp/pico-embedded-mame-current` schreiben. Auf Dirks Mac mit `bash build-probe.sh`
bauen. Mit `TEST_ANDROID=<ADB-Gerät> <PicoChess-Python> run-probe.py` testen.
Der Test startet und beendet nur das eigene Paket `de.molli.mameprobe`.

Abnahme: echte Boris-Anzeige, UCI-Handshake, dann zwei aufeinanderfolgende legale
Boris-Gegenzüge ohne Prozesswechsel, davon einer mit verdeckter MAME-Ansicht.
Erst danach ist die Hintergrund-Rechenfähigkeit praktisch nachgewiesen.

## Ergebnis auf dem Chessnut Evo
Der separat installierte Prototyp hat Seleucos unveränderte ARM64-Bibliotheken
geladen, das interne Boris-Layout gerendert und UCI beantwortet. In der Testpartie
folgten 1. e4 e6 und 2. Sf3 Sc6. Beim zweiten Gegenzug war die Grafik innerhalb
derselben Activity verdeckt. Die Prozess-ID blieb gleich; der Renderzähler stieg
zwischen Aus- und Einblenden von 643 auf 769. Die drei PNGs zeigen die Ansichten
vor, während und nach dem Wechsel.

Das ist kein PicoChess-Produktionsbuild. Die feste Anbindung an Engine-Menü,
PicoChess-Oberfläche und Update-Befehl ist noch nicht integriert.
