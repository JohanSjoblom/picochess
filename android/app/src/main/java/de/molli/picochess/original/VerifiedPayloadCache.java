package de.molli.picochess.original;

import java.io.*;
import java.security.*;
import java.util.Locale;

/** Reuse only bytes proved equal to the actual installed APK asset stream,
 * never a mutable local checksum stamp. Independent of Android for fault tests. */
final class VerifiedPayloadCache {
    interface Source {InputStream open() throws IOException;}

    private static File checked(File dir,File dest)throws IOException{
        File parent=dir.getCanonicalFile();
        File canonical=new File(parent,dest.getName());
        if(!dest.getParentFile().getCanonicalFile().equals(parent)
                ||!canonical.getCanonicalFile().equals(canonical))
            throw new IOException("Unexpected linked payload cache path");
        return canonical;
    }

    private static String digest(InputStream src,OutputStream dst)throws IOException{
        try{
            MessageDigest hash=MessageDigest.getInstance("SHA-256");
            byte[] buf=new byte[65536];int n;
            while((n=src.read(buf))!=-1){hash.update(buf,0,n);if(dst!=null)dst.write(buf,0,n);}
            StringBuilder out=new StringBuilder();for(byte b:hash.digest())out.append(String.format(Locale.ROOT,"%02x",b&255));
            return out.toString();
        }catch(NoSuchAlgorithmException e){throw new IOException(e);}
    }

    static File quarantine(File dir,File dest)throws IOException{
        File safe=checked(dir,dest);
        if(!safe.exists())return null;
        if(!safe.isFile())throw new IOException("Unexpected payload cache type");
        File backup=new File(dir.getCanonicalFile(),"payload-repair-backup");
        if(!backup.getCanonicalFile().equals(backup)||(!backup.isDirectory()&&!backup.mkdirs()))
            throw new IOException("Payload repair backup unavailable");
        File stage=File.createTempFile("retired-", ".payload", backup);
        if(!stage.delete()||!stage.mkdir())throw new IOException("Cannot create unique payload backup");
        File previous=new File(stage,safe.getName());
        if(!safe.renameTo(previous))throw new IOException("Cannot preserve previous payload");
        return previous;
    }

    static void prepare(File dir,File dest,Source installed)throws IOException{
        File safe=checked(dir,dest);
        String expected=null;
        if(safe.exists()){
            if(!safe.isFile())throw new IOException("Unexpected payload cache type");
            // Signed APK is the root of trust. An altered cache and altered
            // local .sha256 metadata cannot manufacture an accepted payload.
            try(InputStream asset=installed.open()){expected=digest(asset,null);}
            try(InputStream cached=new FileInputStream(safe)){
                if(expected.equals(digest(cached,null)))return;
            }catch(IOException damaged){}
        }
        File tmp=File.createTempFile("payload-", ".tmp", dir.getCanonicalFile());
        File previous=null;
        try{
            String actual;
            try(InputStream src=installed.open();FileOutputStream out=new FileOutputStream(tmp)){
                actual=digest(src,out);out.getFD().sync();
            }
            if(expected!=null&&!expected.equals(actual))
                throw new IOException("Installed PicoChess payload changed during read");
            if(safe.exists())previous=quarantine(dir,safe);
            if(!tmp.renameTo(safe)){
                if(previous!=null&&!safe.exists())previous.renameTo(safe);
                throw new IOException("PicoChess payload could not be finalized");
            }
        }finally{tmp.delete();}
    }
}
