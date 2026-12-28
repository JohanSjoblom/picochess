package de.molli.picochess.original;

import java.io.*;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;

public final class RetroRomIndexProbe {
    private static void expect(boolean v,String name){if(!v)throw new AssertionError(name);}
    private static Set<Integer> read(Path p)throws IOException{
        try(FileChannel c=FileChannel.open(p,StandardOpenOption.READ)){return RetroRomIndex.checksums(c);}
    }
    private static int crc(byte[] b){CRC32 c=new CRC32();c.update(b);return (int)c.getValue();}
    private static void refused(Path p,String name)throws IOException{
        try{read(p);}catch(IOException expected){return;}
        throw new AssertionError(name);
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("retro-index");
        Path zip=dir.resolve("parent.zip"),bad=dir.resolve("bad.zip");
        try{
            byte[] a="parent rom".getBytes("UTF-8"),b="clone rom".getBytes("UTF-8");
            for(String comment:new String[]{"","x".repeat(300),"y".repeat(65535)}){
                try(ZipOutputStream z=new ZipOutputStream(Files.newOutputStream(zip))){
                    z.putNextEntry(new ZipEntry("a.bin"));z.write(a);z.closeEntry();
                    z.putNextEntry(new ZipEntry("clone/"));z.closeEntry();
                    z.putNextEntry(new ZipEntry("clone/b.bin"));z.write(b);z.closeEntry();
                    if(!comment.isEmpty())z.setComment(comment);
                }
                expect(read(zip).equals(new HashSet<>(Arrays.asList(crc(a),crc(b)))),"flat and nested, comment "+comment.length());
            }
            byte[] data=Files.readAllBytes(zip);
            Files.write(bad,Arrays.copyOf(data,data.length/2));refused(bad,"truncated");
            Files.write(bad,new byte[0]);refused(bad,"empty");
            Files.write(bad,new byte[4000]);refused(bad,"not a ZIP");
        }finally{Files.deleteIfExists(zip);Files.deleteIfExists(bad);Files.deleteIfExists(dir);}
        System.out.println("RETRO_ROM_INDEX_OK");
    }
}
