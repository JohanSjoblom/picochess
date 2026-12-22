package de.molli.picochess.original;

final class ChessnutEvoWireProbe {
    private static void check(boolean b,String message){if(!b)throw new AssertionError(message);}
    public static void main(String[] args){
        boolean[] seen=new boolean[64];
        for(int rank=8;rank>=1;rank--)for(char file='a';file<='h';file++){
            String square=""+file+rank;
            int index=ChessnutEvoWire.squareIndex(square);
            check(index==(8-rank)*8+file-'a'&&!seen[index],square);
            seen[index]=true;
        }
        check(ChessnutEvoWire.squareIndex("e4")==36,"e4 index");
        for(String bad:new String[]{"a0","i8","a10","E4","",null})
            check(ChessnutEvoWire.squareIndex(bad)==-1,"reject invalid square "+bad);
        for(String fen:new String[]{
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR",
            "4N2k/8/8/8/8/8/8/K7",
            "8/8/8/8/8/8/8/8"})
            check(ChessnutEvoWire.validPlacement(fen),"preserve all pieces including promoted knight");
        for(String bad:new String[]{
            "8/8/8/8/8/8/8","8/8/8/8/8/8/8/81","8/8/8/8/8/8/8/7z",
            "8/8/8/8/8/8/8/8 w - - 0 1","8/8/8/8/8/8/8/8/8","not a position",null})
            check(!ChessnutEvoWire.validPlacement(bad),"reject malformed placement");
        int[] palette={0xF00000,0xFFFFFF,0x1234AB};
        String position="rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR";
        int[] placement=ChessnutEvoWire.placements(position);
        check(ChessnutEvoWire.ledColor(placement,ChessnutEvoWire.squareIndex("e2"),palette)==palette[0],"own move origin now empty");
        check(ChessnutEvoWire.ledColor(placement,ChessnutEvoWire.squareIndex("e4"),palette)==palette[1],"own move destination white; enemy capture destination white");
        check(ChessnutEvoWire.ledColor(placement,ChessnutEvoWire.squareIndex("d5"),palette)==palette[2],"pending enemy move origin black");
        check(ChessnutEvoWire.ledColor(null,36,palette)==0xFFFFFF,"malformed physical position uses safe white fallback");
        check(ChessnutEvoWire.ledColor(placement,36,new int[]{-1,-1,-1})==0xFF0000,"invalid preference uses default role color");
        check(ChessnutEvoWire.defaultColor(0)==0xFFFFFF && ChessnutEvoWire.defaultColor(1)==0xFF0000
            && ChessnutEvoWire.defaultColor(2)==0x0000FF,"white/red/blue by role");
        check(ChessnutEvoWire.DEFAULT_BRIGHTNESS==2 && ChessnutEvoWire.dim(0xFFFFFF,2)==0x333333,"default 2/10 is 20 percent");
        check(ChessnutEvoWire.dim(0xFF8040,0)==0 && ChessnutEvoWire.dim(0xFF8040,-2)==0,"zero and negatives are off");
        check(ChessnutEvoWire.dim(0xFF8040,10)==0xFF8040 && ChessnutEvoWire.dim(0xFF8040,100)==0xFF8040,"full scale and clamp");
        for(String good:new String[]{"V1.5.0","1.3.0","1.10.0 release","2.0.0"})
            check(ChessnutEvoWire.compatible(good),good);
        for(String bad:new String[]{"1.2.99","0.20.1","1.5","garbage","",null})
            check(!ChessnutEvoWire.compatible(bad),"reject unknown/unsupported release "+bad);
        System.out.println("PASS EVO AIDL: all 64 square indices, 8-rank piece placement/promotion, launcher version gate.");
    }
}
