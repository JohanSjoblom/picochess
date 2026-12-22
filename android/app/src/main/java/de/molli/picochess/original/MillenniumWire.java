package de.molli.picochess.original;

import java.util.Arrays;

/** Byte stream format of ChessLink, as used in upstream eboard/chesslink;
 * protocol reference: https://github.com/domschl/python-mchess/blob/main/mchess/magic-board.md */
final class MillenniumWire {
    interface Position { void accept(String fen); }
    private static final String PIECES="PNBRQK.pnbrqk", HEX="0123456789ABCDEF";
    private static final String START="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR";
    private static final String REVERSED="RNBKQBNR/PPPPPPPP/8/8/8/8/pppppppp/rnbkqbnr";
    private final char[] buffer=new char[67];
    private int used;
    private boolean rotated;
    MillenniumWire(boolean rotated){this.rotated=rotated;}
    boolean rotated(){return rotated;}
    private static int size(char c){
        switch(c){case 's':return 67; case 'v':case 'r':case 'w':return 7; case 'l':case 'x':return 3; default:return 0;}
    }
    void feed(byte[] bytes,Position position){
        if(bytes==null||bytes.length>512)return;
        for(byte b:bytes){
            char c=(char)(b&127);
            buffer[used++]=c;
            while(used>0){
                int len=size(buffer[0]);
                if(len>0&&used<len)break;
                if(len>0&&checksum(len)){
                    if(len==67){
                        String p=decode(false);
                        if(START.equals(p))rotated=false;
                        else if(REVERSED.equals(p))rotated=true;
                        if(p!=null)position.accept(rotated?decode(true):p);
                    }
                    discard(len);
                }else discard(1);
            }
        }
    }
    private void discard(int len){
        used-=len;
        if(used>0)System.arraycopy(buffer,len,buffer,0,used);
    }
    private boolean checksum(int len){
        int sum=0;
        for(int i=0;i<len-2;i++){
            if(len==67&&i>0&&PIECES.indexOf(buffer[i])<0)return false;
            sum^=buffer[i];
        }
        return buffer[len-2]==HEX.charAt(sum>>>4)&&buffer[len-1]==HEX.charAt(sum&15);
    }
    private String decode(boolean rotated){
        StringBuilder p=new StringBuilder(75);
        for(int row=0;row<8;row++){
            if(row>0)p.append('/');
            int empty=0;
            for(int col=0;col<8;col++){
                char c=buffer[1+(rotated?row:7-row)*8+(rotated?col:7-col)];
                if(c=='.'){empty++;continue;}
                if(empty>0){p.append(empty);empty=0;}
                p.append(c);
            }
            if(empty>0)p.append(empty);
        }
        return p.toString();
    }
    static byte[] encode(String cmd){
        byte[] frame=new byte[cmd.length()+2];
        int sum=0;
        for(int i=0;i<cmd.length();i++){int c=cmd.charAt(i)&127;sum^=c;frame[i]=odd(c);}
        frame[cmd.length()]=odd(HEX.charAt(sum>>>4));
        frame[cmd.length()+1]=odd(HEX.charAt(sum&15));
        return frame;
    }
    private static byte odd(int n){return (byte)(n|(Integer.bitCount(n)%2==0?128:0));}
    static byte[] lamps(String[] squares,boolean rotated){
        if(squares.length==0)return encode("X");
        char[] leds=new char[81];
        Arrays.fill(leds,'0');
        for(String sq:squares){
            if(sq==null||!sq.matches("[a-h][1-8]"))continue;
            int x=sq.charAt(0)-'a', y=sq.charAt(1)-'1';
            int row=rotated?x:7-x,col=rotated?7-y:y;
            leds[row*9+col]=leds[row*9+col+1]=leds[(row+1)*9+col]=leds[(row+1)*9+col+1]='F';
        }
        StringBuilder cmd=new StringBuilder(165).append("L20");
        for(char value:leds)cmd.append('0').append(value);
        return encode(cmd.toString());
    }
}
