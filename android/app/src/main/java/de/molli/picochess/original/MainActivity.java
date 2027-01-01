package de.molli.picochess.original;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.DocumentsContract;
import android.widget.Toast;
import android.content.ComponentName;
import android.content.Context;
import android.content.ServiceConnection;
import android.os.IBinder;
import android.net.Uri;
import android.os.Bundle;
import android.os.Build;
import android.graphics.Insets;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.FrameLayout;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import android.webkit.ValueCallback;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.security.SecureRandom;
import java.security.MessageDigest;
import org.json.JSONObject;
import java.util.Collections;
import java.util.concurrent.TimeUnit;

/** Only hosts Johans real client: no alternative HTML board or game state. */
public final class MainActivity extends Activity {
    private static final String HOST="127.0.0.1";
    private volatile long generation;
    private WebView web;
    private TextView status;
    private String cookieToken;
    private int port;
    private boolean started;
    private final java.util.concurrent.ExecutorService sessionWorker=java.util.concurrent.Executors.newSingleThreadExecutor();
    private volatile long sessionSequence;
    private boolean sessionBackground, sessionUiPaused;
    private long backgroundAt;
    private boolean launchOnStart=true;
    private String failure;
    private ServiceConnection coreConnection;
    private static final int PICK_ROMS=7102,PICK_ARTWORK=7104,PICK_DOS_FILE=7106;
    private ValueCallback<Uri[]> dosFileCallback;
    private boolean pickingDos, pickingPgn;
    private final java.util.concurrent.atomic.AtomicBoolean pgnImporting=new java.util.concurrent.atomic.AtomicBoolean();
    private final Handler externalTimer=new Handler(Looper.getMainLooper());
    private boolean front, pickingRetro;
    private String retroTicket;
    private EmbeddedMameView embeddedMame;
    private EngineViewFeed engineViewFeed;
    private boolean retroArtworkAvailable;
    private RetroFolders retroFolders;
    private ChessnutAndroidBridge boardBridge;
    private DgtBluetoothBridge dgtBridge;
    private MillenniumAndroidBridge millenniumBridge;
    private CertaboUsbBridge certaboBridge;
    private ChessnutEvoBridge evoBridge;
    private enum BoardMode {TOUCH, CHESSNUT, DGT_BLUETOOTH, MILLENNIUM, CERTABO_USB, CHESSNUT_EVO}
    private static BoardMode boardRoute(String path){
        if("/android/board/chessnut".equals(path))return BoardMode.CHESSNUT;
        if("/android/board/chessnut-evo".equals(path))return BoardMode.CHESSNUT_EVO;
        if("/android/board/dgt-bluetooth".equals(path))return BoardMode.DGT_BLUETOOTH;
        if("/android/board/millennium".equals(path))return BoardMode.MILLENNIUM;
        if("/android/board/certabo-usb".equals(path))return BoardMode.CERTABO_USB;
        if("/android/board/touch".equals(path))return BoardMode.TOUCH;
        return null;
    }
    private AlertDialog boardModeConfirmation;
    private boolean resumed, boardRestartPending, endProcessForBoardRestart;
    private static final String BOARD_HANDOFF = "pending-board-restart";
    private BoardMode coldBoardSelection, requestedBoardAfterExit;
    private int stoppedCorePid;
    private long restartAt, missingAt;
    private final Runnable boardRestartPoll=this::finishBoardRestart;
    private final BroadcastReceiver retroReceiver=new BroadcastReceiver(){
        @Override public void onReceive(Context context,Intent request){
            if(cookieToken==null||!cookieToken.equals(request.getStringExtra("secret")))return;
            if(EngineViewFeed.TOGGLE_ARTWORK.equals(request.getAction())){
                if(front&&resumed&&!pickingRetro&&!boardRestartPending&&!isFinishing()&&
                        !retroArtworkAvailable&&engineViewFeed!=null&&
                        engineViewFeed.toggle(request.getStringExtra("provider"))) {
                    android.util.Log.i("PicoEngineView","Artwork changed by physical board gesture");
                }
                return;
            }
            String ticket=request.getStringExtra("ticket");
            if(ticket==null||!ticket.matches("[a-f0-9]{32}"))return;
            if(RetroUciProcess.SESSION_PAUSE.equals(request.getAction())){
                if(ticket.equals(retroTicket)&&embeddedMame!=null)
                    embeddedMame.setSessionPaused(request.getBooleanExtra("paused",false));
                return;
            }
            if(RetroUciProcess.CLOSE.equals(request.getAction())){
                if(ticket.equals(retroTicket))closeEmbeddedMame();
                return;
            }
            if(RetroUciProcess.TOGGLE_ARTWORK.equals(request.getAction())){
                if(ticket.equals(retroTicket)&&front&&resumed&&!pickingRetro&&
                        !boardRestartPending&&!isFinishing()&&retroArtworkAvailable&&embeddedMame!=null){
                    embeddedMame.show(!embeddedMame.isShowing());
                    android.util.Log.i("PicoRetro", "Artwork changed by physical board gesture");
                }
                return;
            }
            if(RetroUciProcess.START.equals(request.getAction())&&
                    RetroUciProcess.control(MainActivity.this,ticket).isDirectory())
                runRetro(request,ticket);
        }
    };

