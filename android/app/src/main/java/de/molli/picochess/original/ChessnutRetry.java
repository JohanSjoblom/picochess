package de.molli.picochess.original;

/** Main-thread retry timer; one job per session, bounded work even when a board stays off. */
final class ChessnutRetry {
    private static final long[] DELAYS_MS={800,2200,5000,10000,20000,30000};
    private static final int TRIAL_RETRIES=2;

    interface Queue {
        void post(Runnable work,long delay);
        void remove(Runnable work);
    }

    private final Queue queue;
    private Runnable pending;
    private int index;
    private long generation;

    ChessnutRetry(Queue queue){this.queue=queue;}

    boolean pending(){return pending!=null;}
    boolean retrying(){return index>0||pending();}
    boolean exhausted(boolean remembered){return !remembered&&index>=TRIAL_RETRIES;}

    boolean enqueue(boolean remembered,Runnable action){
        if(pending()||exhausted(remembered))return false;
        long ticket=++generation;
        pending=()->{
            if(ticket!=generation||pending==null)return;
            pending=null;
            // Keep the index saturated; a board can be away for days.
            index=Math.min(index+1,DELAYS_MS.length-1);
            action.run();
        };
        queue.post(pending,DELAYS_MS[index]);
        return true;
    }

    void pause(){
        generation++;
        if(pending!=null){queue.remove(pending);pending=null;}
    }

    void reset(){pause();index=0;}
}
