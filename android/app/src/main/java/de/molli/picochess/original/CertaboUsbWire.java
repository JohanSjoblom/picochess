package de.molli.picochess.original;

import java.io.IOException;

/** Android USB-host UART settings for the two single-port Certabo profiles. */
final class CertaboUsbWire {
    static final int NONE=0, CP210X=1, FTDI=2;
    static int profile(int vendor,int product) {
        if(vendor==0x10c4&&product==0xea60)return CP210X;
        if(vendor==0x0403&&(product==0x6001||product==0x6015))return FTDI;
        return NONE;
    }

    interface Control {
        int transfer(int type,int request,int value,int index,byte[] data);
    }
    private static void set(Control c,int type,int request,int value,int index,byte[] bytes)
        throws IOException {
        int n=bytes==null?0:bytes.length;
        if(c.transfer(type,request,value,index,bytes)!=n)
            throw new IOException("Certabo USB UART control request failed: "+request);
    }

    static void configure(int profile,int port,Control c) throws IOException {
        if(profile==CP210X) {
            set(c,0x41,0x00,1,port,null); // enable UART
            set(c,0x41,0x07,0x0300,port,null); // DTR/RTS low
            set(c,0x41,0x13,0,port,new byte[16]); // no flow control
            set(c,0x41,0x1e,0,port,new byte[]{0,(byte)0x96,0,0}); // 38400 LE
            set(c,0x41,0x03,0x0800,port,null); // 8N1
        } else if(profile==FTDI) {
            set(c,0x40,0,0,port+1,null);
            set(c,0x40,1,0x0300,port+1,null); // DTR/RTS low
            set(c,0x40,2,0,port+1,null); // no flow control
            // FTDI 3 MHz / 38400 = 78 + 1/8; fraction 1/8 has selector 3.
            // These are single-port full-speed FT232 / FT-X devices, not H/MPSSE.
            set(c,0x40,3,0xc04e,0,null);
            set(c,0x40,4,8,port+1,null);
        } else throw new IOException("Unsupported Certabo USB serial profile");
    }

    /** FTDI prepends two modem/line-status bytes to each USB packet. */
    static int ftdiPayload(byte[] data,int length,int packetSize) throws IOException {
        if(length<0||length>data.length||packetSize<3)throw new IOException("Invalid FTDI transfer");
        int dst=0;
        for(int at=0;at<length;at+=packetSize) {
            int n=Math.min(packetSize,length-at);
            if(n<2)throw new IOException("Short FTDI status header");
            System.arraycopy(data,at+2,data,dst,n-2);
            dst+=n-2;
        }
        return dst;
    }
}
