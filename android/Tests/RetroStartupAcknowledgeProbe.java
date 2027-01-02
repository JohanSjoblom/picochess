package de.molli.picochess.original;

public final class RetroStartupAcknowledgeProbe {
    private static void expect(boolean v,String name){
        if(!v) throw new AssertionError(name);
    }

    private static boolean auto(RetroStartupAcknowledge gate,long time){
        return gate.tryPress(time,true,true,false,false);
    }

    public static void main(String[] args) {
        RetroStartupAcknowledge gate=new RetroStartupAcknowledge(0);
        expect(!gate.tryPress(10,false,true,false,false),"no native input");
        expect(!gate.tryPress(100,true,false,false,true),"manual waits for native surface");
        expect(!auto(gate,500),"warmup after actual frame");
        expect(!auto(gate,2499),"let ordinary UCI win");
        expect(auto(gate,2500),"automatic first press");
        expect(!gate.tryPress(2510,true,true,false,true),"no duplicate while held");
        expect(!gate.shouldRelease(2719,true,false),"do not release early");
        expect(gate.shouldRelease(2720,true,false),"release on schedule");
        for(int i=1;i<=3;i++){
            long time=2500+i*950;
            expect(auto(gate,time),"bounded later notices");
            expect(gate.shouldRelease(time+220,true,false),"release later notice");
        }
        expect(!auto(gate,6450) && !gate.autoPending(6450),"automatic cap");
        expect(gate.tryPress(6450,true,true,false,true),"manual still works");
        expect(gate.shouldRelease(6460,true,true),"release immediately on handshake");
        expect(!auto(gate,10000) && !gate.tryPress(15000,true,true,false,true),"latched ready, no game input");

        RetroStartupAcknowledge fast=new RetroStartupAcknowledge(0);
        expect(!auto(fast,100),"first native frame");
        expect(!fast.tryPress(150,true,true,true,false),"handshake cancels first pulse");
        expect(!auto(fast,2200),"ready cannot re-arm");
        RetroStartupAcknowledge detached=new RetroStartupAcknowledge(0);
        expect(detached.tryPress(300,true,true,false,true),"manual immediate");
        expect(detached.shouldRelease(320,false,false),"surface removal releases held key");
        expect(!detached.tryPress(5000,true,false,false,false),"no press detached");
        expect(!detached.tryPress(25000,true,true,false,false),"automatic deadline");
        expect(detached.tryPress(64000,true,true,false,true),"manual before expiry");
        expect(detached.shouldRelease(65000,true,false),"timeout releases held key");
        expect(!detached.tryPress(65001,true,true,false,true),"fails closed after timeout");
        System.out.println("PASS MAME startup acknowledgement: surface, grace, bounded pulses, manual fallback, handshake, timeout");
    }
}
