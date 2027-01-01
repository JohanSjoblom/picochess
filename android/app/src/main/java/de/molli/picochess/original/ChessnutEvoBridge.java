package de.molli.picochess.original;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.RemoteException;
import android.os.SystemClock;
import android.util.AtomicFile;
import android.util.Log;
import com.chessnutech.chessnutevo.ChessnutServiceChessBoardCallback;
import com.chessnutech.chessnutevo.ChessnutServiceInterface;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicLong;
import org.json.JSONArray;
import org.json.JSONObject;

/** Opt-in local board transport. No Bluetooth, screen capture, network or Vision calls. */
final class ChessnutEvoBridge {
    private static final String TAG="PicoChessnutEvo", NAME="Chessnut Evo";
    private static final String PACKAGE="com.chessnutech.chessnutevo.launcher";
    private static final ComponentName SERVICE=new ComponentName(PACKAGE,
        "com.chessnutech.chessnutevo.chessnutservice.ChessnutService");
    private static final long RETRY_MS=2200, BIND_TIMEOUT_MS=4000, TRANSACTION_TIMEOUT_MS=5000, MOVE_FLASH_MS=500, LIFT_PREVIEW_MS=1900;
    private static final int MAX_LED_BYTES=4096;
    private final Context context;
    private final SharedPreferences preferences;
    private final Handler h=new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final AtomicFile state;
    private final File lights, confirmation, preview;
    private long revision, ledRevision=Long.MIN_VALUE, nextFenPoll, lastConfirmation, flashUntil;
    private boolean engineLed,refreshLed;
    private long activePreview, lastPreview, previewUntil;
    private JSONArray paintedSquares;
    private boolean enabled, active, covered, stopped;
    private boolean readingFen, writingLed;
    // A previous Activity may have been destroyed while a vendor call was
    // blocked. Keep its transaction lane process-wide until completion, so a
    // new Activity cannot race stale callbacks or LED cleanup.
    private static final VendorTransactionGate transactions=new VendorTransactionGate();
    private String fen="", mode="touch", detail="Touch input";
    private Link link;

    ChessnutEvoBridge(Activity activity){
        context=activity.getApplicationContext();
        preferences=context.getSharedPreferences("chessnut-evo",Context.MODE_PRIVATE);
        final File directory=new File(context.getFilesDir(),"chessnut-evo-bridge");
        directory.mkdirs();
        state=new AtomicFile(new File(directory,"board.json"));
        lights=new File(directory,"led.json");
        confirmation=new File(directory,"confirm.json");
        preview=new File(directory,"preview.json");
        confirmation.delete();
        preview.delete();
        lights.delete();  // previous process cannot own the current LED state
        enabled=preferences.getBoolean("enabled",false)&&available(context);
        if(enabled){mode="connect";detail="Waiting for Chessnut Evo";}
        publish();
    }

    static boolean available(Context context){
        PackageManager pm=context.getPackageManager();
        try{
            ServiceInfo si=pm.getServiceInfo(SERVICE,0);
            return si.exported&&si.enabled&&si.applicationInfo.enabled
                &&(si.permission==null||context.checkSelfPermission(si.permission)==PackageManager.PERMISSION_GRANTED)
                &&ChessnutEvoWire.compatible(pm.getPackageInfo(PACKAGE,0).versionName);
        }catch(PackageManager.NameNotFoundException|RuntimeException ignored){return false;}
    }

    boolean available(){return available(context);}
    boolean enabled(){return enabled;}

    private static String colorKey(int type){return "led-rgb-"+type;}

    int colorPreference(int type){
        try{
            int rgb=preferences.getInt(colorKey(type), ChessnutEvoWire.defaultColor(type));
            return rgb>=0&&rgb<=0xFFFFFF?rgb:ChessnutEvoWire.defaultColor(type);
        }catch(ClassCastException ignored){return ChessnutEvoWire.defaultColor(type);}
    }

    int brightnessPreference(){
        try{
            return ChessnutEvoWire.limitBrightness(preferences.getInt("led-brightness",
                ChessnutEvoWire.DEFAULT_BRIGHTNESS));
        }catch(ClassCastException ignored){return ChessnutEvoWire.DEFAULT_BRIGHTNESS;}
    }

