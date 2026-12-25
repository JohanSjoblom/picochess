package de.molli.picochess.original;

import java.io.File;
import java.nio.file.Files;
import java.nio.charset.StandardCharsets;

final class EngineRevisionProbe {
    public static void main(String[] args) throws Exception {
        String key="oex:a:liba.so",pkg="a";
        // Keep the exact old opaque digest for migration and built-in use.
        String old=EngineRevision.digest(key,pkg,"1","3","/apple","200","100");
        String changed=EngineRevision.digest(key,pkg,"2","3","/another","200","101");
        if(old.equals(changed) || !old.matches("[0-9a-f]{64}") ||
           EngineRevision.digest("a","bc").equals(EngineRevision.digest("ab","c")))
            throw new AssertionError("Invalid legacy revision behavior");
        File dir=Files.createTempDirectory("pico-oex-hash").toFile().getCanonicalFile();
        File before=new File(dir,"old"),after=new File(dir,"new");
        byte[] binary="identical Patricia executable bytes".getBytes(StandardCharsets.UTF_8);
        try {
            Files.write(before.toPath(),binary);
            Files.write(after.toPath(),binary);
            after.setLastModified(before.lastModified()+10000);
            EngineRevision.FileCache cache=new EngineRevision.FileCache();
            String original=cache.contentRevision(key,pkg,before,old);
            String repack=cache.contentRevision(key,pkg,after,changed);
            if(!original.equals(repack) || !original.matches("[0-9a-f]{64}") ||
               !repack.equals(cache.contentRevision(key,pkg,after,changed)))
                throw new AssertionError("Unchanged binary invalidated by app update");
            long sameTimestamp=after.lastModified();
            binary[0]^=1;
            Files.write(after.toPath(),binary);
            after.setLastModified(sameTimestamp);
            String updated=cache.contentRevision(key,pkg,after,"new-install-token");
            if(original.equals(updated)) throw new AssertionError("Changed same-size binary was not rehashed");
            if(updated.equals(cache.contentRevision("oex:b:liba.so","b",after,"new-install-token")))
                throw new AssertionError("Different engine identity collided");
            Files.delete(after.toPath());
            try {cache.contentRevision(key,pkg,after,"new-install-token"); throw new AssertionError("Missing executable accepted");}
            catch(java.io.IOException expected){}
            System.out.println("PASS repack and path change preserve identical bytes; changed same-size binary invalidates; identity and missing file checked");
        } finally {before.delete();after.delete();dir.delete();}
    }
}
