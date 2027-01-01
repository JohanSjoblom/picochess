package de.molli.picochess.original;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.BluetoothStatusCodes;
import android.bluetooth.le.*;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelUuid;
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
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/** Native Android transport for Millennium ChessLink BLE (ISSC serial service). */
final class MillenniumAndroidBridge {
    private static final String TAG="PicoMillennium";
    static final int REQUEST_BT=408;
    private static final UUID SERVICE = UUID.fromString("49535343-fe7d-4ae5-8fa9-9fafd205e455");
    private static final UUID NOTIFY = UUID.fromString("49535343-1e4d-4bd9-ba61-23c647249616");
    private static final UUID WRITE = UUID.fromString("49535343-8841-43f4-a8d4-ecbe34729bb3");
    private static final UUID CCC = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");
    private static final String[] BT31={Manifest.permission.BLUETOOTH_SCAN,Manifest.permission.BLUETOOTH_CONNECT};
    private static final byte[] POSITION=MillenniumWire.encode("S"), LIGHTS_OFF=MillenniumWire.encode("X");
    private final Activity host;
    private final SharedPreferences prefs;
    private final AtomicFile status;
    private final File lamps;
    private final Handler h=new Handler(Looper.getMainLooper());
    private boolean enabled, active, covered, destroyed, permissions, resumeScan, subscribed, noResponse;
    private BluetoothLeScanner scanner;
    private ScanCallback scan;
    private AlertDialog dialog;
    private BluetoothGatt link;
    private BluetoothGattCharacteristic tx, rx;
    private BluetoothDevice device;
    private MillenniumWire wire;
    private int retries, offset;
    private long epoch, rev, ledRev, lastRx, lastAsk;
    private byte[] frame, desired, sent;
    private int chunk;
    private boolean writing, closing, savedRotation;
    private String mode, detail, fen="", candidateFen="";
    private Runnable settle, retry, timeout;
    private final LinkedHashMap<String,BluetoothDevice> found=new LinkedHashMap<>();
    private final LinkedHashMap<String,String> labels=new LinkedHashMap<>();

    MillenniumAndroidBridge(Activity activity){
        host=activity;
        prefs=activity.getSharedPreferences("millennium-chesslink",Context.MODE_PRIVATE);
        enabled=prefs.getBoolean("enabled",false);
        File dir=new File(activity.getFilesDir(),"millennium-bridge");
        dir.mkdirs();
        lamps=new File(dir,"led.json");
        status=new AtomicFile(new File(dir,"board.json"));
        lamps.delete();
        publish(enabled?"search":"touch",tr("Choose a Millennium board.","Millennium-Brett auswählen."));
    }
    boolean enabled(){return enabled;}
    boolean permissionPending(){return permissions;}
    private String[] required(){
        return Build.VERSION.SDK_INT>=31 ? BT31 : new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
    }
    private boolean allowed(){
        for(String p:required())if(host.checkSelfPermission(p)!=PackageManager.PERMISSION_GRANTED)return false;
        return true;
    }
    private static String tr(String en,String de){return Locale.getDefault().getLanguage().equals("de")?de:en;}

