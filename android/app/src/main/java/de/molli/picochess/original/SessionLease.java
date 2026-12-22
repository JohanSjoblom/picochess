package de.molli.picochess.original;

import java.io.File;
import java.io.IOException;

/** One deliberate start consumes one grant, even if Android rebinds after a crash. */
final class SessionLease {
    private static File grant(File dir,String token){
        if(token==null||!token.matches("[a-f0-9]{64}"))throw new IllegalArgumentException("Invalid session token");
        return new File(dir,"launch-"+token);
    }
    static void issue(File dir,String token)throws IOException {
        if(!dir.isDirectory()&&!dir.mkdirs()&&!dir.isDirectory())throw new IOException("Session directory unavailable");
        if(!grant(dir,token).createNewFile())throw new IOException("Session already issued");
    }
    static boolean take(File dir,String token){
        File source=grant(dir,token);
        if(!source.isFile())return false;
        File claim=new File(dir,source.getName()+".claimed");
        try{
            if(!claim.createNewFile())return false;
            try{return source.isFile()&&source.delete();}
            finally{claim.delete();}
        }catch(IOException unavailable){return false;}
    }
    static void revoke(File dir,String token){if(token!=null)grant(dir,token).delete();}
}
