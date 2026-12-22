# Embedded MAME: Wechsel und erneuter Start
Für jeden Versuch getrennt prüfen: ROM/Artwork-Freigabe, nativer Start,
UCI-Bereitschaft und einen legalen Gegenzug. Ein erkanntes ROM allein gilt
nicht als funktionsfähige Engine.

## Reproduzierter Fehler (Evo, Android-Teststand 0.1.46)
Boris lief nach einem frischen Start aus den freigegebenen Ordnern. Nach
Boris → Stockfish → Boris scheiterte die neue MAME-Sitzung, obwohl PicoChess
211 Retro-Geräte erkannte und beide Ordner lesbar waren. Der zweite Start
bekommt ein neues Arbeitsverzeichnis. Die aktuell in den App-Prozess
eingebettete MAME-Laufzeit lässt nach dem ersten Ende absichtlich keinen
zweiten nativen Start im selben Prozess zu. Kein Pfadproblem.

## Ziel für die Korrektur
Eine nicht exportierte Android-MAME-Laufzeit in einem eigenen Prozess pro
Sitzung. PicoChess-Weboberfläche und Spielkern nicht neu starten. Artwork
anzeigen oder wieder einklappen darf die laufende Engine nicht beenden.
Sichtbare Fehler und verspätete Rückmeldungen genau einer Sitzungs-ID
zuordnen. Beenden bestätigen, bevor Arbeitsspeicher, Oberfläche und
temporäre Sitzungsdateien freigegeben werden. Ein abgestürzter oder
hängender Worker darf die nächste Sitzung nicht blockieren. Quellcode von
Johan sowie ROM-/Artwork-Originale bleiben unangetastet.

## Geräte-Abnahme vor einer Freigabe
1. Evo und BOOX: Boris frisch starten und einen legalen Gegenzug prüfen.
2. In derselben PicoChess-Sitzung Boris → Stockfish → Boris, dann ein
   anderes vorhandenes Retro-Gerät; jeweils echte UCI-Bereitschaft
   und Gegenzug prüfen. Die PicoChess-App darf dabei nicht neu starten.
3. Je einmal mit Artwork an und aus. Beim Ein-/Ausblenden bleibt die
   laufende MAME-Sitzung erhalten. Bei einem Fehler darf keine unsichtbare
   Warnung die Engine blockieren.
4. App beenden und prüfen, dass der eigene MAME-Prozess beendet ist.
   Fehlerfall (fehlendes ROM, fehlgeschlagener nativer Start und Timeout)
   darf den nächsten Retro-Start nicht verhindern.

Stand: Ursache lokal bestätigt, isolierte Laufzeit und wiederholter
Gerätetest noch offen. Keine Freigabe aufgrund eines Einzeltests.