    void setColorPreferences(int[] colors,int brightness){
        SharedPreferences.Editor edit=preferences.edit()
            .putInt("led-brightness",ChessnutEvoWire.limitBrightness(brightness));
        for(int i=0;i<3;i++)if(colors[i]>=0&&colors[i]<=0xFFFFFF)edit.putInt(colorKey(i),colors[i]);
        edit.apply();
        refreshLed=true;
    }

    boolean enable(){
        if(stopped||!available())return false;
        if(!enabled){
            enabled=true;
            preferences.edit().putBoolean("enabled",true).apply();
            setState("connect","Waiting for Chessnut Evo","");
        }
        scheduleBind(0);
        return true;
    }

    void leave(){
        if(!enabled)return;
        enabled=false;
        preferences.edit().putBoolean("enabled",false).apply();
        h.removeCallbacks(bind);
        detach();
        setState("touch","Touch input","");
    }

    void foreground(){
        if(stopped)return;
        active=true;covered=false;
        if(enabled)scheduleBind(0);
    }

    void background(){background(false);}
    void background(boolean keepSession){
        active=false;covered=keepSession&&link!=null&&link.api!=null;
        h.removeCallbacks(bind);
        if(covered)return;
        detach();
        if(enabled&&!transactions.timedOut())setState("connect","Waiting for Chessnut Evo","");
    }

    void destroy(){
        if(stopped)return;
        background();
        stopped=true;
        io.shutdown();
    }

    private boolean wantsBoard(){return (active||covered)&&enabled&&!stopped;}
    private final Runnable bind=()->openLink();

    private void scheduleBind(long delay){
        h.removeCallbacks(bind);
        if(active&&wantsBoard()&&link==null)
            h.postDelayed(bind,transactions.busy()?Math.max(delay,RETRY_MS):delay);
    }

    private void openLink(){
        if(!wantsBoard()||link!=null)return;
        if(transactions.busy()||transactions.timedOut()){
            scheduleBind(RETRY_MS);
            return;
        }
        if(!available()){
            setState("error","Chessnut Evo service unavailable","");
            scheduleBind(RETRY_MS);
            return;
        }
        final Link candidate=new Link();
        link=candidate;
        setState("connect","Connecting to Chessnut Evo","");
        try{candidate.bound=context.bindService(new Intent().setComponent(SERVICE),candidate,Context.BIND_AUTO_CREATE);}
        catch(SecurityException ignored){candidate.bound=false;}
        if(!candidate.bound){lost(candidate);return;}
        h.postDelayed(()->{if(link==candidate&&candidate.api==null)lost(candidate);},BIND_TIMEOUT_MS);
    }

    private void vendorCall(Link owner,Runnable call){
        final long serial=transactions.begin();
        h.postDelayed(()->{
            if(!transactions.timeout(serial))return;
            if(link==owner)detach();
            else unbind(owner);
            if(enabled&&!stopped)setState("error","Chessnut Evo service did not respond; waiting for recovery or app restart","");
            scheduleBind(RETRY_MS);
        },TRANSACTION_TIMEOUT_MS);
        io.execute(()->{
            try{call.run();}
            finally{
                if(owner.cancelled)cleanupVendor(owner);
                h.post(()->{
                boolean recovered=transactions.timedOut();
                if(!transactions.finish(serial))return;
                if(recovered){
                    if(enabled&&!stopped)setState("connect","Chessnut Evo service recovered; reconnecting","");
                }
                if(link==null)scheduleBind(RETRY_MS);
            });}
        });
    }

    private void cleanupVendor(Link owner){
        ChessnutServiceInterface api=owner.api;
        if(api==null)return;
        try{if(owner.registered)api.unregisterChessBoardCallback(owner.callback);}
        catch(RemoteException|RuntimeException ignored){}
        finally{owner.registered=false;}
        try{if(owner.wroteLed)api.setLed(null,null,null,null);}
        catch(RemoteException|RuntimeException ignored){}
        finally{owner.wroteLed=false;}
    }

    private void lost(Link candidate){
        if(link!=candidate||stopped)return;
        detach();
        if(enabled)setState("error","Chessnut Evo disconnected; retrying","");
        scheduleBind(RETRY_MS);
    }

