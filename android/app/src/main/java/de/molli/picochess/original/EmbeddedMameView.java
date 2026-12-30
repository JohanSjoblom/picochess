package de.molli.picochess.original;

import android.app.Activity;
import android.app.ActivityManager;
import android.content.*;
import android.graphics.Color;
import android.graphics.SurfaceTexture;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.io.File;
import java.io.IOException;
import java.util.IdentityHashMap;
import java.util.Map;

/** Android-only host for the pinned MAME4droid Current 1.41.2 JNI ABI. */
public final class EmbeddedMameView implements AutoCloseable {
    private static final Handler ui = new Handler(Looper.getMainLooper());
    private final Messenger callback=new Messenger(new Handler(Looper.getMainLooper(),this::onWorker));
    private Messenger remote;
    private String ticket;
    private File workDir;
    private Runnable ended;
    private ServiceConnection connection;
    private boolean bound, ready, sessionPaused;
    private long frame;
    private int drawableWidth,drawableHeight;
    private final Activity activity;
    private final FrameLayout root;
    private final Map<View, Integer> covered = new IdentityHashMap<>();
    private TextureView surface;
    private FrameLayout artworkHost;
    private ImageButton toggle, nextArtwork;
    private Runnable onNextArtwork;
    private long nextArtworkTap;
    private Button confirm;
    private final Runnable syncConfirm = this::refreshConfirm;
    private boolean showing, closed, receivedFrame;

    public EmbeddedMameView(Activity activity, FrameLayout root) {
        this.activity = activity;
        this.root = root;
    }

    private static void mainThread() {
        if (Looper.myLooper() != Looper.getMainLooper())
            throw new IllegalStateException("Embedded MAME views must be operated on the main thread");
    }

    static boolean workerRunning(Context context){
        ActivityManager manager=(ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);
        if(manager==null)return false;
        java.util.List<ActivityManager.RunningAppProcessInfo> running=manager.getRunningAppProcesses();
        if(running==null)return false;
        String name=context.getPackageName()+":retro";
        for(ActivityManager.RunningAppProcessInfo process:running)
            if(process.uid==context.getApplicationInfo().uid && name.equals(process.processName))return true;
        return false;
    }

    public void start(String token,String machine,File work,String cli,boolean sound,boolean artwork,Runnable onEnded,Runnable onNext) throws IOException {
        mainThread();
        ticket=token;workDir=work;ended=onEnded;onNextArtwork=onNext;
        if(!workDir.isDirectory())throw new IOException("Missing private Retro directory");
        if(artwork)attachSurface();
        Intent launch=new Intent(activity,RetroWorkerService.class)
            .putExtra("ticket",ticket).putExtra("machine",machine).putExtra("cli",cli)
            .putExtra("sound",sound).putExtra("artwork",artwork)
            .putExtra("width",Math.max(1,root.getWidth()))
            .putExtra("height",Math.max(1,root.getHeight()));
        Bundle args=new Bundle();args.putBinder("callback",callback.getBinder());launch.putExtras(args);
        connection=new ServiceConnection(){
            @Override public void onServiceConnected(ComponentName name,IBinder binder){
                if(closed)return;
                remote=new Messenger(binder);
                refreshConfirm();
                if(ready){publishSurface();sendSessionPause();}
            }
            @Override public void onServiceDisconnected(ComponentName name){workerEnded();}
            @Override public void onBindingDied(ComponentName name){workerEnded();}
            @Override public void onNullBinding(ComponentName name){workerEnded();}
        };
        bound=activity.bindService(launch,connection,Context.BIND_AUTO_CREATE);
        if(!bound)throw new IOException("Could not bind MAME worker");
    }

    private boolean onWorker(Message msg){
        if(closed||msg.sendingUid!=activity.getApplicationInfo().uid||
                !ticket.equals(msg.getData().getString("ticket")))return true;
        switch(msg.what){
            case RetroWorkerService.READY: ready=true;publishSurface();sendSessionPause();sendArtworkVisibility();refreshConfirm();break;
            case RetroWorkerService.FRAME:
                frame=msg.getData().getLong("frame");
                if(surface!=null)surface.requestLayout();
                if (!receivedFrame && frame != 0) { receivedFrame = true; refreshConfirm(); }
                break;
            case RetroWorkerService.CLOSED: workerEnded();break;
            default: break;
        }
        return true;
    }

