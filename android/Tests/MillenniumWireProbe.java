package de.molli.picochess.original;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public final class MillenniumWireProbe {
    private static final String START="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR";
    private static final String E4="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR";
    // ChessLink piece status in cable-right order + XOR position frame parity.
    private static final String CABLE_RIGHT="sRNBKQBNRPPPPPPPP................................pppppppprnbkqbnr73";
    private static final String CABLE_LEFT="srnbqkbnrpppppppp................................PPPPPPPPRNBQKBNR73";
    private static final String MOVED_E4="sRNBKQBNRPPP.PPPP...........P....................pppppppprnbkqbnr73";
    private static final String ALTERNATE_E4="srnbqkbnrpppppppp....................P...........PPPP.PPPRNBQKBNR73";

    public static void main(String[] args) {
        byte[] s=MillenniumWire.encode("S"), x=MillenniumWire.encode("X");
        check(Arrays.equals(s,new byte[]{(byte)0xd3,(byte)0xb5,(byte)0xb3}),"S request bytes");
        check(Arrays.equals(x,new byte[]{0x58,(byte)0xb5,(byte)0x38}),"X request bytes");
        List<String> seen=new ArrayList<>();
        MillenniumWire w=new MillenniumWire(false);
        byte[] frame=withOddParity(CABLE_RIGHT);
        for(int i=0;i<frame.length;i+=7)w.feed(Arrays.copyOfRange(frame,i,Math.min(i+7,frame.length)),seen::add);
        check(seen.equals(List.of(START))&&!w.rotated(),"fragmented initial position cable-right");
        byte[] moved=withOddParity(MOVED_E4);
        byte[] bad=moved.clone();bad[66]='0';
        byte[] two=new byte[3+bad.length+moved.length];
        two[0]=0;two[1]='?';two[2]='v';
        System.arraycopy(bad,0,two,3,bad.length);
        System.arraycopy(moved,0,two,3+bad.length,moved.length);
        w.feed(two,seen::add);
        check(seen.equals(List.of(START,E4)),"ignore corrupt frame / resynchronise and accept e2-e4");
        w.feed(withOddParity(CABLE_LEFT),seen::add);
        w.feed(withOddParity(ALTERNATE_E4),seen::add);
        check(w.rotated()&&seen.equals(List.of(START,E4,START,E4)),"rotation detection and subsequent e2-e4");
        checkLeds(false,"a1",63,64,72,73);
        checkLeds(true,"a1",7,8,16,17);
        checkLeds(false,"h8",7,8,16,17);
        checkLeds(true,"h8",63,64,72,73);
        checkLeds(false,"e2",28,29,37,38);
        check(Arrays.equals(MillenniumWire.lamps(new String[0],false),x),"empty LED list clears LEDs");
        System.out.println("PASS: Millennium ChessLink wire vectors, stream fragmentation/resync, orientation, e2-e4 and LED coordinates");
    }
    private static void checkLeds(boolean rotated,String square,int... expected){
        byte[] msg=MillenniumWire.lamps(new String[]{square},rotated);
        check(msg.length==167&&(msg[0]&127)=='L'&&(msg[1]&127)=='2'&&(msg[2]&127)=='0',"LED frame length/header");
        List<Integer> actual=new ArrayList<>(), ref=new ArrayList<>();
        int sum=0;
        for(int i=0;i<msg.length-2;i++){
            int b=msg[i]&255;
            check((Integer.bitCount(b)&1)==1,"byte parity");
            sum ^= b&127;
        }
        check(sum==Integer.parseInt(""+(char)(msg[165]&127)+(char)(msg[166]&127),16),"LED block XOR");
        for(int i=0;i<81;i++)if((msg[4+2*i]&127)=='F')actual.add(i);
        for(int n:expected)ref.add(n);
        check(actual.equals(ref),"LED position "+square+" rotated="+rotated+" is "+actual);
    }
    private static byte[] withOddParity(String raw){
        check(raw.length()==67,"fixture position frame length "+raw.length());
        byte[] bytes=new byte[raw.length()];
        for(int i=0;i<bytes.length;i++){
            int c=raw.charAt(i);
            bytes[i]=(byte)(c|((Integer.bitCount(c)&1)==0?128:0));
        }
        return bytes;
    }
    private static void check(boolean ok,String message){if(!ok)throw new AssertionError(message);}
}
