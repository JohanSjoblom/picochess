set -eu
d=$(cat /tmp/pico-embedded-mame-current)
cd "$d"
B=/tmp/molli-pico-android-buildtools/sdk/build-tools/35.0.0
J=/Library/Java/JavaVirtualMachines/jdk-20.jdk/Contents/Home
export JAVA_HOME="$J" PATH="$J/bin:$PATH"
A=/tmp/molli-pico-android-buildtools/sdk/platforms/android-35/android.jar
mkdir -p code/com/seleuco/mame4droid/helpers code/de/molli/mameprobe out/classes out/dex assets/engine/plugins/picochessbridge/interfaces assets/engine/roms
unzip -o -q donor.apk 'lib/arm64-v8a/libMAME4droid.so' 'lib/arm64-v8a/libmame4droid-jni.so'
p="$HOME/Desktop/PicoChess Android/Original-Port/app/src/main/assets/retro"
cp "$p/boot.lua" assets/engine/plugins/
cp "$p/picochessbridge/"{init.lua,plugin.json} assets/engine/plugins/picochessbridge/
cp "$p/picochessbridge/interfaces/boris.lua" assets/engine/plugins/picochessbridge/interfaces/
cp "$HOME/PicoChess Mac Test/engines/mame_emulation/roms/boris.zip" assets/engine/roms/
cat > AndroidManifest.xml <<'EOF'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="de.molli.mameprobe" android:versionCode="1" android:versionName="0.1">
 <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="35"/>
 <application android:label="PicoChess MAME Probe" android:debuggable="true" android:extractNativeLibs="true" android:theme="@android:style/Theme.Material.NoActionBar">
 <activity android:name=".ProbeActivity" android:configChanges="orientation|screenSize" android:exported="true"/>
 </application>
