# PicoChess Android: Millennium und Certabo testen

Stand: Android 0.1.40, Testbuild. Hardwaretests sind offen. Ein bestandener
Softwaretest ist keine Bestätigung für eine konkrete Bluetooth- oder USB-Kombination.

| Menüpunkt | Ziel dieser Testversion | Nicht Bestandteil dieses Tests |
| --- | --- | --- |
| Millennium ChessLink (BLE) | ChessLink-kompatibles Bluetooth LE (insbesondere ChessLink-Modul M822) | Bluetooth Classic, USB, WLAN und andere Millennium-Protokolle |
| Certabo (USB) | Certabo mit passendem USB-Seriell-Chip und Android-USB-Host/OTG | Certabo-Bluetooth und andere USB-Seriell-Chips |

## Ablauf am Gerät

1. Im Webmenü **System → EBoard** wählen, den Neustart bestätigen und das
   Brett verbinden. Prüfen, dass ein getrenntes Brett nicht als verbunden
   angezeigt wird. Bei Certabo ggf. die USB-Freigabe bestätigen und die
   übliche Certabo-Figurenkalibrierung durchführen.
2. Grundstellung aufbauen. Das Webbrett muss alle Figuren auf den richtigen
   Feldern anzeigen. **e2–e4** spielen, den Computerzug in PicoChess ablesen,
   am Brett nachziehen und Weiß erneut ziehen.
3. Sofern das Modell LEDs unterstützt: Prüfen, dass beim Computerzug Start-
   und Zielfeld stimmen. Bei Schlagen, Rochade und (wenn praktisch) Umwandlung
   die Anzeige mit dem echten Brett vergleichen.
4. Verbindung kurz trennen. Prüfen, dass der Status umschaltet, die Verbindung
   beim erneuten Anschließen bzw. Einschalten wiederkommt und die Stellung
   nicht verdoppelt oder verworfen wird. Danach bewusst zu **None** zurückgehen
   und überprüfen, dass das Touchbrett wieder benutzt werden kann. Bei Certabo
   nach dem Wiedereinstecken nötigenfalls erneut **Certabo (USB)** wählen und
   Android den Zugriff bestätigen. Ein Brett mit derselben bestätigten
   USB-Seriennummer soll keine Neukalibrierung benötigen.
5. Eine Partie auch als Schwarz starten und prüfen, dass PicoChess den ersten
   weißen Computerzug liefert und am Brett anzeigt.

Bitte beim Melden angeben: Board-Modell, ggf. ChessLink-Firmware, Verbindung
(BLE oder USB), Android-Gerät/Android-Version, PicoChess-Android-Version und
genau den ersten Schritt, der scheitert. Keine Bluetooth-Adresse und keine
privaten ROMs oder Artworks mitschicken.

### Sources for the test build
- [Millennium: compatible apps and development links](https://computerchess.com/en/Compatible-apps/For-Offline-Chess/)
- [Millennium: ChessLink Android manual](https://computerchess.com/media/57/9b/9b/1749546201/250610_ChessLink-App_manual_ENG.pdf)
- [Certabo: manufacturer's open protocol implementation](https://github.com/CERTABO/CERTABO-CHESSBOARDS-SOFTWARE)
- [Johan's original ChessLink and Certabo board code](https://github.com/JohanSjoblom/picochess/tree/22952c90f9c893bbf44c055992be5ee399e2a23b/eboard)
