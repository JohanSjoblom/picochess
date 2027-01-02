package de.molli.picochess.original;

import java.io.IOException;

/** Retain the first exact Super Mondial B firmware fault already published by
 * the Lua mailbox, even if MAME closes before Java's next response poll. */
final class RetroFirmwareFailure {
    private static final String PREFIX = "info string [SMONDIALB FIRMWARE] ";
    private static final int MAX_PENDING_LINES = 32;
    private RetroFirmwareFailure() {}
    interface LineReader { String next() throws IOException; }
    static String message(String driver, String line) {
        return "smondialb".equals(driver) && line != null && line.length() <= 4096
                && line.startsWith(PREFIX) ? line.substring("info string ".length()) : null;
    }
    static String firstOnClose(String driver, LineReader reader) throws IOException {
        if (!"smondialb".equals(driver)) return null;
        for (int i = 0; i < MAX_PENDING_LINES; i++) {
            String line = reader.next();
            if (line == null) return null;
            String reason = message(driver, line);
            if (reason != null) return reason;
        }
        return null;
    }
}
