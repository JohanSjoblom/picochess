# Grundregel: möglichst nah an Johans PicoChess

1. **Johans GitHub-Quellcode ist die Referenz.** Nicht den älteren Android-Prototyp und nicht eine privat veränderte Kopie als Basis nehmen.
2. **Original vor Eigenbau.** Existierende Funktionen, Menüs, Symbole, Namen, Daten und Einstellungen zuerst suchen und wiederverwenden. Bei Unklarheit den Originalpfad prüfen, bevor Verhalten geändert wird. Keine rein kosmetischen Alternativen ohne Auftrag.
3. **Nur Android-spezifisch ergänzen.** Native Bretter, Engines, Dateizugriff und App-Lebenszyklus über kleine Adapter anbinden. Web-Änderungen eng auf Android begrenzen. Wenn Android einen Dienst braucht, möglichst den echten Originaldienst oder seine originale Suchfunktion über denselben internen Server einbinden. Kein zweiter Internet-/WLAN-Zugang.
4. **Upstream sauber halten.** Das Mac-Checkout und benutzereigene Dateien nicht verändern. Android-Adapter bleiben in diesem Projekt. Beim Bauen wird ein bestimmter Git-Commit mit den offiziellen zugehörigen Ressourcen gepackt. Patches müssen bei geänderten Ankerstellen abbrechen statt stillschweigend anzuwenden.
5. **Updates getrennt prüfen.** Einen neuen Commit erst als Kandidaten packen und die vorhandenen Funktionstests dagegen ausführen. Erst danach die feste Referenz und die Android-Paketversion hochziehen, signieren und auf das Testgerät übertragen. Nicht automatisch auf jeden neuen GitHub-Stand umstellen.
6. **Einstellungen behalten.** Eine Android-Aktualisierung ist eine Installation über die bestehende App, keine Deinstallation. Daten nur migrieren, wenn das wirklich nötig ist. Tests nach Möglichkeit auf dem Evo nachprüfen.

## Integration into this repository

This directory is the experimental Android platform project. The upstream
core is the repository root; the imported snapshot's original developer guide
and diff are under `handoff/`. Read `README.md` for the layout, build inputs
and verification status. Keep the prepared core payload generated from an
explicit upstream commit with `backend/stage_core.py`; make portable platform
adapter changes here and coordinate shared-core API changes with the root
AGENTS.md policies. Retain the original attribution and private development
materials locally pending agreement on distribution.


## VERBINDLICH: SOFTWAREARCHITEKTUR UND AUSLIEFERUNG

**Engine-spezifischer Implementierungscode darf nicht in Johanns allgemeinem
PicoChess-Core, der generischen Schach-GUI oder gemeinsamen Host-/Transportlogik
landen. Softwarearchitektur und Installations-/Auslieferungsarchitektur sind
unterschiedliche Entscheidungen.** Gilt für ALLE Engines: DOS, MAME,
historische Engines, Browser/WASM und OEX.

- Der allgemeine PicoChess-Core ist für Schachspiel und GUI zuständig.
  Schachbefehle und Suchergebnisse werden über UCI ausgetauscht. Die Engine
  entscheidet über die Ausgabe von bestmove.
- Enginespezifische Algorithmen, Emulatorsteuerung, private Protokolle,
  Telemetrieparser, Konsolenbefehle, Artwork, Animationstiming, Prüfungen
  bestimmter Originalprogramme und Sonderbehandlungen gehören in eine
  klar abgegrenzte Engine-Komponente, deren dedizierten Emulator-Adapter
  oder zugehörige Hilfsprogramme, nicht in generische PicoChess-Abläufe.
- Allgemeiner UCI-Transport, Paketverwaltung, deklarative Katalogdaten,
  generisches Hosting undurchsichtiger Engine-Artworks, gemeinsame Overlay-
  Bedienung sowie physische Brettgesten sind erlaubt. In diesen generischen
  Pfaden keine Verzweigung nach Engine-Namen und keine Auswertung privater
  Engine-Protokolle.
- **Die gemeinsame Auslieferung in derselben Android-APK ist erlaubt.**
  Der integrierte MAME-Kern, die dedizierte Retro/MAME-Anbindung, Randys
  Lua-Plugins und maschinenspezifische Renderer-/Audio-Anpassungen wurden
  bewusst als gemeinsames Installationspaket gewählt. Hauptgrund: die
  separat installierte MAME4droid-App pausiert im Hintergrund und störte
  dadurch Zugberechnung und den nahtlosen Artwork-Wechsel. Android schränkt
  zudem den Zugriff auf app-eigene Fremdverzeichnisse ein. MAME bleibt
  softwarearchitektonisch ein eigener Emulator hinter der Retro/UCI-Grenze.
  Nutzer-ROMs und austauschbare Artworks bleiben extern. Eine separate
  Engine-APK ist keine zwingende Architekturvoraussetzung. Nicht allein
  aufgrund der APK-Zugehörigkeit eine Auslagerung verlangen.