    private void workerEnded(){
        if(closed)return;
        if(ended!=null)ended.run();
    }

    private void send(int what,int width,int height,Surface target){
        if(remote==null)return;
        Message msg=Message.obtain(null,what,width,height);
        if(target!=null){
            Bundle data=new Bundle();data.putParcelable("surface",target);msg.setData(data);
        }
        try{remote.send(msg);}catch(RemoteException ignored){}
    }

    boolean sessionReady(){return ready&&workDir!=null&&new File(workDir,"ui-ready").isFile();}

    /** App lifecycle only; showing/hiding the artwork never pauses emulation. */
    void setSessionPaused(boolean value){
        mainThread();
        if(closed)return;
        sessionPaused=value;
        sendSessionPause();
    }

    private void sendArtworkVisibility(){
        if(ready)send(RetroWorkerService.ARTWORK_VISIBLE,showing?1:0,0,null);
    }

    private void sendSessionPause(){
        if(ready)send(RetroWorkerService.SESSION_PAUSE,sessionPaused?1:0,0,null);
    }

    private void publishSurface(){
        if(!ready||surface==null||!surface.isAvailable())return;
        send(RetroWorkerService.SIZE,drawableWidth,drawableHeight,null);
        Surface parcel=new Surface(surface.getSurfaceTexture());
        try{send(RetroWorkerService.SURFACE,surface.getWidth(),surface.getHeight(),parcel);}
        finally{parcel.release();}
    }

    private final class ProportionalSurface extends TextureView {
        ProportionalSurface(){super(activity);}
        // The native donor TextureView is display-only. Forward only a
        // fresh, explicitly marked synthetic PicoChess artwork view to its
        // own private Lua mailbox, not to the emulated computer's keypad.
        private int touchSequence;
        private String downView;
        private boolean forwardTouch(MotionEvent event, String kind, String viewName) {
            if(workDir==null || getWidth()<=0 || getHeight()<=0 || touchSequence>=999999) return false;
            if(event.getPointerCount()!=1) return false;
            float x=event.getX()/getWidth(), y=event.getY()/getHeight();
            if(x<0 || x>1 || y<0 || y>1) return false;
            String payload=(System.currentTimeMillis()/1000L)+"|"+kind+"|"+x+"|"+y+"|"+viewName+"\n";
            File next=new File(workDir,String.format(java.util.Locale.ROOT,"touch-%06d",++touchSequence));
            File part=new File(workDir,"touch.tmp");
            try(java.io.FileOutputStream out=new java.io.FileOutputStream(part)) {
                out.write(payload.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            } catch(java.io.IOException failure) { touchSequence--;return false; }
            if(!part.renameTo(next)){touchSequence--;part.delete();return false;}
            return true;
        }
        private boolean nativeDown;
        private void nativeTouch(int action,MotionEvent event) {
            if(remote==null || getWidth()<=0 || getHeight()<=0)return;
            Bundle data=new Bundle(); data.putFloat("x",Math.max(0,Math.min(1,event.getX()/getWidth())));
            data.putFloat("y",Math.max(0,Math.min(1,event.getY()/getHeight())));
            Message msg=Message.obtain(null,RetroWorkerService.TOUCH,action,0); msg.setData(data);
            try{remote.send(msg);}catch(RemoteException ignored){}
        }
        @Override public boolean onTouchEvent(MotionEvent event) {
            int action=event.getActionMasked();
            if(action==MotionEvent.ACTION_CANCEL || action==MotionEvent.ACTION_POINTER_DOWN) {
                if(nativeDown)nativeTouch(3,event);
                nativeDown=false;downView=null;return true;
            }
            if(!showing || closed || sessionPaused || workDir==null || !ready || !receivedFrame) return super.onTouchEvent(event);
            if(action==MotionEvent.ACTION_DOWN) {
                downView=null;nativeDown=false;
                File marker=new File(workDir,"pico-touch-enabled");
                if(marker.isFile()) {
                    long age=System.currentTimeMillis()-marker.lastModified();
                    if(age<0 || age>2500 || marker.length()>16384)return true;
                    try(java.io.BufferedReader reader=new java.io.BufferedReader(new java.io.FileReader(marker))) {
                        String name=reader.readLine(),line;
                        float x=event.getX()/getWidth(),y=event.getY()/getHeight();
                        if(name==null || !name.endsWith(" - PicoChess"))return true;
                        boolean synthetic=false;int count=0;
                        while((line=reader.readLine())!=null) {
                            String[] parts=line.split(" ");if(parts.length!=4)return true;
                            float x0=Float.parseFloat(parts[0]),y0=Float.parseFloat(parts[1]),x1=Float.parseFloat(parts[2]),y1=Float.parseFloat(parts[3]);
                            if(x>=x0 && x<=x1 && y>=y0 && y<=y1)synthetic=true;count++;
                        }
                        if(count<64)return true;
                        if(synthetic) {if(forwardTouch(event,"down",name))downView=name;return true;}
                    } catch(java.io.IOException | NumberFormatException failure) {return true;}
                }
                nativeDown=true;nativeTouch(2,event);return true;
            }
            if(downView!=null) {
                if(action==MotionEvent.ACTION_UP) {forwardTouch(event,"up",downView);downView=null;performClick();}
                return true;
            }
            if(nativeDown) {
                if(action==MotionEvent.ACTION_UP){nativeTouch(3,event);nativeDown=false;performClick();}
                else if(action==MotionEvent.ACTION_MOVE)nativeTouch(1,event);
                return true;
            }
            return super.onTouchEvent(event);
        }
        @Override public boolean performClick(){super.performClick();return true;}
        @Override protected void onMeasure(int widthSpec,int heightSpec){
            int w=MeasureSpec.getSize(widthSpec),h=MeasureSpec.getSize(heightSpec);
            if(w>0&&h>0&&(w!=drawableWidth||h!=drawableHeight)){
                drawableWidth=w;drawableHeight=h;
                if(ready)send(RetroWorkerService.SIZE,w,h,null);
            }
            long fitted=ArtworkFrameFit.contain(frame,w,h);
            setMeasuredDimension(ArtworkFrameFit.width(fitted),ArtworkFrameFit.height(fitted));
        }
    }

