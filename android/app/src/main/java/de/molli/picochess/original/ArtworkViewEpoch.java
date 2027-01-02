package de.molli.picochess.original;

/** UI-thread-only ownership token for callbacks from background discovery and
 * WebView; reopening the same provider/session still changes ownership. */
final class ArtworkViewEpoch {
    private long epoch;
    long next(){return ++epoch;}
    void revoke(){++epoch;}
    boolean owns(long candidate){return epoch==candidate;}
}
