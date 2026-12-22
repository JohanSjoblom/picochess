# PicoChess for Android · Test notes

This is an experimental Android port of Johan Sjöblom’s PicoChess. It runs the original PicoChess core and web interface locally on the tablet. You don’t need a Raspberry Pi or a separate web server. The first target is a 64-bit ARM Android device (Android 7 or later); not every model or Android version has been tested.

## First run
1. Open PicoChess. The chessboard should appear after a brief startup screen, without another Start button.
2. Play a few moves against the built-in Stockfish. Check the clock, the move list and the voice announcements.
3. If you already have trusted OEX chess engines installed: open **Engine → Add engine**, choose **Modern** or **Special**, and pick an engine. Once it is added, open that group and select the engine to play against it. Adding it does not switch the current opponent or mark it as a favorite. In the engine list, the gear next to an engine opens **Engine Options**. Adjust settings and use **Save as Level**. The new name appears in the original level picker; saving does not activate it.
4. Use **Exit** or dismiss the app from Android's recent-apps screen when you’re done. PicoChess is designed not to keep an engine running in the background.

The board toolbar keeps the original Flip and Sync icons and adds a palette shortcut to the original one-tap board-color cycle. The full color and piece selection is under Menu → Display. Chessnut Go, classic DGT Bluetooth, and MAME4droid Retro have been tested on the Evo. OEX support varies by engine. Historical Games lookup uses Johan’s original Scid database. External PGN import is not yet available; external PGN export is not verified. Please include the tablet model, Android version, and exact message with any issue.

## Private draft for Randy

Hi Randy, I finally have Johan’s original PicoChess interface running directly on my Chessnut Evo, without a Pi. Would you like to try it on your Android tablet? I’d love to know how the board, clock and voices behave on a different device. After all the testing and work you’ve put into PicoChess, I thought you might enjoy seeing this.  

Dirk
