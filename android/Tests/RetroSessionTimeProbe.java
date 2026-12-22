package de.molli.picochess.original;
public final class RetroSessionTimeProbe {
    private static void equal(long expected,long actual){if(expected!=actual)throw new AssertionError(expected+" != "+actual);}
    public static void main(String[] args){
        RetroSessionTime time=new RetroSessionTime();
        equal(1000,RetroSessionTime.activeTime(1000,time.snapshot()));
        time.setPaused(true,1000);
        equal(1000,RetroSessionTime.activeTime(400000,time.snapshot()));
        time.setPaused(true,400000);
        equal(1000,RetroSessionTime.activeTime(500000,time.snapshot()));
        time.setPaused(false,500000);
        equal(1000,RetroSessionTime.activeTime(500000,time.snapshot()));
        equal(1100,RetroSessionTime.activeTime(500100,time.snapshot()));
        time.setPaused(false,500100);
        time.setPaused(true,500100);
        equal(1100,RetroSessionTime.activeTime(800000,time.snapshot()));
        time.setPaused(false,800000);
        equal(1200,RetroSessionTime.activeTime(800100,time.snapshot()));
        equal(5,RetroSessionTime.activeTime(5,"damaged"));
        if(RetroSessionTime.isPaused(time.snapshot()))throw new AssertionError("still paused");
        System.out.println("MAME deadline excludes repeated long sleep and app pauses");
    }
}
