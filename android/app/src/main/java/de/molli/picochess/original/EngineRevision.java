package de.molli.picochess.original;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Version fingerprint, not a package authenticity check. */
final class EngineRevision {
    private static final char[] HEX = "0123456789abcdef".toCharArray();

    static String digest(String... fields) {
        try {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            for (String field : fields) {
                byte[] bytes = field.getBytes(StandardCharsets.UTF_8);
                int n = bytes.length;
                for (int shift = 24; shift >= 0; shift -= 8) hash.update((byte) (n >>> shift));
                hash.update(bytes);
            }
            byte[] fingerprint = hash.digest();
            char[] hex = new char[fingerprint.length * 2];
            for (int i = 0; i < fingerprint.length; i++) {
                int value = fingerprint[i] & 255;
                hex[i * 2] = HEX[value >>> 4];
                hex[i * 2 + 1] = HEX[value & 15];
            }
            return new String(hex);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private EngineRevision() {}
}
