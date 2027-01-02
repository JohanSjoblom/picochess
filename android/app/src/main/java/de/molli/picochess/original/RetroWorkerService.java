package de.molli.picochess.original;

import android.app.Service;
import android.content.Intent;
import android.opengl.*;
import android.os.*;
import android.os.Process;
import android.util.Log;
import android.view.KeyEvent;
import android.view.Surface;
import com.seleuco.mame4droid.Emulator;
import java.io.File;
import java.io.IOException;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicBoolean;

/** One disposable native MAME runtime per private Android process. */
public final class RetroWorkerService extends Service {
    static final int READY=1, SURFACE=2, SIZE=3, ACK=4, CLOSED=5, FRAME=6, STOP=7, SESSION_PAUSE=8, ARTWORK_VISIBLE=9, TOUCH=10;
    private static final String TAG="PicoRetroWorker";
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final Messenger inbound=new Messenger(new Handler(Looper.getMainLooper(),this::receive));
    private final AtomicBoolean pending=new AtomicBoolean();
    private HandlerThread graphics;
    private Handler gl;
    private volatile Messenger client;
    private volatile boolean initialized, ending, nativeRunning;
    private volatile boolean sessionPaused;
    private boolean artworkVisible,surfaceAvailable,nativeTouchDown;
    private void releaseNativeTouch(){if(nativeTouchDown){Emulator.setTouchData(0,3,-1,-1);nativeTouchDown=false;}}
    private NovagMechanicalAudio novagAudio;
    private void refreshNovag(){
        if(novagAudio!=null)novagAudio.setEnabled(artworkVisible&&surfaceAvailable&&usableGeneration==surfaceGeneration&&!sessionPaused&&!ending);
    }
    private final RetroSessionTime sessionTime=new RetroSessionTime();
    private String ticket;
    private File control;
    private RetroStartupAcknowledge startupAck;
    private volatile long surfaceGeneration;
    private volatile long usableGeneration=-1;
    private long drawingGeneration=-1;
    private final Runnable startupTick = () -> checkStartupAcknowledgement(false);
    private EGLDisplay display=EGL14.EGL_NO_DISPLAY;
    private EGLContext context=EGL14.EGL_NO_CONTEXT;
    private EGLSurface window=EGL14.EGL_NO_SURFACE;
    private EGLConfig config;
    private Surface surface;
    private int renderer=-1, width, height;
    private boolean softwareRenderer;

    @Override public IBinder onBind(Intent intent) {
        ticket=intent.getStringExtra("ticket");
        String machine=intent.getStringExtra("machine"), cli=intent.getStringExtra("cli");
        Bundle extras=intent.getExtras();
        if(ticket==null||!ticket.matches("[a-f0-9]{32}")||machine==null||
                !machine.matches("[a-z0-9_]{1,48}")||cli==null||cli.length()>4096
                ||extras==null)return null;
        IBinder callback=extras.getBinder("callback");
        if(callback==null)return null;
        client=new Messenger(callback);
        control=RetroUciProcess.control(this,ticket);
        File work=new File(control,"session");
        if(!work.isDirectory())return null;
        boolean artwork=intent.getBooleanExtra("artwork",false);
        softwareRenderer=artwork && "robotadv".equals(machine);
        Log.i(TAG,"MAME artwork renderer: "+(softwareRenderer?"software (GLES1)":"native (GLES3)"));
        if("robotadv".equals(machine)&&artwork&&intent.getBooleanExtra("sound",false)){
            try{novagAudio=new NovagMechanicalAudio(this,ui,work);}
            catch(IOException|RuntimeException e){Log.w(TAG,"Optional Novag audio unavailable",e);}
        }
        if(artwork){
            startupAck=new RetroStartupAcknowledge(SystemClock.elapsedRealtime());
            graphics=new HandlerThread("pico-retro-egl");
            graphics.start();
            gl=new Handler(graphics.getLooper());
        }
        new Thread(()->runNative(machine,work,cli,intent.getBooleanExtra("sound",false),artwork,
            Math.max(1,intent.getIntExtra("width",1)),Math.max(1,intent.getIntExtra("height",1))),
            "pico-native-mame").start();
        return inbound.getBinder();
    }