    void enableAndChoose(){
        if(destroyed)return;
        enabled=true;
        prefs.edit().putBoolean("enabled",true).apply();
        cancelRetry(); stopScan(); close();
        if(!allowed()){
            if(!permissions){
                permissions=true;
                host.requestPermissions(required(),REQUEST_BT);
            }
            return;
        }
        beginScan();
    }
    void permissionResult(){
        permissions=false;
        if(!enabled||destroyed)return;
        if(allowed()){
            if(active)beginScan();
            else resumeScan=true;
        }else publish("error",tr("Bluetooth permission is missing.","Bluetooth-Berechtigung fehlt."));
    }
    void foreground(){
        if(destroyed)return;
        boolean entering=!active;
        active=true;covered=false;
        if(!enabled||!entering)return;
        if(resumeScan){resumeScan=false;beginScan();return;}
        if(link!=null||scan!=null||permissions||dialog!=null)return;
        retries=0;
        String address=prefs.getString("address","");
        BluetoothAdapter adapter=adapter();
        try{
            if(allowed() && adapter!=null && adapter.isEnabled() && BluetoothAdapter.checkBluetoothAddress(address)){
                device=adapter.getRemoteDevice(address);
                connect();
                return;
            }
        }catch(RuntimeException ignored){}
        publish("search",tr("Choose a Millennium board.","Millennium-Brett auswählen."));
    }
    void background(boolean keepForOverlay){
        active=false;covered=keepForOverlay;
        cancelRetry();stopScan();
        if(!keepForOverlay){
            disconnect();
            if(enabled)publish("error",tr("Bluetooth paused.","Bluetooth pausiert."));
        }
    }
    void leave(boolean clearAddress){
        if(!enabled)return;
        enabled=false;resumeScan=false;cancelRetry();stopScan();disconnect();
        SharedPreferences.Editor change=prefs.edit().putBoolean("enabled",false);
        if(clearAddress)change.remove("address").remove("rotated");
        change.apply();
        publish("touch","");
    }
    void destroy(){
        destroyed=true; enabled=false; cancelRetry(); stopScan(); close();
        h.removeCallbacksAndMessages(null);
    }
    private BluetoothAdapter adapter(){
        BluetoothManager bm=(BluetoothManager)host.getSystemService(Context.BLUETOOTH_SERVICE);
        return bm==null?null:bm.getAdapter();
    }
    private void beginScan(){
        if(!active||!enabled||destroyed||scan!=null)return;
        try{
            BluetoothAdapter adapter=adapter();
            if(adapter==null||!adapter.isEnabled()||(scanner=adapter.getBluetoothLeScanner())==null){
                publish("error",tr("Turn on Bluetooth before looking for a Millennium board.","Für die Millennium-Suche Bluetooth einschalten."));
                return;
            }
            found.clear(); labels.clear();
            ScanCallback cb=new ScanCallback(){
                @Override public void onScanResult(int type,ScanResult result){h.post(()->add(this,result));}
                @Override public void onBatchScanResults(List<ScanResult> results){
                    h.post(()->{for(ScanResult r:results)add(this,r);});
                }
                @Override public void onScanFailed(int code){h.post(()->{
                    if(scan!=this)return;
                    stopScan();
                    publish("error",tr("Bluetooth scan failed (","Bluetooth-Suche fehlgeschlagen (")+code+").");
                });}
            };
            scan=cb;
            publish("search",tr("Searching for Millennium ChessLink…","Millennium ChessLink wird gesucht …"));
            dialog=new AlertDialog.Builder(host).setTitle("Millennium ChessLink")
                .setMessage(tr("Switch on the board and disconnect it from other apps.",
                               "Brett einschalten und gegebenenfalls aus anderen Apps trennen."))
                .setNegativeButton(android.R.string.cancel,(d,w)->cancelScan())
                .setOnCancelListener(d->cancelScan()).create();
            dialog.show();
            scanner.startScan(Collections.emptyList(),new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(),cb);
            h.postDelayed(()->{if(scan==cb){stopScan();showDevices();}},5000);
        }catch(SecurityException revoked){
            stopScan();
            publish("error",tr("Bluetooth permission unavailable.","Bluetooth-Berechtigung fehlt."));
        }catch(RuntimeException ex){
            stopScan();
            publish("error",tr("Bluetooth scan could not start.","Bluetooth-Suche konnte nicht starten."));
        }
    }
    private void cancelScan(){stopScan();publish("search",tr("Choose a Millennium board.","Millennium-Brett auswählen."));}
    private void add(ScanCallback cb,ScanResult r){
        if(scan!=cb||r==null||r.getDevice()==null)return;
        try{
            ScanRecord record=r.getScanRecord();
            String name=record==null?null:record.getDeviceName();
            if(name==null)name=r.getDevice().getName();
            List<ParcelUuid> ids=record==null?null:record.getServiceUuids();
            String normalized=name==null?"":name.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]","");
            if(!(normalized.startsWith("millenniumchess")||normalized.startsWith("chesslink")||
                normalized.equals("eone")||normalized.equals("millenniumeone")||
                (ids!=null&&ids.contains(new ParcelUuid(SERVICE)))))return;
            String address=r.getDevice().getAddress();
            if(address==null||(found.size()>=24&&!found.containsKey(address)))return;
            found.put(address,r.getDevice());
            String clean=name==null?"":name.replaceAll("[\\p{Cntrl}]"," ").trim();
            labels.put(address,clean.isEmpty()?"Millennium ChessLink":clean.substring(0,Math.min(clean.length(),56)));
        }catch(SecurityException revoked){}catch(RuntimeException ignored){}
    }
    private void showDevices(){
        if(!active||!enabled||destroyed||host.isFinishing())return;
        if(found.isEmpty()){
            publish("error",tr("No Millennium board found. Check Bluetooth and other apps.","Kein Millennium-Brett gefunden. Bluetooth und andere Apps prüfen."));
            return;
        }
        publish("search",tr("Choose a Millennium board.","Millennium-Brett auswählen."));
        List<String> keys=new ArrayList<>(found.keySet()), names=new ArrayList<>();
        for(String key:keys)names.add(labels.get(key)+(keys.size()>1?" · "+key.substring(key.length()-5):""));
        final AlertDialog picker=new AlertDialog.Builder(host)
            .setTitle(tr("Choose a Millennium board","Millennium-Brett auswählen"))
            .setItems(names.toArray(new String[0]),(d,n)->{
                device=found.get(keys.get(n));retries=0;connect();
            }).setNegativeButton(android.R.string.cancel,(d,w)->cancelScan())
            .setOnCancelListener(d->cancelScan()).create();
        dialog=picker;
        picker.setOnDismissListener(d->{if(dialog==picker)dialog=null;});
        picker.show();
    }
    private void stopScan(){
        ScanCallback cb=scan;scan=null;
        if(scanner!=null&&cb!=null)try{scanner.stopScan(cb);}catch(SecurityException revoked){}catch(RuntimeException ignored){}
        scanner=null;
        if(dialog!=null){dialog.dismiss();dialog=null;}
    }
    private void connect(){
        if(!enabled||!active||destroyed||device==null||!allowed())return;
        close();
        try{
            boolean rotated=device.getAddress().equals(prefs.getString("address",""))&&prefs.getBoolean("rotated",false);
            savedRotation=rotated;
            wire=new MillenniumWire(rotated);
            epoch=SystemClock.elapsedRealtimeNanos();
            publish("connect",tr("Connecting to Millennium…","Millennium wird verbunden …"));
            BluetoothGatt fresh=device.connectGatt(host,false,gatt,BluetoothDevice.TRANSPORT_LE);
            if(fresh==null){lost(tr("Bluetooth connection failed.","Bluetooth-Verbindung fehlgeschlagen."));return;}
            link=fresh;
            timeout=()->{if(link==fresh&&!"connected".equals(mode))
                lost(tr("Millennium did not send a board position.","Millennium sendet keine Brettstellung."));};
            h.postDelayed(timeout,14000);
        }catch(SecurityException revoked){lost(tr("Bluetooth permission unavailable.","Bluetooth-Berechtigung fehlt."));}
        catch(RuntimeException e){lost(tr("Bluetooth connection failed.","Bluetooth-Verbindung fehlgeschlagen."));}
    }
    private final BluetoothGattCallback gatt=new BluetoothGattCallback(){
        @Override public void onConnectionStateChange(BluetoothGatt b,int result,int state){
            h.post(()->{
                if(link!=b)return;
                if(result!=BluetoothGatt.GATT_SUCCESS||state==BluetoothProfile.STATE_DISCONNECTED){
                    lost(tr("Millennium Bluetooth disconnected.","Millennium-Bluetooth getrennt."));return;
                }
                if(state==BluetoothProfile.STATE_CONNECTED)try{
                    if(!b.discoverServices())lost(tr("ChessLink service discovery failed.","ChessLink-Dienste nicht lesbar."));
                }catch(SecurityException revoked){lost(tr("Bluetooth permission unavailable.","Bluetooth-Berechtigung fehlt."));}
                catch(RuntimeException e){lost(tr("ChessLink service discovery failed.","ChessLink-Dienste nicht lesbar."));}
            });
        }
        @Override public void onServicesDiscovered(BluetoothGatt b,int code){h.post(()->subscribe(b,code));}
        @Override public void onDescriptorWrite(BluetoothGatt b,BluetoothGattDescriptor d,int code){
            h.post(()->{
                if(link!=b||rx==null||!CCC.equals(d.getUuid())||!NOTIFY.equals(d.getCharacteristic().getUuid()))return;
                if(code!=BluetoothGatt.GATT_SUCCESS){lost(tr("ChessLink refused notifications.","ChessLink verweigert Benachrichtigungen."));return;}
                subscribed=true; lastRx=SystemClock.elapsedRealtime();lastAsk=0;
                h.removeCallbacks(tick); tick.run();
            });
        }
        @Override public void onCharacteristicWrite(BluetoothGatt b,BluetoothGattCharacteristic ch,int code){
            h.post(()->{
                if(link!=b||!WRITE.equals(ch.getUuid())||!writing||noResponse)return;
                if(code==BluetoothGatt.GATT_SUCCESS)wrote(b);
                else lost(tr("ChessLink write failed.","ChessLink-Schreibfehler."));
            });
        }
        @Override public void onCharacteristicChanged(BluetoothGatt b,BluetoothGattCharacteristic ch,byte[] data){receive(b,ch,data);}
        @Override public void onCharacteristicChanged(BluetoothGatt b,BluetoothGattCharacteristic ch){receive(b,ch,ch.getValue());}
    };
    private void subscribe(BluetoothGatt b,int code){
        if(link!=b)return;
        try{
            // The documented data characteristic UUIDs matter more than firmware's service ordering.
            if(code==BluetoothGatt.GATT_SUCCESS)for(BluetoothGattService service:b.getServices()){
                BluetoothGattCharacteristic r=service.getCharacteristic(NOTIFY),t=service.getCharacteristic(WRITE);
                if(r!=null&&t!=null){rx=r;tx=t;break;}
            }
            if(rx==null||tx==null)throw new IllegalStateException();
            int flags=tx.getProperties();
            noResponse=(flags&BluetoothGattCharacteristic.PROPERTY_WRITE)==0;
            if(noResponse&&(flags&BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE)==0)throw new IllegalStateException();
            boolean notify=(rx.getProperties()&BluetoothGattCharacteristic.PROPERTY_NOTIFY)!=0;
            boolean indicate=(rx.getProperties()&BluetoothGattCharacteristic.PROPERTY_INDICATE)!=0;
            BluetoothGattDescriptor d=rx.getDescriptor(CCC);
            if((!notify&&!indicate)||d==null||!b.setCharacteristicNotification(rx,true))throw new IllegalStateException();
            byte[] val=notify?BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE:BluetoothGattDescriptor.ENABLE_INDICATION_VALUE;
            boolean ok;
            if(Build.VERSION.SDK_INT>=33)ok=b.writeDescriptor(d,val)==BluetoothStatusCodes.SUCCESS;
            else{d.setValue(val);ok=b.writeDescriptor(d);}
            if(!ok)throw new IllegalStateException();
        }catch(SecurityException revoked){
            lost(tr("Bluetooth permission unavailable.","Bluetooth-Berechtigung fehlt."));
        }catch(RuntimeException e){
            lost(tr("Device has no compatible ChessLink BLE data service.","Kein kompatibler ChessLink-BLE-Datendienst."));
        }
    }
    private void receive(BluetoothGatt b,BluetoothGattCharacteristic ch,byte[] bytes){
        if(bytes==null||bytes.length>512||!NOTIFY.equals(ch.getUuid()))return;
        byte[] copy=bytes.clone();
        h.post(()->{if(link==b&&wire!=null&&!closing)wire.feed(copy,this::position);});
    }
    private void position(String placement){
        lastRx=SystemClock.elapsedRealtime();
        if(!"connected".equals(mode)||savedRotation!=wire.rotated()){
            savedRotation=wire.rotated();
            try{prefs.edit().putString("address",device.getAddress()).putBoolean("rotated",savedRotation).apply();}
            catch(RuntimeException ignored){}
        }
        if(!placement.equals(candidateFen)){
            candidateFen=placement;
            if(settle!=null)h.removeCallbacks(settle);
            final BluetoothGatt owner=link;
            settle=()->{
                if(link!=owner||closing)return;
                if(!"connected".equals(mode)){retries=0;if(timeout!=null)h.removeCallbacks(timeout);}
                if(!"connected".equals(mode)||!candidateFen.equals(fen)){
                    fen=candidateFen;
                    publish("connected","Millennium ChessLink");
                }
            };
            h.postDelayed(settle,300);
        }
    }
    private final Runnable tick=new Runnable(){@Override public void run(){
        if(link==null||!subscribed||closing||(!active&&!covered))return;
        long now=SystemClock.elapsedRealtime();
        if(now-lastRx>11000){
            lost(tr("Millennium sent no recent board position.","Millennium meldet keine aktuelle Brettstellung."));
            return;
        }
        readLamps();
        if(frame==null){
            if(now-lastAsk>=700){lastAsk=now;queue(POSITION);}
            else if(desired!=null&&!Arrays.equals(desired,sent)){queue(desired);sent=desired;desired=null;}
        }
        h.postDelayed(this,140);
    }};
    private void readLamps(){
        if(!"connected".equals(mode)||!lamps.isFile())return;
        try(FileInputStream in=new FileInputStream(lamps)){
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            byte[] bytes=new byte[384];
            for(int n;(n=in.read(bytes))>0;){if(out.size()+n>1024)return;out.write(bytes,0,n);}
            JSONObject j=new JSONObject(out.toString("UTF-8"));
            long r=j.optLong("revision",0);
            JSONArray sq=j.optJSONArray("squares");
            if(j.optLong("epoch",-1)!=epoch||r<=ledRev||sq==null||sq.length()>8)return;
            String[] fields=new String[sq.length()];
            for(int i=0;i<fields.length;i++){
                fields[i]=sq.getString(i);
                if(!fields[i].matches("[a-h][1-8]"))return;
            }
            desired=MillenniumWire.lamps(fields,wire.rotated());ledRev=r;
        }catch(Exception ignored){}
    }
    private void queue(byte[] data){
        if(link==null||!subscribed||frame!=null)return;
        frame=data;offset=0;writeNext(link);
    }
    private void writeNext(BluetoothGatt owner){
        if(link!=owner||frame==null||writing)return;
        // The ISSC transport is a byte stream. Limit each write to the default ATT payload.
        chunk=Math.min(20,frame.length-offset);
        byte[] part=Arrays.copyOfRange(frame,offset,offset+chunk);
        try{
            int type=noResponse?BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE:BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT;
            boolean ok;
            if(Build.VERSION.SDK_INT>=33)ok=owner.writeCharacteristic(tx,part,type)==BluetoothStatusCodes.SUCCESS;
            else{tx.setWriteType(type);tx.setValue(part);ok=owner.writeCharacteristic(tx);}
            if(!ok)throw new IllegalStateException();
            writing=true;
            final byte[] message=frame;
            final int point=offset;
            h.postDelayed(()->{
                if(link!=owner||!writing||frame!=message||offset!=point)return;
                if(noResponse)wrote(owner);
                else lost(tr("ChessLink did not acknowledge a write.","ChessLink hat einen Schreibbefehl nicht bestätigt."));
            }, noResponse?35:2500);
        }catch(SecurityException revoked){lost(tr("Bluetooth permission unavailable.","Bluetooth-Berechtigung fehlt."));}
        catch(RuntimeException e){lost(tr("ChessLink write failed.","ChessLink-Schreibfehler."));}
    }
    private void wrote(BluetoothGatt owner){
        if(link!=owner||!writing||frame==null)return;
        writing=false;offset+=chunk;
        if(offset<frame.length)writeNext(owner);
        else{frame=null;if(closing){close();if(enabled&&active)foregroundReconnect();}}
    }
    private void foregroundReconnect(){
        if(enabled&&active&&device!=null&&!destroyed)connect();
    }
    private void disconnect(){
        if(link==null||!subscribed||frame!=null){close();return;}
        closing=true;
        BluetoothGatt owner=link;
        queue(LIGHTS_OFF);
        h.postDelayed(()->{if(link==owner&&closing){close();foregroundReconnect();}},450);
    }
    private void cancelRetry(){if(retry!=null){h.removeCallbacks(retry);retry=null;}}
    private void lost(String reason){
        boolean wasClosing=closing;
        close();
        if(wasClosing){foregroundReconnect();return;}
        publish("error",reason);
        if(!active||!enabled||device==null||destroyed||retries>=3||!allowed())return;
        int delay=900<<retries++;
        cancelRetry();
        retry=()->{retry=null;connect();};
        h.postDelayed(retry,delay);
    }
    private void close(){
        h.removeCallbacks(tick);
        if(timeout!=null)h.removeCallbacks(timeout);
        if(settle!=null)h.removeCallbacks(settle);
        timeout=settle=null;
        BluetoothGatt old=link;
        link=null;tx=rx=null;wire=null;frame=desired=sent=null;
        subscribed=writing=closing=false;fen=candidateFen="";lastAsk=lastRx=ledRev=0;
        lamps.delete();
        if(old!=null){
            try{old.disconnect();}catch(SecurityException revoked){}catch(RuntimeException ignored){}
            try{old.close();}catch(SecurityException revoked){}catch(RuntimeException ignored){}
        }
    }
    private void publish(String newMode,String message){
        mode=newMode; detail=message;
        FileOutputStream out=null;
        try{
            rev=Math.max(rev+1,SystemClock.elapsedRealtimeNanos());
            byte[] bytes=new JSONObject().put("revision",rev).put("epoch",epoch).put("enabled",enabled)
                .put("mode",mode).put("detail",detail).put("fen",fen).toString().getBytes(StandardCharsets.UTF_8);
            out=status.startWrite();out.write(bytes);status.finishWrite(out);
        }catch(Exception e){
            if(out!=null)status.failWrite(out);
            Log.w(TAG,"Unable to publish local ChessLink status",e);
        }
    }
}
