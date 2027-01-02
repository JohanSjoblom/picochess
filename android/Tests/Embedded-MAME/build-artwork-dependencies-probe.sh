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
rm -f assets/engine/roms/boris.zip
rmdir assets/engine/roms
rm -rf assets/engine/user-artwork
cat > AndroidManifest.xml <<'EOF'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="de.molli.mameprobe" android:versionCode="5" android:versionName="0.5-Artwork-Dependencies">
 <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="35"/>
 <application android:label="PicoChess MAME Artwork Test" android:debuggable="true" android:extractNativeLibs="true" android:theme="@android:style/Theme.Material.NoActionBar">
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
    private Button selectRom, selectArt, start;
    private TextView label;
    private final AtomicBoolean demo=new AtomicBoolean();
    private final AtomicBoolean loading=new AtomicBoolean();
    private synchronized void logText(String s){ui.post(()->label.setText(s));}
    private File work(){return new File(getFilesDir(),"engine");}
    private static final String A="artwork", R="roms";
    private android.net.Uri tree(String key){
        String v=getPreferences(0).getString(key,null);return v==null?null:android.net.Uri.parse(v);
    }
    private void pick(int request){
        android.content.Intent i=new android.content.Intent(android.content.Intent.ACTION_OPEN_DOCUMENT_TREE);
        i.addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION
            |android.content.Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(i,request);
    }
    private void reflectFolders(){
        selectRom.setText(tree(R)==null?"ROM folder":"ROM folder ✓");
        selectArt.setText(tree(A)==null?"Artwork folder":"Artwork folder ✓");
        start.setEnabled(tree(R)!=null && !started.get() && !loading.get());
    }
    @Override public void onActivityResult(int request,int result,android.content.Intent data){
        super.onActivityResult(request,result,data);
        if((request!=17&&request!=18)||result!=RESULT_OK||data==null||data.getData()==null||started.get())return;
        android.net.Uri uri=data.getData();
        try {
            getContentResolver().takePersistableUriPermission(uri,android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION);
            String key=request==17?R:A;
            android.net.Uri prior=tree(key);
            getPreferences(0).edit().putString(key,uri.toString()).apply();
            if(prior!=null&&!prior.equals(uri)&&!prior.equals(tree(request==17?A:R))){
                getContentResolver().releasePersistableUriPermission(prior,android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION);
            }
            reflectFolders();
        }catch(RuntimeException e){logText("Read access was not granted.");}
    }
    private android.net.Uri child(android.net.Uri tree, String parent, String name, boolean directory)throws IOException{
        android.net.Uri children=android.provider.DocumentsContract.buildChildDocumentsUriUsingTree(tree,parent);
        String[] columns={"document_id","_display_name","mime_type"};
        try(android.database.Cursor c=getContentResolver().query(children,columns,null,null,null)){
            if(c==null)return null;
            while(c.moveToNext()){
                if(name.equalsIgnoreCase(c.getString(1))&&directory=="vnd.android.document/directory".equals(c.getString(2)))
                    return android.provider.DocumentsContract.buildDocumentUriUsingTree(tree,c.getString(0));
            }
        }
        return null;
    }
    private android.net.Uri entry(android.net.Uri tree,String name,boolean directory)throws IOException{
        return child(tree,android.provider.DocumentsContract.getTreeDocumentId(tree),name,directory);
    }
    private void stage(android.net.Uri src,File dst,long max)throws IOException{
        File parent=dst.getParentFile();
        if(!parent.isDirectory()&&!parent.mkdirs())throw new IOException("Unable to create private test cache");
        File tmp=new File(parent,dst.getName()+".tmp");
        try(InputStream input=getContentResolver().openInputStream(src);OutputStream out=new FileOutputStream(tmp)){
            if(input==null)throw new IOException("Cannot read selected folder");
            byte[] buf=new byte[16384];int n;long total=0;
            while((n=input.read(buf))>0){total+=n;if(total>max)throw new IOException("Selected file is too large");out.write(buf,0,n);}
        }catch(IOException e){tmp.delete();throw e;}
        if(!tmp.renameTo(dst)){tmp.delete();throw new IOException("Private cache could not be updated");}
    }
    private void clearOwnCache(File f){
        File[] entries=f.listFiles();if(entries!=null)for(File n:entries)clearOwnCache(n);
        f.delete();
    }
    private void stageArtworkImages(android.net.Uri tree, File art, String collection, String[] names)throws IOException{
        File destination=new File(art,collection);
        android.net.Uri archive=entry(tree,collection+".zip",false);
        if(archive!=null){
            File cached=new File(art,collection+".zip");
            stage(archive,cached,52428800);
            // Also expose the few referenced files as ordinary siblings, since
            // layouts inside a system ZIP may reference ../collection/name.
            try(java.util.zip.ZipFile z=new java.util.zip.ZipFile(cached)){
                for(String name:names){
                    java.util.zip.ZipEntry item=z.getEntry(name);
                    if(item==null)item=z.getEntry(collection+"/"+name);
                    if(item==null||item.isDirectory())continue;
                    if(!destination.isDirectory()&&!destination.mkdirs())throw new IOException("Artwork cache");
                    try(InputStream input=z.getInputStream(item);OutputStream o=new FileOutputStream(new File(destination,name))){
                        byte[] b=new byte[4096];int n;long total=0;
                        while((n=input.read(b))>0){total+=n;if(total>2097152)throw new IOException("Artwork image too large");o.write(b,0,n);}
                    }
                }
            }
        }else{
            android.net.Uri folder=entry(tree,collection,true);
            if(folder==null)return;
            String id=android.provider.DocumentsContract.getDocumentId(folder);
            for(String name:names){
                android.net.Uri value=child(tree,id,name,false);
                if(value!=null)stage(value,new File(destination,name),2097152);
            }
        }
    }
    private String romName="boris.zip";
    private void stageBoris(){
        if(tree(R)==null||started.get()||!loading.compareAndSet(false,true))return;
        final android.net.Uri romTree=tree(R),artTree=tree(A);reflectFolders();
        new Thread(()->{
            try{
                android.net.Uri rom=entry(romTree,"boris.zip",false);
                if(rom==null){rom=entry(romTree,"boris.7z",false);romName="boris.7z";}
                else romName="boris.zip";
                if(rom==null)throw new IOException("Boris was not found. Choose the folder that contains boris.zip.");
                File roms=new File(work(),"roms"),art=new File(work(),"user-artwork");
                clearOwnCache(roms);clearOwnCache(art);
                stage(rom,new File(roms,romName),1048576);
                if(!art.mkdir()&&!art.isDirectory())throw new IOException("Artwork cache unavailable");
                if(artTree!=null){
                    android.net.Uri packed=entry(artTree,"boris.zip",false);
                    if(packed!=null)stage(packed,new File(art,"boris.zip"),52428800);
                    else{
                        android.net.Uri loose=entry(artTree,"boris",true);
                        if(loose==null)throw new IOException("Boris artwork was not found in the selected folder.");
                        String id=android.provider.DocumentsContract.getDocumentId(loose);
                        String[] names={"boris.lay","default.lay","master1d.png","off2.png","on.png","boris.jpg","boris.jpg.png"};
                        boolean layout=false;
                        for(String name:names){
                            android.net.Uri uri=child(artTree,id,name,false);
                            if(uri!=null){
                                stage(uri,new File(new File(art,"boris"),name),20971520);
                                if(name.endsWith(".lay"))layout=true;
                            }
                        }
                        if(!layout)throw new IOException("Boris artwork layout is missing.");
                        android.net.Uri buttons=entry(artTree,"buttons",true);
                        if(buttons!=null){
                            String bid=android.provider.DocumentsContract.getDocumentId(buttons);
                            for(String name:new String[]{"down.png","down_sel2.png"}){
                                android.net.Uri uri=child(artTree,bid,name,false);
                                if(uri!=null)stage(uri,new File(new File(art,"buttons"),name),2097152);
                            }
                        }
                    }
                    stageArtworkImages(artTree,art,"brettfarben",new String[]{
                        "classic_board.svg","virtual_board.svg","virtual_dark.svg","virtual_light.svg"});
                    stageArtworkImages(artTree,art,"chess",new String[]{
                        "bb.svg","bk.svg","bn.svg","bp.svg","bq.svg","br.svg",
                        "wb.svg","wk.svg","wn.svg","wp.svg","wq.svg","wr.svg"});
                }
                ui.post(()->{selectRom.setVisibility(View.GONE);selectArt.setVisibility(View.GONE);start.setVisibility(View.GONE);startCore();});
            }catch(Exception e){logText(e.getMessage());}
            finally{loading.set(false);ui.post(()->reflectFolders());}
        },"folder-reading").start();
    }
    private int tx=0,rx=0;
    private void send(String command)throws Exception{
        String name=String.format(java.util.Locale.ROOT,"in-%06d",++tx);
        File tmp=new File(work(),"tmp-"+name);
        try(OutputStream o=new FileOutputStream(tmp)){o.write((command+"\n").getBytes("UTF-8"));}
        if(!tmp.renameTo(new File(work(),name)))throw new IOException("UCI write");
    }
    private String await(String prefix,int seconds)throws Exception{
        long end=android.os.SystemClock.elapsedRealtime()+seconds*1000L;
        while(android.os.SystemClock.elapsedRealtime()<end){
            File f=new File(work(),String.format(java.util.Locale.ROOT,"out-%06d",rx+1));
            if(f.isFile()){
                String l;
                try(BufferedReader r=new BufferedReader(new FileReader(f))){l=r.readLine();}
                rx++;if(l!=null&&l.startsWith(prefix))return l;
            }else Thread.sleep(100);
        }
        throw new IOException("No "+prefix.trim()+". Confirm any MAME notice with OK.");
    }
    private void runDemo(){
        if(!started.get()){logText("Select the ROM folder and tap Start Boris first.");return;}
        if(!demo.compareAndSet(false,true))return;
        new Thread(()->{
            try{
                send("uci");await("uciok",45);send("isready");await("readyok",30);
                send("setoption name Level value 000005");send("ucinewgame");
                send("position startpos moves e2e4");send("go wtime 300000 btime 300000");
                String first=await("bestmove ",70).split(" ")[1];
                if(!first.matches("[a-h][1-8][a-h][1-8][qrbn]?"))throw new IOException("Invalid reply");
                logText("1. e4 "+first+"\n2. Nf3 …");
                ui.post(()->showView(true));
                send("position startpos moves e2e4 "+first+" g1f3");send("go wtime 300000 btime 300000");
                String second=await("bestmove ",70).split(" ")[1];
                logText("1. e4 "+first+"\n2. Nf3 "+second+"\nSame Boris session.");
            }catch(Exception e){logText(e.getMessage());ui.post(()->showView(true));}
        },"boris-demo").start();
    }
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
        label=new TextView(this); label.setText("PicoChess MAME probe\nSelect the ROM and artwork folders, then Start Boris.");
        label.setGravity(Gravity.CENTER); label.setTextSize(25); label.setTextColor(-1);
        cover.addView(label,new FrameLayout.LayoutParams(-1,-1));
        root.addView(cover,new FrameLayout.LayoutParams(-1,-1));
        Button button=new Button(this);button.setText("Switch view");
        FrameLayout.LayoutParams bp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.RIGHT);
        root.addView(button,bp);
        Button confirm=new Button(this); confirm.setText("OK");
        FrameLayout.LayoutParams cp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.LEFT);
        root.addView(confirm,cp);
        confirm.setOnClickListener(v->{
            Emulator.setKeyData(android.view.KeyEvent.KEYCODE_ENTER,1,(char)13);
            ui.postDelayed(()->Emulator.setKeyData(android.view.KeyEvent.KEYCODE_ENTER,2,(char)13),180);
        });
        button.setOnClickListener(v->showView(cover.getVisibility()!=View.VISIBLE));
        android.widget.LinearLayout folders=new android.widget.LinearLayout(this);
        folders.setOrientation(android.widget.LinearLayout.VERTICAL);
        FrameLayout.LayoutParams fp=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
        root.addView(folders,fp);
        selectRom=new Button(this); folders.addView(selectRom); selectRom.setOnClickListener(v->pick(17));
        selectArt=new Button(this); folders.addView(selectArt); selectArt.setOnClickListener(v->pick(18));
        start=new Button(this);start.setText("Start Boris");folders.addView(start);start.setOnClickListener(v->stageBoris());
        Button run=new Button(this);run.setText("Demo");
        FrameLayout.LayoutParams dp=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.CENTER_HORIZONTAL);
        root.addView(run,dp);run.setOnClickListener(v->runDemo());
        setContentView(root);
        Emulator.surface=surface;
        cover.setVisibility(View.VISIBLE);
        reflectFolders();
    }
    private void startCore(){
        showView(false);
        if(started.compareAndSet(false,true))new Thread(()->{
            try {
                File dir=new File(getFilesDir(),"engine");
                copy(getAssets(),"engine",dir);
                String work=dir.getCanonicalPath(),plugins=work+"/plugins";
                for(String name:new String[]{"cfg","nvram","home","internal-artwork"})new File(dir,name).mkdirs();
                Emulator.init(getApplicationInfo().nativeLibraryDir,work+"/",1280,720);
                Emulator.setValueStr(3,0,"1.41.2 PicoChess-local-probe");
                Emulator.setValueStr(7,0,"English");
                Emulator.setValueStr(2,0,romName);
                Emulator.setValueStr(6,0,"boris");
                Emulator.setValueStr(5,0,"-verbose -skip_gameinfo -plugins -plugin picochessbridge -pluginspath "+plugins+
                    " -rompath "+work+"/roms -artpath "+work+"/user-artwork -cfg_directory "+work+"/cfg -nvram_directory "+work+"/nvram -homepath "+work+"/home");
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
