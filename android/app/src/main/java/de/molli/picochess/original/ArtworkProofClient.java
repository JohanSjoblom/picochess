package de.molli.picochess.original;

import org.json.JSONObject;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;

/** No bearer is ever sent to discovery. Exact expected origin/path is supplied
 * by the native lease, not by descriptor data. Never follow redirects. */
final class ArtworkProofClient {
    static String verify(String secret,String id,String origin,String expected)throws IOException{
        String challenge=ArtworkAuthWire.random(32);
        HttpURLConnection conn=null;
        try{
            conn=(HttpURLConnection)new URL(origin+"/engine-display").openConnection(Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(1200);conn.setReadTimeout(1200);conn.setUseCaches(false);
            conn.setRequestProperty("X-Pico-Artwork-Challenge",challenge);
            // No cookie is supplied by this native proof client. The path and
            // .2 domain also exclude all existing scoped browser credentials.
            if(conn.getResponseCode()!=200)throw new IOException("Artwork authentication failed");
            ByteArrayOutputStream data=new ByteArrayOutputStream();try(InputStream in=conn.getInputStream()){byte[] b=new byte[512];for(int n;(n=in.read(b))!=-1;){if(data.size()+n>4096)throw new IOException("Artwork descriptor too large");data.write(b,0,n);}}
            JSONObject v=new JSONObject(data.toString("UTF-8"));
            if(v.getInt("version")!=2||!expected.equals(v.getString("url"))||!ArtworkAuthWire.proof(secret,id,challenge,expected,v.getString("proof")))throw new IOException("Artwork authentication failed");
            return expected;
        }catch(org.json.JSONException|IllegalArgumentException e){throw new IOException("Artwork descriptor invalid");}finally{if(conn!=null)conn.disconnect();}
    }
}
