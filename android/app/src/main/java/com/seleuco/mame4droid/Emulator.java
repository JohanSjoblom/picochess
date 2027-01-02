package com.seleuco.mame4droid;
import android.opengl.GLSurfaceView;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.util.Log;
import de.molli.picochess.original.ArtworkFrameFit;
public final class Emulator {
    public static volatile GLSurfaceView surface;
    public static volatile Runnable renderCallback, videoCallback;
    public static volatile long frames;
    public static volatile long artworkFrame;
    public static volatile int emulatedWidth=1,emulatedHeight=1;
    static { System.loadLibrary("mame4droid-jni"); }
    public static native void init(String lib,String work,int width,int height);
    public static native void runT();
    public static native void setValue(int key,int i,int value);
    public static native void setValueStr(int k,int i,String value);
    public static native int newRenderer();
    public static native int onDrawFrame(int renderer,int hdr);
    public static native void setNativeSize(int width,int height);
    public static native int setTouchData(int device,int action,float x,float y);
    public static native int setKeyData(int code,int action,char ch);
    public static void requestRenderFrame(){frames++; Runnable callback=renderCallback;if(callback!=null)callback.run(); GLSurfaceView s=surface;if(s!=null)s.requestRender();}
    public static void changeVideo(int width,int height,int visibleWidth,int visibleHeight){
        emulatedWidth=width;emulatedHeight=height;
        long next = ArtworkFrameFit.visible(width,height,visibleWidth,visibleHeight);
        if (next != artworkFrame) {
            artworkFrame = next;
            Runnable callback=videoCallback;if(callback!=null)callback.run();
            GLSurfaceView view = surface;
            if (view != null) view.post(() -> {
                if (surface == view) {
                    view.requestLayout();
                    view.requestRender();
                }
            });
        }
        Log.i("PicoEmbeddedMame","video "+width+"x"+height+" visible "+visibleWidth+"x"+visibleHeight);
    }
    private static boolean audioEnabled, sessionPaused;
    // Native values are taken from the pinned MAME4droid Current 1.41.2 Emulator.java.
    private static final int PAUSE=11, EXIT_PAUSE=2;
    public static synchronized void setSessionPaused(boolean paused) {
        if(sessionPaused==paused)return;
        if(paused){
            if(audioTrack!=null)try{audioTrack.pause();audioTrack.flush();}catch(RuntimeException ignored){}
            setValue(PAUSE,0,1);
        }else{
            setValue(PAUSE,0,0);
            setValue(EXIT_PAUSE,0,1);
            if(audioTrack!=null)try{audioTrack.play();}catch(RuntimeException ignored){}
        }
        sessionPaused=paused;
    }
    private static AudioTrack audioTrack;
    private static int frameBytes;
    public static synchronized void setAudioEnabled(boolean enabled) {
        audioEnabled=enabled;
        if(!enabled)endAudio();
    }
    public static synchronized void initAudio(int rate,boolean stereo){
        endAudio();
        if(!audioEnabled||rate<8000||rate>96000)return;
        final int channels=stereo?AudioFormat.CHANNEL_OUT_STEREO:AudioFormat.CHANNEL_OUT_MONO;
        frameBytes=stereo?4:2;
        AudioTrack opened=null;
        try{
            int min=AudioTrack.getMinBufferSize(rate,channels,AudioFormat.ENCODING_PCM_16BIT);
            if(min<=0)return;
            int buffer=Math.max(min*2,frameBytes*2048);
            buffer-=buffer%frameBytes;
            opened=new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                .setAudioFormat(new AudioFormat.Builder().setSampleRate(rate).setChannelMask(channels)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                .setBufferSizeInBytes(buffer).setTransferMode(AudioTrack.MODE_STREAM).build();
            if(opened.getState()!=AudioTrack.STATE_INITIALIZED)return;
            if(!sessionPaused)opened.play();
            audioTrack=opened;
            opened=null;
            Log.i("PicoRetroAudio","MAME audio active: "+rate+" Hz");
        }catch(RuntimeException e){
            Log.w("PicoRetroAudio","MAME audio unavailable; keeping the engine running",e);
        }finally{
            if(opened!=null)opened.release();
        }
    }
    public static synchronized void writeAudio(byte[] data,int length){
        AudioTrack out=audioTrack;
        if(sessionPaused||!audioEnabled||out==null||data==null||length<=0)return;
        int n=Math.min(length,data.length);
        n-=n%frameBytes;
        if(n==0)return;
        try{
            // A stalled audio device may drop samples, never stall UCI moves.
            if(out.write(data,0,n,AudioTrack.WRITE_NON_BLOCKING)<0)endAudio();
        }catch(RuntimeException e){endAudio();}
    }
    public static synchronized void endAudio(){
        AudioTrack out=audioTrack;audioTrack=null;
        if(out!=null){
            try{out.pause();out.flush();}catch(RuntimeException ignored){}
            try{out.release();}catch(RuntimeException ignored){}
        }
    }
    public static void initInput(){}
    public static int safOpenFile(String p,String mode){return -1;}
    public static int safDeleteFile(String p){return -1;}
    public static int safReadDir(String path,int reload){return -1;}
    public static String[] safGetNextDirEntry(int i){return null;}
    public static void safCloseDir(int i){}
    public static void netplayWarn(String s){}
}
