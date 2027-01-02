package de.molli.picochess.original;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Data-only validation and indexing for Chessnut's published EVO AIDL contract. */
final class ChessnutEvoWire {
    private static final Pattern RELEASE=Pattern.compile("(?i)^v?(\\d+)\\.(\\d+)\\.(\\d+)(?:[ +._-].*)?$");

    static boolean compatible(String version){
        if(version==null)return false;
        Matcher m=RELEASE.matcher(version.trim());
        if(!m.matches())return false;
        try{
            int major=Integer.parseInt(m.group(1)),minor=Integer.parseInt(m.group(2));
            return major>1||(major==1&&minor>=3);
        }catch(NumberFormatException ignored){return false;}
    }

    static boolean validPlacement(String fen){
        if(fen==null||fen.length()<15||fen.length()>71)return false;
        int file=0,rank=0;
        for(int i=0;i<fen.length();i++){
            char c=fen.charAt(i);
            if(c=='/'){
                if(file!=8||rank==7)return false;
                rank++;file=0;
            }else if(c>='1'&&c<='8')file+=c-'0';
            else if("prnbqkPRNBQK".indexOf(c)>=0)file++;
            else return false;
            if(file>8)return false;
        }
        return rank==7&&file==8;
    }

    static int squareIndex(String square){
        if(square==null||square.length()!=2)return -1;
        int file=square.charAt(0)-'a', rank=square.charAt(1)-'1';
        return file>=0&&file<8&&rank>=0&&rank<8?(7-rank)*8+file:-1;
    }

    static final int EMPTY=0, WHITE=1, BLACK=2, UNKNOWN=-1;
    static final int DEFAULT_RGB=0xFFFFFF, DEFAULT_BRIGHTNESS=2;

    static int defaultColor(int type){
        if(type==WHITE)return 0xFF0000;
        if(type==BLACK)return 0x0000FF;
        return DEFAULT_RGB;
    }

    static int limitBrightness(int value){return Math.max(0,Math.min(10,value));}

    static int dim(int rgb,int value){
        int level=limitBrightness(value);
        int red=((rgb>>16)&255)*level/10;
        int green=((rgb>>8)&255)*level/10;
        int blue=(rgb&255)*level/10;
        return (red<<16)|(green<<8)|blue;
    }

    static int[] placements(String fen){
        if(!validPlacement(fen))return null;
        int[] pieces=new int[64];
        int i=0;
        for(int j=0;j<fen.length();j++){
            char ch=fen.charAt(j);
            if(ch=='/')continue;
            if(ch>='1'&&ch<='8')i+=ch-'0';
            else pieces[i++]=Character.isUpperCase(ch)?WHITE:BLACK;
        }
        return pieces;
    }

    static int ledColor(int[] pieces,int square,int[] colors){
        if(pieces==null||pieces.length!=64||square<0||square>=64||colors==null)return DEFAULT_RGB;
        int type=pieces[square];
        if(type<EMPTY||type>BLACK||type>=colors.length)return DEFAULT_RGB;
        int rgb=colors[type];
        return rgb>=0&&rgb<=0xFFFFFF?rgb:defaultColor(type);
    }

    private ChessnutEvoWire(){}
}
