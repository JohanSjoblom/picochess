package de.molli.picochess.original;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.*;
import android.bluetooth.le.*;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.LocationManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelUuid;
import java.util.*;

final class ChessnutBle {
    private static UUID uuid(String n){return UUID.fromString("1b7e"+n+"-2877-41c3-b46e-cf057c562023");}
    private static final UUID RX_SERVICE=uuid("8261"), RX=uuid("8262"), TX_SERVICE=uuid("8271"), TX=uuid("8272"), RESPONSE=uuid("8273");
    private static final UUID CCC=UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");
    static final int REQUEST=406;
    private static final long GATT_OPEN_MS=16000, GATT_WRITE_MS=3000;
    interface Listener {
        void state(String mode,String detail);
        void position(String fen);
        void rawPosition(String fen);
        void battery(int percent);
    }
    private final Activity host;
    private final Listener listener;
    private final Handler h=new Handler(Looper.getMainLooper());
    private final ChessnutRetry retry=new ChessnutRetry(new ChessnutRetry.Queue(){
        @Override public void post(Runnable work,long delay){h.postDelayed(work,delay);}
        @Override public void remove(Runnable work){h.removeCallbacks(work);}
    });
    private BluetoothLeScanner scanner;
    private ScanCallback scan;
    private AlertDialog dialog;
    private boolean dead, foreground, discovered, online, writeBusy, disconnecting, scanAfterPermission;
    private boolean permissionPending;
    private BluetoothDevice selected;
    private boolean rememberedTarget;
    private String phase="";
    private Runnable stable, writeDeadline, ledRetry;
    private byte[] inFlight;
    private BluetoothGatt gatt;
    private BluetoothGattCharacteristic tx, rx, response;
    private ChessnutWire wire, responseWire;
    private boolean realtimeStarted;
    private final LinkedHashMap<String,BluetoothDevice> found=new LinkedHashMap<>();
    private final LinkedHashMap<String,String> names=new LinkedHashMap<>();
    private String latest="", sent="", deviceLabel="";
    private Runnable settle, timeout;
    private byte[] nextLed, lastLed;
    private Runnable batteryPoll;
    private long lampSeq;
    ChessnutBle(Activity host, Listener listener){this.host=host;this.listener=listener;}
    private String[] permissions(){
        if(Build.VERSION.SDK_INT>=31)return new String[]{Manifest.permission.BLUETOOTH_SCAN,Manifest.permission.BLUETOOTH_CONNECT};
        return new String[]{Manifest.permission.ACCESS_FINE_LOCATION};
    }
    private boolean allowed(){for(String p:permissions())if(host.checkSelfPermission(p)!=PackageManager.PERMISSION_GRANTED)return false;return true;}
    void menu(){
        if(dead||!foreground||permissionPending||scan!=null||dialog!=null)return;
        if(gatt!=null || retry.pending() || selected!=null){
            AlertDialog menu=new AlertDialog.Builder(host).setTitle("Chessnut Go")
                .setMessage(online?"Verbunden mit "+deviceLabel:"Verbindung wird aufgebaut.")
                .setPositiveButton("Neu suchen",(d,i)->{
                    forget();stopScan();closeGatt();start();
                }).setNegativeButton("Schließen",null).create();
            dialog=menu;
            menu.setOnDismissListener(d->{if(dialog==menu)dialog=null;});
            menu.show();
        }else start();
    }
    boolean isPermissionPending(){return permissionPending;}
    boolean isDisconnecting(){return disconnecting;}
    boolean isRetrying(){return !online&&selected!=null&&retry.retrying();}
    boolean hasPermissions(){return allowed();}
    String rememberedAddress(){
        try{return online&&selected!=null?selected.getAddress():"";}
        catch(SecurityException e){return "";}
    }
    String boardName(){return selected!=null?deviceLabel:"";}
    // Reading the adapter also verifies a received system broadcast; Android 12+
    // still requires Nearby Devices permission before we may inspect its state.
    int adapterState(){
        try{
            BluetoothManager manager=(BluetoothManager)host.getSystemService(Context.BLUETOOTH_SERVICE);
            BluetoothAdapter adapter=manager==null?null:manager.getAdapter();
            return adapter==null?BluetoothAdapter.ERROR:adapter.getState();
        }catch(RuntimeException ignored){return BluetoothAdapter.ERROR;}
    }
    boolean hasConnectionWork(){return selected!=null||gatt!=null||retry.pending()||scan!=null||dialog!=null||permissionPending;}
    void adapterUnavailable(){
        forget();
        stopScan();
        closeGatt();
    }
    boolean reconnectSaved(String address,String label){
        if(dead||!foreground||gatt!=null||retry.pending()||selected!=null||!allowed()||
                !BluetoothAdapter.checkBluetoothAddress(address))return false;
        try{
            BluetoothManager bm=(BluetoothManager)host.getSystemService(Context.BLUETOOTH_SERVICE);
            BluetoothAdapter adapter=bm==null?null:bm.getAdapter();
            if(adapter==null||!adapter.isEnabled())return false;
            BluetoothDevice device=adapter.getRemoteDevice(address);
            if(device==null)return false;
            connect(device,label==null||label.trim().isEmpty()?"Chessnut Go":label,true);
            return true;
        }catch(RuntimeException ignored){return false;}
    }
    void suspend(){
        foreground=false;
        stopScan();
        disconnectClean();
    }
    private void start(){
        if(dead)return;
        if(!allowed()){
            if(!permissionPending){
                permissionPending=true;
                host.requestPermissions(permissions(),REQUEST);
            }
            return;
        }
        if(foreground)doScan();
    }
    void permissionResult(){
        permissionPending=false;
        if(dead)return;
        if(allowed()){
            if(foreground)doScan();
            else scanAfterPermission=true;
        }else listener.state("error","Bluetooth-Berechtigung fehlt");
    }
    void setForeground(boolean value){
        foreground=value;
        if(dead)return;
        if(!value){
            if(scan!=null || (dialog!=null && gatt==null && selected==null)){
                stopScan();
                listener.state("touch","Bildschirm");
            }
            retry.pause();
            return;
        }
        if(scanAfterPermission){scanAfterPermission=false;doScan();}
        else if(gatt==null&&selected!=null&&!retry.pending())interrupted("Bluetooth-Verbindung wird wieder aufgenommen");
    }
    private void doScan(){
        if(dead||!foreground||scan!=null)return;
        BluetoothManager bm=(BluetoothManager)host.getSystemService(Context.BLUETOOTH_SERVICE);
        if(bm==null || !host.getPackageManager().hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE)){
            listener.state("error","Dieses Gerät meldet kein Bluetooth LE");return;
        }
        try{
            BluetoothAdapter a=bm.getAdapter();
            if(a==null || !a.isEnabled()){
                listener.state("error","Bluetooth ist ausgeschaltet");return;
            }
            if(Build.VERSION.SDK_INT<31){
                LocationManager m=(LocationManager)host.getSystemService(Context.LOCATION_SERVICE);
                if(m!=null && !m.isProviderEnabled(LocationManager.GPS_PROVIDER) && !m.isProviderEnabled(LocationManager.NETWORK_PROVIDER)){
                    listener.state("error","Älteres Android: Standort für die Bluetooth-Suche einschalten");return;
                }
            }
            scanner=a.getBluetoothLeScanner();
            if(scanner==null){listener.state("error","Bluetooth-Suche nicht verfügbar");return;}
            found.clear();names.clear();
            ScanCallback cb=new ScanCallback(){
                @Override public void onScanResult(int type,ScanResult result){h.post(()->add(this,result));}
                @Override public void onBatchScanResults(List<ScanResult> rs){h.post(()->{for(ScanResult r:rs)add(this,r);});}
                @Override public void onScanFailed(int code){h.post(()->{
                    if(scan!=this)return;stopScan();listener.state("error","Bluetooth-Suche fehlgeschlagen ("+code+")");
                });}
            };
            scan=cb;
            listener.state("search","Suche nach Chessnut …");
            dialog=new AlertDialog.Builder(host).setTitle("Chessnut suchen")
                .setMessage("Brett einschalten und gegebenenfalls in einer anderen App trennen.")
                .setNegativeButton("Abbrechen",(d,i)->{stopScan();listener.state("touch","Bildschirm");})
                .setOnCancelListener(d->{stopScan();listener.state("touch","Bildschirm");}).create();
            dialog.show();
            scanner.startScan(Collections.emptyList(),new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(),cb);
            h.postDelayed(()->{if(scan==cb){stopScan();showDevices();}},5000);
        }catch(SecurityException revoked){stopScan();listener.state("error","Bluetooth-Berechtigung fehlt");}
        catch(RuntimeException e){stopScan();listener.state("error","Bluetooth-Suche konnte nicht starten");}
    }
    private void add(ScanCallback owner,ScanResult result){
        if(scan!=owner||result==null||result.getDevice()==null)return;
        ScanRecord r=result.getScanRecord();
        String n=r==null?null:r.getDeviceName();
        List<ParcelUuid> ids=r==null?null:r.getServiceUuids();
        boolean chessnut=ids!=null && (ids.contains(new ParcelUuid(RX_SERVICE))||ids.contains(new ParcelUuid(TX_SERVICE)));
        if(n==null){try{n=result.getDevice().getName();}catch(SecurityException ignored){}}
        if(n!=null){
            String normalized=n.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]","");
            if(normalized.startsWith("chessnutevo")||normalized.startsWith("chessnutmove"))return;
            if(normalized.startsWith("chessnut"))chessnut=true;
        }
        if(!chessnut)return;
        String id;
        try{id=result.getDevice().getAddress();}catch(SecurityException ignored){return;}
        if(id==null||(found.size()>=24&&!found.containsKey(id)))return;
        found.put(id,result.getDevice());
        if(n!=null||!names.containsKey(id))names.put(id,n==null?"Chessnut":n);
    }
    private void stopScan(){
        ScanCallback cb=scan;scan=null;
        if(scanner!=null && cb!=null){try{scanner.stopScan(cb);}catch(SecurityException revoked){}catch(RuntimeException ignored){}}
        if(dialog!=null){dialog.dismiss();dialog=null;}
    }
    private void showDevices(){
        if(dead||!foreground||host.isFinishing())return;
        if(found.isEmpty()){
            listener.state("error","Kein Chessnut gefunden. Brett einschalten und alte Verbindung trennen.");
            return;
        }
        listener.state("search","Chessnut-Brett auswählen.");
        List<String> keys=new ArrayList<>(found.keySet()), labels=new ArrayList<>();
        for(String k:keys)labels.add(names.get(k)+(keys.size()>1?" · "+k.substring(Math.max(0,k.length()-5)):""));
        AlertDialog picker=new AlertDialog.Builder(host).setTitle("Welches Chessnut?")
            .setItems(labels.toArray(new String[0]),(d,i)->{String k=keys.get(i);connect(found.get(k),names.get(k),false);})
            .setNegativeButton("Abbrechen",(d,i)->listener.state("touch","Bildschirm"))
            .setOnCancelListener(d->listener.state("touch","Bildschirm")).create();
        dialog=picker;
        picker.setOnDismissListener(d->{if(dialog==picker)dialog=null;});
        picker.show();
    }
    private void connect(BluetoothDevice d,String name,boolean saved){
        if(dead||!foreground||d==null)return;
        forget();
        selected=d;deviceLabel=name;rememberedTarget=saved;
        connectSelected();
    }
    private void connectSelected(){
        if(dead||!foreground||selected==null)return;
        closeGatt();
        if(!canConnect())return;
        wire=new ChessnutWire();
        responseWire=new ChessnutWire();
        phase="Bluetooth-Verbindung";
        listener.state("connect",(retry.retrying()?"Verbinde erneut mit ":"Verbinde mit ")+deviceLabel+" …");
        try{
            final BluetoothGatt connection=selected.connectGatt(host,false,callback,BluetoothDevice.TRANSPORT_LE);
            if(connection==null){interrupted("Bluetooth konnte nicht verbinden");return;}
            gatt=connection;
            timeout=()->{if(gatt==connection&&!online)interrupted("Zeitlimit bei "+phase);};
            h.postDelayed(timeout,GATT_OPEN_MS);
        }catch(SecurityException revoked){interrupted("Bluetooth-Berechtigung fehlt");}
        catch(RuntimeException ex){interrupted("Bluetooth konnte nicht verbinden");}
    }
    private boolean canConnect(){
        if(!allowed()){
            adapterUnavailable();
            listener.state("error","Bluetooth-Berechtigung fehlt");
            return false;
        }
        int radio=adapterState();
        if(radio!=BluetoothAdapter.STATE_ON){
            adapterUnavailable();
            listener.state("error",radio==BluetoothAdapter.ERROR
                ?"Bluetooth nicht verfügbar":"Bluetooth ist ausgeschaltet");
            return false;
        }
        return true;
    }
    private void interrupted(String why){
        if(disconnecting){finishTouch();return;}
        closeGatt();
        if(dead||selected==null)return;
        // An intentional handoff may keep a live link but never initiates a
        // new connection while PicoChess is covered. Foreground resumes it.
        if(!foreground){
            listener.state("error","Bluetooth pausiert");
            return;
        }
        if(!canConnect())return;
        if(retry.exhausted(rememberedTarget)){
            forget();
            listener.state("error",why+". Brett einschalten und gegebenenfalls aus anderer App trennen.");
            return;
        }
        BluetoothDevice wanted=selected;
        if(retry.enqueue(rememberedTarget,()->{
            if(wanted==selected&&foreground&&!dead)connectSelected();
        }))listener.state("connect",why+" · automatischer Wiederverbindungsversuch");
    }
    private void forget(){
        selected=null;rememberedTarget=false;scanAfterPermission=false;
        retry.reset();
    }
    private void discover(BluetoothGatt b){
        if(gatt!=b||discovered)return;
        discovered=true;phase="Abfrage der Chessnut-Dienste";
        try{if(!b.discoverServices())fail("Chessnut-Dienste konnten nicht gelesen werden");}
        catch(SecurityException revoked){fail("Bluetooth-Berechtigung fehlt");}
        catch(RuntimeException e){fail("Chessnut-Dienste konnten nicht gelesen werden");}
    }
    private final BluetoothGattCallback callback=new BluetoothGattCallback(){
        @Override public void onConnectionStateChange(BluetoothGatt b,int result,int state){
            h.post(()->{
                if(gatt!=b)return;
                if(result!=BluetoothGatt.GATT_SUCCESS||state==BluetoothProfile.STATE_DISCONNECTED){
                    interrupted(online?"Brett getrennt":"Bluetooth-Verbindung fehlgeschlagen ("+result+")");
                }else if(state==BluetoothProfile.STATE_CONNECTED){
                    listener.state("connect","Bluetooth verbunden. Lese Brettstellung …");
                    try{
                        if(!b.requestMtu(64))discover(b);
                        else h.postDelayed(()->discover(b),1700);
                    }catch(SecurityException revoked){interrupted("Bluetooth-Berechtigung fehlt");}
                    catch(RuntimeException e){discover(b);}
                }
            });
        }
        @Override public void onMtuChanged(BluetoothGatt b,int mtu,int status){h.post(()->discover(b));}
        @Override public void onServicesDiscovered(BluetoothGatt b,int status){h.post(()->subscribe(b,status));}
        @Override public void onDescriptorWrite(BluetoothGatt b,BluetoothGattDescriptor d,int status){
            h.post(()->{
                if(gatt!=b||!CCC.equals(d.getUuid())||d.getCharacteristic()==null)return;
                UUID channel=d.getCharacteristic().getUuid();
                if(RESPONSE.equals(channel)){
                    android.util.Log.d("PicoChessnutBattery","Response subscription status: "+status);
                    startRealtime(b);
                    return;
                }
                if(!RX.equals(channel))return;
                if(status!=BluetoothGatt.GATT_SUCCESS){interrupted("Das Brett lehnt Stellungsupdates ab ("+status+")");return;}
                // Newer Chessnut boards deliver command responses on 8273,
                // while the piece positions keep arriving on 8262.
                try{
                    if(response!=null&&enableNotifications(b,response)){
                        h.postDelayed(()->startRealtime(b),1500);
                        return;
                    }
                }catch(RuntimeException ignored){}
                startRealtime(b);
            });
        }
        @Override public void onCharacteristicWrite(BluetoothGatt b,BluetoothGattCharacteristic c,int status){
            h.post(()->{
                if(gatt!=b||!TX.equals(c.getUuid())||!writeBusy||noResponse())return;
                if(status!=BluetoothGatt.GATT_SUCCESS&&inFlight!=ChessnutWire.BATTERY_REQUEST){interrupted("Schreibfehler am Chessnut ("+status+")");return;}
                writeComplete(b);
            });
        }
        @Override public void onCharacteristicChanged(BluetoothGatt b,BluetoothGattCharacteristic c,byte[] value){
            receive(b,c,value);
        }
        @Override public void onCharacteristicChanged(BluetoothGatt b,BluetoothGattCharacteristic c){
            byte[] data=c.getValue();
            if(data!=null)receive(b,c,data);
        }
    };
    private void subscribe(BluetoothGatt b,int status){
        if(gatt!=b)return;
        phase="Anmeldung für Stellungsupdates";
        try{
            BluetoothGattService in=b.getService(RX_SERVICE),out=b.getService(TX_SERVICE);
            if(status!=BluetoothGatt.GATT_SUCCESS||in==null||out==null){fail("Chessnut-GATT-Dienste fehlen");return;}
            rx=in.getCharacteristic(RX);tx=out.getCharacteristic(TX);
            if(rx==null||tx==null||(tx.getProperties()&(BluetoothGattCharacteristic.PROPERTY_WRITE|BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE))==0){
                fail("Chessnut-Brettkanal fehlt");return;
            }
            response=out.getCharacteristic(RESPONSE);
            if(!enableNotifications(b,rx))fail("Stellungsupdates konnten nicht abonniert werden");
        }catch(RuntimeException e){fail("Stellungsupdates konnten nicht abonniert werden");}
    }

    private boolean enableNotifications(BluetoothGatt b,BluetoothGattCharacteristic channel){
        boolean notify=(channel.getProperties()&BluetoothGattCharacteristic.PROPERTY_NOTIFY)!=0;
        boolean indicate=(channel.getProperties()&BluetoothGattCharacteristic.PROPERTY_INDICATE)!=0;
        BluetoothGattDescriptor desc=channel.getDescriptor(CCC);
        try{
            if((!notify&&!indicate)||desc==null||!b.setCharacteristicNotification(channel,true))return false;
            byte[] enable=notify?BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE:BluetoothGattDescriptor.ENABLE_INDICATION_VALUE;
            if(Build.VERSION.SDK_INT>=33)return b.writeDescriptor(desc,enable)==BluetoothStatusCodes.SUCCESS;
            desc.setValue(enable);
            return b.writeDescriptor(desc);
        }catch(SecurityException revoked){return false;}
    }

    private void startRealtime(BluetoothGatt owner){
        if(gatt!=owner||realtimeStarted||disconnecting)return;
        realtimeStarted=true;
        phase="erste Brettstellung";
        realtime(owner,0);
    }

    private void reportBattery(int percent){
        android.util.Log.d("PicoChessnutBattery","Battery response: "+percent+"%");
        listener.battery(percent);
    }

    private void receive(BluetoothGatt b,BluetoothGattCharacteristic ch,byte[] value){
        boolean command=RESPONSE.equals(ch.getUuid());
        if(value==null||(!command&&!RX.equals(ch.getUuid())))return;
        byte[] copy=value.clone();
        h.post(()->{
            if(gatt!=b||disconnecting)return;
            if(command&&responseWire!=null)responseWire.feed(copy,fen->{},this::reportBattery);
            else if(!command&&wire!=null)wire.feed(copy,this::accept,this::reportBattery);
        });
    }
    private void accept(String fen){
        if(gatt==null)return;
        if(!online){
            online=true;
            rememberedTarget=true;
            if(timeout!=null)h.removeCallbacks(timeout);
            BluetoothGatt owner=gatt;
            stable=()->{if(gatt==owner&&online)retry.reset();};
            h.postDelayed(stable,20000);
            scheduleBattery(owner,1500);
            listener.state("connected",deviceLabel);
        }
        if(!fen.equals(latest)){
            latest=fen;
            listener.rawPosition(fen);
            if(settle!=null)h.removeCallbacks(settle);
            settle=()->{if(gatt!=null&&!disconnecting&&!latest.equals(sent)){sent=latest;listener.position(sent);}};
            h.postDelayed(settle,380);
        }
    }
    private void scheduleBattery(BluetoothGatt owner,long delay){
        batteryPoll=()->{
            if(gatt!=owner||!online||disconnecting)return;
            if(writeBusy||nextLed!=null){scheduleBattery(owner,1000);return;}
            boolean queued=write(ChessnutWire.BATTERY_REQUEST);
            android.util.Log.d("PicoChessnutBattery",queued?"Battery request queued":"Battery request not queued");
            scheduleBattery(owner,60000);
        };
        h.postDelayed(batteryPoll,delay);
    }
    private boolean noResponse(){return tx!=null && (tx.getProperties()&BluetoothGattCharacteristic.PROPERTY_WRITE)==0;}
    private boolean write(byte[] command){
        final BluetoothGatt owner=gatt;
        if(owner==null||tx==null||writeBusy)return false;
        try{
            final boolean fast=noResponse();
            int type=fast?BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE:BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT;
            boolean ok;
            if(Build.VERSION.SDK_INT>=33)ok=owner.writeCharacteristic(tx,command,type)==BluetoothStatusCodes.SUCCESS;
            else {tx.setWriteType(type);tx.setValue(command);ok=owner.writeCharacteristic(tx);}
            if(ok){
                writeBusy=true;inFlight=command;
                writeDeadline=()->{
                    if(gatt!=owner||!writeBusy)return;
                    if(fast||inFlight==ChessnutWire.BATTERY_REQUEST)writeComplete(owner);
                    else interrupted("Chessnut hat einen Schreibbefehl nicht bestätigt");
                };
                h.postDelayed(writeDeadline,fast?100:GATT_WRITE_MS);
            }
            return ok;
        }catch(SecurityException revoked){return false;}catch(RuntimeException e){return false;}
    }
    private void writeComplete(BluetoothGatt owner){
        if(gatt!=owner)return;
        if(writeDeadline!=null)h.removeCallbacks(writeDeadline);
        byte[] sentCommand=inFlight;
        writeBusy=false;inFlight=null;
        if(sentCommand!=null&&sentCommand.length==10){
            lastLed=sentCommand;
            if(disconnecting&&Arrays.equals(lastLed,ChessnutWire.lights(""))){finishTouch();return;}
        }
        drain();
    }
    private void realtime(BluetoothGatt owner,int count){
        if(gatt!=owner||online||count>=4)return;
        if(!writeBusy)write(ChessnutWire.REALTIME);
        h.postDelayed(()->realtime(owner,count+1),750);
    }
    void led(long seq,byte[] command){
        if(!online||disconnecting||gatt==null||command==null||seq<=lampSeq)return;
        lampSeq=seq;
        if(ledRetry!=null){h.removeCallbacks(ledRetry);ledRetry=null;}
        nextLed=command;drain();
    }
    private void drain(){drain(0);}
    private void drain(int attempts){
        if(!online||writeBusy||nextLed==null)return;
        if(Arrays.equals(nextLed,lastLed)){
            nextLed=null;
            if(disconnecting)finishTouch();
            return;
        }
        if(write(nextLed)){nextLed=null;return;}
        if(attempts>=2){interrupted("Schreibkanal am Chessnut ist blockiert");return;}
        BluetoothGatt owner=gatt;
        if(ledRetry!=null)h.removeCallbacks(ledRetry);
        ledRetry=()->{ledRetry=null;if(gatt==owner)drain(attempts+1);};
        h.postDelayed(ledRetry,180L*(attempts+1));
    }
    private void disconnectClean(){
        forget();
        if(gatt==null||!online){finishTouch();return;}
        if(disconnecting)return;
        disconnecting=true;
        BluetoothGatt owner=gatt;
        nextLed=ChessnutWire.lights("");
        drain();
        h.postDelayed(()->{if(gatt==owner&&disconnecting)finishTouch();},900);
    }
    private void finishTouch(){closeGatt();listener.state("touch","Bildschirm");}
    void touch(){stopScan();disconnectClean();}
    private void fail(String why){interrupted(why);}
    private void closeGatt(){
        if(batteryPoll!=null)h.removeCallbacks(batteryPoll);
        batteryPoll=null;
        if(timeout!=null)h.removeCallbacks(timeout);
        if(settle!=null)h.removeCallbacks(settle);
        if(stable!=null)h.removeCallbacks(stable);
        if(writeDeadline!=null)h.removeCallbacks(writeDeadline);
        if(ledRetry!=null)h.removeCallbacks(ledRetry);
        timeout=settle=stable=writeDeadline=ledRetry=null;
        final BluetoothGatt old=gatt;gatt=null;rx=null;tx=null;response=null;wire=null;responseWire=null;online=false;discovered=false;realtimeStarted=false;
        writeBusy=false;disconnecting=false;nextLed=null;lastLed=null;inFlight=null;latest="";sent="";lampSeq=0;
        if(old!=null){
            try{old.disconnect();}catch(SecurityException revoked){}catch(RuntimeException ignored){}
            try{old.close();}catch(SecurityException revoked){}catch(RuntimeException ignored){}
        }
    }
    void destroy(){dead=true;forget();stopScan();closeGatt();h.removeCallbacksAndMessages(null);}
}
