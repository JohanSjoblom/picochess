package de.molli.picochess.original;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;
import android.os.Build;
import android.util.AtomicFile;
import android.util.Log;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Locale;
import java.util.UUID;

import org.json.JSONObject;

/** UI only selects a USB device and requests Android's explicit USB grant. */
public final class CertaboUsbBridge {
    private static final String TAG="PicoCertaboUsb";
    private final Activity host;
    private final UsbManager usb;
    private final AtomicFile config;
    private final String grantAction;
    private final Runnable permissionResolved;
    private boolean enabled, active, dead;
    private String device="";
    private int vid,pid;
    private PendingIntent pending;
    private UsbDevice requesting;
    private AlertDialog choice;
    private final BroadcastReceiver receiver=new BroadcastReceiver() {
        @Override public void onReceive(Context c,Intent intent) {
            if(!grantAction.equals(intent.getAction())||dead||requesting==null)return;
            UsbDevice target=requesting;
            endRequest();
            // The grant is checked against the Android USB manager, never against extras.
            if(enabled&&usb.hasPermission(target)&&stillAttached(target)) select(target);
            else if(enabled) notice(R.string.certabo_usb_denied);
            permissionResolved.run();
        }
    };

    CertaboUsbBridge(Activity host){this(host,()->{});}

    CertaboUsbBridge(Activity host,Runnable permissionResolved) {
        this.host=host;
        this.permissionResolved=permissionResolved;
        usb=(UsbManager)host.getSystemService(Context.USB_SERVICE);
        config=file(host);
        JSONObject saved=read(config);
        enabled=saved.optBoolean("enabled",false);
        device=saved.optString("device","");
        vid=saved.optInt("vid",0);pid=saved.optInt("pid",0);
        grantAction=host.getPackageName()+".USB_CERTABO."+UUID.randomUUID();
        IntentFilter filter=new IntentFilter(grantAction);
        if(Build.VERSION.SDK_INT>=33)host.registerReceiver(receiver,filter,Context.RECEIVER_NOT_EXPORTED);
        else host.registerReceiver(receiver,filter);
    }

    private static AtomicFile file(Context ctx) {
        return new AtomicFile(new File(new File(ctx.getFilesDir(),"certabo-bridge"),"board.json"));
    }

    private static JSONObject read(AtomicFile file) {
        try { return new JSONObject(new String(file.readFully(),StandardCharsets.UTF_8)); }
        catch(Exception missing) { return new JSONObject(); }
    }

    private void save() {
        FileOutputStream out=null;
        try {
            JSONObject data=new JSONObject().put("enabled",enabled).put("device",device)
                .put("vid",vid).put("pid",pid);
            out=config.startWrite();
            out.write(data.toString().getBytes(StandardCharsets.UTF_8));
            config.finishWrite(out);
        } catch(Exception e) {
            if(out!=null)config.failWrite(out);
            Log.e(TAG,"Cannot save Certabo input setting",e);
        }
    }

    boolean enabled(){return enabled;}
    boolean permissionPending(){return requesting!=null;}
    void foreground(){active=true;}
    void background(boolean covered){active=false;dismissChoice();}
    boolean enableAndChoose(){
        boolean changed=!enabled;
        enabled=true;
        if(changed)save();
        choose();
        return changed;
    }
    void leave(boolean clearAddress) {
        if(!enabled)return;
        enabled=false;
        if(clearAddress){device="";vid=pid=0;}
        endRequest();
        dismissChoice();
        save();
    }
    void destroy(){
        if(dead)return;
        dead=true;
        dismissChoice();
        endRequest();
        host.unregisterReceiver(receiver);
    }
    private void dismissChoice(){
        if(choice!=null){AlertDialog dialog=choice;choice=null;dialog.dismiss();}
    }
    private void endRequest(){
        if(pending!=null)pending.cancel();
        pending=null;requesting=null;
    }
    private void notice(int resource){Toast.makeText(host,resource,Toast.LENGTH_LONG).show();}
    private boolean stillAttached(UsbDevice d){return d.equals(usb.getDeviceList().get(d.getDeviceName()));}
    private static boolean compatible(UsbDevice d){
        return d.getInterfaceCount()==1&&CertaboUsbWire.profile(d.getVendorId(),d.getProductId())!=0;
    }
    private void choose(){
        if(!active||dead||requesting!=null||choice!=null||host.isFinishing())return;
        if(usb==null||!host.getPackageManager().hasSystemFeature("android.hardware.usb.host")){
            notice(R.string.certabo_usb_unavailable);return;
        }
        ArrayList<UsbDevice> list=new ArrayList<>();
        for(UsbDevice d:usb.getDeviceList().values())if(compatible(d))list.add(d);
        list.sort(Comparator.comparing(UsbDevice::getDeviceName));
        if(list.isEmpty()){notice(R.string.certabo_usb_connect);return;}
        if(list.size()==1){request(list.get(0));return;}
        String[] names=new String[list.size()];
        for(int i=0;i<names.length;i++){
            UsbDevice d=list.get(i);
            String name=d.getProductName();
            if(name==null||name.trim().isEmpty())name="USB Serial";
            name=name.replaceAll("[\\p{Cntrl}]+"," ").trim();
            names[i]=String.format(Locale.ROOT,"%s • %04x:%04x (%d)",
                name.substring(0,Math.min(name.length(),80)),d.getVendorId(),d.getProductId(),d.getDeviceId());
        }
        AlertDialog dialog=new AlertDialog.Builder(host).setTitle(R.string.certabo_usb_pick)
            .setItems(names,(unused,i)->request(list.get(i)))
            .setNegativeButton(android.R.string.cancel,null).create();
        choice=dialog;
        dialog.setOnDismissListener(unused->{if(choice==dialog)choice=null;});
        dialog.show();
    }

    private void request(UsbDevice d){
        if(!active||!enabled||dead||!stillAttached(d))return;
        if(usb.hasPermission(d)){select(d);return;}
        device="";vid=pid=0;save();
        try {
            pending=PendingIntent.getBroadcast(host,0,
                new Intent(grantAction).setPackage(host.getPackageName()),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_ONE_SHOT);
            requesting=d;
            usb.requestPermission(d,pending);
        } catch(RuntimeException e) {
            endRequest();
            notice(R.string.certabo_usb_denied);
        }
    }
    private void select(UsbDevice d){
        device=d.getDeviceName();vid=d.getVendorId();pid=d.getProductId();save();
    }

    private static UsbDevice selected(Context context,UsbManager manager){
        if(manager==null)return null;
        JSONObject s=read(file(context));
        if(!s.optBoolean("enabled",false))return null;
        UsbDevice d=manager.getDeviceList().get(s.optString("device",""));
        if(d==null||!compatible(d)||d.getVendorId()!=s.optInt("vid")||d.getProductId()!=s.optInt("pid")
            ||!manager.hasPermission(d))return null;
        return d;
    }

    public static String approvedDevice(Context context){
        UsbManager manager=(UsbManager)context.getSystemService(Context.USB_SERVICE);
        UsbDevice d=selected(context,manager);
        return d==null?null:d.getDeviceName();
    }

    public static CertaboUsbSerial openSerial(Context context,String expected) throws IOException {
        UsbManager manager=(UsbManager)context.getSystemService(Context.USB_SERVICE);
        UsbDevice d=selected(context,manager);
        if(d==null||!d.getDeviceName().equals(expected))throw new IOException("Certabo USB is not selected or authorized");
        return new CertaboUsbSerial(manager,d);
    }
}