    private void detach(){
        h.removeCallbacks(tick);
        Link old=link;
        link=null;
        lights.delete();
        confirmation.delete();
        preview.delete();
        engineLed=false;
        refreshLed=false;
        activePreview=lastPreview=previewUntil=0;
        paintedSquares=null;
        lastConfirmation=0;
        flashUntil=0;
        ledRevision=Long.MIN_VALUE;
        readingFen=false;
        writingLed=false;
        if(old==null)return;
        old.cancelled=true;
        final ChessnutServiceInterface api=old.api;
        if(api!=null&&!transactions.busy()&&!transactions.timedOut())vendorCall(old,()->{
            cleanupVendor(old);
            h.post(()->unbind(old));
        });
        else unbind(old);
    }

    private void unbind(Link old){
        if(old.bound){
            try{context.unbindService(old);}catch(IllegalArgumentException ignored){}
            old.bound=false;
        }
    }

    private final class Link implements ServiceConnection {
        boolean bound;
        volatile boolean cancelled,registered,wroteLed;
        ChessnutServiceInterface api;
        final long id=ThreadLocalRandom.current().nextLong(1,Long.MAX_VALUE);
        final AtomicLong callbacks=new AtomicLong();
        final ChessnutServiceChessBoardCallback callback=new ChessnutServiceChessBoardCallback.Stub(){
            @Override public void onFenChanged(String value){
                callbacks.incrementAndGet();
                h.post(()->accept(Link.this,value));
            }
        };

        @Override public void onServiceConnected(ComponentName name,IBinder service){
            if(link!=this||!wantsBoard())return;
            api=ChessnutServiceInterface.Stub.asInterface(service);
            if(api==null){lost(this);return;}
            final ChessnutServiceInterface remote=api;
            nextFenPoll=SystemClock.elapsedRealtime()+1000;
            readingFen=true;
            vendorCall(this,()->{
                try{
                    if(cancelled)return;
                    remote.registerChessBoardCallback(callback);
                    registered=true;
                    final long seen=callbacks.get();
                    final String initial=remote.getFen();
                    h.post(()->finishRead(this,seen,initial));
                }catch(RemoteException|RuntimeException e){h.post(()->lost(this));}
            });
            h.removeCallbacks(tick);
            h.post(tick);
        }
        @Override public void onServiceDisconnected(ComponentName name){lost(this);}
        @Override public void onBindingDied(ComponentName name){lost(this);}
        @Override public void onNullBinding(ComponentName name){lost(this);}
    }

    private void finishRead(Link from,long seen,String initial){
        if(link!=from)return;
        readingFen=false;
        if(seen==from.callbacks.get())accept(from,initial);
    }

    private void accept(Link from,String value){
        if(link!=from||!wantsBoard()||!ChessnutEvoWire.validPlacement(value))return;
        setState("connected","Chessnut Evo connected",value);
    }

    private final Runnable tick=new Runnable(){
        @Override public void run(){
            final Link current=link;
            if(!wantsBoard()||current==null||current.api==null)return;
            if(!transactions.busy()&&!readingFen&&SystemClock.elapsedRealtime()>=nextFenPoll){
                readingFen=true;
                nextFenPoll=SystemClock.elapsedRealtime()+1000;
                final long seen=current.callbacks.get();
                vendorCall(current,()->{
                    try{
                        if(current.cancelled)return;
                        final String initial=current.api.getFen();
                        h.post(()->finishRead(current,seen,initial));
                    }catch(RemoteException|RuntimeException e){h.post(()->lost(current));}
                });
            }
            if("connected".equals(mode)&&!writingLed&&!transactions.busy())updateLed(current);
            h.postDelayed(this,140);
        }
    };

    private JSONObject readMailbox(File file){
        if(!file.isFile())return null;
        try(FileInputStream in=new FileInputStream(file)){
            ByteArrayOutputStream content=new ByteArrayOutputStream();
            byte[] buffer=new byte[512];
            for(int n;(n=in.read(buffer))>0;){
                if(content.size()+n>MAX_LED_BYTES)return null;
                content.write(buffer,0,n);
            }
            return new JSONObject(content.toString("UTF-8"));
        }catch(Exception ignored){return null;}
    }

