package de.molli.picochess.original;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

/** Feature data is consulted ONLY after the catalog has verified the installed
 * package signer, engine record, exact asset root and viewer entry point. */
final class ViewerCapabilities {
    static final String HEADER="picochess-viewer-capabilities-v1";
    static final String LEGACY_HEADER="picochess-viewer-legacy-v2";
    static final Set<String> KNOWN=Collections.unmodifiableSet(new HashSet<>(Arrays.asList(
        "presentation-order-v1","native-graphics-follows-overlay-v1","structured-position-telemetry-v1",
        "heritage-renderer-v1","explicit-artwork-opt-in-v1","historical-trace-v1",
        "paper-trace-v1","reason-trace-v1","board-trace-v1","console-dec-v1","console-its-v1","console-chess-v1")));
    interface AssetReader { InputStream open(String path) throws IOException; }
    interface BinaryRevision { String contentRevision() throws IOException; }
    private static byte[] read(InputStream raw,int limit) throws IOException {
        try(InputStream in=raw; ByteArrayOutputStream out=new ByteArrayOutputStream()) {
            byte[] buf=new byte[4096];int n;
            while((n=in.read(buf))!=-1) {if(out.size()+n>limit)throw new IOException("viewer metadata limit");out.write(buf,0,n);}
            return out.toByteArray();
        }
    }
    /** Null denotes missing, not malformed. Missing is the only legacy fallback. */
    static byte[] optional(AssetReader reader,String path,int limit) throws IOException {
        InputStream input;
        try{input=reader.open(path);}catch(FileNotFoundException e){return null;}
        return read(input,limit);
    }
    static Set<String> declaration(byte[] bytes) {
        if(bytes==null||bytes.length>4096)return Collections.emptySet();
        String[] lines=new String(bytes,StandardCharsets.UTF_8).split("\\r?\\n",-1);
        if(lines.length<2||lines.length>32||!HEADER.equals(lines[0]))return Collections.emptySet();
        Set<String> result=new TreeSet<>();Set<String> seen=new HashSet<>();
        for(int i=1;i<lines.length;i++){
            String line=lines[i];if(line.isEmpty()&&i==lines.length-1)continue;
            if(!line.matches("[a-z][a-z0-9-]{0,62}")||!seen.add(line))return Collections.emptySet();
            // Unknown future features never grant permissions on an older host.
            if(KNOWN.contains(line))result.add(line);
        }
        return Collections.unmodifiableSet(result);
    }
    private static void i32(MessageDigest d,int n){d.update(new byte[]{(byte)(n>>>24),(byte)(n>>>16),(byte)(n>>>8),(byte)n});}
    static String fingerprint(AssetReader reader,String root,String executable) throws Exception {
        MessageDigest d=MessageDigest.getInstance("SHA-256");
        String[] paths={root+"index.html",root+"host-entry.js",root+executable+".uci","pico-engine-presets/"+executable+".json"};
        for(String path:paths){byte[] name=path.getBytes(StandardCharsets.UTF_8);i32(d,name.length);d.update(name);
            byte[] content=optional(reader,path,8*1024*1024);if(content==null){i32(d,-1);continue;}i32(d,content.length);d.update(content);}
        StringBuilder out=new StringBuilder();for(byte b:d.digest())out.append(String.format(Locale.ROOT,"%02x",b&255));return out.toString();
    }
    static Set<String> legacy(byte[] bytes,String identity,String fingerprint){
        if(bytes==null||bytes.length>262144||identity==null||fingerprint==null)return Collections.emptySet();
        String[] lines=new String(bytes,StandardCharsets.UTF_8).split("\\r?\\n",-1);
        if(lines.length>2049||!LEGACY_HEADER.equals(lines[0]))return Collections.emptySet();
        Set<String> result=null;
        for(int i=1;i<lines.length;i++){
            String line=lines[i];if(line.isEmpty()&&i==lines.length-1)continue;
            String[] row=line.split("\\t",-1);if(row.length!=3||!row[0].matches("[0-9a-f]{64}")||!row[1].matches("[0-9a-f]{64}"))return Collections.emptySet();
            if(!identity.equals(row[0])||!fingerprint.equals(row[1]))continue;
            if(result!=null)return Collections.emptySet(); // ambiguous migration data
            result=new TreeSet<>();for(String token:row[2].split(",",-1))if(!KNOWN.contains(token)||!result.add(token))return Collections.emptySet();
        }
        return result==null?Collections.emptySet():Collections.unmodifiableSet(result);
    }
    static String legacyIdentity(String identity,long version){return EngineRevision.digest("viewer-legacy-id-v2",identity,Long.toString(version));}
    static String legacyContent(String binaryRevision,String viewerFingerprint){return EngineRevision.digest("viewer-legacy-content-v2",binaryRevision,viewerFingerprint);}
    static Set<String> resolve(AssetReader provider,AssetReader host,String identity,long version,String root,String executable,BinaryRevision binary) {
        try{
            byte[] declared=optional(provider,"pico-engine-capabilities/"+executable+".caps",4096);
            if(declared!=null)return declaration(declared);
            byte[] old=optional(host,"legacy-viewer-capabilities.txt",262144);
            if(old==null)return Collections.emptySet();
            String key=legacyIdentity(identity,version);
            // No private package or engine names appear in the shared table.
            // No executable hash work for non-migrated providers.
            if(!new String(old,StandardCharsets.UTF_8).contains("\n"+key+"\t"))return Collections.emptySet();
            return legacy(old,key,legacyContent(binary.contentRevision(),fingerprint(provider,root,executable)));
        }catch(Exception invalid){return Collections.emptySet();}
    }
    private ViewerCapabilities(){}
}
