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
