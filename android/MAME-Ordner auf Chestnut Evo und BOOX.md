# MAME-Ordner auf Chestnut Evo und BOOX

## Chestnut Evo

Im eigenständigen MAME4droid 1.41.2 wurde nicht nur der ROM-Pfad,
sondern der komplette Datenordner umgestellt:

- **OPTION → Settings → Advanced → Installation path**:
  `/storage/emulated/0/Android/media/com.seleuco.mame4d2024/files/`
- **OPTION → Settings → General → Change ROMs path → Internal**:
  MAME verwendet damit den Unterordner `roms` des oben eingestellten
  Datenordners. „Internal“ meint hier relativ zu diesem Datenordner,
  nicht den alten Pfad unter `Android/data`.
- Artwork liegt im Unterordner `artwork`, Plugins und Konfiguration ebenfalls
  unter diesem Datenordner. Die Option **Use mame.ini for paths** blieb aus.

Nach einem normalen APK-Update bleibt die Einstellung normalerweise erhalten.
Falls MAME4droid erneut danach fragt, die obigen Einstellungen wählen. Änderungen
am Installationspfad verschieben bereits vorhandene Dateien nicht automatisch.

Beide Apps wurden aus diesem Datenordner geprüft: MAME4droid zeigte Mephisto
Excalibur mit vollständigem Artwork, PicoChess Android 0.1.46 erkannte 211
Retro-Geräte und zeigte das Boris-Artwork. Die beiden alten Dubletten unter
`Android/data` wurden erst nach dem bytegenauen Vergleich entfernt
(430 ROM-Dateien, 160 Artwork-Dateien). Die Konfiguration am alten Ort
blieb als Rückweg unangetastet. PicoChess hat für beide neuen Unterordner
nur Lesefreigaben.

Falls Boris beim Start „This system has no sound hardware“ zeigt, einmal
**OK** oben links drücken. Die Meldung betrifft das emulierte Gerät, nicht
PicoChess' Sprachausgabe.

## BOOX Note Air 4C

- ROMs: `/storage/emulated/0/Android/roms`
- Artwork: `/storage/emulated/0/Android/media/com.seleuco.mame4d2024/files/artwork`

Die beiden Verzeichnisse werden im PicoChess-Retro-Menü separat freigegeben.