    private void updateLed(Link current){
        // Original engine/setup LEDs always win, including on the expiration tick.
        JSONObject command=readMailbox(lights);
        if(command!=null){
            long seen=command.optLong("revision",Long.MIN_VALUE);
            JSONArray squares=command.optJSONArray("squares");
            if(seen>ledRevision&&squares!=null&&squares.length()<=64){
                ledRevision=seen;
                if(squares.length()!=0){
                    if(writeLed(current,squares)){
                        engineLed=true;
                        flashUntil=activePreview=0;
                    }
                    // A confirmation queued with the response is obsolete.
                    lastConfirmation=lastPreview=revision;
                    return;
                }
                if(engineLed){
                    engineLed=false;
                    lastConfirmation=lastPreview=revision;
                    writeLed(current,new JSONArray());
                    return;
                }
                // A redundant core clear must not cut off the brief own-move flash.
            }
        }
        JSONObject own=readMailbox(confirmation);
        if(own!=null){
            long boardRev=own.optLong("boardRevision",0);
            JSONArray squares=own.optJSONArray("squares");
            if(boardRev>lastConfirmation&&own.optLong("link",0)==current.id){
                lastConfirmation=boardRev;
                if(!engineLed&&boardRev==revision&&squares!=null&&squares.length()==2
                    &&writeLed(current,squares)){
                    flashUntil=SystemClock.elapsedRealtime()+MOVE_FLASH_MS;
                    activePreview=0;
                    lastPreview=revision;
                    return;
                }
            }
        }
        long now=SystemClock.elapsedRealtime();
        if(!engineLed&&flashUntil==0){
            if(activePreview!=0&&(activePreview!=revision||now>=previewUntil)){
                activePreview=0;
                writeLed(current,new JSONArray());
                return;
            }
            JSONObject lift=readMailbox(preview);
            if(lift!=null&&lift.optLong("link",0)==current.id){
                long rev=lift.optLong("boardRevision",0);
                if(rev==revision&&rev>lastPreview){
                    lastPreview=rev;
                    JSONArray square=new JSONArray().put(lift.optString("square",""));
                    if(writeLed(current,square)){
                        activePreview=rev;
                        previewUntil=now+LIFT_PREVIEW_MS;
                        return;
                    }
                }
            }
        }
        if(!engineLed&&flashUntil!=0&&SystemClock.elapsedRealtime()>=flashUntil){
            flashUntil=0;
            writeLed(current,new JSONArray());
        }else if(refreshLed&&paintedSquares!=null){
            writeLed(current,paintedSquares);
        }
    }

    private boolean writeLed(Link current,JSONArray squares){
        final boolean[] on=new boolean[64];
        final byte[] red=new byte[64], green=new byte[64], blue=new byte[64];
        int brightness=brightnessPreference();
        int[] pieces=ChessnutEvoWire.placements(fen);
        int[] colors={colorPreference(0),colorPreference(1),colorPreference(2)};
        for(int i=0;i<squares.length();i++){
            int square=ChessnutEvoWire.squareIndex(squares.optString(i,""));
            if(square<0)return false;
            on[square]=true;
            int color=ChessnutEvoWire.dim(ChessnutEvoWire.ledColor(pieces,square,colors),brightness);
            red[square]=(byte)(color>>16);
            green[square]=(byte)(color>>8);
            blue[square]=(byte)color;
        }
        final boolean clear=squares.length()==0||brightness==0;
        paintedSquares=squares;
        refreshLed=false;
        if(clear&&!current.wroteLed)return true;
        writingLed=true;
        vendorCall(current,()->{
            try{
                if(current.cancelled)return;
                current.api.setLed(clear?null:on,clear?null:red,clear?null:green,clear?null:blue);
                current.wroteLed=!clear;
                h.post(()->{if(link==current)writingLed=false;});
            }catch(RemoteException|RuntimeException e){h.post(()->lost(current));}
        });
        return true;
    }

    private void setState(String next,String note,String p){
        if(mode.equals(next)&&detail.equals(note)&&fen.equals(p))return;
        mode=next;detail=note;fen=p;
        publish();
    }

    private void publish(){
        FileOutputStream out=null;
        try{
            revision=Math.max(revision+1,SystemClock.elapsedRealtime()*1000L);
            byte[] bytes=new JSONObject().put("revision",revision).put("enabled",enabled)
                .put("device",NAME).put("link",link==null?0:link.id).put("mode",mode).put("detail",detail).put("fen",fen)
                .toString().getBytes(StandardCharsets.UTF_8);
            out=state.startWrite();
            out.write(bytes);
            state.finishWrite(out);
            Log.i(TAG,detail);
        }catch(Exception e){
            if(out!=null)state.failWrite(out);
            Log.w(TAG,"Unable to publish EVO board state",e);
        }
    }
}
