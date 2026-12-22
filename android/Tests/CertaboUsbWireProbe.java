package de.molli.picochess.original;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public final class CertaboUsbWireProbe {
    public static void main(String[] args) throws Exception {
        check(CertaboUsbWire.profile(0x10c4,0xea60)==CertaboUsbWire.CP210X);
        check(CertaboUsbWire.profile(0x0403,0x6001)==CertaboUsbWire.FTDI);
        check(CertaboUsbWire.profile(0x0403,0x6015)==CertaboUsbWire.FTDI);
        check(CertaboUsbWire.profile(0x1a86,0x7523)==CertaboUsbWire.NONE);
        check(CertaboUsbWire.profile(0x0403,0x6010)==CertaboUsbWire.NONE);
        List<String> commands=new ArrayList<>();
        CertaboUsbWire.configure(CertaboUsbWire.CP210X,0,(type,request,value,index,data)->{
            commands.add(String.format("%02x:%02x:%04x:%d:%s",type,request,value,index,Arrays.toString(data)));
            return data==null ? 0:data.length;
        });
        check(commands.equals(Arrays.asList("41:00:0001:0:null","41:07:0300:0:null",
            "41:13:0000:0:[0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]",
            "41:1e:0000:0:[0, -106, 0, 0]","41:03:0800:0:null")));
        commands.clear();
        CertaboUsbWire.configure(CertaboUsbWire.FTDI,0,(type,request,value,index,data)->{
            commands.add(String.format("%02x:%02x:%04x:%d",type,request,value,index));return 0;
        });
        check(commands.equals(Arrays.asList("40:00:0000:1","40:01:0300:1","40:02:0000:1","40:03:c04e:0","40:04:0008:1")));
        byte[] transfer={11,12,1,2,3,4,13,14,5,6};
        int size=CertaboUsbWire.ftdiPayload(transfer,10,6);
        check(Arrays.equals(Arrays.copyOf(transfer,size),new byte[]{1,2,3,4,5,6}));
        check(CertaboUsbWire.ftdiPayload(new byte[]{1,2},2,64)==0);
        try {
            CertaboUsbWire.configure(CertaboUsbWire.CP210X,0,(a,b,c,d,e)->-1);
            throw new AssertionError("UART setup errors should fail closed");
        } catch(java.io.IOException expected){}
        System.out.println("PASS Certabo CP210x/FTDI UART profiles and multi-packet FTDI framing");
    }
    private static void check(boolean value){if(!value)throw new AssertionError();}
}
