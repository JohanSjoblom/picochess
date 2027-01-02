package de.molli.picochess.original;

import android.app.Service;
import android.content.Intent;
import android.os.IBinder;
import android.os.Binder;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;
import android.util.Log;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
import java.nio.charset.StandardCharsets;

/** Original PicoChess runs in an app-owned backend process, never in the browser. */
public final class PicoCoreService extends Service {
    private static final String TAG = "PicoChessCore";
    private final IBinder binding = new Binder();
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile Thread worker;
    private volatile AndroidUciProcess.Launcher engineLauncher;
    private volatile boolean stopping;

    @Override public IBinder onBind(Intent intent) {
        if(intent==null||worker!=null||stopping)return null;
        String token=intent.getStringExtra("token");
        File privateDir=new File(getFilesDir(),"pico-core");
        try{
            if(!SessionLease.take(privateDir,token))return null;
        }catch(IllegalArgumentException|SecurityException invalid){return null;}
        worker=new Thread(()->runCore(privateDir,0,token),"picochess-python");
        worker.start();
        return binding;
    }

    @Override public boolean onUnbind(Intent intent) {
        stopBackend();
        return false;
    }

    @Override public void onTaskRemoved(Intent rootIntent) {
        stopBackend();
        super.onTaskRemoved(rootIntent);
    }

    private void preparePayload(File dir,String asset,File dest)throws IOException{
        VerifiedPayloadCache.prepare(dir,dest,()->getAssets().open(asset));
    }

    private void runCore(File dir, int port, String token) {
        try {
            if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("PicoChess state directory unavailable");
            File assets = new File(dir, "picochess-core.tar.gz");
            preparePayload(dir,"picochess-core.payload",assets);
            RetroUciProcess.retireAbandonedRuns(this);
            File stockfish = new File(getApplicationInfo().nativeLibraryDir, "libpico_stockfish.so");
            engineLauncher = new AndroidUciProcess.Launcher(this, stockfish, dir, token);
            if (stopping) return;
            if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
            Python.getInstance().getModule("android_launch")
                .callAttr("run", dir.getPath(), assets.getPath(), port, token, stockfish.getPath(), engineLauncher);
        } catch (Exception e) {
            // The token is not included in the diagnostic.
            Log.e(TAG, "Offline PicoChess backend failed", e);
            File diagnostic = new File(dir, "startup-error.txt");
            try (OutputStream out = new FileOutputStream(diagnostic, true)) {
                out.write(("\n" + e.getClass().getName() + ": " + e.getMessage()).getBytes(StandardCharsets.UTF_8));
            } catch (IOException ignored) {}
        } finally {
            if(engineLauncher!=null)engineLauncher.stopAll();
            finishCore();
        }
    }

    private void finishCore(){
        // This is only the private :core process, never the main Activity.
        new File(new File(getFilesDir(),"pico-core"),"ready.json").delete();
        Process.killProcess(Process.myPid());
    }

    private synchronized void stopBackend() {
        if(stopping)return;
        stopping=true;
        // Python normally saves its game and shuts down cleanly. A stuck native
        // engine or interpreter cannot leave this private service running.
        main.postDelayed(this::finishCore,5500);
        Thread running=worker;
        if(running==null){finishCore();return;}
        new Thread(()->{
            try{
                if(Python.isStarted())Python.getInstance().getModule("android_launch").callAttr("stop");
                running.join(3500);
            }catch(Exception ignored){
            }finally{
                if(engineLauncher!=null)engineLauncher.stopAll();
                finishCore();
            }
        },"pico-stop").start();
    }

    @Override public void onDestroy() { stopBackend(); super.onDestroy(); }
}
