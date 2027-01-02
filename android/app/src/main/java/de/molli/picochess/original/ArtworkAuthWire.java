package de.molli.picochess.original;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** v2 generic local transport wire format; no Android or engine dependency. */
final class ArtworkAuthWire {
    static final String HOST="127.0.0.2";
    static final SecureRandom RNG=new SecureRandom();
    static String hex(byte[] b){StringBuilder s=new StringBuilder();for(byte v:b)s.append(String.format(java.util.Locale.ROOT,"%02x",v&255));return s.toString();}
    static String random(int n){byte[] b=new byte[n];RNG.nextBytes(b);return hex(b);}
    static byte[] decode(String h){if(h==null||!h.matches("[0-9a-f]{64}"))throw new IllegalArgumentException("Invalid artwork secret");byte[] b=new byte[32];for(int i=0;i<32;i++)b[i]=(byte)Integer.parseInt(h.substring(2*i,2*i+2),16);return b;}
    static String mac(String secret,String... fields){try{Mac h=Mac.getInstance("HmacSHA256");h.init(new SecretKeySpec(decode(secret),"HmacSHA256"));StringBuilder message=new StringBuilder();for(String field:fields){if(message.length()>0)message.append('|');message.append(field);}return hex(h.doFinal(message.toString().getBytes(StandardCharsets.US_ASCII)));}catch(java.security.GeneralSecurityException impossible){throw new IllegalStateException("HMAC unavailable",impossible);}}
    static String hash(String secret){try{return hex(MessageDigest.getInstance("SHA-256").digest(secret.getBytes(StandardCharsets.UTF_8)));}catch(java.security.GeneralSecurityException impossible){throw new IllegalStateException("SHA256 unavailable",impossible);}}
    static boolean same(String a,String b){return a!=null&&b!=null&&MessageDigest.isEqual(a.getBytes(StandardCharsets.US_ASCII),b.getBytes(StandardCharsets.US_ASCII));}
    static boolean session(String id){return id!=null&&id.matches("[0-9a-f]{32}");}
    static String url(int port,String id){if(port<1024||port>65535||!session(id))throw new IllegalArgumentException("Invalid artwork endpoint");return "http://"+HOST+":"+port+"/"+id+"/";}
    static String cookieName(String id){if(!session(id))throw new IllegalArgumentException("Invalid artwork session");return "pico_art_"+id;}
    static String cookie(String secret,String id){return cookieName(id)+"="+mac(secret,"cookie-v2",id)+"; Path=/"+id+"/; HttpOnly; SameSite=Strict";}
    static String expiredCookie(String id){return cookieName(id)+"=; Path=/"+id+"/; Max-Age=0; HttpOnly; SameSite=Strict";}
    static boolean proof(String secret,String id,String challenge,String url,String proof){return challenge.matches("[0-9a-f]{64}")&&proof!=null&&proof.matches("[0-9a-f]{64}")&&same(mac(secret,"proof-v2",id,challenge,url),proof);}
}
