package de.molli.picochess.original;

import java.io.*;
/** PCM from the original private Novag recordings; no MAME beep mixing. */
final class NovagMechanicalMixer {
    static final int RATE=44100,BLOCK=882;
    final Loop motor,lift;
    final short[] grip,release;
    int gp=-1,rp=-1;
    interface Samples { InputStream open(String name)throws IOException; }
    NovagMechanicalMixer(Samples s)throws IOException{
        motor=new Loop(load(s,"motor.wav",.34,(int)(.13*RATE),(int)(.09*RATE)));
        lift=new Loop(load(s,"lift.wav",.30,(int)(.02*RATE),(int)(.035*RATE)));
        grip=load(s,"grip.wav",.43,0,0);release=load(s,"release.wav",.43,0,0);
    }
    static int le(byte[] b,int i){return (b[i]&255)|((b[i+1]&255)<<8);}
    static int le32(byte[] b,int i){return le(b,i)|(le(b,i+2)<<16);}
    static short[] load(Samples s,String f,double gain,int margin,int overlap)throws IOException{
        byte[] b;
        try(InputStream in=s.open(f);ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1)out.write(buf,0,n);b=out.toByteArray();
        }
        if(b.length<44||!tag(b,0,"RIFF")||!tag(b,8,"WAVE"))throw new IOException("invalid WAV "+f);
        boolean format=false;short[] pcm=null;
        for(int p=12;p+8<=b.length;){
            int n=le32(b,p+4),start=p+8;
            if(n<0||n>b.length-start)throw new IOException("invalid WAV chunk "+f);
            if(tag(b,p,"fmt ")&&n>=16)format=le(b,start)==1&&le(b,start+2)==1&&le32(b,start+4)==RATE&&le(b,start+14)==16;
            if(tag(b,p,"data")){
                if((n&1)!=0)throw new IOException("invalid data "+f);
                pcm=new short[n/2];for(int i=0;i<pcm.length;i++)pcm[i]=(short)Math.rint(gain*(short)le(b,start+i*2));
            }
            p=start+n+(n&1);
        }
        if(!format||pcm==null||pcm.length<=2*margin+2*overlap)throw new IOException("invalid PCM "+f);
        if(overlap==0)return pcm;
        int end=pcm.length-margin;
        short[] loop=java.util.Arrays.copyOfRange(pcm,margin,end-overlap);
        for(int i=0;i<overlap;i++){
            double w=(double)i/overlap;loop[i]=(short)Math.rint(pcm[end-overlap+i]*(1-w)+loop[i]*w);
        }
        return loop;
    }
    static boolean tag(byte[] b,int p,String t){for(int i=0;i<t.length();i++)if(b[p+i]!=(byte)t.charAt(i))return false;return true;}
    static final class Loop{
        final short[] pcm;int pos;double level;boolean playing;
        Loop(short[] pcm){this.pcm=pcm;}
        void clear(){pos=0;level=0;playing=false;}
        void render(int[] mix){
            double step=1/(RATE*(playing?.03:.05));
            for(int i=0;i<mix.length;i++){
                level=playing?Math.min(1,level+step):Math.max(0,level-step);
                if(level==0){pos=0;break;}
                mix[i]+=(int)Math.rint(pcm[pos]*level);pos=(pos+1)%pcm.length;
            }
        }
    }
    void event(String e){
        switch(e){
            case "motor_on":motor.playing=true;break;case "motor_off":motor.playing=false;break;
            case "lift_on":lift.playing=true;break;case "lift_off":lift.playing=false;break;
            case "grip":gp=0;break;case "release":rp=0;break;case "silence":clear();break;
        }
    }
    void clear(){motor.clear();lift.clear();gp=rp=-1;}
    short[] render(){
        int[] m=new int[BLOCK];motor.render(m);lift.render(m);
        if(gp>=0){int n=Math.min(BLOCK,grip.length-gp);for(int i=0;i<n;i++)m[i]+=grip[gp+i];gp+=n;if(gp==grip.length)gp=-1;}
        if(rp>=0){int n=Math.min(BLOCK,release.length-rp);for(int i=0;i<n;i++)m[i]+=release[rp+i];rp+=n;if(rp==release.length)rp=-1;}
        short[] out=new short[BLOCK*2];
        for(int i=0;i<BLOCK;i++){short v=(short)Math.max(-32768,Math.min(32767,m[i]));out[i*2]=v;out[i*2+1]=v;}
        return out;
    }
}
