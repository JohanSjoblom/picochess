package de.molli.picochess.original;

import android.content.Context;
import android.media.*;
import android.os.*;
import android.util.Log;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/** Owned by one disposable Retro worker, only constructed for robotadv artwork+sound. */
final class NovagMechanicalAudio implements AutoCloseable {
    private final Handler ui;
    private final File gate,events;
    private final NovagMechanicalMixer mixer;
    private final Runnable tick=this::poll;
    private boolean enabled,closed,active;
    private String epoch="";
    private long offset,lastHeartbeat,written;
    private AudioTrack track;
    private short[] pending;
    private int pendingOffset, capacity;
    private boolean started;
    NovagMechanicalAudio(Context c,Handler ui,File session)throws IOException{
        this.ui=ui;gate=new File(session,"novag-audio-gate");events=new File(session,"novag-audio-events");
        mixer=new NovagMechanicalMixer(n->c.getAssets().open("retro/novag-mechanical/"+n));
    }
    void setEnabled(boolean value){
        if(closed||enabled==value)return;
        enabled=value;ui.removeCallbacks(tick);release();gate.delete();
        if(!enabled)return;
        epoch=UUID.randomUUID().toString().replace("-","");
        offset=events.length();
        File tmp=new File(gate.getParentFile(),".novag-audio-gate.tmp");
        try(FileOutputStream out=new FileOutputStream(tmp)){out.write(epoch.getBytes(StandardCharsets.US_ASCII));}
        catch(IOException e){enabled=false;tmp.delete();return;}
        if(!tmp.renameTo(gate)){enabled=false;tmp.delete();return;}
        ui.post(tick);
    }
    private void release(){
        active=false;mixer.clear();lastHeartbeat=0;written=0;pending=null;pendingOffset=0;capacity=0;started=false;
        if(track!=null){
            try{track.pause();track.flush();}catch(RuntimeException ignored){}
            track.release();track=null;
        }
    }
    private boolean startTrack(){
        if(track!=null)return true;
        int min=AudioTrack.getMinBufferSize(NovagMechanicalMixer.RATE,AudioFormat.CHANNEL_OUT_STEREO,AudioFormat.ENCODING_PCM_16BIT);
        if(min<=0)return false;
        track=new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            .setAudioFormat(new AudioFormat.Builder().setSampleRate(NovagMechanicalMixer.RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
            .setTransferMode(AudioTrack.MODE_STREAM).setBufferSizeInBytes(Math.max(min,NovagMechanicalMixer.BLOCK*4*3)).build();
        if(track.getState()!=AudioTrack.STATE_INITIALIZED){release();return false;}
        capacity=track.getBufferSizeInFrames();
        if(capacity<=0){release();return false;}
        Log.i("PicoNovagAudio","Mechanical audio buffer: "+capacity+" frames");
        return true;
    }
    private void poll(){
        if(!enabled||closed)return;
        try{
            if(events.isFile()){
                try(RandomAccessFile r=new RandomAccessFile(events,"r")){
                    if(r.length()<offset){offset=0;release();}
                    r.seek(offset);
                    // Strictly bounded I/O; no stale partial line consumed.
                    for(int i=0;i<128 && r.getFilePointer()<r.length();i++){
                        long begin=r.getFilePointer();String line=r.readLine();
                        if(line==null||r.getFilePointer()-begin>96){release();offset=r.length();break;}
                        long end=r.getFilePointer();r.seek(end-1);if(r.read()!='\n')break;
                        offset=end;
                        if(!line.startsWith(epoch+" "))continue;
                        String e=line.substring(epoch.length()+1);
                        if("silence".equals(e)){release();continue;}
                        if("tick".equals(e)){active=true;lastHeartbeat=SystemClock.elapsedRealtime();continue;}
                        if(active)mixer.event(e);
                    }
                }
            }
            // The Evo audio device requires a primed streaming buffer before playback starts.
            // A single 20 ms block cannot reliably reach the hardware start threshold.
            if(active&&SystemClock.elapsedRealtime()-lastHeartbeat>900)release();
            if(active&&startTrack()){
                for(int block=0;block<12;block++){
                    long played=started?Integer.toUnsignedLong(track.getPlaybackHeadPosition()):0;
                    if(started && written-played>=capacity)break;
                    if(pending==null){pending=mixer.render();pendingOffset=0;}
                    int n=track.write(pending,pendingOffset,pending.length-pendingOffset,AudioTrack.WRITE_NON_BLOCKING);
                    if(n<0){Log.w("PicoNovagAudio","PCM write returned "+n);release();break;}
                    if(n==0){if(!started&&written>0){track.play();started=true;}break;}
                    written+=n/2;pendingOffset+=n;
                    if(pendingOffset==pending.length){pending=null;pendingOffset=0;}
                    if(!started&&written>=capacity){track.play();started=true;}
                }
            }
        }catch(IOException|RuntimeException e){Log.w("PicoNovagAudio","Mechanical sound disabled for this worker",e);setEnabled(false);return;}
        ui.postDelayed(tick,10);
    }
    @Override public void close(){if(closed)return;setEnabled(false);closed=true;release();}
}
