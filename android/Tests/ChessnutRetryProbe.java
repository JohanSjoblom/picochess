package de.molli.picochess.original;

import java.util.ArrayList;
import java.util.List;

/** Simulated main looper: test actual timer owner without a physical radio. */
final class ChessnutRetryProbe {
    private static void require(boolean ok,String message){if(!ok)throw new AssertionError(message);}

    private static final class Clock implements ChessnutRetry.Queue {
        Runnable pending;
        long delay;
        final List<Long> elapsed=new ArrayList<>();
        @Override public void post(Runnable work,long ms){
            require(pending==null,"Two simultaneous auto-retries");
            pending=work;delay=ms;
        }
        @Override public void remove(Runnable work){
            if(pending==work)pending=null;
        }
        void run(){
            require(pending!=null,"Missing retry");
            Runnable work=pending;pending=null;elapsed.add(delay);work.run();
        }
    }

    private static final class Link {
        final Clock clock=new Clock();
        final ChessnutRetry retry=new ChessnutRetry(clock);
        boolean active=true,radio=true,permission=true,saved=true,online;
        int tries,nextSuccess=Integer.MAX_VALUE;
        long revision;
        String remembered="GO-old",lastAddress;
        void start(){
            if(!active||!radio||!permission||remembered==null)return;
            tries++;lastAddress=remembered;
            if(tries==nextSuccess){online=true;retry.reset();return;}
            timeout();
        }
        void timeout(){
            if(!active||!radio||!permission||remembered==null||retry.exhausted(saved))return;
            long session=revision;
            retry.enqueue(saved,()->{if(session==revision)start();});
        }
        void leave(){
            active=false;revision++;retry.reset();
        }
        void bluetooth(boolean on){
            radio=on;online=false;revision++;retry.reset();
            if(on)start();
        }
    }

    public static void main(String[] args){
        Link link=new Link();link.nextSuccess=9;
        link.start(); // initial 16 s connection deadline fulfilled in the fixture
        for(int i=1;i<=8;i++){
            require("GO-old".equals(link.lastAddress),"Retry used a different target");
            require(link.retry.retrying(),"Missing retry state");
            require(!link.retry.enqueue(true,()->{throw new AssertionError("duplicate was accepted");}),
                    "A second job was accepted during pending retry");
            link.clock.run();
        }
        require(link.online&&link.tries==9&&!link.retry.pending(),"Failed to accept a late ninth connection");
        require(link.clock.elapsed.equals(List.of(800L,2200L,5000L,10000L,20000L,30000L,30000L,30000L)),
                "Retry pacing not capped: "+link.clock.elapsed);
        link.online=false;
        link.timeout();
        require(link.clock.delay==800,"A stable link did not reset the retry pacing");

        Runnable preOff=link.clock.pending;
        int before=link.tries;
        link.bluetooth(false);
        require(!link.retry.pending(),"Adapter OFF left a retry scheduled");
        preOff.run();
        require(link.tries==before,"A previously posted retry ran while OFF");
        link.bluetooth(true);
        require(link.tries==before+1&&link.retry.pending(),"Adapter ON did not resume existing target");
        Runnable newJob=link.clock.pending;
        preOff.run();
        require(link.clock.pending==newJob&&link.retry.pending(),"Old adapter generation cancelled new work");

        link.leave();
        newJob.run();
        require(!link.retry.pending()&&link.tries==before+1,"Mode switch allowed a stale callback");
        link.active=true;link.remembered="GO-new";link.start();
        require("GO-new".equals(link.lastAddress),"Old target revived after replacing selected board");
        link.permission=false;
        before=link.tries;
        link.clock.run();
        require(link.tries==before&&!link.retry.pending(),"Permission loss did not stop attempts");

        Link trial=new Link();trial.saved=false;trial.start();
        trial.clock.run();trial.clock.run();
        require(trial.tries==3&&!trial.retry.pending(),"Unconfirmed picker choice must not retry forever");
        System.out.println("PASS: saved retries, cap, late success, adapter cycle, stale callbacks, permissions and unsaved trial");
    }
}
