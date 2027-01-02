# Retro-Katalog: Bestandsaufnahme (kein Start)
Randy, Stand `picochess_randy_122026/engines/aarch64/retro.ini`: Amsterdam,
Dallas 16, MM IV, MM V, Rebel 5.0 und Roma 32. Die Original-INI bleibt unangetastet.
Die Mac-Referenz und die lokale Evo-Kopiervorlage wurden rein lesend inventarisiert.
Das ist kein Test auf dem Evo.

```sh
python3 retro_inventory.py --retro-ini /Pfad/retro.ini --mame-data /Pfad/MAME \
    --listxml /Pfad/amsterd.xml --listxml /Pfad/dallas16.xml
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v
```

`--listxml` ist wiederholbar; Metadaten vom Ziel-MAME mit `-listxml <System>`
exportieren und Clone-Eltern separat einschließen, falls der erste Export sie
nicht enthält. Ohne XML bleibt die Abhängigkeit unbekannt. Das Tool ruft
MAME nicht auf und liest keine ROM-/Artwork-Dateiinhalte. Es vergleicht nur
Dateinamen. Es respektiert weder fremde MAME-Pfadeinstellungen noch simuliert
es MAMEs ROM-Auflösung (merged/split/non-merged); ein nicht gefundener Name
bedeutet nicht zwangsläufig fehlende ROM-Daten. Artwork ist optional. Die
Softwarelisten IDs bei MM4/MM5 beweisen nicht, dass die Grundprofile ein
Modul benötigen. Extraprofile mit gewählten Modulen brauchen ein eigenes,
durch den Transport validiertes Profil.

Die zwei JSON-Berichte zeigen: Alle sechs direkten ROM-, Artwork- und
Interface-Kandidaten existieren in der Mac-Referenz. Dallas 16 hat den
Elternsatz Dallas 32. Die gewählte lokale Evo-Kopiervorlage enthält kein
`roms`-Verzeichnis, kein separat aufgebautes `chessengine` und keine
passenden Artwork-Namen für diese sechs; das ist keine Aussage über den
tatsächlichen Evo-Datenträger. Ein autozug-Plugin ist kein Nachweis eines
PicoChess-UCI-Transports.

## Android-Übergabe (SAF)
Der Desktop-Helfer ist keine Android-Berechtigungslösung. Der Kotlin-/Java-
Adapter nutzt den gewählten `ACTION_OPEN_DOCUMENT_TREE`-URI und dauerhaft
nur die Lesefreigabe. Per DocumentFile oder DocumentsContract die Kinder
`roms`, `artwork`, `plugins/chessengine`, darin `plugin.json`, `init.lua`
und `interfaces/<machine>.lua` aufzählen. Original-INI und MAME-Metadaten
werden als strukturierte Katalogdaten gebündelt; keine Skripte und keine
ROMs mitliefern. URI nicht in einen vermeintlichen Dateipfad umwandeln.
Nicht lesbare Ordner separat ausweisen und nicht als leere, erfolgreich
gescannte Sammlung darstellen. Der Katalog verwendet die PicoChess-IDs
`mame/<machine>`, die später für die explizite Transport-Zuordnung bleiben.

JSON-Schema 1: `profiles[]` mit stabilem `id`, `machine`, `title`,
`manifest.{media,parents,unknown,software_lists}`, Kandidatenflags sowie
`state=inspection_only`; auf Wurzelebene `transport=unverified`.
Ein Profil erst nach belegtem UCI-Handshake, legalem Zug und sauberem
Prozessende als spielbar im Retro-Katalog anbieten.

## Anzeigetexte der eingebauten Retro-Engines

Die APK enthält eine generierte, feste Kopie der Originalfelder `web`,
`large`, `medium` und `small`. Profile, Level und verfügbare ROMs ändern
sich dadurch nicht. Der normale Build braucht keinen Zugriff auf den Randy-Ordner.

Bei einer neuen Referenz aus dem Android-Projektordner ausführen:

```sh
python3 retro-bridge/catalog/generate_pico_profiles.py --display-only \
  app/src/main/python/android_retro_display.py \
  "/Pfad/zur/vollständigen/retro.ini" "/Pfad/zu/Randys/retro.ini"
```

Die optionale zweite INI überschreibt nur die vorhandenen Textfelder für
passende Geräte. Die Routine liest weder ROMs noch Artwork noch Startbefehle.
