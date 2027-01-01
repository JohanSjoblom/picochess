package de.molli.picochess.original;

import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.AtomicFile;
import android.util.Log;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Locale;
import java.util.regex.Pattern;

/** Only the Activity owns Bluetooth; the original Python core uses these two private atomic snapshots. */
final class ChessnutAndroidBridge implements ChessnutBle.Listener {
    private static final String TAG="PicoChessnut";
    private static final Pattern MAC=Pattern.compile("(?i)[0-9a-f]{2}(:[0-9a-f]{2}){5}");
    private final Activity host;
    private final SharedPreferences prefs;
    private final File directory, commands, preview, confirm;
    private final AtomicFile snapshot, rawSnapshot;
    private final Handler h=new Handler(Looper.getMainLooper());
    private final ChessnutBle ble;
    private boolean enabled, active, covered, destroyed, resumeAfterClose;
    private long revision, link, rawRevision, positionRevision, ledDispatch;
    private String rawFen="";
    private ChessnutGoLeds goLeds;
    private String mode, detail, fen="", device="";
    private int battery=-1;
    private boolean adapterRegistered, recoveringRadio;
    private final BroadcastReceiver adapterReceiver=new BroadcastReceiver(){
        @Override public void onReceive(Context context,Intent intent){
            if(destroyed||!enabled||!active||!BluetoothAdapter.ACTION_STATE_CHANGED.equals(intent.getAction()))return;
            int state=intent.getIntExtra(BluetoothAdapter.EXTRA_STATE,BluetoothAdapter.ERROR);
            if(ble.adapterState()!=state)return;
            if(state==BluetoothAdapter.STATE_OFF||state==BluetoothAdapter.STATE_TURNING_OFF){
                resumeAfterClose=false;
                ble.adapterUnavailable();
                reportRadioOff();
            }else if(state==BluetoothAdapter.STATE_ON&&!"connected".equals(mode)){
                recoveringRadio=true;
                reconnectRemembered();
            }
        }
    };
    private final Runnable lampPoll=new Runnable(){@Override public void run(){
        if(destroyed||!enabled||(!active&&!covered))return;
        if("connected".equals(mode))readLamp();
        h.postDelayed(this,90);
    }};

