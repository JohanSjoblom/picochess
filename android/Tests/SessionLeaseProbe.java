package de.molli.picochess.original;

import java.io.File;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicInteger;

public final class SessionLeaseProbe {
    public static void main(String[] args)throws Exception{
        File dir=Files.createTempDirectory("pico-session-lease").toFile();
        String grant=new String(new char[64]).replace('\0','a');
        String canceled=new String(new char[64]).replace('\0','b');
        try {
            SessionLease.issue(dir,grant);
            CountDownLatch start=new CountDownLatch(1);
            AtomicInteger accepted=new AtomicInteger();
            ArrayList<Thread> workers=new ArrayList<>();
            for(int i=0;i<20;i++){
                Thread w=new Thread(()->{
                    try{start.await();}catch(InterruptedException e){Thread.currentThread().interrupt();return;}
                    if(SessionLease.take(dir,grant))accepted.incrementAndGet();
                });
                w.start();workers.add(w);
            }
            start.countDown();
            for(Thread w:workers)w.join();
            if(accepted.get()!=1||SessionLease.take(dir,grant))throw new AssertionError("Android could replay a start.");
            SessionLease.issue(dir,canceled);
            SessionLease.revoke(dir,canceled);
            if(SessionLease.take(dir,canceled))throw new AssertionError("Canceled start accepted.");
            try{SessionLease.take(dir,"../../bad");throw new AssertionError("Bad token accepted.");}
            catch(IllegalArgumentException expected){}
            System.out.println("PASS: one owner, one start; 20 racing rebinds; cancellation; invalid token.");
        } finally {
            SessionLease.revoke(dir,grant);
            SessionLease.revoke(dir,canceled);
            dir.delete();
        }
    }
}
