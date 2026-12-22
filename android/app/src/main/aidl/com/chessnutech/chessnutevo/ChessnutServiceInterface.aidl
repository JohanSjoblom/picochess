package com.chessnutech.chessnutevo;

import android.graphics.Bitmap;
import com.chessnutech.chessnutevo.ChessnutServiceChessBoardCallback;
import com.chessnutech.chessnutevo.ChessnutServiceChessnutVisionCallback;

// ABI declarations from the documented public EVO contract.
// Order is significant; PicoChess does not invoke any Vision operations.
interface ChessnutServiceInterface {
    String getFen();
    oneway void setLed(in boolean[] ledSwitches, in byte[] r, in byte[] g, in byte[] b);
    oneway void chessDetect(in Bitmap imageBitmap, in String UUID);
    String registerChessnutVisionCallback(ChessnutServiceChessnutVisionCallback callback);
    void unregisterChessnutVisionCallback(ChessnutServiceChessnutVisionCallback callback);
    void registerChessBoardCallback(ChessnutServiceChessBoardCallback callback);
    void unregisterChessBoardCallback(ChessnutServiceChessBoardCallback callback);
}
