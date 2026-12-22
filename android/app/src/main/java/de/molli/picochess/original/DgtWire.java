package de.molli.picochess.original;

/** Classic DGT single e-board: version 0x93 and full piece dump 0x86. */
final class DgtWire {
    static final int GET_VERSION = 0x4d, GET_BOARD = 0x42, GET_BATTERY = 0x4c;
    private static final String PIECES = ".PRNBKQprnbkq";
    private final byte[] fields = new byte[64];
    private int id, step, high, size, offset;
    private boolean version;
    interface Position { void accept(String fen); }
    interface Battery { void accept(int percent); }
    boolean sawVersion(){return version;}
    void feed(byte[] data,int length,Position target){feed(data,length,target,percent->{});}
    void feed(byte[] data,int length,Position target,Battery battery){
        for(int i=0;i<length;i++){
            int b=data[i]&255;
            if((b&128)!=0){
                id=b;step=1;offset=0;continue;
            }
            if(step==0)continue;
            if(step==1){high=b;step=2;continue;}
            if(step==2){
                size=(high<<7)+b-3;
                if((id==0x86&&size==64)||(id==0x93&&size==2)||(id==0xa0&&size>=4&&size<=9))step=3;
                else step=0;
                continue;
            }
            fields[offset++]=(byte)b;
            if(offset==size){
                step=0;
                if(id==0x93)version=true;
                else if(id==0xa0){
                    int percent=fields[0]&255;
                    if(version&&(percent<=100||percent==127))battery.accept(percent==127?-1:percent);
                }else if(version){
                    String placement=placement(fields);
                    if(placement!=null)target.accept(placement);
                }
            }
        }
    }
    private static String placement(byte[] bytes){
        StringBuilder fen=new StringBuilder(71);
        for(int row=0;row<8;row++){
            if(row!=0)fen.append('/');
            int empties=0;
            for(int col=0;col<8;col++){
                int piece=bytes[row*8+col]&255;
                if(piece>=PIECES.length())return null;
                if(piece==0){empties++;continue;}
                if(empties>0){fen.append(empties);empties=0;}
                fen.append(PIECES.charAt(piece));
            }
            if(empties>0)fen.append(empties);
        }
        return fen.toString();
    }
}
