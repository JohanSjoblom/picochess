package de.molli.picochess.original;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
/** Synthetic signed-provider metadata fixture. OexCatalog is the actual signer gate. */
public class ViewerCapabilitiesProbe {
 static void check(boolean yes){if(!yes)throw new AssertionError();}
 static byte[] bytes(String s){return s.getBytes(StandardCharsets.UTF_8);}
 public static void main(String[] args)throws Exception{
  final String id="oex:org.example.provider:libarbitrary.so",exe="libarbitrary.so",root="pico-engine-view/libarbitrary.so/",rev="binary-revision-fixture";
  Map<String,byte[]> assets=new HashMap<>();assets.put(root+"index.html",bytes("fixture"));
  ViewerCapabilities.AssetReader provider=p->{byte[] b=assets.get(p);if(b==null)throw new FileNotFoundException(p);return new ByteArrayInputStream(b);};
  String table=ViewerCapabilities.LEGACY_HEADER+"\n"+ViewerCapabilities.legacyIdentity(id,42)+"\t"+ViewerCapabilities.legacyContent(rev,ViewerCapabilities.fingerprint(provider,root,exe))+"\texplicit-artwork-opt-in-v1\n";
  ViewerCapabilities.AssetReader host=p->new ByteArrayInputStream(bytes(table));
  check(ViewerCapabilities.resolve(provider,host,id,42,root,exe,()->rev).equals(Collections.singleton("explicit-artwork-opt-in-v1")));
  check(ViewerCapabilities.resolve(provider,host,id,43,root,exe,()->rev).isEmpty());
  check(ViewerCapabilities.resolve(provider,host,id,42,root,exe,()->"tampered").isEmpty());
  assets.put(root+"index.html",bytes("tampered"));check(ViewerCapabilities.resolve(provider,host,id,42,root,exe,()->rev).isEmpty());
  assets.put(root+"index.html",bytes("fixture"));String path="pico-engine-capabilities/"+exe+".caps";
  assets.put(path,bytes("invalid\n"));check(ViewerCapabilities.resolve(provider,host,id,42,root,exe,()->rev).isEmpty());
  assets.put(path,bytes(ViewerCapabilities.HEADER+"\nexplicit-artwork-opt-in-v1\nunknown-future-v1\n"));
  check(ViewerCapabilities.resolve(provider,host,id,42,root,exe,()->{throw new AssertionError("legacy must not run for declaration");}).equals(Collections.singleton("explicit-artwork-opt-in-v1")));
  check(ViewerCapabilities.declaration(bytes(ViewerCapabilities.HEADER+"\nexplicit-artwork-opt-in-v1\nexplicit-artwork-opt-in-v1\n")).isEmpty());
  System.out.println("PASS exact identity, version, native code revision and viewer fingerprint; signed declaration priority, invalid metadata fails closed");
 }
}
