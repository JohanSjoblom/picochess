package de.molli.picochess.original;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothSocket;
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
import org.json.JSONObject;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/** Classic DGT Bluetooth SPP; no BLE (Pegasus), USB, or LED claims. */
final class DgtBluetoothBridge {
    static final int REQUEST_BT=592;
    private static final UUID SPP=UUID.fromString("00001101-0000-1000-8000-00805f9b34fb");
    private static final String TAG="PicoDgtBluetooth";
    private static final long[] RETRY_DELAY={850L,2200L,15000L};
    private final Activity host;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final SharedPreferences prefs;
    private final AtomicFile snapshot;
    private boolean enabled, active, covered, dead, pendingPermission, pickerAfterPermission;
    private String mode, detail, name="", fen="";
    private long revision;
    private AlertDialog choice;
    private Link link;
    private Candidate preferred;
    private int attempts;
    private Runnable retry;

    private static final class Candidate{
        final BluetoothDevice device;
        final String label, address;
        Candidate(BluetoothDevice d,String l,String a){device=d;label=l;address=a;}
    }
    private static final class Link{
        final Candidate candidate;
        final DgtWire wire=new DgtWire();
        volatile boolean stop;
        volatile long lastFrame;
        volatile BluetoothSocket socket;
        long started;
        boolean confirmed;
        String observed="", delivered="";
        Thread connector, reader, writer;
        int battery=-1;
        Link(Candidate c){candidate=c;}
    }

    DgtBluetoothBridge(Activity a){
        host=a;
        prefs=host.getSharedPreferences("dgt-classic",Context.MODE_PRIVATE);
        enabled=prefs.getBoolean("enabled",false);
        File directory=new File(host.getFilesDir(),"dgt-bridge");
        directory.mkdirs();
        snapshot=new AtomicFile(new File(directory,"board.json"));
        mode=enabled?"connect":"touch";
        detail=enabled?text(R.string.dgt_wait_connection):text(R.string.dgt_touch_input);
        publish();
    }

    boolean enabled(){return enabled;}
    boolean permissionPending(){return pendingPermission;}
    boolean enableAndChoose(){
        boolean changed=!enabled;
        if(changed){
            enabled=true;
            prefs.edit().putBoolean("enabled",true).apply();
            state("search",text(R.string.dgt_choose_bonded),"");
        }
        choose();
        return changed;
    }

    void leave(boolean clearAddress){
        if(!enabled)return;
        enabled=false;
        SharedPreferences.Editor change=prefs.edit().putBoolean("enabled",false);
        if(clearAddress)change.remove("address");
        change.apply();
        pickerAfterPermission=false;
        dismissChoice();
        forgetAttempt();
        closeLink();
        state("touch",text(R.string.dgt_touch_input),"");
    }

