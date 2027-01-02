package de.molli.picochess.original;

import android.content.Context;
import android.util.Log;
import java.io.*;
import java.util.*;
import java.util.zip.*;
import java.security.*;
/** Only the exact installed 10-view private Android XML is repaired, never the source archive. */
final class NovagLayoutCompat {
    static final String ORIGINAL="ebda72999424254198ab45a0888b10b032e5c197e42120e27041dfdbf0a55a36";
    static boolean matches(InputStream in)throws IOException{
        try{
            MessageDigest d=MessageDigest.getInstance("SHA-256");byte[] b=new byte[8192];int n;long size=0;
            while((n=in.read(b))!=-1){size+=n;if(size>1048576)return false;d.update(b,0,n);}
            StringBuilder hex=new StringBuilder();for(byte v:d.digest())hex.append(String.format(Locale.ROOT,"%02x",v&255));
            return size==343960&&ORIGINAL.equals(hex.toString());
        }catch(NoSuchAlgorithmException e){throw new IOException(e);}
    }
    static void patchExactKnownLayout(Context context,File art){
        File src=new File(art,"robotadv.zip"),tmp=null;
        if(!src.isFile())return;
        try{
            try(ZipFile zip=new ZipFile(src)){
                ZipEntry layout=zip.getEntry("robotadv.lay");
                if(layout==null||layout.getSize()!=343960)return;
                try(InputStream in=zip.getInputStream(layout)){if(!matches(in))return;}
                long total=0;int count=0;
                Set<String> names=new HashSet<>();
                Enumeration<? extends ZipEntry> checked=zip.entries();
                while(checked.hasMoreElements()){
                    ZipEntry e=checked.nextElement();
                    if(++count>4096||e.getSize()<0||e.getSize()>(384L<<20)
                        ||(total+=e.getSize())>(384L<<20)||!names.add(e.getName()))
                        throw new IOException("Invalid or oversized Novag artwork archive");
                }
                tmp=File.createTempFile(".novag-layout-",".zip",art);
                try(ZipOutputStream out=new ZipOutputStream(new FileOutputStream(tmp))){
                    Enumeration<? extends ZipEntry> it=zip.entries();
                    long remaining=384L<<20;
                    while(it.hasMoreElements()){
                        ZipEntry e=it.nextElement();out.putNextEntry(new ZipEntry(e.getName()));
                        if("robotadv.lay".equals(e.getName())){
                            try(InputStream in=context.getAssets().open("retro/novag-android-10view.lay")){remaining-=BoundedArchiveCopy.copy(in,out,remaining);}
                        }else if(!e.isDirectory())try(InputStream in=zip.getInputStream(e)){remaining-=BoundedArchiveCopy.copy(in,out,remaining);}
                        out.closeEntry();
                    }
                }
            }
            if(!tmp.renameTo(src))throw new IOException("Cannot publish optional private Novag layout");
        }catch(IOException|RuntimeException e){Log.w("PicoNovagLayout","Original artwork retained",e);}
        finally{if(tmp!=null)tmp.delete();}
    }
}
