package de.molli.picochess.original;

import java.nio.file.*;
import java.io.*;

final class AndroidIndependentReviewProbe {
    static void check(boolean value,String label){if(!value)throw new AssertionError(label);}
    public static void main(String[] args)throws Exception{
        VendorTransactionGate gate=new VendorTransactionGate();
        long first=gate.begin();
        check(gate.timeout(first),"blocked call detected");
        try{gate.begin();throw new AssertionError("parallel LED/vendor call");}
        catch(IllegalStateException expected){}
        check(gate.finish(first),"late completion releases quarantine only");
        long second=gate.begin();
        check(!gate.timeout(first)&&!gate.finish(first)&&gate.busy(),"stale callbacks cannot retire new call");
        check(gate.finish(second)&&!gate.busy()&&!gate.timedOut(),"normal recovery");
        Path root=Files.createTempDirectory("pico-retro-review");
        try{
            Path old=Files.createDirectory(root.resolve("11111111111111111111111111111111"));
            Path fresh=Files.createDirectory(root.resolve("22222222222222222222222222222222"));
            Path done=Files.createDirectory(root.resolve("33333333333333333333333333333333"));
            Path unrelated=Files.createDirectory(root.resolve("user-configuration"));
            Files.write(done.resolve("returned"),new byte[]{1});
            Files.write(unrelated.resolve("board.cfg"),new byte[]{42});
            Files.createSymbolicLink(old.resolve("do-not-follow"),unrelated);
            old.toFile().setLastModified(System.currentTimeMillis()-48L*60*60*1000);
            RetroScratch.retire(root.toFile(),System.currentTimeMillis(),false);
            check(Files.exists(old)&&Files.exists(done),"worker alive: no cleanup");
            RetroScratch.retire(root.toFile(),System.currentTimeMillis(),true);
            check(!Files.exists(old)&&!Files.exists(done)&&Files.exists(fresh),"stale and closed only");
            check(Files.readAllBytes(unrelated.resolve("board.cfg"))[0]==42,"never follow external link");
        }finally{
            try(java.util.stream.Stream<Path> paths=Files.walk(root)){
                for(Path p:paths.sorted(java.util.Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(p);
            }
        }
        Path cacheRoot=Files.createTempDirectory("pico-payload-proof");
        try{
            File dest=cacheRoot.resolve("core.payload").toFile();
            byte[] expected="authoritative APK asset".getBytes(java.nio.charset.StandardCharsets.UTF_8);
            byte[] altered=expected.clone();altered[0]^=1;
            VerifiedPayloadCache.Source installed=()->new ByteArrayInputStream(expected);
            VerifiedPayloadCache.prepare(cacheRoot.toFile(),dest,installed);
            check(java.util.Arrays.equals(Files.readAllBytes(dest.toPath()),expected),"initial signed bytes");
            dest.setLastModified(1234567000L);
            long before=dest.lastModified();
            VerifiedPayloadCache.prepare(cacheRoot.toFile(),dest,installed);
            check(dest.lastModified()==before,"healthy cache not rewritten");
            Files.write(dest.toPath(),altered);
            // Old code accepted a corresponding forged local checksum stamp.
            StringBuilder forgedHash=new StringBuilder();for(byte b:java.security.MessageDigest.getInstance("SHA-256").digest(altered))forgedHash.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
            String forged="12345"+(char)10+forgedHash+(char)10;
            Files.write(cacheRoot.resolve("core.payload.sha256"),forged.getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            VerifiedPayloadCache.prepare(cacheRoot.toFile(),dest,installed);
            check(java.util.Arrays.equals(Files.readAllBytes(dest.toPath()),expected),"altered archive+mutable stamp cannot bypass");
            try(java.util.stream.Stream<Path> paths=Files.walk(cacheRoot.resolve("payload-repair-backup"))){
                Path previous=paths.filter(Files::isRegularFile).findFirst().orElseThrow(AssertionError::new);
                check(java.util.Arrays.equals(Files.readAllBytes(previous),altered),"previous damaged cache bytes preserved");
            }
            Path linked=cacheRoot.resolve("linked.payload"),outside=cacheRoot.resolve("untouched.txt");
            Files.write(outside,new byte[]{42});Files.createSymbolicLink(linked,outside);
            try{VerifiedPayloadCache.prepare(cacheRoot.toFile(),linked.toFile(),installed);throw new AssertionError("payload link accepted");}
            catch(IOException denied){check(Files.readAllBytes(outside)[0]==42&&Files.isSymbolicLink(linked),"linked external data untouched");}
            try{VerifiedPayloadCache.prepare(cacheRoot.toFile(),dest,()->{throw new IOException("missing APK asset");});throw new AssertionError("missing signed asset accepted");}
            catch(IOException denied){check(java.util.Arrays.equals(Files.readAllBytes(dest.toPath()),expected),"unavailable source preserves bytes without authorizing cache");}
        }finally{
            try(java.util.stream.Stream<Path> paths=Files.walk(cacheRoot)){
                for(Path p:paths.sorted(java.util.Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(p);
            }
        }
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        try{BoundedArchiveCopy.copy(new ByteArrayInputStream(new byte[64]),out,32);throw new AssertionError("oversized artwork");}
        catch(IOException expected){check(out.size()==0,"over-limit bytes not written");}
        check(BoundedArchiveCopy.copy(new ByteArrayInputStream(new byte[16]),out,32)==16&&out.size()==16,"bounded artwork copy");
        System.out.println("PASS stale Binder transaction gate, guarded scratch cleanup, bounded Novag archive copy, signed APK payload cache identity");
    }
}