    private void attachSurface() {
        TextureView view = new ProportionalSurface();
        view.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            @Override public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h){publishSurface();}
            @Override public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h){publishSurface();}
            @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture t){
                send(RetroWorkerService.SURFACE,0,0,null);return true;
            }
            @Override public void onSurfaceTextureUpdated(SurfaceTexture t){}
        });
        artworkHost = new FrameLayout(activity);
        artworkHost.setBackgroundColor(Color.BLACK);
        artworkHost.addView(view, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        surface = view;
        root.addView(artworkHost, 0, new FrameLayout.LayoutParams(-1, -1));
        toggle = new ImageButton(activity);
        toggle.setImageResource(android.R.drawable.ic_menu_revert);
        toggle.setContentDescription(activity.getString(R.string.retro_return_picochess));
        if (android.os.Build.VERSION.SDK_INT >= 26)
            toggle.setTooltipText(activity.getString(R.string.retro_return_picochess));
        toggle.setColorFilter(Color.WHITE);
        toggle.setPadding(dp(11),dp(11),dp(11),dp(11));
        toggle.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
        GradientDrawable toggleBg = new GradientDrawable();
        toggleBg.setColor(0xe0303030);
        toggleBg.setCornerRadius(dp(10));
        toggle.setBackground(toggleBg);
        toggle.setVisibility(View.GONE);
        toggle.setOnClickListener(v -> show(false));
        FrameLayout.LayoutParams toggleParams = new FrameLayout.LayoutParams(dp(52), dp(52), Gravity.TOP | Gravity.END);
        toggleParams.setMargins(dp(4),dp(4),dp(4),dp(4));
        toggleParams.setMarginEnd(dp(4));
        root.addView(toggle,toggleParams);
        nextArtwork = new ImageButton(activity);
        nextArtwork.setImageResource(android.R.drawable.ic_popup_sync);
        nextArtwork.setContentDescription(activity.getString(R.string.retro_next_artwork));
        if (android.os.Build.VERSION.SDK_INT >= 26)
            nextArtwork.setTooltipText(activity.getString(R.string.retro_next_artwork));
        nextArtwork.setColorFilter(Color.WHITE);
        nextArtwork.setPadding(dp(11),dp(11),dp(11),dp(11));
        nextArtwork.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
        GradientDrawable nextBg = new GradientDrawable();
        nextBg.setColor(0xe0303030);
        nextBg.setCornerRadius(dp(10));
        nextArtwork.setBackground(nextBg);
        nextArtwork.setVisibility(View.GONE);
        nextArtwork.setOnClickListener(v -> {
            long now=SystemClock.elapsedRealtime();
            if(onNextArtwork!=null && canCycleArtwork() && now>=nextArtworkTap){
                nextArtworkTap=now+200;
                onNextArtwork.run();
            }
        });
        FrameLayout.LayoutParams nextParams = new FrameLayout.LayoutParams(dp(52), dp(52), Gravity.TOP | Gravity.LEFT);
        nextParams.setMargins(dp(4),dp(4),dp(4),dp(4));
        root.addView(nextArtwork,nextParams);
        confirm = new Button(activity);
        confirm.setText(R.string.retro_startup_continue);
        confirm.setMinHeight(dp(52));
        confirm.setMinWidth(dp(160));
        confirm.setVisibility(View.GONE);
        confirm.setOnClickListener(v -> {
            if (startupConfirmAvailable()) send(RetroWorkerService.ACK,0,0,null);
        });
        FrameLayout.LayoutParams confirmParams = new FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        confirmParams.bottomMargin = dp(12);
        root.addView(confirm, confirmParams);
        if (showing) {
            showing = false;
            show(true);
        }
    }

    private int dp(int value) {
        return Math.round(value * activity.getResources().getDisplayMetrics().density);
    }

    private boolean startupConfirmAvailable() {
        return !closed && showing && ready && receivedFrame && remote != null &&
            workDir != null && !new File(workDir, "ui-ready").isFile();
    }

    private boolean canCycleArtwork() {
        return !closed && showing && ready && receivedFrame && workDir != null &&
            new File(workDir, "ui-ready").isFile() &&
            new File(workDir, "ui-view-cycle").isFile();
    }

    private void refreshConfirm() {
        ui.removeCallbacks(syncConfirm);
        if (!showing || confirm == null || workDir == null) return;
        boolean available = startupConfirmAvailable();
        confirm.setVisibility(available ? View.VISIBLE : View.GONE);
        nextArtwork.setVisibility(canCycleArtwork() ? View.VISIBLE : View.GONE);
        if (available) ui.postDelayed(syncConfirm, 250);
    }

    public boolean isShowing() { return showing; }

    public void toggle() { show(!showing); }

    /**
     * Keeps the same GLSurfaceView, EGL context and native worker in place.
     * Only the ordinary PicoChess content above the surface is hidden/shown.
     */
    public void show(boolean visible) {
        mainThread();
        if (closed || surface == null || showing == visible) return;
        if (surface != null) {
            if (visible) {
                for (int i = 0; i < root.getChildCount(); i++) {
                    View child = root.getChildAt(i);
                    if (child == artworkHost || child == toggle || child == confirm || child == nextArtwork) continue;
                    covered.put(child, child.getVisibility());
                    if (child.getVisibility() == View.VISIBLE) child.setVisibility(View.INVISIBLE);
                }
            } else {
                for (Map.Entry<View, Integer> entry : covered.entrySet()) {
                    if (entry.getKey().getParent() == root)
                        entry.getKey().setVisibility(entry.getValue());
                }
                covered.clear();
            }
            toggle.setVisibility(visible ? View.VISIBLE : View.GONE);
            confirm.setVisibility(View.GONE);
            nextArtwork.setVisibility(View.GONE);
        }
        showing = visible;
        sendArtworkVisibility();
        ui.removeCallbacks(syncConfirm);
        if (visible && surface != null) refreshConfirm();
    }

    private void detachSurface() {
        show(false);
        if (surface == null) return;
        root.removeView(toggle);
        root.removeView(confirm);
        root.removeView(nextArtwork);
        artworkHost.removeView(surface);
        root.removeView(artworkHost);
        artworkHost = null;
        toggle = null;
        nextArtwork = null;
        onNextArtwork = null;
        confirm = null;
        surface = null;
    }

    /** Detaches Android views. The transport must close its native session separately. */
    @Override public void close() {
        mainThread();
        if (closed) return;
        detachSurface();
        closed = true;
        send(RetroWorkerService.STOP,0,0,null);
        if(bound){try{activity.unbindService(connection);}catch(IllegalArgumentException ignored){}}
        bound=false;remote=null;
    }
}
