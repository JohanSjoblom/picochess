package de.molli.picochess.original;

/** Fit the entire logical MAME canvas into the Android drawable, with uniform scaling. */
public final class ArtworkFrameFit {
    private ArtworkFrameFit() {}
    static long size(int width, int height) {
        return ((long) width << 32) | (height & 0xffffffffL);
    }
    static int width(long size) { return (int)(size >>> 32); }
    static int height(long size) { return (int)size; }
    public static long visible(int bufferWidth, int bufferHeight, int visibleWidth, int visibleHeight) {
        return visibleWidth > 0 && visibleHeight > 0
            ? size(visibleWidth, visibleHeight) : size(bufferWidth, bufferHeight);
    }
    static long contain(long frame, int availableWidth, int availableHeight) {
        int w = width(frame), h = height(frame);
        if (w <= 0 || h <= 0 || availableWidth <= 0 || availableHeight <= 0)
            return size(Math.max(0, availableWidth), Math.max(0, availableHeight));
        if ((long) availableWidth * h <= (long) availableHeight * w)
            return size(availableWidth, Math.max(1, (int)Math.round((double) availableWidth * h / w)));
        return size(Math.max(1, (int)Math.round((double) availableHeight * w / h)), availableHeight);
    }
}
