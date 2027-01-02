package de.molli.picochess.original;

import java.util.Arrays;

public final class ChessnutLedProbe {
    public static void main(String[] args) {
        for (char rank = '1'; rank <= '8'; rank++) {
            for (char file = 'a'; file <= 'h'; file++) {
                String square = "" + file + rank;
                byte[] expected = new byte[10];
                expected[0] = 0x0a;
                expected[1] = 0x08;
                expected[2+('8'-rank)] = (byte) (0x80 >>> (file-'a'));
                if (!Arrays.equals(expected, ChessnutWire.lights(square)))
                    throw new AssertionError("Wrong LED for " + square);
            }
        }
        byte[] nc6 = {0x0a,0x08,0x40,0,0x20,0,0,0,0,0};
        if (!Arrays.equals(nc6,ChessnutWire.lights("b8,c6")))
            throw new AssertionError("1...Nc6 must not light b1/c3");
        if (!Arrays.equals(new byte[]{10,8,0,0,0,0,0,0,0,0},ChessnutWire.lights("")))
            throw new AssertionError("LED clear no longer works");
        ChessnutWire wire=new ChessnutWire();
        java.util.ArrayList<Integer> readings=new java.util.ArrayList<>();
        java.util.ArrayList<String> positions=new java.util.ArrayList<>();
        wire.feed(new byte[]{0x2a},positions::add,readings::add);
        wire.feed(new byte[]{2,100,1,1,0x24},positions::add,readings::add);
        wire.feed(new byte[36],positions::add,readings::add);
        wire.feed(new byte[]{0x2a,2,127,0,0x2a,2,0,0,0x2a,2,38,0},positions::add,readings::add);
        if(!readings.equals(Arrays.asList(100,38))||positions.size()!=1)
            throw new AssertionError("Fragmented battery and board packets must both parse");
        System.out.println("PASS: all 64 squares, b8–c6 and LED clear");
    }
}