    private boolean hasPermission(){
        return Build.VERSION.SDK_INT<31||
            host.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)==PackageManager.PERMISSION_GRANTED;
    }

    private boolean userWindow(){return !dead&&enabled&&active&&!host.isFinishing()&&!host.isDestroyed();}
    private void choose(){
        if(!userWindow()||pendingPermission||choice!=null)return;
        if(!hasPermission()){
            pendingPermission=true;
            try{host.requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT},REQUEST_BT);}
            catch(RuntimeException e){pendingPermission=false;state("error",text(R.string.dgt_permission_request_failed),"");}
            return;
        }
        showPicker();
    }
    void permissionResult(){
        if(!pendingPermission||dead)return;
        pendingPermission=false;
        if(!enabled)return;
        if(!hasPermission()){
            state("error",text(R.string.dgt_permission_missing),"");
            return;
        }
        pickerAfterPermission=true;
        ui.post(this::maybeShowPickerAfterPermission);
    }
    private void maybeShowPickerAfterPermission(){
        if(pickerAfterPermission&&userWindow()){
            pickerAfterPermission=false;
            showPicker();
        }
    }

    @SuppressWarnings("MissingPermission")
    private List<Candidate> paired(){
        if(!hasPermission())throw new SecurityException();
        BluetoothManager m=(BluetoothManager)host.getSystemService(Context.BLUETOOTH_SERVICE);
        BluetoothAdapter a=m==null?null:m.getAdapter();
        if(a==null||!a.isEnabled())throw new BluetoothUnavailable();
        ArrayList<Candidate> result=new ArrayList<>();
        for(BluetoothDevice d:a.getBondedDevices()){
            if(d.getType()==BluetoothDevice.DEVICE_TYPE_LE)continue;
            String name=d.getName();
            if(name==null)name="";
            name=safe(name,80);
            String n=name.toLowerCase(Locale.ROOT);
            if(n.contains("pegasus")||n.contains("chessnut"))continue;
            boolean candidate=n.contains("dgt")||n.contains("revii")||n.contains("revelation");
            ParcelUuid[] uuids=d.getUuids();
            if(!candidate&&uuids!=null)for(ParcelUuid uuid:uuids)if(uuid!=null&&SPP.equals(uuid.getUuid())){candidate=true;break;}
            if(!candidate)continue;
            String address=d.getAddress();
            if(address==null||!BluetoothAdapter.checkBluetoothAddress(address))continue;
            result.add(new Candidate(d,name.isEmpty()?text(R.string.dgt_serial_device):name,address));
        }
        Collections.sort(result,(x,y)->x.label.compareToIgnoreCase(y.label));
        return result;
    }

    private void showPicker(){
        if(!userWindow()||choice!=null)return;
        final List<Candidate> list;
        try{list=paired();}
        catch(BluetoothUnavailable e){if(link==null)state("error",text(R.string.dgt_bluetooth_unavailable),"");return;}
        catch(RuntimeException e){if(link==null)state("error",text(R.string.dgt_bonded_unavailable),"");return;}
        if(list.isEmpty()){
            if(link==null)state("error",text(R.string.dgt_pair_first),"");
            return;
        }
        String[] labels=new String[list.size()];
        for(int i=0;i<list.size();i++){
            Candidate c=list.get(i);
            labels[i]=c.label+" · "+c.address.substring(c.address.length()-5);
        }
        if(link==null)state("search",text(R.string.dgt_choose_bonded),"");
        AlertDialog picker=new AlertDialog.Builder(host).setTitle(text(R.string.dgt_picker_title))
            .setItems(labels,(d,i)->{
                if(!userWindow())return;
                Candidate c=list.get(i);
                if(link!=null&&c.address.equals(link.candidate.address)&&link.confirmed)return;
                forgetAttempt();preferred=c;open(c);
            })
            .setNegativeButton(android.R.string.cancel,(d,i)->selectionCancelled())
            .setOnCancelListener(d->selectionCancelled()).create();
        choice=picker;
        picker.setOnDismissListener(d->{if(choice==picker)choice=null;});
        picker.show();
    }

    private void selectionCancelled(){
        if(link==null&&retry==null&&enabled)state("error",text(R.string.dgt_not_connected),"");
    }

    private void restoreChosen(){
        if(!userWindow()||link!=null||retry!=null||choice!=null||pendingPermission)return;
        String address=prefs.getString("address","");
        // No automatic permission prompt or fallback to a different device.
        if(address.isEmpty()||!hasPermission()){
            state("error",text(R.string.dgt_not_connected),"");
            return;
        }
        try{
            for(Candidate c:paired())if(address.equals(c.address)){
                preferred=c;attempts=0;open(c);return;
            }
        }catch(RuntimeException ignored){}
        state("error",text(R.string.dgt_remembered_unavailable),"");
    }

    void foreground(){
        if(dead)return;
        boolean returning=!active;
        active=true;covered=false;
        if(!enabled)return;
        if(pickerAfterPermission)maybeShowPickerAfterPermission();
        else if(returning&&preferred!=null&&link==null)
            scheduleRetry();
        else if(returning)restoreChosen();
    }

    void background(boolean retroHandoff){
        active=false;covered=retroHandoff;
        if(!enabled)return;
        dismissChoice();
        if(retry!=null){ui.removeCallbacks(retry);retry=null;}
        // Preserve only an already-confirmed link during our supervised MAME handoff.
        if(!retroHandoff||link==null||!link.confirmed){
            forgetAttempt();closeLink();
            state("error",text(R.string.dgt_paused),"");
        }
    }

    private void dismissChoice(){
        if(choice!=null){AlertDialog old=choice;choice=null;old.dismiss();}
    }

    private void forgetAttempt(){
        preferred=null;attempts=0;
        if(retry!=null){ui.removeCallbacks(retry);retry=null;}
    }

    @SuppressWarnings("MissingPermission")
    private void open(Candidate c){
        if(!userWindow()||c!=preferred)return;
        closeLink();
        Link l=new Link(c);link=l;
        state("connect",text(attempts>0?R.string.dgt_reconnecting:R.string.dgt_connecting,c.label),c.label);
        l.connector=thread("dgt-rfcomm",()->{
            try{
                BluetoothSocket s=c.device.createRfcommSocketToServiceRecord(SPP);
                synchronized(l){
                    if(l.stop){s.close();return;}
                    l.socket=s;
                }
                s.connect();
                InputStream in=s.getInputStream();
                OutputStream out=s.getOutputStream();
                ui.post(()->startProtocol(l,in,out));
            }catch(IOException|RuntimeException e){ui.post(()->failed(l,text(R.string.dgt_classic_connect_failure)));}
        });
        l.connector.start();
        ui.postDelayed(()->{
            if(link==l&&l.started==0)failed(l,text(R.string.dgt_connect_deadline));
        },16000);
    }

    private static Thread thread(String n,Runnable r){
        Thread t=new Thread(r,n);t.setDaemon(true);return t;
    }

    private void startProtocol(Link l,InputStream in,OutputStream out){
        if(!current(l))return;
        l.started=SystemClock.elapsedRealtime();
        state("connect",text(R.string.dgt_wait_board_data),l.candidate.label);
        l.reader=thread("dgt-read",()->{
            byte[] buf=new byte[512];
            try{
                while(!l.stop){
                    int n=in.read(buf);
                    if(n<0)throw new IOException();
                    if(n>0)l.wire.feed(buf,n,placement->{
                        l.lastFrame=SystemClock.elapsedRealtime();
                        if(placement.equals(l.observed)&&!placement.equals(l.delivered)){
                            l.delivered=placement;
                            ui.post(()->stable(l,placement));
                        }
                        l.observed=placement;
                    },percent->ui.post(()->{
                        if(current(l)&&l.battery!=percent){
                            l.battery=percent;
                            if(l.confirmed)publish();
                        }
                    }));
                }
            }catch(IOException|RuntimeException e){ui.post(()->failed(l,text(R.string.dgt_link_interrupted)));}
        });
        l.writer=thread("dgt-poll",()->{
            try{
                int polls=0;
                while(!l.stop){
                    if(polls==0||polls==4){
                        out.write(DgtWire.GET_VERSION);out.flush();Thread.sleep(100);
                    }
                    if(l.stop)return;
                    if(polls>0&&polls%180==8)out.write(DgtWire.GET_BATTERY);
                    out.write(DgtWire.GET_BOARD);out.flush();
                    polls++;Thread.sleep(330);
                }
            }catch(IOException|RuntimeException e){ui.post(()->failed(l,text(R.string.dgt_poll_failed)));}
            catch(InterruptedException ignored){Thread.currentThread().interrupt();}
        });
        l.reader.start();l.writer.start();watch(l);
    }

    private boolean current(Link l){return !dead&&enabled&&link==l&&!l.stop&&(active||covered);}
    private void stable(Link l,String placement){
        if(!current(l)||!ChessnutAndroidBridge.validPlacement(placement))return;
        if(!l.confirmed){
            l.confirmed=true;
            prefs.edit().putString("address",l.candidate.address).apply();
            ui.postDelayed(()->{if(current(l)&&l.confirmed)attempts=0;},20000);
            mode="connected";name=l.candidate.label;
            detail=text(R.string.dgt_classic_connected);
        }
        fen=placement;publish();
    }
    private void watch(Link l){
        ui.postDelayed(()->{
            if(!current(l))return;
            long base=l.lastFrame==0?l.started:l.lastFrame;
            if(SystemClock.elapsedRealtime()-base>7500){
                failed(l,l.lastFrame==0?text(R.string.dgt_no_position):text(R.string.dgt_no_further_data));
            }else watch(l);
        },1200);
    }

    private void failed(Link l,String why){
        if(!current(l))return;
        closeLink();
        if(preferred!=null&&userWindow()&&hasPermission()){
            state("connect",text(R.string.dgt_retry_after_error,why),l.candidate.label);
            scheduleRetry();
        }else{
            forgetAttempt();state("error",text(R.string.dgt_choose_after_error,why),l.candidate.label);
        }
    }

    private void scheduleRetry(){
        if(!userWindow()||preferred==null||retry!=null||!hasPermission())return;
        final Candidate next=preferred;
        // Continue only for the chosen board while foregrounded and space out late attempts.
        final int index=Math.min(attempts,RETRY_DELAY.length-1);
        retry=()->{
            retry=null;
            if(!userWindow()||preferred!=next||!hasPermission()||link!=null)return;
            attempts=index+1;open(next);
        };
        ui.postDelayed(retry,RETRY_DELAY[index]);
    }

    private void closeLink(){
        Link old=link;link=null;
        if(old==null)return;
        final BluetoothSocket socket;
        synchronized(old){old.stop=true;socket=old.socket;}
        if(old.writer!=null)old.writer.interrupt();
        if(socket!=null)thread("dgt-close",()->{try{socket.close();}catch(IOException ignored){}}).start();
    }

    void destroy(){
        dead=true;
        ui.removeCallbacksAndMessages(null);dismissChoice();closeLink();
    }

    private void state(String value,String text,String label){
        mode=value;detail=text;name=label;
        if(!"connected".equals(mode))fen="";
        publish();
    }

    private void publish(){
        FileOutputStream out=null;
        try{
            revision=Math.max(revision+1,SystemClock.elapsedRealtime()*1000L);
            byte[] bytes=new JSONObject().put("revision",revision).put("enabled",enabled).put("mode",mode)
                .put("detail",safe(detail,160)).put("device",safe(name,80)).put("fen",fen)
                .put("battery",link!=null&&"connected".equals(mode)?link.battery:-1)
                .toString().getBytes(StandardCharsets.UTF_8);
            out=snapshot.startWrite();out.write(bytes);snapshot.finishWrite(out);
            Log.i(TAG,mode+" · "+detail+(fen.isEmpty()?"":" · position received"));
        }catch(Exception e){
            if(out!=null)snapshot.failWrite(out);
            Log.w(TAG,"Cannot save DGT board status",e);
        }
    }
    private static final class BluetoothUnavailable extends RuntimeException {}
    private String text(int id,Object... args){return args.length==0?host.getString(id):host.getString(id,args);}

    private static String safe(String value,int limit){
        if(value==null)return "";
        String s=value.replaceAll("[\\p{Cntrl}]"," ").trim();
        return s.length()>limit?s.substring(0,limit):s;
    }
}