    /** API 24–32 lack RECEIVER_NOT_EXPORTED. The manifest declares a
     * signature-level permission, and the receiver additionally validates the
     * private session token. Lint cannot infer the dynamic applicationId
     * permission string, so only this compatibility registration is annotated. */
    @android.annotation.SuppressLint("UnspecifiedRegisterReceiverFlag")
    private void registerLegacyInternalReceiver(IntentFilter filter,String privateEvents){
        if(Build.VERSION.SDK_INT>=33)throw new IllegalStateException("Legacy receiver on modern Android");
        if(!privateEvents.equals(getPackageName()+".permission.INTERNAL_EVENTS"))
            throw new SecurityException("Invalid private receiver permission");
        registerReceiver(retroReceiver,filter,privateEvents,null);
    }

    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        // The native snapshot must exist before starting the private Python core.
        boardBridge=new ChessnutAndroidBridge(this);
        evoBridge=new ChessnutEvoBridge(this);
        dgtBridge=new DgtBluetoothBridge(this);
        millenniumBridge=new MillenniumAndroidBridge(this);
        certaboBridge=new CertaboUsbBridge(this,()->{
            if(boardRestartPending){
                externalTimer.removeCallbacks(boardRestartPoll);
                externalTimer.post(boardRestartPoll);
            }
        });
        // Persisted categories must never arm two independent transports.
        leaveOtherBoards(activeBoardMode(),false);
        retroFolders=new RetroFolders(this);
        IntentFilter filter=new IntentFilter(RetroUciProcess.START);
        filter.addAction(RetroUciProcess.CLOSE);
        filter.addAction(RetroUciProcess.SESSION_PAUSE);
        filter.addAction(RetroUciProcess.TOGGLE_ARTWORK);
        filter.addAction(EngineViewFeed.TOGGLE_ARTWORK);
        // A signature permission protects same-app cross-process events even on
        // API 24–32 where RECEIVER_NOT_EXPORTED was not yet available.
        String privateEvents=getPackageName()+".permission.INTERNAL_EVENTS";
        if(Build.VERSION.SDK_INT>=33)registerReceiver(retroReceiver,filter,privateEvents,null,Context.RECEIVER_NOT_EXPORTED);
        else registerLegacyInternalReceiver(filter,privateEvents);
        failure=state==null ? null : state.getString("pico_failure");
        launchOnStart=failure==null;
        android.content.SharedPreferences handoff=getSharedPreferences(BOARD_HANDOFF,MODE_PRIVATE);
        String next=handoff.getString("mode",null);
        if(next!=null&&handoff.edit().remove("mode").commit()){
            try{coldBoardSelection=BoardMode.valueOf(next);launchOnStart=false;}
            catch(IllegalArgumentException ignored){}
        }
        if(failure!=null)showStatus(failure,true);
    }

    @Override protected void onStart(){
        super.onStart();
        front=true;
        if(launchOnStart&&!boardRestartPending&&!isFinishing())launch();
    }

    @Override protected void onSaveInstanceState(Bundle state){
        super.onSaveInstanceState(state);
        if(failure!=null)state.putString("pico_failure",failure);
    }

    private Intent serviceIntent(){
        return new Intent().setClassName(this,getPackageName()+".PicoCoreService");
    }

    private void showStatus(String message,boolean offerRetry){
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        int p=(int)(22*getResources().getDisplayMetrics().density+.5f);
        l.setPadding(p,p,p,p);
        TextView title=new TextView(this);title.setText("PicoChess");title.setTextSize(27);l.addView(title);
        status=new TextView(this);status.setText(message);status.setTextSize(17);l.addView(status);
        if(offerRetry){
            Button retry=new Button(this);retry.setText(getString(R.string.retry));l.addView(retry);
            retry.setOnClickListener(v->launch());
        }
        fitContent(l);
    }

    private static String token(){
        byte[] bytes=new byte[32];new SecureRandom().nextBytes(bytes);
        StringBuilder out=new StringBuilder(64);
        for(byte b:bytes){
            out.append(Character.forDigit((b>>>4)&15,16));
            out.append(Character.forDigit(b&15,16));
        }
        return out.toString();
    }

    private static String digest(String value){
        try {
            byte[] binary=MessageDigest.getInstance("SHA-256").digest(value.getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            StringBuilder out=new StringBuilder(64);
            for(byte b:binary){out.append(Character.forDigit((b>>>4)&15,16));out.append(Character.forDigit(b&15,16));}
            return out.toString();
        }catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}
    }

    private void launch(){
        if(started)return;
        long g=++generation;
        launchOnStart=false;
        failure=null;
        showStatus(getString(R.string.starting),false);
        started=true;
        startSessionKeeper();
        final String secret=token();
        cookieToken=secret;
        new Thread(()->{
            try{
                File directory=new File(getFilesDir(),"pico-core");
                File ready=new File(directory,"ready.json");
                SessionLease.issue(directory,secret);
                String session=digest(secret);
                runOnUiThread(()->{
                    if(generation==g && !isFinishing())bindCore(g,secret);
                    else SessionLease.revoke(directory,secret);
                });
                long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(50);
                while(generation==g && System.nanoTime()<until){
                    if (ready.isFile()){
                        int bound=readPort(ready,session);
                        if(bound>0&&probe(bound,secret)){
                            runOnUiThread(()->{
                                if(generation==g && !isFinishing()) openWeb(bound,secret);
                            });
                            return;
                        }
                    }
                    Thread.sleep(250);
                }
                fail(g,getString(R.string.engine_not_ready));
            }catch(InterruptedException e){Thread.currentThread().interrupt();}
            catch(IOException|RuntimeException e){fail(g,getString(R.string.start_failed));}
        },"pico-local-start").start();
    }

    private void bindCore(long g,String secret){
        ServiceConnection c=new ServiceConnection(){
            @Override public void onServiceConnected(ComponentName name,IBinder binder){}
            @Override public void onServiceDisconnected(ComponentName name){
                fail(g,getString(R.string.service_ended));
            }
            @Override public void onBindingDied(ComponentName name){onServiceDisconnected(name);}
            @Override public void onNullBinding(ComponentName name){
                fail(g,getString(R.string.service_no_session));
            }
        };
        try{
            boolean bound=bindService(serviceIntent().putExtra("token",secret),c,Context.BIND_AUTO_CREATE);
            if(bound)coreConnection=c;
            else{
                // Android asks clients to release the binding even on a failed bind.
                try{unbindService(c);}catch(IllegalArgumentException ignored){}
                fail(g,getString(R.string.service_bind_error));
            }
        }catch(RuntimeException e){fail(g,getString(R.string.service_bind_error));}
    }

    private static int readPort(File mark,String session){
        try(FileInputStream in=new FileInputStream(mark)){
            byte[] buf=new byte[512];int n=in.read(buf);
            if(n<1||in.read()!=-1)return -1;
            JSONObject json=new JSONObject(new String(buf,0,n,java.nio.charset.StandardCharsets.US_ASCII));
            if(!session.equals(json.optString("session")))return -1;
            int port=json.optInt("port",-1);
            return port>0&&port<=65535?port:-1;
        }catch(IOException|org.json.JSONException e){return -1;}
    }

    private static boolean probe(int port,String secret){
        HttpURLConnection conn=null;
        try{
            conn=(HttpURLConnection)new URL("http://"+HOST+":"+port+"/info?action=get_system_info").openConnection(Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestProperty("Cookie","pico_session="+secret);
            conn.setConnectTimeout(600);conn.setReadTimeout(600);
            if(conn.getResponseCode()!=200)return false;
            try(InputStream in=conn.getInputStream(); ByteArrayOutputStream bytes=new ByteArrayOutputStream()){
                byte[] chunk=new byte[2048];
                for(int n;(n=in.read(chunk))!=-1;){
                    if(bytes.size()+n>65536)return false;
                    bytes.write(chunk,0,n);
                }
                JSONObject info=new JSONObject(bytes.toString("UTF-8"));
                return info.has("has_board")&&!info.optString("engine_name","").trim().isEmpty();
            }
        }catch(IOException|org.json.JSONException e){return false;}
        finally{if(conn!=null)conn.disconnect();}
    }

    private void fail(long g,String message){
        runOnUiThread(()->{
            if(generation==g && !isFinishing()){
                stopCore();failure=message;showStatus(message,true);
            }
        });
    }

    private void openWeb(int bound,String secret){
        port=bound;
        String origin="http://"+HOST+":"+bound;
        CookieManager cookies=CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setCookie(origin,"pico_session="+secret+"; Path=/; HttpOnly; SameSite=Strict",ok->{
            if(!started||!secret.equals(cookieToken)||isFinishing())return;
            if(!ok){fail(generation,getString(R.string.web_open_failed));return;}
            web=new WebView(this);
            web.setOnTouchListener((view,event)->sessionUiPaused);
            cookies.setAcceptThirdPartyCookies(web,false);
            String appVersion = "unknown";
            try {
                String installed = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
                if (installed != null && installed.matches("[A-Za-z0-9._+-]{1,48}")) appVersion = installed;
            } catch (android.content.pm.PackageManager.NameNotFoundException ignored) {}
            String evoAgent=evoBridge!=null&&evoBridge.available()?" PicoEvoBoard/1":"";
            if(evoBridge!=null&&evoBridge.enabled())evoAgent+=" PicoEvoSelected/1";
            web.getSettings().setUserAgentString(web.getSettings().getUserAgentString()+" PicoChessAndroid/"+appVersion+evoAgent);
            web.getSettings().setJavaScriptEnabled(true);
            web.getSettings().setDomStorageEnabled(true);
            web.getSettings().setAllowFileAccess(false);
            web.getSettings().setAllowContentAccess(false);
            web.getSettings().setSupportMultipleWindows(false);
            // Original move announcements are locally generated and selected by
            // the user. No arbitrary remote page shares this WebView.
            web.getSettings().setMediaPlaybackRequiresUserGesture(false);
            web.setWebChromeClient(new WebChromeClient(){
                @Override public boolean onShowFileChooser(WebView view,ValueCallback<Uri[]> callback,FileChooserParams params){
                    if(view!=web||!front||view.getUrl()==null||!local(Uri.parse(view.getUrl()),bound)||dosFileCallback!=null)return false;
                    boolean zip=false,pgn=false;
                    for(String type:params.getAcceptTypes()){
                        if(".zip".equalsIgnoreCase(type)||"application/zip".equalsIgnoreCase(type))zip=true;
                        if("application/x-picochess-pgn".equalsIgnoreCase(type))pgn=true;
                    }
                    if((!zip&&!pgn)||params.isCaptureEnabled()||params.getMode()!=FileChooserParams.MODE_OPEN)return false;
                    // Read one document selected by the user into the authenticated private
                    // backend, not content:// access for general WebView JavaScript.
                    dosFileCallback=callback;pickingDos=true;pickingPgn=pgn;
                    Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT);
                    picker.addCategory(Intent.CATEGORY_OPENABLE);picker.setType("*/*");
                    picker.putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"application/zip","application/x-zip-compressed","application/octet-stream"});
                    try{startActivityForResult(picker,PICK_DOS_FILE);return true;}
                    catch(RuntimeException bad){dosFileCallback=null;pickingDos=false;pickingPgn=false;callback.onReceiveValue(null);return true;}
                }
            });
            web.setWebViewClient(new WebViewClient(){
                @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest req){
                    Uri target=req.getUrl();
                    if(!local(target,bound))return true;
                    String path=target.getPath();
                    BoardMode board=boardRoute(path);
                    boolean showArtwork="/android/retro/show-artwork".equals(path);
                    if(board!=null||showArtwork||"/android/retro/choose-roms".equals(path)||
                       "/android/retro/choose-artwork".equals(path)){
                        String cookie=cookies.getCookie(origin);
                        String ref=w.getUrl();
                        if(req.isForMainFrame()&&"GET".equals(req.getMethod())&&front&&
                            ref!=null&&local(Uri.parse(ref),bound)&&cookie!=null&&
                            java.util.Arrays.asList(cookie.split(";\\s*")).contains("pico_session="+secret)){
                            if(board!=null){
                                if(target.getEncodedQuery()==null&&target.getEncodedFragment()==null)
                                    externalTimer.post(()->{
                                        if(board==BoardMode.CHESSNUT_EVO)openEvoOptions(secret);
                                        else selectBoardMode(board,secret);
                                    });
                            }else if(showArtwork){
                                if(!pickingRetro&&target.getEncodedQuery()==null&&target.getEncodedFragment()==null)
                                    showEngineArtwork();
                            }else pickRetro("/android/retro/choose-roms".equals(path)?PICK_ROMS:PICK_ARTWORK);
                        }
                        return true;
                    }
                    return false;
                }
                @Override public void onPageFinished(WebView view,String url){
                    if(view==web&&local(Uri.parse(url),bound)){
                        view.evaluateJavascript("if(!window.picoAndroidDOS&&!document.getElementById('picoDosLauncherSource')){let s=document.createElement('script');s.id='picoDosLauncherSource';s.src='/android/dos/ui/launcher.js';document.head.append(s)}",null);
                        updateArtworkButton();
                        if(sessionUiPaused)view.evaluateJavascript("window.picoAndroidSetSessionPaused?.(true)",null);
                    }
                }
                @Override public boolean onRenderProcessGone(WebView view,RenderProcessGoneDetail detail){
                    if(view==web){
                        stopCore();
                        if(!isFinishing()){
                            failure=getString(R.string.web_stopped);
                            showStatus(failure,true);
                        }
                    }
                    return true;
                }
                @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest req){
                    String scheme=req.getUrl().getScheme();
                    if(local(req.getUrl(),bound)||"data".equals(scheme)||"blob".equals(scheme))return null;
                    return new WebResourceResponse("text/plain","utf-8",403,"Blocked",
                        Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
                }
            });
            fitContent(web);
            if(web.getParent() instanceof FrameLayout)
                engineViewFeed=new EngineViewFeed(this,externalTimer,(FrameLayout)web.getParent(),
                    bound,secret,this::updateArtworkButton);
            web.loadUrl(origin+"/");
            if(sessionBackground){
                suspendWebSession();
                requestSessionState(true,0);
            }
        });
    }

    private boolean allowBoardModeRequest(String expectedToken){
        return started&&front&&!isFinishing()&&!isDestroyed()&&!pickingRetro&&
                expectedToken.equals(cookieToken)&&boardBridge!=null&&dgtBridge!=null&&
                millenniumBridge!=null&&certaboBridge!=null&&evoBridge!=null;
    }

    private BoardMode activeBoardMode(){
        if(evoBridge!=null&&evoBridge.enabled())return BoardMode.CHESSNUT_EVO;
        if(certaboBridge!=null&&certaboBridge.enabled())return BoardMode.CERTABO_USB;
        if(millenniumBridge!=null&&millenniumBridge.enabled())return BoardMode.MILLENNIUM;
        if(dgtBridge!=null&&dgtBridge.enabled())return BoardMode.DGT_BLUETOOTH;
        if(boardBridge!=null&&boardBridge.enabled())return BoardMode.CHESSNUT;
        return BoardMode.TOUCH;
    }

    private boolean boardPermissionPending(){
        return (boardBridge!=null&&boardBridge.permissionPending())||
            (dgtBridge!=null&&dgtBridge.permissionPending())||
            (millenniumBridge!=null&&millenniumBridge.permissionPending())||
            (certaboBridge!=null&&certaboBridge.permissionPending());
    }

    private void leaveOtherBoards(BoardMode mode,boolean reset){
        if(mode!=BoardMode.CHESSNUT&&boardBridge.enabled()){
            if(reset)boardBridge.chooseTouch();
            else boardBridge.leaveForOtherBoard();
        }
        if(mode!=BoardMode.DGT_BLUETOOTH)dgtBridge.leave(reset);
        if(mode!=BoardMode.MILLENNIUM)millenniumBridge.leave(reset);
        if(mode!=BoardMode.CERTABO_USB)certaboBridge.leave(reset);
        if(mode!=BoardMode.CHESSNUT_EVO)evoBridge.leave();
    }

    private void openBoardChooser(BoardMode mode){
        switch(mode){
            case CHESSNUT: boardBridge.chooseChessnut(); break;
            case DGT_BLUETOOTH: dgtBridge.enableAndChoose(); break;
            case MILLENNIUM: millenniumBridge.enableAndChoose(); break;
            case CERTABO_USB: certaboBridge.enableAndChoose(); break;
            case CHESSNUT_EVO: evoBridge.enable(); break;
            case TOUCH: break;
        }
    }

    private void openEvoOptions(String token){
        if(!allowBoardModeRequest(token)||boardModeConfirmation!=null||!evoBridge.available())return;
        showBoardDialog(new AlertDialog.Builder(this).setTitle(R.string.board_evo_title)
            .setItems(new String[]{"Connect","LED Colors"},(dialog, which)->{
                if(boardModeConfirmation!=dialog)return;
                // The old dialog's dismiss listener may be queued after the selection callback.
                boardModeConfirmation=null;
                externalTimer.post(()->{
                    if(!allowBoardModeRequest(token)||!evoBridge.available())return;
                    if(which==0)selectBoardMode(BoardMode.CHESSNUT_EVO,token);
                    else showBoardDialog(ChessnutEvoColorDialog.create(this,evoBridge));
                });
            }).setNegativeButton(android.R.string.cancel,null).create());
    }

    private void showBoardDialog(AlertDialog dialog){
        if(boardModeConfirmation!=null)return;
        boardModeConfirmation=dialog;
        dialog.setOnDismissListener(d->{if(boardModeConfirmation==dialog)boardModeConfirmation=null;});
        dialog.show();
    }

    private void selectBoardMode(BoardMode mode,String expectedToken){
        if(!allowBoardModeRequest(expectedToken)||boardModeConfirmation!=null)return;
        if(mode==BoardMode.CHESSNUT_EVO&&!evoBridge.available())return;
        if(mode==activeBoardMode()){
            openBoardChooser(mode);
            return;
        }
        int title;
        switch(mode){
            case CHESSNUT: title=R.string.board_chessnut_title; break;
            case DGT_BLUETOOTH: title=R.string.board_dgt_bluetooth_title; break;
            case MILLENNIUM: title=R.string.board_millennium_title; break;
            case CERTABO_USB: title=R.string.board_certabo_usb_title; break;
            case CHESSNUT_EVO: title=R.string.board_evo_title; break;
            default: title=R.string.board_touch_title;
        }
        AlertDialog confirm=new AlertDialog.Builder(this).setTitle(title)
            .setMessage(mode==BoardMode.CHESSNUT_EVO?R.string.board_evo_warning:R.string.board_change_restart)
            .setCancelable(false)
            .setNegativeButton(android.R.string.cancel,(d,i)->
                android.util.Log.i("PicoBoardSwitch","Cancelled change to "+mode))
            .setPositiveButton(R.string.board_change_continue,(d,i)->{
                if(!allowBoardModeRequest(expectedToken)||mode==activeBoardMode())return;
                if(mode==BoardMode.CHESSNUT_EVO&&!evoBridge.enable())return;
                android.util.Log.i("PicoBoardSwitch","Confirmed change to "+mode);
                leaveOtherBoards(mode,mode==BoardMode.TOUCH);
                if(mode!=BoardMode.CHESSNUT_EVO)openBoardChooser(mode);
                beginBoardRestart();
            }).create();
        boardModeConfirmation=confirm;
        confirm.setOnDismissListener(d->{if(boardModeConfirmation==confirm)boardModeConfirmation=null;});
        confirm.show();
    }

    private int runningCorePid(){
        ActivityManager m=(ActivityManager)getSystemService(Context.ACTIVITY_SERVICE);
        if(m==null)return -1;
        try{
            java.util.List<ActivityManager.RunningAppProcessInfo> processes=m.getRunningAppProcesses();
            if(processes==null)return -1;
            String name=getPackageName()+":core";
            for(ActivityManager.RunningAppProcessInfo p:processes)
                if(p.uid==getApplicationInfo().uid&&name.equals(p.processName))return p.pid;
            return 0;
        }catch(RuntimeException ignored){return -1;}
    }

    private void beginBoardRestart(){
        stoppedCorePid=runningCorePid();
        boardRestartPending=true;restartAt=SystemClock.elapsedRealtime();missingAt=0L;
        stopCore();
        launchOnStart=false;
        showStatus(getString(R.string.board_wait_restart),false);
        externalTimer.removeCallbacks(boardRestartPoll);
        externalTimer.postDelayed(boardRestartPoll,180);
    }

    private void finishBoardRestart(){
        if(!boardRestartPending||isFinishing()||isDestroyed()||!front||!resumed||boardPermissionPending())return;
        long now=SystemClock.elapsedRealtime(), elapsed=now-restartAt;
        int pid=runningCorePid();
        if(stoppedCorePid>0&&pid==0){
            if(missingAt==0L)missingAt=now;
        }else missingAt=0L;
        boolean oldGone=missingAt!=0L&&now-missingAt>=150L;
        // The private core stops itself, with a 5.5 second watchdog. On
        // Android variants without its process-list entry, wait past that watchdog.
        boolean fallback=elapsed>=6100L&&(stoppedCorePid<=0||pid<0||pid==0);
        if(oldGone||fallback){
            boardRestartPending=false;
            BoardMode afterExit=requestedBoardAfterExit;
            requestedBoardAfterExit=null;
            if(afterExit==null){
                launch();
            }else if(!relaunchForBoard(afterExit)){
                failure=getString(R.string.board_restart_timeout);
                showStatus(failure,false);
            }
        }else if(elapsed>=8000L&&pid>0){
            requestedBoardAfterExit=null;
            boardRestartPending=false;
            failure=getString(R.string.board_restart_timeout);
            showStatus(failure,true);
        }else externalTimer.postDelayed(boardRestartPoll,220);
    }

    private boolean relaunchForBoard(BoardMode mode){
        android.content.SharedPreferences handoff=getSharedPreferences(BOARD_HANDOFF,MODE_PRIVATE);
        if(!handoff.edit().putString("mode",mode.name()).commit())return false;
        try{
            startActivity(new Intent(this,BoardRestartActivity.class)
                .putExtra(BoardRestartActivity.PREVIOUS_PID,android.os.Process.myPid()));
        }catch(RuntimeException failure){
            handoff.edit().remove("mode").commit();
            return false;
        }
        endProcessForBoardRestart=true;
        finish();
        return true;
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){
        super.onRequestPermissionsResult(code,permissions,results);
        boolean handled=false;
        if(code==ChessnutBle.REQUEST&&boardBridge!=null){boardBridge.permissionResult();handled=true;}
        if(code==DgtBluetoothBridge.REQUEST_BT&&dgtBridge!=null){dgtBridge.permissionResult();handled=true;}
        if(code==MillenniumAndroidBridge.REQUEST_BT&&millenniumBridge!=null){millenniumBridge.permissionResult();handled=true;}
        if(handled&&boardRestartPending){
            externalTimer.removeCallbacks(boardRestartPoll);
            externalTimer.post(boardRestartPoll);
        }
    }

    private static String retroFolderKey(int code){
        return code==PICK_ARTWORK?RetroFolders.ARTWORK:RetroFolders.ROMS;
    }

    private void pickRetro(int code){
        if(pickingRetro||retroTicket!=null||!front||isFinishing()||isDestroyed()||!started)return;
        pickingRetro=true;
        Uri initial=retroFolders.previous(retroFolderKey(code));
        if(initial==null)initial=retroFolders.previous(RetroFolders.INSTALL);
        Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
            .addFlags(RetroFolders.READ|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
                |Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
        if(initial!=null&&Build.VERSION.SDK_INT>=26)
            picker.putExtra(DocumentsContract.EXTRA_INITIAL_URI,initial);
        try{startActivityForResult(picker,code);}
        catch(RuntimeException fail){pickingRetro=false;Toast.makeText(this,R.string.retro_picker_failed,Toast.LENGTH_LONG).show();}
    }

    private void retroMark(String ticket,String marker){
        try {
            File control=RetroUciProcess.control(this,ticket);
            if(control.isDirectory())new File(control,marker).createNewFile();
        }catch(IOException|RuntimeException ignored){}
    }

    private void runRetro(Intent request,String ticket){
        runRetro(request,ticket,SystemClock.elapsedRealtime()+4800);
    }

    private void runRetro(Intent request,String ticket,long deadline){
        if(cookieToken==null||!cookieToken.equals(request.getStringExtra("secret"))||
                !RetroUciProcess.control(this,ticket).isDirectory())return;
        if((!front&&!sessionBackground)||pickingRetro||web==null||
                !(web.getParent() instanceof FrameLayout)){
            retroMark(ticket,"returned");
            return;
        }
        if(retroTicket!=null||EmbeddedMameView.workerRunning(this)){
            if(SystemClock.elapsedRealtime()<deadline){
                externalTimer.postDelayed(()->runRetro(request,ticket,deadline),100);
            }else retroMark(ticket,"returned");
            return;
        }
        String machine=request.getStringExtra("machine"),cli=request.getStringExtra("cli");
        if(machine==null||!machine.matches("[a-z0-9_]{1,48}")||cli==null||cli.length()>4096){
            retroMark(ticket,"returned");return;
        }
        try{
            if(engineViewFeed!=null)engineViewFeed.hide();
            embeddedMame=new EmbeddedMameView(this,(FrameLayout)web.getParent());
            File workDir=new File(RetroUciProcess.control(this,ticket),"session");
            retroTicket=ticket;
            boolean artwork=request.getBooleanExtra("artwork",false);
            embeddedMame.start(ticket,machine,workDir,cli,request.getBooleanExtra("sound",false),artwork,()->{
                if(ticket.equals(retroTicket)){
                    retroMark(ticket,"returned");
                    closeEmbeddedMame();
                }
            },()->requestNextRetroView(ticket));
            retroArtworkAvailable=artwork;
            updateArtworkButton();
            if(retroArtworkAvailable) embeddedMame.show(true);
        }catch(IOException|RuntimeException fail){
            closeEmbeddedMame();
            retroMark(ticket,"returned");
            Toast.makeText(this,fail.getMessage()==null?getString(R.string.retro_start_failed):
                fail.getMessage(),Toast.LENGTH_LONG).show();
        }
    }

    private void requestNextRetroView(String ticket){
        if(!front || pickingRetro || !ticket.equals(retroTicket) || web==null ||
            !retroArtworkAvailable || embeddedMame==null || !embeddedMame.isShowing()) return;
        // The WebView's host-only session cookie authenticates the same POST as System → Retro View.
        web.evaluateJavascript("fetch('/channel',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'action=rview'}).catch(function(){})",null);
    }

    private void showEngineArtwork(){
        if(retroArtworkAvailable&&embeddedMame!=null)embeddedMame.show(true);
        else if(retroTicket==null&&engineViewFeed!=null&&engineViewFeed.available())engineViewFeed.show();
        else if(web!=null)web.evaluateJavascript("if(window.picoAndroidDOS?.available()) window.picoAndroidDOS.show()",null);
    }

    private void updateArtworkButton(){
        boolean available=retroTicket!=null?retroArtworkAvailable:(engineViewFeed!=null&&engineViewFeed.available());
        if(web!=null)web.evaluateJavascript("window.picoAndroidArtworkAvailable=("+available+"||!!window.picoAndroidDOS?.available());"+
            "if(window.picoSetArtworkAvailable)window.picoSetArtworkAvailable(window.picoAndroidArtworkAvailable);",null);
    }

    private void closeEmbeddedMame(){
        if(embeddedMame!=null){embeddedMame.close();embeddedMame=null;}
        boolean hadRetro=retroTicket!=null;
        retroTicket=null;
        retroArtworkAvailable=false;
        if(hadRetro)updateArtworkButton();
    }

    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data){
        super.onActivityResult(requestCode,resultCode,data);
        if(requestCode==PICK_DOS_FILE){
            ValueCallback<Uri[]> callback=dosFileCallback;dosFileCallback=null;pickingDos=false;
            boolean pgn=pickingPgn;pickingPgn=false;
            if(callback!=null)callback.onReceiveValue(null); // no URI is exposed to page JavaScript
            Uri uri=data==null?null:data.getData();
            if(resultCode==RESULT_OK&&uri!=null&&"content".equals(uri.getScheme())&&started&&port>0&&cookieToken!=null){
                final int currentPort=port;final String currentToken=cookieToken;
                if(pgn){
                    if(!pgnImporting.compareAndSet(false,true))return;
                    Toast.makeText(this,german()?"PGN-Sammlung wird importiert …":"Importing PGN collection …",Toast.LENGTH_LONG).show();
                    final long currentGeneration=generation;
                    new Thread(()->importPgnDocument(uri,currentPort,currentToken,currentGeneration),"pico-pgn-import").start();
                }else new Thread(()->importDosDocument(uri,currentPort,currentToken),"pico-private-dos-import").start();
            }
            return;
        }
        if(requestCode==PICK_ROMS||requestCode==PICK_ARTWORK){
            pickingRetro=false;
            if(resultCode==RESULT_OK&&data!=null&&data.getData()!=null){
                try{retroFolders.select(data.getData(),data.getFlags(),retroFolderKey(requestCode));}
                catch(IOException|RuntimeException e){
                    Toast.makeText(this,R.string.retro_folder_failed,Toast.LENGTH_LONG).show();
                }
            }
            if(web!=null)web.evaluateJavascript("window.dispatchEvent(new Event('picoRetroFoldersChanged'))",null);
        }
    }

    private void importDosDocument(Uri uri,int targetPort,String token){
        HttpURLConnection conn=null; String error=null;
        try (InputStream input=getContentResolver().openInputStream(uri)) {
            if(input==null)throw new IOException("Private DOS ZIP could not be opened");
            if(!token.equals(cookieToken)||targetPort!=port)throw new IOException("PicoChess session changed");
            String origin="http://"+HOST+":"+targetPort;
            conn=(HttpURLConnection)new URL(origin+"/android/dos/import").openConnection(Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(5000);conn.setReadTimeout(20000);
            conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setChunkedStreamingMode(65536);
            conn.setRequestProperty("Cookie","pico_session="+token);conn.setRequestProperty("Origin",origin);
            conn.setRequestProperty("Content-Type","application/zip");
            try(java.io.OutputStream out=conn.getOutputStream()){
                byte[] buffer=new byte[65536];int n;long size=0;
                while((n=input.read(buffer))!=-1){
                    size+=n;if(size>48L*1024*1024)throw new IOException("Private DOS ZIP is too large");
                    out.write(buffer,0,n);
                }
            }
            if(conn.getResponseCode()!=200)throw new IOException("Private DOS ZIP rejected; check the supported original edition");
        }catch(Exception e){error=e.getMessage()==null?"Private DOS ZIP import failed":e.getMessage();}
        finally{if(conn!=null)conn.disconnect();}
        final String result=error;
        runOnUiThread(()->{
            if(web==null||!started||!token.equals(cookieToken)||targetPort!=port)return;
            if(result==null)web.evaluateJavascript("window.picoAndroidDOS?.refreshImport()",null);
            else Toast.makeText(this,result,Toast.LENGTH_LONG).show();
        });
    }

    private static boolean german(){return "de".equals(java.util.Locale.getDefault().getLanguage());}

    /** The optional user-provided PGN/audio collection stays entirely in app-private storage.
     * The WebView never receives the selected content URI. The native picker stages the
     * validated document and calls the existing authenticated local importer with an empty body. */
    private void importPgnDocument(Uri uri,int targetPort,String token,long targetGeneration){
        File inbox=new File(getFilesDir(),"pico-pgn-import"), upload=new File(inbox,"upload.zip");
        HttpURLConnection conn=null; String error=null; JSONObject result=null;
        try{
            if(generation!=targetGeneration||!token.equals(cookieToken)||targetPort!=port)throw new IOException("PicoChess session changed");
            if(!inbox.isDirectory()&&!inbox.mkdirs())throw new IOException("No storage for the PGN import");
            long available=inbox.getUsableSpace()-200L*1024*1024;
            try(InputStream input=getContentResolver().openInputStream(uri);java.io.OutputStream out=new java.io.FileOutputStream(upload)){
                if(input==null)throw new IOException("PGN ZIP could not be opened");
                byte[] buffer=new byte[262144]; long size=0; int n;
                while((n=input.read(buffer))!=-1){
                    size+=n;
                    if(size>3L*1024*1024*1024)throw new IOException("PGN ZIP is too large");
                    if(size>available)throw new IOException(german()?"Zu wenig freier Speicher":"Not enough free storage");
                    out.write(buffer,0,n);
                }
            }
            if(generation!=targetGeneration||!token.equals(cookieToken)||targetPort!=port)throw new IOException("PicoChess session changed");
            String origin="http://"+HOST+":"+targetPort;
            conn=(HttpURLConnection)new URL(origin+"/android/pgn/import").openConnection(Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(5000);conn.setReadTimeout(900000);
            conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setFixedLengthStreamingMode(0);
            conn.setRequestProperty("Cookie","pico_session="+token);conn.setRequestProperty("Origin",origin);
            conn.getOutputStream().close();int code=conn.getResponseCode();
            ByteArrayOutputStream body=new ByteArrayOutputStream();
            try(InputStream response=code==200?conn.getInputStream():conn.getErrorStream()){
                if(response!=null){byte[] buffer=new byte[4096];int n;while(body.size()<65536&&(n=response.read(buffer,0,Math.min(buffer.length,65536-body.size())))!=-1)body.write(buffer,0,n);}
            }
            JSONObject answer=new JSONObject(new String(body.toByteArray(),java.nio.charset.StandardCharsets.UTF_8));
            if(code!=200)throw new IOException(answer.optString("error","PGN ZIP rejected"));
            result=answer;
        }catch(Exception e){error=e.getMessage()==null?"PGN import failed":e.getMessage();}
        finally{if(conn!=null)conn.disconnect();upload.delete();inbox.delete();pgnImporting.set(false);}
        final boolean success=result!=null; final String message;
        if(success){int games=result.optInt("games",0),audio=result.optInt("audio",0);
            message=german()?"PGN-Sammlung importiert: "+games+" Partien, "+audio+" Tondateien":"PGN collection imported: "+games+" games, "+audio+" audio files";
        }else message=(german()?"PGN-Import fehlgeschlagen: ":"PGN import failed: ")+error;
        runOnUiThread(()->{
            if(generation!=targetGeneration||web==null||!started||!token.equals(cookieToken)||targetPort!=port)return;
            if(success)web.evaluateJavascript("window.dispatchEvent(new Event('picoPgnImported'))",null);
            Toast.makeText(this,message,Toast.LENGTH_LONG).show();
        });
    }

    /** Hide the empty BOOX-specific System UI strip without hiding navigation. */
    private void hideEmptyBooxStatusBar(){
        if(Build.VERSION.SDK_INT<30||
                !Build.MODEL.replaceAll("[^A-Za-z0-9]","").equalsIgnoreCase("NoteAir4C"))return;
        WindowInsetsController bars=getWindow().getInsetsController();
        if(bars!=null){
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            bars.hide(WindowInsets.Type.statusBars());
        }
    }

    @Override public void onWindowFocusChanged(boolean hasFocus){
        super.onWindowFocusChanged(hasFocus);
        if(hasFocus)hideEmptyBooxStatusBar();
    }

    private void fitContent(View view){
        FrameLayout root=new FrameLayout(this);
        root.addView(view,new FrameLayout.LayoutParams(-1,-1));
        if(Build.VERSION.SDK_INT>=35)root.setOnApplyWindowInsetsListener((v,insets)->{
            Insets safe=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
            v.setPadding(safe.left,safe.top,safe.right,safe.bottom);
            return WindowInsets.CONSUMED;
        });
        setContentView(root);
        root.requestApplyInsets();
    }

    private static boolean local(Uri u,int port){
        return "http".equals(u.getScheme())&&HOST.equals(u.getHost())&&u.getPort()==port&&u.getUserInfo()==null;
    }

    private void stopCore(){
        ++generation;
        ++sessionSequence;
        if(dosFileCallback!=null){dosFileCallback.onReceiveValue(null);dosFileCallback=null;}
        pickingDos=false;pickingPgn=false;
        sessionBackground=false;sessionUiPaused=false;
        stopService(new Intent(this,PicoSessionService.class));
        if(engineViewFeed!=null){engineViewFeed.close();engineViewFeed=null;}
        closeEmbeddedMame();
        ServiceConnection link=coreConnection;coreConnection=null;
        if(link!=null){
            try{unbindService(link);}catch(IllegalArgumentException ignored){}
        }
        SessionLease.revoke(new File(getFilesDir(),"pico-core"),cookieToken);
        started=false;
        if(web!=null){
            web.resumeTimers();
            android.view.ViewParent parent=web.getParent();
            if(parent instanceof android.view.ViewGroup)((android.view.ViewGroup)parent).removeView(web);
            web.destroy();web=null;
        }
        if(port>0)CookieManager.getInstance().setCookie("http://"+HOST+":"+port,"pico_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict");
        port=0;cookieToken=null;
    }

    @Override public void onBackPressed(){
        if(web!=null){
            WebView current=web;
            current.evaluateJavascript("(()=>{if(window.picoAndroidDOS?.report().shown){window.picoAndroidDOS.hide();return true}return false})()",handled->{
                if(current==web&&!"true".equals(handled))normalBack();
            });
        }else normalBack();
    }
    private void normalBack(){
        if(engineViewFeed!=null&&engineViewFeed.showing()){engineViewFeed.hide();return;}
        if(embeddedMame!=null&&embeddedMame.isShowing()){embeddedMame.show(false);return;}
        if(web!=null&&web.canGoBack()){web.goBack();return;}
        if(!started){super.onBackPressed();return;}
        new AlertDialog.Builder(this).setMessage(getString(R.string.quit_question))
            .setNegativeButton(getString(R.string.continue_playing),null)
            .setPositiveButton(getString(R.string.quit),(dialog,choice)->{stopCore();finish();}).show();
    }

    private void startSessionKeeper(){
        try{
            Intent i=new Intent(this,PicoSessionService.class);
            if(Build.VERSION.SDK_INT>=26)startForegroundService(i);else startService(i);
        }catch(RuntimeException e){
            android.util.Log.w("PicoSession","Unable to keep Android session in foreground service",e);
            Toast.makeText(this,R.string.session_keepalive_failed,Toast.LENGTH_LONG).show();
        }
    }

    private void suspendWebSession(){
        sessionUiPaused=true;
        if(engineViewFeed!=null)engineViewFeed.setSessionPaused(true);
        if(web!=null){
            web.evaluateJavascript("window.picoAndroidSetSessionPaused?.(true)",null);
            web.onPause();web.pauseTimers();
        }
    }

    private void resumeWebSession(){
        sessionUiPaused=false;
        if(web!=null){
            web.resumeTimers();web.onResume();
            web.evaluateJavascript("window.picoAndroidSetSessionPaused?.(false)",null);
        }
        if(engineViewFeed!=null)engineViewFeed.setSessionPaused(false);
    }

    /** Serialize the two lifecycle requests; discard replies from an old core or
     * an app switch that has already been superseded. Only this real lifecycle
     * path requests the pause, not the internal artwork buttons. */
    private void requestSessionState(boolean paused,int attempt){
        if(!started||isFinishing()||isDestroyed()||paused!=sessionBackground)return;
        long g=generation, seq=++sessionSequence, at=backgroundAt;
        int targetPort=port; String secret=cookieToken;
        if(targetPort==0||secret==null)return; // openWeb handles a hidden startup.
        sessionWorker.execute(()->{
            if(generation!=g||sessionSequence!=seq)return;
            JSONObject result=postSessionState(targetPort,secret,paused,at);
            runOnUiThread(()->{
                if(generation!=g||sessionSequence!=seq||isFinishing()||isDestroyed())return;
                if(result!=null&&result.optBoolean("ok")){
                    if(!paused)resumeWebSession();
                    return;
                }
                String why=result==null?"connection":result.optString("error","startup");
                android.util.Log.w("PicoSession","Lifecycle transition pending: "+why);
                boolean restore=why.startsWith("Restore the physical board");
                if(!paused&&attempt==0)Toast.makeText(this,restore?R.string.session_restore_board:
                    R.string.session_resume_failed,Toast.LENGTH_LONG).show();
                if(attempt<6||restore)externalTimer.postDelayed(()->{
                    if(generation==g&&sessionSequence==seq)requestSessionState(paused,attempt+1);
                },restore?1000:500);
                else if(!paused && !sessionBackground){
                    new AlertDialog.Builder(this).setMessage(getString(R.string.session_recovery)).setCancelable(false)
                        .setPositiveButton(R.string.retry,(dialog,choice)->requestSessionState(false,0))
                        .setNeutralButton(R.string.quit,(dialog,choice)->new AlertDialog.Builder(this)
                            .setMessage(R.string.quit_question).setNegativeButton(android.R.string.cancel,null)
                            .setPositiveButton(R.string.quit,(d,c)->{stopCore();finish();}).show())
                        .show();
                }
            });
        });
    }

    private static JSONObject postSessionState(int port,String secret,boolean paused,long at){
        HttpURLConnection conn=null;
        try{
            JSONObject request=new JSONObject().put("paused",paused);
            if(paused)request.put("at",at);
            byte[] data=request.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8);
            conn=(HttpURLConnection)new URL("http://"+HOST+":"+port+"/android/session").openConnection(Proxy.NO_PROXY);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestProperty("Cookie","pico_session="+secret);
            conn.setRequestProperty("Content-Type","application/json");
            conn.setConnectTimeout(1500);conn.setReadTimeout(30000);
            conn.setRequestMethod("POST");conn.setDoOutput(true);
            conn.setFixedLengthStreamingMode(data.length);
            try(java.io.OutputStream out=conn.getOutputStream()){out.write(data);}
            int code=conn.getResponseCode();
            InputStream stream=code==200?conn.getInputStream():conn.getErrorStream();
            if(stream==null)return null;
            try(InputStream in=stream;ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] chunk=new byte[512];int n;
                while((n=in.read(chunk))!=-1){if(out.size()+n>16000)return null;out.write(chunk,0,n);}
                return new JSONObject(new String(out.toByteArray(),java.nio.charset.StandardCharsets.UTF_8));
            }
        }catch(Exception e){return null;}
        finally{if(conn!=null)conn.disconnect();}
    }

    @Override protected void onPause(){
        resumed=false;
        if(web!=null)web.evaluateJavascript("window.picoAndroidDOS?.setPaused(true)",null);
        externalTimer.removeCallbacks(boardRestartPoll);
        super.onPause();
    }

    @Override protected void onResume(){
        super.onResume();
        resumed=true;
        if(web!=null)web.evaluateJavascript("window.picoAndroidDOS?.setPaused(false)",null);
        hideEmptyBooxStatusBar();
        if(boardBridge!=null)boardBridge.foreground();
        if(dgtBridge!=null)dgtBridge.foreground();
        if(millenniumBridge!=null)millenniumBridge.foreground();
        if(certaboBridge!=null)certaboBridge.foreground();
        if(evoBridge!=null)evoBridge.foreground();
        if(sessionBackground){
            sessionBackground=false;
            if(port==0)resumeWebSession(); // Returned before the original core was ready.
            else requestSessionState(false,0);
        }
        if(coldBoardSelection!=null){
            BoardMode mode=coldBoardSelection;
            coldBoardSelection=null;
            leaveOtherBoards(mode,false);
            openBoardChooser(mode);
            // The old core and UI have both exited; the new app owns the picker.
            boardRestartPending=true;
            restartAt=SystemClock.elapsedRealtime()-6100L;
            stoppedCorePid=0;missingAt=0L;
            showStatus(getString(R.string.board_wait_restart),false);
        }
        if(boardRestartPending){
            externalTimer.removeCallbacks(boardRestartPoll);
            externalTimer.post(boardRestartPoll);
        }

    }

    @Override protected void onStop(){
        front=false;
        boolean boardPermission=boardPermissionPending();
        boolean preserve=started&&!isFinishing()&&!boardRestartPending&&!isChangingConfigurations();
        if(boardBridge!=null&&!boardPermission)boardBridge.background(preserve);
        if(dgtBridge!=null&&!boardPermission)dgtBridge.background(preserve);
        if(millenniumBridge!=null&&!boardPermission)millenniumBridge.background(preserve);
        if(certaboBridge!=null&&!boardPermission)certaboBridge.background(preserve);
        if(evoBridge!=null)evoBridge.background(preserve||boardPermission);
        if(preserve&&!pickingRetro&&!pickingDos&&!boardPermission){
            sessionBackground=true;
            backgroundAt=System.currentTimeMillis();
            suspendWebSession();
            requestSessionState(true,0);
        }else if(!preserve&&started&&!isChangingConfigurations()&&!pickingRetro&&!pickingDos&&!boardPermission){
            stopCore();
            if(!isFinishing())launchOnStart=true;
        }
        super.onStop();
    }

    @Override protected void onDestroy(){
        externalTimer.removeCallbacksAndMessages(null);
        unregisterReceiver(retroReceiver);
        closeEmbeddedMame();
        if(boardModeConfirmation!=null){boardModeConfirmation.dismiss();boardModeConfirmation=null;}
        if(boardBridge!=null){boardBridge.destroy();boardBridge=null;}
        if(dgtBridge!=null){dgtBridge.destroy();dgtBridge=null;}
        if(millenniumBridge!=null){millenniumBridge.destroy();millenniumBridge=null;}
        if(certaboBridge!=null){certaboBridge.destroy();certaboBridge=null;}
        if(evoBridge!=null){evoBridge.destroy();evoBridge=null;}
        stopCore();
        sessionWorker.shutdownNow();
        super.onDestroy();
        if(endProcessForBoardRestart)android.os.Process.killProcess(android.os.Process.myPid());
    }
}
