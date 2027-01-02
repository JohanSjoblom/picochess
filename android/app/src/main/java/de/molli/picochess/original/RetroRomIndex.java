package de.molli.picochess.original;

import java.io.EOFException;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.channels.FileChannel;
import java.util.HashSet;
import java.util.Set;

/** Checksums from a ZIP's central directory; no ROM data is read or unpacked. */
final class RetroRomIndex {
    private static final int END=0x06054b50, ENTRY=0x02014b50, END_SIZE=22, ENTRY_SIZE=46;
    private static final int DIRECTORY_MAX=1<<20, ENTRIES_MAX=4096;
    private RetroRomIndex(){}

    static Set<Integer> checksums(FileChannel file)throws IOException {
        long size=file.size();
        if(size<END_SIZE)throw new IOException("Not a ZIP archive");
        // Almost every archive has no comment, so try the short tail first.
        Set<Integer> found=read(file,size,END_SIZE);
        if(found==null)found=read(file,size,(int)Math.min(size,END_SIZE+65535));
        if(found==null)throw new IOException("Not a ZIP archive");
        return found;
    }

    private static Set<Integer> read(FileChannel file,long size,int length)throws IOException {
        ByteBuffer tail=load(file,size-length,length);
        for(int at=length-END_SIZE;at>=0;at--){
            if(tail.getInt(at)!=END||at+END_SIZE+(tail.getShort(at+20)&0xffff)!=length)continue;
            int count=tail.getShort(at+10)&0xffff;
            long bytes=tail.getInt(at+12)&0xffffffffL, start=tail.getInt(at+16)&0xffffffffL;
            if(count>ENTRIES_MAX||bytes>DIRECTORY_MAX||start+bytes>size-length+at)
                throw new IOException("Unsupported ZIP directory");
            ByteBuffer directory=load(file,start,(int)bytes);
            Set<Integer> sums=new HashSet<>();
            int pos=0;
            for(int i=0;i<count;i++){
                if(pos+ENTRY_SIZE>bytes||directory.getInt(pos)!=ENTRY)throw new IOException("Damaged ZIP directory");
                // An empty file or folder cannot be a ROM.
                if(directory.getInt(pos+24)!=0)sums.add(directory.getInt(pos+16));
                pos+=ENTRY_SIZE+(directory.getShort(pos+28)&0xffff)+(directory.getShort(pos+30)&0xffff)
                    +(directory.getShort(pos+32)&0xffff);
            }
            if(pos>bytes)throw new IOException("Damaged ZIP directory");
            return sums;
        }
        return null;
    }

    private static ByteBuffer load(FileChannel file,long from,int length)throws IOException {
        ByteBuffer data=ByteBuffer.allocate(length).order(ByteOrder.LITTLE_ENDIAN);
        while(data.hasRemaining()){
            int n=file.read(data,from+data.position());
            if(n<0)throw new EOFException("Truncated ZIP archive");
        }
        return data;
    }
}
