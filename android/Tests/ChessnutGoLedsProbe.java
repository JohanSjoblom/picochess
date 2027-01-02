package de.molli.picochess.original;

final class ChessnutGoLedsProbe {
    private static ChessnutGoLeds.Command c(long link,long rev,String sq){return new ChessnutGoLeds.Command(link,rev,sq);}
    private static void paint(ChessnutGoLeds.Paint p,String owner,String square){
        if(p==null||!owner.equals(p.owner)||!square.equals(p.squares))
            throw new AssertionError("Expected "+owner+" "+square+"; got "+(p==null?"null":p.owner+" "+p.squares));
    }
    private static void same(ChessnutGoLeds.Paint p){if(p!=null)throw new AssertionError("Unexpected change "+p.owner+" "+p.squares);}
    public static void main(String[] args){
        ChessnutGoLeds leds=new ChessnutGoLeds(9);
        paint(leds.tick(0,1,1,true,null,null,null),"clear","");
        paint(leds.tick(100,2,1,false,null,null,c(9,2,"e2")),"lift","e2");
        paint(leds.tick(170,3,1,true,null,null,c(9,2,"e2")),"clear",""); // replace e2
        same(leds.tick(200,3,2,true,null,c(8,2,"e2"),c(9,2,"e2")));     // stale generation
        paint(leds.tick(220,4,2,false,null,null,c(9,4,"e2")),"lift","e2");
        paint(leds.tick(310,5,2,false,null,null,null),"clear","");        // place e4, await accepted
        same(leds.tick(380,5,3,false,null,c(9,3,"e4"),null));             // changed scan ≠ accepted position
        paint(leds.tick(500,6,4,true,c(9,90,""),c(9,4,"e4"),null),"target","e4"); // redundant clear
        same(leds.tick(949,6,4,true,null,null,null));
        paint(leds.tick(950,6,4,true,null,null,null),"clear","");
        paint(leds.tick(1000,7,5,true,c(9,100,"b8,c6"),c(9,5,"e4"),c(9,7,"d2")),"core","b8,c6");
        same(leds.tick(1200,8,6,true,null,c(9,6,"e4"),c(9,8,"d2")));
        paint(leds.tick(1300,8,6,true,c(9,110,"e1"),null,null),"core","e1"); // correction
        paint(leds.tick(1400,8,6,true,c(9,120,""),c(9,6,"e4"),c(9,8,"d2")),"clear","");
        same(leds.tick(1450,8,6,true,null,c(9,6,"e4"),c(9,8,"d2")));      // no replay on clear
        paint(leds.tick(1550,9,6,false,null,null,c(9,9,"d2")),"lift","d2");
        paint(leds.tick(3950,9,6,false,null,null,c(9,9,"d2")),"clear",""); // held too long
        ChessnutGoLeds reopened=new ChessnutGoLeds(10);
        paint(reopened.tick(4000,1,1,true,c(9,999,"b8,c6"),c(9,1,"e4"),c(9,1,"e2")),"clear","");
        paint(reopened.tick(4200,2,1,false,null,null,c(10,2,"e2")),"lift","e2");
        System.out.println("PASS: lift, replacement, accepted target, expiry, guide/correction priority, reconnect");
    }
}
