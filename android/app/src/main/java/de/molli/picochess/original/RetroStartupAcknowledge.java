package de.molli.picochess.original;

/** One session's bounded, main-thread-only startup key policy. */
final class RetroStartupAcknowledge {
    static final long INITIAL_GRACE_MS=2000, REPEAT_MS=950, KEY_HOLD_MS=220;
    static final long AUTO_WINDOW_MS=25000, STARTUP_WINDOW_MS=65000;
    static final int MAX_AUTO_PULSES=4;
    private final long started;
    private long nextAuto=Long.MAX_VALUE, releaseAt;
    private int pulses;
    private boolean terminal, held;

    RetroStartupAcknowledge(long now){started=now;}

    boolean tryPress(long now,boolean inputReady,boolean usableSurface,boolean complete,boolean manual){
        if(complete || now-started>=STARTUP_WINDOW_MS) terminal=true;
        if(terminal || !inputReady || !usableSurface) return false;
        if(nextAuto==Long.MAX_VALUE) nextAuto=now+INITIAL_GRACE_MS;
        if(held) return false;
        if(!manual && (pulses>=MAX_AUTO_PULSES || now>=started+AUTO_WINDOW_MS || now<nextAuto)) return false;
        if(!manual) pulses++;
        held=true;
        releaseAt=now+KEY_HOLD_MS;
        nextAuto=Math.max(nextAuto,now+REPEAT_MS);
        return true;
    }

    boolean shouldRelease(long now,boolean surface,boolean complete){
        if(complete || now-started>=STARTUP_WINDOW_MS) terminal=true;
        if(!held || (!terminal && surface && now<releaseAt)) return false;
        held=false;
        return true;
    }

    boolean autoPending(long now){
        return !terminal && pulses<MAX_AUTO_PULSES && now<started+AUTO_WINDOW_MS;
    }

    boolean keyHeld(){return held;}
}
