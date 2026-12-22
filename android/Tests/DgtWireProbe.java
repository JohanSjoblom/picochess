package de.molli.picochess.original;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public final class DgtWireProbe {
    private static final String START="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR";
    private static final String ONE_E4="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR";
    private static final byte[] VERSION={(byte)0x93,0,5,1,7};
    private static byte[] dump(boolean e4){
        byte[] arr=new byte[67];
        arr[0]=(byte)0x86;arr[2]=67;
        byte[] black={8,9,10,12,11,10,9,8},white={2,3,4,6,5,4,3,2};
        System.arraycopy(black,0,arr,3,8);
        System.arraycopy(white,0,arr,59,8);
        Arrays.fill(arr,11,19,(byte)7);
        Arrays.fill(arr,51,59,(byte)1);
        if(e4){arr[55]=0;arr[39]=1;}
        return arr;
    }
    private static void send(DgtWire w,byte[] array,List<String> placements){
        w.feed(array,array.length,placements::add);
    }
    private static void eq(Object actual,Object expected){
        if(!actual.equals(expected))throw new AssertionError(actual+" != "+expected);
    }
    public static void main(String[] args){
        byte[] start=dump(false),e4=dump(true);
        eq(DgtWire.GET_VERSION,0x4d);eq(DgtWire.GET_BOARD,0x42);
        for(int i=0;i<=start.length;i++){
            DgtWire w=new DgtWire();List<String> seen=new ArrayList<>();
            send(w,start,seen);eq(seen.size(),0);
            send(w,Arrays.copyOfRange(VERSION,0,2),seen);
            eq(w.sawVersion(),false);
            send(w,Arrays.copyOfRange(VERSION,2,VERSION.length),seen);
            eq(w.sawVersion(),true);
            send(w,Arrays.copyOfRange(start,0,i),seen);
            send(w,Arrays.copyOfRange(start,i,start.length),seen);
            eq(seen,Arrays.asList(START));
            byte[] invalid=start.clone();invalid[22]=14;
            send(w,invalid,seen);eq(seen.size(),1);
            // Unknown message and a truncated dump must not jam the next valid packet.
            send(w,new byte[]{(byte)0x8e,0,7,9,3,(byte)0x86,0,67,0,0},seen);
            send(w,e4,seen);eq(seen,Arrays.asList(START,ONE_E4));
        }
        DgtWire batteryWire=new DgtWire();
        java.util.ArrayList<Integer> readings=new java.util.ArrayList<>();
        batteryWire.feed(new byte[]{(byte)0x93,0,5,1,2,(byte)0xa0,0},7,f->{},readings::add);
        batteryWire.feed(new byte[]{7,72,0,0,0,(byte)0xa0,0,7,127,0,0,0},12,f->{},readings::add);
        if(!readings.equals(java.util.Arrays.asList(72,-1)))
            throw new AssertionError("DGT battery frame validation failed: "+readings);
        System.out.println("PASS: DGT version handshake, all 68 packet cuts, DGT start and e2e4 FEN, malformed/unknown frame recovery");
    }
}
