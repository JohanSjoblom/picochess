package de.molli.picochess.original;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** A deliberate menu exit belongs only to the session which requested it. */
final class AppExitNotice {
    private static File marker(File dir){return new File(dir,"user-exit.session");}
    private static byte[] fingerprint(String token){
        if(token==null||!token.matches("[a-f0-9]{64}"))throw new IllegalArgumentException("Invalid session token");
        try{return MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.US_ASCII));}
        catch(NoSuchAlgorithmException impossible){throw new AssertionError(impossible);}
    }
    static void mark(File dir,String token)throws IOException {
        byte[] value=fingerprint(token);
        File temporary=new File(dir,"user-exit.session.tmp");
        try(FileOutputStream out=new FileOutputStream(temporary)){
            out.write(value);out.getFD().sync();
        }
        if(!temporary.renameTo(marker(dir)))throw new IOException("Cannot record app exit");
    }
    static boolean matches(File dir,String token){
        if(token==null)return false;
        byte[] expected=fingerprint(token),actual=new byte[expected.length];
        try(FileInputStream in=new FileInputStream(marker(dir))){
            int offset=0,n;
            while(offset<actual.length&&(n=in.read(actual,offset,actual.length-offset))>0)offset+=n;
            return offset==actual.length&&in.read()==-1&&MessageDigest.isEqual(expected,actual);
        }catch(IOException unavailable){return false;}
    }
}