    private boolean receive(Message msg) {
        if(ending||msg.sendingUid!=getApplicationInfo().uid)return true;
        switch(msg.what){
            case SURFACE:
                Surface next=msg.getData().getParcelable("surface");
                int w=msg.arg1,h=msg.arg2;
                surfaceAvailable=next!=null&&next.isValid();if(!surfaceAvailable)releaseNativeTouch();
                long generation=++surfaceGeneration;refreshNovag();
                checkStartupAcknowledgement(false);
                if(gl!=null)gl.post(()->setSurface(next,w,h,generation));
                else if(next!=null)next.release();
                break;
            case SIZE:
                if(initialized&&msg.arg1>0&&msg.arg2>0)Emulator.setNativeSize(msg.arg1,msg.arg2);
                break;
            case ACK:
                checkStartupAcknowledgement(true);
                break;
            case SESSION_PAUSE:
                sessionPaused=msg.arg1!=0;if(sessionPaused)releaseNativeTouch();refreshNovag();
                if(initialized&&nativeRunning)applySessionPause(sessionPaused);
                break;
            case ARTWORK_VISIBLE: artworkVisible=msg.arg1!=0;if(!artworkVisible)releaseNativeTouch();refreshNovag();break;
            case TOUCH:
                if(!initialized||!nativeRunning||sessionPaused||!artworkVisible||!surfaceAvailable||usableGeneration!=surfaceGeneration){releaseNativeTouch();break;}
                int action=msg.arg1;
                float x=msg.getData().getFloat("x",-1),y=msg.getData().getFloat("y",-1);
                if(!Float.isFinite(x)||!Float.isFinite(y)||x<0||x>1||y<0||y>1)break;
                if(action==2){releaseNativeTouch();Emulator.setTouchData(0,1,x*Emulator.emulatedWidth,y*Emulator.emulatedHeight);Emulator.setTouchData(0,2,x*Emulator.emulatedWidth,y*Emulator.emulatedHeight);nativeTouchDown=true;}
                else if(nativeTouchDown&&(action==1||action==3)){Emulator.setTouchData(0,action,x*Emulator.emulatedWidth,y*Emulator.emulatedHeight);if(action==3)nativeTouchDown=false;}
                break;
            case STOP: endProcess(); break;
            default: break;
        }
        return true;
    }

    /** Never synthesize a press after native UCI readiness or on an unrelated surface. */
    private void checkStartupAcknowledgement(boolean manual){
        ui.removeCallbacks(startupTick);
        if(ending || startupAck==null || control==null) return;
        long now=SystemClock.elapsedRealtime();
        boolean complete=new File(control,"session/ui-ready").isFile() ||
            new File(control,"session/closed").isFile() || new File(control,"returned").isFile();
        boolean drawable=nativeRunning && !sessionPaused && usableGeneration==surfaceGeneration;
        if(startupAck.shouldRelease(now,drawable,complete))
            Emulator.setKeyData(KeyEvent.KEYCODE_ENTER,2,(char)13);
        if(startupAck.tryPress(now,nativeRunning,drawable,complete,manual))
            Emulator.setKeyData(KeyEvent.KEYCODE_ENTER,1,(char)13);
        if(startupAck.keyHeld() || (drawable && startupAck.autoPending(now)))
            ui.postDelayed(startupTick,75);
    }

    private void runNative(String machine,File work,String cli,boolean sound,boolean artwork,int w,int h){
        try {
            String lib=getApplicationInfo().nativeLibraryDir;
            if(!new File(lib,"libMAME4droid.so").isFile())throw new IOException("Missing embedded MAME");
            // The pinned donor ROM_NAME is argv[1], not an archive pathname:
            // a cartridge-only driver may have no machine-named ZIP at all.
            Emulator.setAudioEnabled(sound);
            Emulator.renderCallback=artwork?this::requestFrame:null;
            Emulator.videoCallback=artwork?()->send(FRAME,Emulator.artworkFrame):null;
            Emulator.init(lib,work.getCanonicalPath()+"/",w,h);
            Emulator.setValue(21,0,10);
            Emulator.setValue(20,0,10);
            Emulator.setValue(3,0,0);
            Emulator.setValueStr(3,0,"1.41.2 PicoChess");
            Emulator.setValueStr(7,0,"English");
            Emulator.setValueStr(2,0,machine);
            Emulator.setValueStr(6,0,machine);
            Emulator.setValueStr(5,0,cli);
            initialized=true;
            mark("accepted");
            send(READY,0);
            Log.i(TAG,"Started "+machine+", PID "+Process.myPid());
            nativeRunning=true;
            if(sessionPaused)applySessionPause(true);
            Emulator.runT();
            Log.i(TAG,"Native runtime returned for "+machine);
        }catch(IOException|RuntimeException|LinkageError failure){
            Log.e(TAG,"Could not run internal MAME",failure);
        }finally{nativeRunning=false;ui.post(this::endProcess);}
    }

    private synchronized void applySessionPause(boolean paused){
        if(control==null||ending)return;
        long now=SystemClock.elapsedRealtime();
        File session=new File(control,"session");
        try{
            if(!paused){
                // If the phone slept, the Lua lease could be old. Refresh it
                // BEFORE the pinned native emulator resumes its periodic hook.
                atomicSessionText(session,"lease",Long.toString(System.currentTimeMillis()/1000));
            }
            Emulator.setSessionPaused(paused);
            sessionTime.setPaused(paused,now);
            // Publish acknowledgement only after the actual native call succeeded.
            atomicSessionText(session,"session-pause",sessionTime.snapshot());
        }catch(IOException|RuntimeException e){
            Log.e(TAG,"Could not change MAME session pause",e);
        }
    }

