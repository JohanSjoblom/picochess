package de.molli.picochess.original;

import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;

import java.io.IOException;
import java.util.Arrays;

/** Private :core process endpoint. No global port enumeration or permissions here. */
public final class CertaboUsbSerial {
    private final UsbManager manager;
    private final UsbDevice device;
    private final UsbDeviceConnection connection;
    private final UsbInterface iface;
    private final UsbEndpoint read,write;
    private final int profile;
    private final byte[] buffer=new byte[4096];
    private volatile boolean closed;

    CertaboUsbSerial(UsbManager manager,UsbDevice device) throws IOException {
        this.manager=manager;
        this.device=device;
        profile=CertaboUsbWire.profile(device.getVendorId(),device.getProductId());
        if(profile==0||device.getInterfaceCount()!=1)throw new IOException("Unsupported Certabo USB interface");
        iface=device.getInterface(0);
        UsbEndpoint in=null,out=null;
        for(int i=0;i<iface.getEndpointCount();i++) {
            UsbEndpoint ep=iface.getEndpoint(i);
            if(ep.getType()!=UsbConstants.USB_ENDPOINT_XFER_BULK)continue;
            if(ep.getDirection()==UsbConstants.USB_DIR_IN)in=ep;
            else if(ep.getDirection()==UsbConstants.USB_DIR_OUT)out=ep;
        }
        if(in==null||out==null)throw new IOException("Serial bulk endpoints not found");
        read=in;write=out;
        connection=manager.openDevice(device);
        if(connection==null)throw new IOException("Android could not open Certabo USB");
        try {
            if(!connection.claimInterface(iface,true))throw new IOException("Cannot claim Certabo USB interface");
            CertaboUsbWire.configure(profile,iface.getId(),(type,request,value,index,data)->
                connection.controlTransfer(type,request,value,index,data,data==null?0:data.length,400));
        } catch(IOException|RuntimeException e) {
            close();
            throw e;
        }
    }

    private boolean attached() {
        return !closed && device.equals(manager.getDeviceList().get(device.getDeviceName()))
                       && manager.hasPermission(device);
    }

    /** Device-private reconnect hint; never used to grant USB access. */
    public String identity(){
        try {
            String serial=device.getSerialNumber();
            if(serial==null||serial.trim().length()<3||serial.matches("0+")||
                serial.length()>128)return null;
            return device.getVendorId()+":"+device.getProductId()+":"+serial;
        } catch(SecurityException e){return null;}
    }

    public byte[] readBytes() throws IOException {
        if(closed)throw new IOException("Certabo USB closed");
        int n=connection.bulkTransfer(read,buffer,buffer.length,180);
        if(n<0) {
            if(!attached())throw new IOException("Certabo USB disconnected");
            return new byte[0];
        }
        if(profile==CertaboUsbWire.FTDI)n=CertaboUsbWire.ftdiPayload(buffer,n,read.getMaxPacketSize());
        return Arrays.copyOf(buffer,n);
    }

    public void writeBytes(byte[] data) throws IOException {
        if(closed||data.length==0||data.length>1024)throw new IOException("Invalid Certabo USB write");
        if(connection.bulkTransfer(write,data,data.length,500)!=data.length)
            throw new IOException("Certabo USB write failed");
    }

    public synchronized void close() {
        if(closed)return;
        closed=true;
        try { connection.releaseInterface(iface); } finally { connection.close(); }
    }
}
