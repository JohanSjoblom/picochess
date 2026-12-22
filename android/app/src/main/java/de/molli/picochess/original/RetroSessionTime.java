package de.molli.picochess.original;

/** Active elapsed time excludes Android background suspension of a MAME session. */
final class RetroSessionTime {
    private long pausedAt=-1, totalPaused;
    synchronized void setPaused(boolean paused,long now){
        if(paused && pausedAt<0)pausedAt=now;
        if(!paused && pausedAt>=0){
            totalPaused+=Math.max(0,now-pausedAt);
            pausedAt=-1;
        }
    }
    synchronized String snapshot(){return pausedAt+" "+totalPaused;}
    static long activeTime(long now,String snapshot){
        if(snapshot==null)return now;
        String[] parts=snapshot.trim().split(" ");
        if(parts.length!=2)return now;
        try{
            long at=Long.parseLong(parts[0]),total=Long.parseLong(parts[1]);
            if(total<0||total>now||at< -1||at>now)return now;
            long active=now-total-(at<0?0:now-at);
            return Math.max(0,active);
        }catch(NumberFormatException e){return now;}
    }
    static boolean isPaused(String snapshot){
        if(snapshot==null)return false;
        String[] parts=snapshot.trim().split(" ");
        if(parts.length!=2)return false;
        try{return Long.parseLong(parts[0])>=0 && Long.parseLong(parts[1])>=0;}
        catch(NumberFormatException e){return false;}
    }
}