    private void atomicSessionText(File session,String name,String value)throws IOException{
        File temp=new File(session,"."+name+"-worker.tmp");
        try(FileOutputStream out=new FileOutputStream(temp)){
            out.write(value.getBytes(StandardCharsets.US_ASCII));
        }
        if(!temp.renameTo(new File(session,name)))throw new IOException("Cannot publish "+name);
    }

    private void send(int what,long frame){
        if(client==null||ending)return;
        Message msg=Message.obtain(null,what);
        Bundle data=new Bundle(); data.putString("ticket",ticket);data.putLong("frame",frame);msg.setData(data);
        try{client.send(msg);}catch(RemoteException e){ui.post(this::endProcess);}
    }

    private void mark(String marker){
        try{if(control!=null&&control.isDirectory())new File(control,marker).createNewFile();}
        catch(IOException ignored){}
    }

    private void endProcess(){
        if(ending)return;
        if(novagAudio!=null){novagAudio.close();novagAudio=null;}
        ui.removeCallbacks(startupTick);
        if(initialized && startupAck!=null && startupAck.shouldRelease(SystemClock.elapsedRealtime(),false,true))
            Emulator.setKeyData(KeyEvent.KEYCODE_ENTER,2,(char)13);
        mark("returned");
        send(CLOSED,0);
        ending=true;
        // Never run the pinned native library a second time in one process.
        Process.killProcess(Process.myPid());
    }

    @Override public void onDestroy(){super.onDestroy();endProcess();}

    private void requestFrame(){
        if(!initialized||ending||gl==null||!pending.compareAndSet(false,true))return;
        gl.post(()->{pending.set(false);draw();});
    }
    private void setSurface(Surface next,int w,int h,long generation){
        drawingGeneration=generation;
        if(window!=EGL14.EGL_NO_SURFACE){
            EGL14.eglMakeCurrent(display,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_CONTEXT);
            EGL14.eglDestroySurface(display,window);window=EGL14.EGL_NO_SURFACE;
        }
        if(surface!=null)surface.release();
        surface=next;width=w;height=h;
        if(next==null||!next.isValid())return;
        try{
            if(context==EGL14.EGL_NO_CONTEXT){
                display=EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
                if(!EGL14.eglInitialize(display,new int[1],0,new int[1],0))throw new IOException("EGL initialize");
                EGLConfig[] choices=new EGLConfig[1];int[] count=new int[1];
                int[] attrs={EGL14.EGL_SURFACE_TYPE,EGL14.EGL_WINDOW_BIT,EGL14.EGL_RENDERABLE_TYPE,softwareRenderer?EGL14.EGL_OPENGL_ES_BIT:0x40,
                    EGL14.EGL_RED_SIZE,8,EGL14.EGL_GREEN_SIZE,8,EGL14.EGL_BLUE_SIZE,8,EGL14.EGL_NONE};
                if(!EGL14.eglChooseConfig(display,attrs,0,choices,0,1,count,0)||count[0]==0)
                    throw new IOException("EGL config");
                config=choices[0];
                context=EGL14.eglCreateContext(display,config,EGL14.EGL_NO_CONTEXT,
                    new int[]{EGL14.EGL_CONTEXT_CLIENT_VERSION,softwareRenderer?1:3,EGL14.EGL_NONE},0);
                if(context==EGL14.EGL_NO_CONTEXT)throw new IOException("EGL context");
            }
            window=EGL14.eglCreateWindowSurface(display,config,next,new int[]{EGL14.EGL_NONE},0);
            if(window==EGL14.EGL_NO_SURFACE||!EGL14.eglMakeCurrent(display,window,window,context))
                throw new IOException("EGL window");
            draw();
        }catch(IOException|RuntimeException failure){
            Log.e(TAG,"Artwork surface unavailable",failure);
        }
    }

    private void draw(){
        if(!initialized||ending||window==EGL14.EGL_NO_SURFACE||surface==null||!surface.isValid())return;
        if(renderer<0)renderer=Emulator.newRenderer();
        if(renderer>=0&&width>0&&height>0){
            if(softwareRenderer) GLES10.glViewport(0,0,width,height);
            else GLES20.glViewport(0,0,width,height);
            Emulator.onDrawFrame(softwareRenderer?1:2,0);
            boolean swapped=EGL14.eglSwapBuffers(display,window);
            if(swapped && drawingGeneration==surfaceGeneration && usableGeneration!=drawingGeneration
                    && Emulator.artworkFrame!=0 && Emulator.frames>0){
                usableGeneration=drawingGeneration;
                ui.post(() -> {refreshNovag();checkStartupAcknowledgement(false);});
            }
        }
    }
}
