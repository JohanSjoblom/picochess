package de.molli.picochess.original;
import java.io.*;

/** Enforce actual decompressed-byte bound, not only ZIP header claims. */
final class BoundedArchiveCopy {
    static long copy(InputStream in,OutputStream out,long remaining)throws IOException{
        byte[] b=new byte[32768];int n;long size=0;
        while((n=in.read(b))!=-1){
            size+=n;if(size>remaining)throw new IOException("Novag artwork exceeds unpacking limit");
            out.write(b,0,n);
        }
        return size;
    }
}
