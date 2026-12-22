# Certabo auf Android: USB-OTG-Testplan

**Status:** Protokoll-Fixtures bestanden, echtes Brett nicht verfügbar. Unterstützt
wird in diesem Build nur **USB-OTG**, nicht Certabo-Bluetooth/BLE oder WLAN.
Voraussetzung ist ein Android-Gerät mit USB-Host-Modus und ein Datenkabel bzw.
OTG-Adapter. Die gefilterten Einport-UARTs sind CP210x 10c4:ea60 sowie FTDI
0403:6001 und 0403:6015. Andere VID/PID, mehrportige Chips und CH340 sind
nicht implementiert. Die Chipprofile sind keine Garantie für jedes Brettmodell.

## So testet jemand mit echtem Brett

1. Brett verbinden, Standardaufstellung aufbauen, in PicoChess unter
   System → E-Board **Certabo USB** wählen, Wechsel bestätigen und Androids
   USB-Zugriff erlauben. Bei mehreren passenden Adaptern den richtigen wählen.
2. Prüfen, ob der Fußleistenstatus von „wartet“ auf verbunden wechselt, das
   Brett korrekt auf der Web-Oberfläche erscheint und LEDs nach der
   Anfangskalibrierung erlöschen. Zusätzliche Damen für den ersten Test vom
   Spielfeld nehmen. Die Kalibrierung und Orientierung kommen aus Johan
   Sjöbloms Originaltreiber.
3. e2–e4 auf dem Brett ziehen, sichtbaren Zug bestätigen; die zwei aufleuchtenden
   Felder des Engine-Gegenzugs und die übertragene Stellung prüfen.
4. USB abziehen, getrennten Status prüfen. Einstecken, erneut **Certabo USB**
   öffnen und Androids neue USB-Freigabe erteilen. Bei gleicher gemeldeter
   USB-Serienidentität bleibt die Kalibrierung erhalten. Bei einem anderen Gerät
   oder fehlender eindeutiger Serienidentität zur Grundstellung zurück, damit
   der PicoChess-Treiber neu kalibrieren kann.
5. Wenn es hakt: Android-Version, Brettmodell, USB-VID/PID, sichtbarer Status und
   welcher Schritt nicht funktionierte notieren. Keine Seriennummer oder
   persönlichen Angaben für die Fehlerbeschreibung nötig.

## Automatische Abnahme

- `test_android_certabo_usb.py`: verdrahtet Johans echten Parser, Kalibrierung,
  Stellungsweitergabe, LED-Ausgabe, Ausschluss unpassender UART-Daten,
  USB-Verlust, erneute Freigabe mit gleicher Hardware, neue Kalibrierung für
  andere Hardware. Benutzt keine echten USB-Geräte.
- `CertaboUsbWireProbe.java`: uart-Kontrollwerte für 38400 8N1, Profile,
  FTDI-Statusbytes pro USB-Paket und Abbruch bei fehlerhafter USB-Konfiguration.
- Auf dem Mac sind die 39 vorhandenen Johan-Tests für Certabo, Sentio und RGB-LED
  zusätzlich durchgelaufen. Android SDK 35 hat die Java-Adapter kompiliert.

Referenzen: [Certabo: öffentliches serielles USB-Protokoll](https://www.certabo.com/faq/),
[Hersteller-App mit USB-OTG](https://play.google.com/store/apps/details?id=org.petero.certabodroid),
[Johan Sjöbloms Certabo-Code](https://github.com/JohanSjoblom/picochess/tree/master/eboard/certabo),
[Certabo-Lichess (SiLabs)](https://github.com/haklein/certabo-lichess),
[Android USB-UART-Referenz](https://github.com/mik3y/usb-serial-for-android).
