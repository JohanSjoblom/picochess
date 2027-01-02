package de.molli.picochess.original;

import android.content.Context;
import org.json.JSONObject;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Private per-child lease; shared between app's :core and Activity processes,
 * never exposed to provider JS, public descriptors, game snapshots or logs. */
final class ArtworkSessionStore {
    final String id, secret, provider, revision, coreTag;
    final File record, ready;
    private ArtworkSessionStore(File root,String id,String secret,String provider,String revision,String coreTag){
        this.id=id;this.secret=secret;this.provider=provider;this.revision=revision;this.coreTag=coreTag;
        record=new File(root,id+".json");ready=new File(root,id+".port");
    }
    private static File root(Context c){return new File(new File(c.getFilesDir(),"pico-core"),"artwork-auth");}
    /** Called only after SessionLease grants this fresh :core exclusive ownership. */
    static void retireAbandoned(Context c){
        File dir=root(c);File[] files=dir.listFiles();if(files==null)return;
        for(File f:files)if(f.getName().matches("[0-9a-f]{32}\\.(json|port)"))f.delete();
    }
    static ArtworkSessionStore create(Context c,String provider,String revision,String coreToken)throws IOException{
        File dir=root(c);if(!dir.isDirectory()&&!dir.mkdirs())throw new IOException("Artwork lease directory unavailable");
        ArtworkSessionStore s=new ArtworkSessionStore(dir,ArtworkAuthWire.random(16),ArtworkAuthWire.random(32),provider,revision,ArtworkAuthWire.hash(coreToken));
        File temp=File.createTempFile("lease-",".tmp",dir);
        try{
            JSONObject v=new JSONObject().put("id",s.id).put("secret",s.secret).put("provider",provider).put("revision",revision).put("coreTag",s.coreTag);
            try(FileOutputStream out=new FileOutputStream(temp)){out.write(v.toString().getBytes(StandardCharsets.UTF_8));out.getFD().sync();}
            if(!temp.renameTo(s.record))throw new IOException("Artwork lease publication failed");
            return s;
        }catch(org.json.JSONException e){throw new IOException("Artwork lease invalid");}finally{temp.delete();}
    }
    private static String read(File f,int max)throws IOException{
        try(InputStream in=new FileInputStream(f);ByteArrayOutputStream data=new ByteArrayOutputStream()){
            byte[] buf=new byte[512];for(int n;(n=in.read(buf))!=-1;){if(data.size()+n>max)throw new IOException("Artwork lease too large");data.write(buf,0,n);}return data.toString("UTF-8");
        }
    }
    static ArtworkSessionStore open(Context c,String id,String provider,String revision,String coreToken)throws IOException{
        if(!ArtworkAuthWire.session(id))throw new IOException("No active artwork session");
        File dir=root(c), path=new File(dir,id+".json");
        try{
            JSONObject v=new JSONObject(read(path,2048));String tag=ArtworkAuthWire.hash(coreToken);
            if(!id.equals(v.getString("id"))||!provider.equals(v.getString("provider"))||!revision.equals(v.getString("revision"))||!ArtworkAuthWire.same(tag,v.getString("coreTag")))throw new IOException("Artwork session mismatch");
            String key=v.getString("secret");ArtworkAuthWire.decode(key);
            return new ArtworkSessionStore(dir,id,key,provider,revision,tag);
        }catch(org.json.JSONException|IllegalArgumentException e){throw new IOException("Invalid artwork lease");}
    }
    void attach(ProcessBuilder builder){builder.environment().put("PICO_ARTWORK_SESSION",id);builder.environment().put("PICO_ARTWORK_SECRET",secret);builder.environment().put("PICO_ARTWORK_READY",ready.getPath());}
    boolean live(){return record.isFile();}
    void revoke(){record.delete();ready.delete();}
    String authenticate()throws IOException{
        // Bounded readiness wait on background worker only. Never fallback to v1.
        long deadline=android.os.SystemClock.elapsedRealtime()+3000;
        while(live()&&!ready.isFile()&&android.os.SystemClock.elapsedRealtime()<deadline){try{Thread.sleep(50);}catch(InterruptedException e){Thread.currentThread().interrupt();throw new IOException("Artwork interrupted");}}
        if(!live())throw new IOException("Artwork lease expired");
        int port;try{port=Integer.parseInt(read(ready,16).trim());}catch(NumberFormatException e){throw new IOException("Invalid local artwork port");}
        String url=ArtworkAuthWire.url(port,id),origin="http://"+ArtworkAuthWire.HOST+":"+port;
        String verified=ArtworkProofClient.verify(secret,id,origin,url);
        if(!live())throw new IOException("Artwork lease expired");
        return verified;
    }
}
