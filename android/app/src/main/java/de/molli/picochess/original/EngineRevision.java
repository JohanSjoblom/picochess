package de.molli.picochess.original;

import java.nio.charset.StandardCharsets;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.Map;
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
            return hex(hash.digest());
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static String hex(byte[] fingerprint) {
        char[] result = new char[fingerprint.length * 2];
        for (int i = 0; i < fingerprint.length; i++) {
            int value = fingerprint[i] & 255;
            result[i * 2] = HEX[value >>> 4];
            result[i * 2 + 1] = HEX[value & 15];
        }
        return new String(result);
    }

    /** Per-launcher bounded cache. Installation metadata is a cache key only:
     * it is deliberately not part of the revision returned to saved levels. */
    static final class FileCache {
        private final Map<String, String> cache = new LinkedHashMap<String,String>(16,0.75f,true) {
            @Override protected boolean removeEldestEntry(Map.Entry<String,String> eldest) {
                return size() > 64;
            }
        };
        String contentRevision(String key,String pkg,File binary,String installationKey) throws IOException {
            if (!binary.isFile() || !binary.equals(binary.getCanonicalFile()))
                throw new IOException("Engine file is unavailable");
            long size=binary.length(), modified=binary.lastModified();
            String cacheKey=digest(installationKey,binary.getPath(),Long.toString(size),Long.toString(modified));
            String content;
            synchronized(cache){content=cache.get(cacheKey);}
            if(content==null) {
                MessageDigest hash;
                try { hash=MessageDigest.getInstance("SHA-256"); }
                catch(NoSuchAlgorithmException impossible){throw new IllegalStateException(impossible);}
                long read=0;
                try(FileInputStream in=new FileInputStream(binary)) {
                    byte[] buffer=new byte[131072];
                    int n;
                    while((n=in.read(buffer))!=-1) { hash.update(buffer,0,n); read+=n; }
                }
                if(read!=size || !binary.isFile() || !binary.equals(binary.getCanonicalFile())
                    || binary.length()!=size || binary.lastModified()!=modified)
                    throw new IOException("Engine changed while reading");
                content=hex(hash.digest());
                synchronized(cache){cache.put(cacheKey,content);}
            }
            return digest("oex-sha256-v1",key,pkg,content);
        }
    }

    private EngineRevision() {}
}