</manifest>
EOF
cat > code/com/seleuco/mame4droid/Emulator.java <<'EOF'
package com.seleuco.mame4droid;
import android.opengl.GLSurfaceView;
import android.util.Log;
public final class Emulator {
    public static volatile GLSurfaceView surface;
    public static volatile long frames;
    static { System.loadLibrary("mame4droid-jni"); }
    public static native void init(String lib,String work,int width,int height);
    public static native void runT();
    public static native void setValueStr(int k,int i,String value);
    public static native int newRenderer();
    public static native int onDrawFrame(int renderer,int hdr);
    public static native void setNativeSize(int width,int height);
    public static native int setKeyData(int code,int action,char ch);
    public static void requestRenderFrame(){frames++; GLSurfaceView s=surface;if(s!=null)s.requestRender();}
    public static void changeVideo(int a,int b,int c,int d){Log.i("MameProbe","video "+a+"x"+b);}
    public static void writeAudio(byte[] b,int n){}
    public static void initAudio(int rate,boolean stereo){}
    public static void endAudio(){}
    public static void initInput(){}
    public static int safOpenFile(String p,String mode){return -1;}
    public static int safDeleteFile(String p){return -1;}
    public static int safReadDir(String path,int reload){return -1;}
    public static String[] safGetNextDirEntry(int i){return null;}
    public static void safCloseDir(int i){}
    public static void netplayWarn(String s){}
}
EOF
cat > code/com/seleuco/mame4droid/helpers/FontHelper.java <<'EOF'
package com.seleuco.mame4droid.helpers;
public final class FontHelper {
    public static int[] renderFontChar(int a,int b,int c,int d){return null;}
}
EOF
cat > code/de/molli/mameprobe/ProbeActivity.java <<'EOF'
package de.molli.mameprobe;
import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.content.res.AssetManager;
import android.opengl.GLSurfaceView;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.*;
import java.util.concurrent.atomic.AtomicBoolean;
import com.seleuco.mame4droid.Emulator;
import javax.microedition.khronos.opengles.GL10;
import javax.microedition.khronos.egl.EGLConfig;
public final class ProbeActivity extends Activity {
    private static final AtomicBoolean started=new AtomicBoolean();
    private final Handler ui=new Handler(Looper.getMainLooper());
    private FrameLayout cover;
    private GLSurfaceView surface;
    void copy(AssetManager source,String key,File path)throws IOException {
        String[] list=source.list(key);
        if(list!=null&&list.length>0){
            if(!path.isDirectory()&&!path.mkdirs())throw new IOException(path.toString());
            for(String n:list)copy(source,key+"/"+n,new File(path,n));
        }else try(InputStream i=source.open(key);OutputStream o=new FileOutputStream(path)){
            byte[] b=new byte[16384];int n;while((n=i.read(b))>0)o.write(b,0,n);
        }
    }
    void showView(boolean visible) {
        cover.setVisibility(visible?View.VISIBLE:View.GONE);
        Log.i("MameProbe","view="+(visible?"board-cover":"mame")+" frames="+Emulator.frames);
    }
    @Override public boolean dispatchKeyEvent(android.view.KeyEvent e) {
        if(e.getKeyCode()==android.view.KeyEvent.KEYCODE_ENTER && cover!=null) {
            Emulator.setKeyData(e.getKeyCode(),e.getAction()==android.view.KeyEvent.ACTION_DOWN?1:2,(char)13);
            return true;
        }
        return super.dispatchKeyEvent(e);
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root=new FrameLayout(this);
        surface=new GLSurfaceView(this);
        surface.setEGLContextClientVersion(3);
        surface.setRenderer(new GLSurfaceView.Renderer(){
            int renderer;
            public void onSurfaceCreated(GL10 gl,EGLConfig config){renderer=Emulator.newRenderer();}
            public void onSurfaceChanged(GL10 gl,int w,int h){Emulator.setNativeSize(w,h);}
            public void onDrawFrame(GL10 gl){if(renderer<0)renderer=Emulator.newRenderer();if(renderer>=0)Emulator.onDrawFrame(2,0);}
        });
        surface.setRenderMode(GLSurfaceView.RENDERMODE_WHEN_DIRTY);
        root.addView(surface);
        cover=new FrameLayout(this);
        cover.setBackgroundColor(0xff163325);
        TextView label=new TextView(this); label.setText("PicoChess MAME probe: board view");
        label.setGravity(Gravity.CENTER); label.setTextSize(25); label.setTextColor(-1);
        cover.addView(label,new FrameLayout.LayoutParams(-1,-1));
        root.addView(cover,new FrameLayout.LayoutParams(-1,-1));
        Button button=new Button(this);button.setText("Switch view");
        FrameLayout.LayoutParams bp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);
        root.addView(button,bp);
        button.setOnClickListener(v->showView(cover.getVisibility()!=View.VISIBLE));
        cover.setVisibility(View.GONE);
        setContentView(root);
        Emulator.surface=surface;
        if(started.compareAndSet(false,true))new Thread(()->{
            try {
                File dir=new File(getFilesDir(),"engine");
                copy(getAssets(),"engine",dir);
                String work=dir.getCanonicalPath(),plugins=work+"/plugins";
                for(String name:new String[]{"cfg","nvram","home","internal-artwork"})new File(dir,name).mkdirs();
                Emulator.init(getApplicationInfo().nativeLibraryDir,work+"/",1280,720);
                Emulator.setValueStr(3,0,"1.41.2 PicoChess-local-probe");
                Emulator.setValueStr(7,0,"English");
                Emulator.setValueStr(2,0,"boris.zip");
                Emulator.setValueStr(6,0,"boris");
                Emulator.setValueStr(5,0,"-verbose -skip_gameinfo -plugins -plugin picochessbridge -pluginspath "+plugins+
                    " -rompath "+work+"/roms -artpath "+work+"/internal-artwork -cfg_directory "+work+"/cfg -nvram_directory "+work+"/nvram -homepath "+work+"/home");
                Log.i("MameProbe","native start pid="+android.os.Process.myPid());
                Emulator.runT();
                Log.i("MameProbe","native returned");
            } catch(Throwable e){Log.e("MameProbe","native probe failed",e);}
        },"private-native-mame").start();
    }
}
EOF
"$J/bin/javac" --release 8 -cp "$A" -d out/classes $(find code -name '*.java')
"$B/d8" --min-api 29 --lib "$A" --output out/dex $(find out/classes -name '*.class')
"$B/aapt2" link -I "$A" --manifest AndroidManifest.xml -A assets -o probe-unsigned.apk
cp out/dex/classes.dex .
zip -q -6 probe-unsigned.apk classes.dex lib/arm64-v8a/*.so
"$B/zipalign" -f 4 probe-unsigned.apk probe-aligned.apk
key=/tmp/molli-pico-android-buildtools/gradle-home/debug.keystore
if [ ! -f "$key" ]; then key="$HOME/.android/debug.keystore"; fi
"$B/apksigner" sign --ks "$key" --ks-pass pass:android --key-pass pass:android --out PicoChess-MAME-Internal-Probe.apk probe-aligned.apk
"$B/apksigner" verify PicoChess-MAME-Internal-Probe.apk
ls -lh PicoChess-MAME-Internal-Probe.apk
