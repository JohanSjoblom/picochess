package de.molli.picochess.original;

/** Main-thread-owned guard for serialized Binder reads and writes. */
final class VendorTransactionGate {
    private long serial;
    private boolean busy,timedOut;
    boolean busy(){return busy;}
    boolean timedOut(){return timedOut;}
    long begin(){
        if(busy||timedOut)throw new IllegalStateException("Concurrent vendor transaction");
        busy=true;
        return ++serial;
    }
    boolean timeout(long ticket){
        if(!busy||ticket!=serial||timedOut)return false;
        timedOut=true;
        return true;
    }
    boolean finish(long ticket){
        if(!busy||ticket!=serial)return false;
        busy=false;timedOut=false;
        return true;
    }
}
