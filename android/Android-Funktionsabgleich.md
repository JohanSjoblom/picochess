# PicoChess Android: Funktionsabgleich

Referenz: Johans PicoChess `22952c90f9c893bbf44c055992be5ee399e2a23b` (4.4.1).
Die Android-Hülle nutzt den Originalkern und -Webclient. Dies ist ein Abgleich
der wesentlichen Funktionsgruppen, kein Beleg, dass jeder Menüpunkt oder jede
Gerätekombination real ausprobiert wurde.

| Bereich | Stand Android |
| --- | --- |
| Spiel, Uhr, Zugliste, Brettansicht | Original-Webclient und echte UCI-Engine. Züge und Sprachausgabe am Evo ausprobiert; reine Ansichtsdrehung ändert weder Stellung noch Zugrecht. Sync bleibt die Originalfunktion. |
| Brettansicht und Figuren | Alle sieben Original-Brettfarben und sechs Figurensätze enthalten. Die Palette ruft Johans vorhandenen direkten Farbwechsel auf; gezielte Farb- und Figurenauswahl wie im Original unter **Menu → Display**. |
| PicoTutor | Watcher und Coach aktivierbar; echter Browser-Test für Patzeransage, Rücknahme und Brain-Hinweis. Stockfish 16 Classic ist der leichte Android-Standard des Tutors. Bei Rücknahme bleibt ein alter Patzer im Original in der Watcher-Liste. |
| Bücher und Endspiele | Komplette 40 Bücher, No Book und lokales OBookSrv am Evo geprüft. OBookSrv unabhängig vom Spielbuch. Private Syzygy-Tabellen bis fünf Figuren auf diesem Evo separat eingerichtet und von Stockfish gelesen. |
| Engines | Stockfish 18 und Stockfish 16 Classic nativ. OEX-Import mit Berserk auf dem Evo belegt; keine Zusage für jedes OEX-Paket. Namen und UCI-Level über die regulären Kategorien. |
| Physische Bretter | Chessnut Go und klassisches DGT Bluetooth mit echter Brettstellung und Zügen auf dem Evo belegt. Evo direkt über lokale AIDL-Anbindung; Sonderzüge mit Teststellungen geprüft. Millennium ChessLink BLE und Certabo USB sind mit Protokoll-Tests versehen, aber nicht mit echten Brettern abgenommen. DGT USB ist nicht zugesichert. Vision bleibt ein separater Weg. |
| MAME4droid | Eingebauter Emulator mit separaten ROM-/Artwork-Freigaben und eigener Konfiguration. Amsterdam und Boris wurden am Gerät benutzt. Startdialog-Fallback, Artwork-Wechsel und Rückkehr geprüft; keine Einzelabnahme des ganzen Retro-Katalogs. |
| Games (historische Partien) | Johans unveränderte Scid-Datenbank und Suche sind eingebunden. Android nutzt einen eigenen Scid-Prozess hinter dem bestehenden internen Webserver. Am Evo geprüft: je 50 echte Partien für die Startstellung und nach 1. e4. |
| Eigene PGNs | Laufende Zugliste und das private Speichern eigener Partien sind vorhanden. Externer PGN-Import ist in der aktuellen Android-App nicht angebunden. Export auf dem Evo ist noch nicht zuverlässig bestätigt. |
| Plattformdienste | Absichtlich nur lokale Weboberfläche; kein WLAN-Fernzugriff. Desktop-Kiosk, Linux-Update und SSH-Engine-Start wurden nicht als Android-Funktionen übernommen. |

**Android-Hochformat:** Brett und Fußzeile bleiben sichtbar; Buchliste, Buchauswahl und Analyse scrollen im eigenen Bereich. Die schmalere Scrollleiste ist unabhängig von der Größe der Tasten.

Offen für weitere Gleichheit: ein nativer Dateidialog für **PGN importieren/exportieren**.

[Versionsstand, Geräte und Ursprung der Änderungen](Android%20–%20Änderungen%20und%20Wartung.md) · [Update-Kurzanleitung](Android%20–%20Update-Kurzanleitung.md).