    ChessnutAndroidBridge(Activity activity){
        host=activity;
        prefs=activity.getSharedPreferences("chessnut-go",Activity.MODE_PRIVATE);
        enabled=prefs.getBoolean("enabled",false);
        directory=new File(activity.getFilesDir(),"chessnut-bridge");
        directory.mkdirs();
        snapshot=new AtomicFile(new File(directory,"board.json"));
        commands=new File(directory,"led.json");
        preview=new File(directory,"preview.json");
        confirm=new File(directory,"confirm.json");
        rawSnapshot=new AtomicFile(new File(directory,"raw.json"));
        // New Activity means no live GATT, even if an old process left a snapshot.
        // Old LEDs are never applied to a newly launched link.
        discardLamp();
        mode=enabled?"connect":"touch";
        detail=enabled?"Chessnut: warte auf Verbindung":"Eingabe am Bildschirm";
        ble=new ChessnutBle(activity,this);
        try{
            IntentFilter states=new IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED);
            // Bluetooth events originate in the privileged Bluetooth app, not
            // necessarily the system UID. Validate actual adapter state above.
            if(Build.VERSION.SDK_INT>=33)host.registerReceiver(adapterReceiver,states,Context.RECEIVER_EXPORTED);
            else host.registerReceiver(adapterReceiver,states);
            adapterRegistered=true;
        }catch(RuntimeException e){Log.w(TAG,"Could not observe Bluetooth adapter changes",e);}
        publish();
    }

    boolean enabled(){return enabled;}
    boolean permissionPending(){return ble.isPermissionPending();}
    void permissionResult(){ble.permissionResult();}

    boolean chooseChessnut(){
        boolean changed=!enabled;
        if(changed){
            enabled=true;
            prefs.edit().putBoolean("enabled",true).apply();
            mode="search";detail="Chessnut-Brett wählen";device="";fen="";
            discardLamp();publish();
        }
        ble.menu();
        lampStart();
        return changed;
    }

    boolean chooseTouch(){return leave(true);}
    boolean leaveForOtherBoard(){return leave(false);}
    private boolean leave(boolean clearAddress){
        if(!enabled)return false;
        enabled=false;resumeAfterClose=false;recoveringRadio=false;
        SharedPreferences.Editor change=prefs.edit().putBoolean("enabled",false);
        if(clearAddress)change.remove("address").remove("label");
        change.apply();
        mode="touch";detail="Eingabe am Bildschirm";device="";fen="";
        discardLamp();publish();
        ble.touch();
        lampStart();
        return true;
    }

    void foreground(){
        if(destroyed)return;
        boolean entering=!active;
        active=true;covered=false;
        ble.setForeground(true);
        if(enabled&&!"connected".equals(mode)&&(entering||"error".equals(mode))){
            if(ble.isDisconnecting()){
                resumeAfterClose=true;
                mode="connect";detail="Bluetooth wird wieder aufgenommen";fen="";device="";
                publish();
            }else reconnectRemembered();
        }
        lampStart();
    }

    private void reportRadioOff(){
        recoveringRadio=true;
        if(!"error".equals(mode)||!"Bluetooth ist ausgeschaltet".equals(detail))
            state("error","Bluetooth ist ausgeschaltet");
    }

    private boolean reconnectRemembered(){
        int adapter=ble.adapterState();
        if(adapter==BluetoothAdapter.STATE_OFF||adapter==BluetoothAdapter.STATE_TURNING_OFF){
            ble.adapterUnavailable();
            reportRadioOff();
            return false;
        }
        // The permission picker or foreground transition can overlap STATE_ON.
        // Leave an already active connection, scan or pending retry alone.
        if(ble.hasConnectionWork())return true;
        String address=prefs.getString("address","");
        String label=prefs.getString("label","Chessnut Go");
        if(MAC.matcher(address).matches()&&ble.reconnectSaved(address,label))return true;
        if(!"search".equals(mode)){
            state("error",!ble.hasPermissions()?"Bluetooth-Berechtigung fehlt":
                "Chessnut nicht verbunden. Bitte Brett verbinden.");
        }
        return false;
    }

    void background(boolean retroHandoff){
        if(destroyed)return;
        active=false;covered=retroHandoff;resumeAfterClose=false;
        ble.setForeground(false);
        if(!retroHandoff){
            ble.suspend();
            if(enabled){
                mode="error";detail="Bluetooth pausiert";fen="";device="";publish();
            }
        }
        lampStart();
    }

    void destroy(){
        if(destroyed)return;
        destroyed=true;
        if(adapterRegistered){host.unregisterReceiver(adapterReceiver);adapterRegistered=false;}
        h.removeCallbacksAndMessages(null);ble.destroy();
    }

    private void lampStart(){
        h.removeCallbacks(lampPoll);
        if(!destroyed&&enabled&&(active||covered))h.post(lampPoll);
    }

    private void discardLamp(){
        commands.delete();preview.delete();confirm.delete();rawSnapshot.delete();
        goLeds=null;link=rawRevision=positionRevision=0;rawFen="";
    }

    @Override public void state(String value,String text){
        if(!enabled||destroyed)return;
        if("touch".equals(value)&&resumeAfterClose&&active){
            resumeAfterClose=false;
            reconnectRemembered();
            return;
        }
        boolean connected="connected".equals(value);
        if(!connected){
            if(goLeds!=null)discardLamp();
            fen="";
        }
        if("touch".equals(value)){
            value="error";
            text=active?"Chessnut nicht verbunden. Bitte Brett verbinden.":"Bluetooth pausiert";
        }
        mode=value;
        detail=sanitize(text,160);
        String label=sanitize(ble.boardName(),80);
        if(connected){
            recoveringRadio=false;
            device=label;
            String addr=ble.rememberedAddress();
            if(MAC.matcher(addr).matches())prefs.edit().putString("address",addr.toUpperCase(Locale.ROOT))
                .putString("label",label).apply();
            discardLamp();
            link=Math.max(1,SystemClock.elapsedRealtimeNanos());
            goLeds=new ChessnutGoLeds(link);
        } else if(!label.isEmpty())device=label;
        else if("error".equals(value)||"search".equals(value))device="";
        publish();
    }

    @Override public void position(String placement){
        if(destroyed||!enabled||!"connected".equals(mode)||!validPlacement(placement)||placement.equals(fen))return;
        fen=placement;
        positionRevision++;
        publish();
    }

    @Override public void rawPosition(String placement){
        if(destroyed||!enabled||(!active&&!covered)||goLeds==null||!validPlacement(placement)||placement.equals(rawFen))return;
        rawFen=placement;
        rawRevision++;
        FileOutputStream out=null;
        try{
            byte[] data=new JSONObject().put("link",link).put("revision",rawRevision)
                .put("fen",rawFen).toString().getBytes(StandardCharsets.UTF_8);
            out=rawSnapshot.startWrite();
            out.write(data);
            rawSnapshot.finishWrite(out);
        }catch(Exception e){
            if(out!=null)rawSnapshot.failWrite(out);
        }
        // Clear an old lift immediately on any new physical placement. The
        // new preview follows in the ordinary LED poll after the core checks it.
        readLamp();
    }

    @Override public void battery(int percent){
        if(!destroyed&&enabled&&"connected".equals(mode)&&percent!=battery){
            battery=percent;publish();
        }
    }

    private void publish(){
        if(!"connected".equals(mode))battery=-1;
        FileOutputStream out=null;
        try{
            revision=Math.max(revision+1,SystemClock.elapsedRealtime()*1000L);
            JSONObject data=new JSONObject().put("revision",revision).put("enabled",enabled).put("mode",mode)
                .put("detail",detail).put("device",device).put("fen",fen).put("battery",battery)
                .put("link",link).put("positionRevision",positionRevision);
            if("error".equals(mode)&&"Bluetooth ist ausgeschaltet".equals(detail))data.put("notice","bluetooth-off");
            else if("connect".equals(mode)&&(recoveringRadio||ble.isRetrying()))data.put("notice","retrying");
            out=snapshot.startWrite();
            out.write(data.toString().getBytes(StandardCharsets.UTF_8));
            snapshot.finishWrite(out);
            Log.i(TAG,mode+" · "+detail+(fen.isEmpty()?"":" · Stellung empfangen"));
        }catch(Exception e){
            if(out!=null)snapshot.failWrite(out);
            Log.w(TAG,"Brettstatus konnte nicht gespeichert werden",e);
        }
    }

    private static ChessnutGoLeds.Command readLamp(File file,String revisionKey,int limit){
        if(!file.isFile())return null;
        try(FileInputStream in=new FileInputStream(file)){
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            byte[] bytes=new byte[512];
            for(int n;(n=in.read(bytes))>0;){
                if(out.size()+n>4096)return null;
                out.write(bytes,0,n);
            }
            JSONObject j=new JSONObject(out.toString("UTF-8"));
            long r=j.optLong(revisionKey,0);
            long id=j.optLong("link",0);
            JSONArray items=j.optJSONArray("squares");
            if(r<=0||id<=0||items==null||items.length()>limit)return null;
            ArrayList<String> legal=new ArrayList<>(items.length());
            for(int i=0;i<items.length();i++){
                String square=items.optString(i,"");
                if(!square.matches("[a-h][1-8]"))return null;
                legal.add(square);
            }
            return new ChessnutGoLeds.Command(id,r,android.text.TextUtils.join(",",legal));
        }catch(Exception ignored){return null;/* no complete new instruction yet */}
    }

    private void readLamp(){
        if(goLeds==null)return;
        ChessnutGoLeds.Paint paint=goLeds.tick(SystemClock.elapsedRealtime(),rawRevision,positionRevision,
            !fen.isEmpty()&&fen.equals(rawFen),readLamp(commands,"revision",8),
            active?readLamp(confirm,"boardRevision",1):null,active?readLamp(preview,"boardRevision",1):null);
        if(paint!=null){
            byte[] payload=ChessnutWire.lights(paint.squares);
            if(payload!=null){
                // One entry per changed mask, useful for a cable-free hardware
                // acceptance check. No identity/address/FEN is logged here.
                Log.d("PicoChessnutLed",paint.owner+" "+paint.squares);
                ble.led(++ledDispatch,payload);
            }
        }
    }

    private static String sanitize(String s,int max){
        if(s==null)return "";
        String value=s.replaceAll("[\\p{Cntrl}]"," ").trim();
        return value.length()<=max?value:value.substring(0,max);
    }

    static boolean validPlacement(String p){
        if(p==null||p.length()<15||p.length()>71)return false;
        String[] ranks=p.split("/",-1);
        if(ranks.length!=8)return false;
        for(String rank:ranks){
            int squares=0;
            for(int i=0;i<rank.length();i++){
                char c=rank.charAt(i);
                if(c>='1'&&c<='8')squares+=c-'0';
                else if("prnbqkPRNBQK".indexOf(c)>=0)squares++;
                else return false;
            }
            if(squares!=8)return false;
        }
        return true;
    }
}
