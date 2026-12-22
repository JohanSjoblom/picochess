package de.molli.picochess.original;

import android.content.Context;
import java.io.*;
import java.util.zip.*;

/** Private support files from the same verified MAME4droid archive as the core. */
final class RetroEmbeddedSupport {
    static synchronized File ensure(Context context, File own)throws IOException {
        File support=new File(own,"support-1.41.2");
        File done=new File(support,".ready");
        if(done.isFile())return support;
        if(!support.isDirectory()&&!support.mkdirs())throw new IOException("Cannot create MAME support directory");
        String prefix=support.getCanonicalPath()+File.separator;
        long total=0;int count=0;
        try(ZipInputStream zip=new ZipInputStream(context.getAssets().open("retro/mame-support.zip"))){
            ZipEntry e;byte[] b=new byte[16384];
            while((e=zip.getNextEntry())!=null){
                if(++count>2500)throw new IOException("Too many MAME support files");
                File target=new File(support,e.getName()).getCanonicalFile();
                if(!target.getPath().startsWith(prefix))throw new IOException("Invalid MAME support path");
                if(e.isDirectory())continue;
                File parent=target.getParentFile();
                if(!parent.isDirectory()&&!parent.mkdirs())throw new IOException("Cannot create MAME resource folder");
                try(OutputStream out=new FileOutputStream(target)){
                    long size=0;int n;
                    while((n=zip.read(b))!=-1){
                        size+=n;total+=n;
                        if(size>16_000_000||total>130_000_000)throw new IOException("MAME support data too large");
                        out.write(b,0,n);
                    }
                }
            }
        }
        try(OutputStream out=new FileOutputStream(done)){out.write(1);}
        return support;
    }
}
