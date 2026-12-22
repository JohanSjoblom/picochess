package com.chessnutech.chessnutevo;
interface ChessnutServiceChessnutVisionCallback {
    oneway void onDetectionResult(in boolean valid, in float[] x, in float[] y, in float[] w,
        in boolean promote, in String fen, in int[] stars);
}