- Tatsächliche Aufrufpfade und Abhängigkeiten prüfen. Nur eine Datei
  innerhalb generischer Core-/Transportlogik umzubenennen oder zu
  verschieben ist keine Kapselung; dagegen darf ein klar dedizierter
  Emulator-Adapter maschinenspezifische Implementierung enthalten.
- Vor einer notwendigen Änderung am allgemeinen PicoChess-Core oder
  generischen Android-Ablauf ihren Umfang und die Architekturgrenze
  erklären. Engine-spezifische Ausnahme dort nur mit Dirks ausdrücklicher
  Zustimmung; eine Build- oder Testfreigabe reicht dafür nicht.
- Vor einer Vollständigkeitsbehauptung die betroffenen Engine-Familien
  prüfen. Die bestehende eigenständige DOS-OEX-Implementierung
  (UCI, DOSBox Pure, Import, Grafik und Ton) bleibt erhalten; alle sechs
  OEX-Importe und Artwork-Starts wurden am Evo geprüft. Diese sinnvolle
  Auslieferung ist kein Zwang zur separaten APK bei anderen Engines.
  Physische Gesten bleiben im gemeinsamen generischen Pfad. Android-
  Nachweise belegen weder iOS-Unterstützung noch die Prüfung anderer Familien.

Präzisierung von Dirk am 02.01.2027; siehe auch den MAME-Abschnitt in README
und START HIER.

## Engine-owned artwork boundary

Historical explanations, engine console protocols, graphical move timing and
private telemetry parsers belong to their engine-owned components (the
respective OEX provider for OEX engines, the dedicated emulator adapter for
bundled MAME). Do not add a special
engine name, private UCI prefix, or bestmove delay to the Android transport.
`engine-http-v1` is only a same-signer package-owned loopback display contract.
The host keeps generic overlay visibility, standard game actions and legal move
authority. Physical lift-and-return switching remains on that generic path.
Use ArtworkBackButton for both MAME and OEX return controls.

## Verbindliche Android-Artwork-Abnahme

- Vor „fertig“ oder „verteilbereit“ sämtliche angebotenen Bedienfunktionen am
  tatsächlich installierten Kandidaten prüfen. Ein erfolgreicher Start, ein
  legales UCI-Ergebnis oder eine laufende Animation reichen nicht.
- Bei jedem Artwork mit zusätzlichem interaktivem 2D-Brett in No-Eboard eine
  frische Partie ausschließlich dort spielen: erster Nutzerzug, Engine-Antwort,
  zweiter und weitere Nutzerzüge. Kein Neuladen und kein GUI-Wechsel als
  Reparatur. Eingaberecht und legale Züge müssen sich auch bei unveränderter
  bereits dargestellter FEN aktualisieren. Beide spielbaren Farben, optionales
  Ein-/Ausblenden und unterstützte Umwandlung berücksichtigen.
- Nach einer gemeinsamen Schnittstellenänderung alle betroffenen Artworks
  erfassen. Bei diesem Eingabefehler alle zusätzlichen interaktiven 2D-Bretter
  prüfen, einschließlich nur einblendbarer Bretter beim Schachtürken und der
  entsprechenden Funktion bei El Ajedrecista; keine Auswahl nur nach Stichprobe.
- No-Eboard-Eingaben und echtes Eboard getrennt prüfen. Engine-Denken,
  absichtlich noch nicht freigegebene Animation und ausstehende Bestätigung am
  physischen Brett dürfen keine vorzeitige Eingabe erlauben.
- Je Engine/Feature konkrete Testfolge, Host-/Paketversion, erwartetes und
  beobachtetes Ergebnis sowie Nachweis dokumentieren. Fast/Auto/Step-by-step,
  Navigation, Overlay-Zurück, Brettgesten, Ton und unterstützte Spielaktionen
  einschließen. Alte Versionen und iOS-Ergebnisse ersetzen keine Android-Tests.
- Gefundene Fehler im zuständigen Paket beheben und den neuen Kandidaten erneut
  testen. Offene Pflichtprüfungen ausdrücklich nennen; vorher keine fertige
  Abnahme behaupten oder den aktiven Verteilstand als geprüft aktualisieren.

## Lokale Upstream-Korrekturen erhalten

Das zusätzliche Register `backend/upstream-fixes.json` beschreibt die genehmigten
vorübergehenden Shared-Core-Korrekturen. Bei jedem übernommenen Master-Stand
müssen alle Einträge entweder nachweislich bereits enthalten sein oder geprüft
angewendet werden. Unerwartete Anker/Konflikte stoppen den Kandidatenbau; niemals
lokale Korrekturen stillschweigend mit Upstream überschreiben. Status und Hashes
stehen im neuen Payload unter `UPSTREAM-FIXES.json`. Details und die ausdrücklich
noch offene automatische Latest-Master-Anbindung des gewöhnlichen APK-Starts
stehen in `backend/UPSTREAM-FIXES.md`.
