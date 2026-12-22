package de.molli.picochess.original;

import java.util.Arrays;

final class ChessnutWire {
    static final byte[] REALTIME={0x21,0x01,0x00}, BATTERY_REQUEST={0x29,0x01,0x00};
    interface Battery { void accept(int percent); }
    private static final String PIECES=" qkbpnRPrBNQK";
    private byte[] tail={};
    interface Position { void accept(String fen); }
    // Regular Go/Air/Pro: 2-byte header, 0x24 payload bytes including tail fields.
    void feed(byte[] chunk,Position seen){feed(chunk,seen,percent->{});}
    void feed(byte[] chunk,Position seen,Battery battery){
        if(chunk==null||chunk.length==0||chunk.length>520)return;
        byte[] all=Arrays.copyOf(tail,tail.length+chunk.length);
        System.arraycopy(chunk,0,all,tail.length,chunk.length);
        int start=0;
        while(start+1<all.length){
            int type=all[start]&255, length=all[start+1]&255;
            if(type==0x2a&&length==2){
                if(all.length-start<4)break;
                int percent=all[start+2]&255;
                // Like upstream, ignore a spurious 0% packet from unsupported models.
                if(percent>0&&percent<=100)battery.accept(percent);
                start+=4;
                continue;
            }
            if(type!=1||length!=0x24){start++;continue;}
            if(all.length-start<38)break;
            String fen=decode(all,start+2);
            if(fen!=null){seen.accept(fen);start+=38;}else start++;
        }
        tail=start+1==all.length && all[start]!=1 && all[start]!=0x2a
             ?new byte[0]:Arrays.copyOfRange(all,start,all.length);
    }
    static String decode(byte[] b,int at){
        if(at<0||b.length-at<32)return null;
        StringBuilder f=new StringBuilder(70);
        for(int rank=0;rank<8;rank++){
            int empty=0;
            for(int file=0;file<8;file++){
                int cell=b[at+4*rank+3-file/2]&255;
                int value=(file&1)==0?cell>>4:cell&15;
                if(value>=PIECES.length())return null;
                if(value==0){empty++;continue;}
                if(empty>0){f.append(empty);empty=0;}
                f.append(PIECES.charAt(value));
            }
            if(empty>0)f.append(empty);
            if(rank!=7)f.append('/');
        }
        return f.toString();
    }
    static byte[] lights(String squares){
        byte[] bytes={0x0a,0x08,0,0,0,0,0,0,0,0};
        if(squares==null||squares.isEmpty())return bytes;
        if(squares.length()>23 || !squares.matches("[a-h][1-8](,[a-h][1-8])*"))return null;
        // Regular Chessnut LED bytes run from rank 8 down to rank 1.
        for(String s:squares.split(","))bytes[2+'8'-s.charAt(1)]|=(byte)(128>>(s.charAt(0)-'a'));
        return bytes;
    }
}
