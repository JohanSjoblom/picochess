package de.molli.picochess.original;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.res.AssetManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceError;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Consumer;
import org.json.JSONObject;

/** An optional read-only engine view. It owns neither the game nor the engine process. */
final class ExternalEngineView {
    private static final String HOST = "engine-view.invalid";
    private static final String ENTRY = "https://" + HOST + "/index.html";
    private final FrameLayout parent;
    private final FrameLayout panel;
    private final WebView view;
    private volatile boolean closed;
    private boolean loaded;
    private JSONObject last;
    private final boolean engineOwned;
    private volatile String engineOrigin="",enginePath="";
    private long verificationEpoch;
    private final ArtworkSessionStore auth;
    private ArtworkFilePicker filePicker;

    ExternalEngineView(Activity activity, FrameLayout parent, OexCatalog.ViewerAssets provider, ArtworkSessionStore auth, Runnable back, Runnable broken, Consumer<Boolean> ownBook, Consumer<String> game, Consumer<JSONObject> heritageMove) {
        this.parent = parent;
        this.auth=auth;
        if(provider.authVersion==2&&auth==null)throw new IllegalArgumentException("Missing authenticated artwork lease");
        this.engineOwned = provider.root.engineOwned;
        final AssetManager assets = provider.context.getAssets();
        final boolean readOnly = provider.root.readOnly;
        panel = new FrameLayout(activity);
        panel.setBackgroundColor(Color.BLACK);
        view = new WebView(activity);
        view.setBackgroundColor(Color.BLACK);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(!readOnly);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setSupportMultipleWindows(false);
        view.getSettings().setJavaScriptCanOpenWindowsAutomatically(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(view, false);
        if(engineOwned){
            initializeEngineOwned(activity, parent, provider, back, broken, ownBook, game, heritageMove);
            return;
        }
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                String target=request.getUrl().toString();
                if((readOnly||provider.root.interactive)&&request.isForMainFrame()&&request.hasGesture()&&loaded&&showing()&&
                        ENTRY.equals(w.getUrl())&&"GET".equals(request.getMethod())){
                    JSONObject move=heritageMoveRequest(request.getUrl());
                    if(move!=null){heritageMove.accept(move);return true;}
                }
                if(!readOnly && request.isForMainFrame() && request.hasGesture() && loaded && showing() &&
                        ENTRY.equals(w.getUrl()) && "GET".equals(request.getMethod())){
                    if(("https://"+HOST+"/pico-own-book/on").equals(target))ownBook.accept(true);
                    if(("https://"+HOST+"/pico-own-book/off").equals(target))ownBook.accept(false);
                    if (target.startsWith("https://"+HOST+"/pico-game/")) {
                        String action=request.getUrl().getLastPathSegment();
                        if ("new".equals(action)) {
                            new AlertDialog.Builder(activity)
                                .setMessage(R.string.engine_view_confirm_new)
                                .setNegativeButton(android.R.string.cancel,null)
                                .setPositiveButton(android.R.string.ok,(d,i)-> {
                                    if(!closed&&showing())game.accept("new");
                                }).show();
                        } else if ("black".equals(action)||"white".equals(action)||"take-back".equals(action)||"move".equals(action)){
                            game.accept(action);
                        }
                    }
                }
                if(provider.root.readOnly&&!request.isForMainFrame()&&assetPath(request.getUrl())!=null)return false;
                return !ENTRY.equals(target);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest request) {
                String path = assetPath(request.getUrl());
                if (path == null || !"GET".equals(request.getMethod())) return reject(403, "Blocked");
                String mime = mime(path);
                if (mime == null) return reject(403, "Blocked");
                try {
                    InputStream in = assets.open(provider.root.prefix + path, AssetManager.ACCESS_STREAMING);
                    Map<String,String> headers = new HashMap<>();
                    headers.put("X-Content-Type-Options","nosniff");
                    headers.put("Content-Security-Policy", provider.root.readOnly
                        ? "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'self'; frame-src 'self'; form-action 'none'; base-uri 'none'"
                        : readOnly
                        ? "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'none'; frame-ancestors 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'"
                        : "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'");
                    return new WebResourceResponse(mime, mime.startsWith("text/")||mime.equals("application/json") ? "utf-8" : null, 200,"OK",headers,in);
                } catch (IOException e) { return reject(404, "Not Found"); }
            }
            @Override public void onPageFinished(WebView w,String url) {
                if (closed || !ENTRY.equals(url)) return;
                loaded = true;
                if(readOnly||provider.root.interactive)installHeritageMoveCallback();
                visibleSignal();
                if (last != null) snapshot(last);
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest request,WebResourceError error) {
                if(!closed&&request.isForMainFrame())broken.run();
            }
            @Override public void onReceivedHttpError(WebView w,WebResourceRequest request,WebResourceResponse error) {
                if(!closed&&request.isForMainFrame())broken.run();
            }
            @Override public boolean onRenderProcessGone(WebView w,RenderProcessGoneDetail detail) {
                if(!closed)broken.run(); return true;
            }
        });
        panel.addView(view,new FrameLayout.LayoutParams(-1,-1));
        ArtworkBackButton.attach(activity,panel,activity.getString(R.string.engine_view_back),back);
        parent.addView(panel,new FrameLayout.LayoutParams(-1,-1));
        try { view.loadUrl(ENTRY); }
        catch(RuntimeException failure){
            parent.removeView(panel);panel.removeView(view);view.destroy();throw failure;
        }
    }

    /** Display transport only: private engine state is never parsed by the host. */
    private void initializeEngineOwned(Activity activity,FrameLayout parent,OexCatalog.ViewerAssets provider,
            Runnable back,Runnable broken,Consumer<Boolean> ownBook,Consumer<String> game,Consumer<JSONObject> move) {
        if(auth==null)engineOrigin="http://127.0.0.1:"+provider.enginePort;
        else view.setVisibility(View.INVISIBLE);
        view.getSettings().setMediaPlaybackRequiresUserGesture(false);
        filePicker=new ArtworkFilePicker(activity,()->ready()&&engineUrl(view.getUrl()));
        view.setWebChromeClient(filePicker);
        view.getSettings().setDomStorageEnabled(true);
        view.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest request){
                String target=request.getUrl().toString();
                if(request.isForMainFrame()&&request.hasGesture()&&ready()&&
                        engineUrl(w.getUrl())){
                    JSONObject input=heritageMoveRequest(request.getUrl());
                    if(input!=null){move.accept(input);return true;}
                    if(target.startsWith("https://"+HOST+"/pico-game/")){
                        String action=request.getUrl().getLastPathSegment();
                        if("new".equals(action))new AlertDialog.Builder(activity)
                            .setMessage(R.string.engine_view_confirm_new)
                            .setNegativeButton(android.R.string.cancel,null)
                            .setPositiveButton(android.R.string.ok,(d,i)->{if(ready())game.accept("new");}).show();
                        else if(java.util.Arrays.asList("black","white","take-back","move").contains(action))game.accept(action);
                        return true;
                    }
                    if(target.equals("https://"+HOST+"/pico-own-book/on")){ownBook.accept(true);return true;}
                    if(target.equals("https://"+HOST+"/pico-own-book/off")){ownBook.accept(false);return true;}
                }
                return !engineUrl(target);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest request){
                return engineUrl(request.getUrl().toString())?null:reject(403,"Blocked");
            }
            @Override public void onPageFinished(WebView w,String url){
                if(closed||!engineUrl(url))return;
                if(auth==null){activateEngineView();return;}
                // A server can die/rebind after the first native proof. Do not
                // enable picker/game bridge or show page until another proof.
                loaded=false;view.setVisibility(View.INVISIBLE);long ticket=++verificationEpoch;
                new Thread(()->{
                    String checked=null;try{checked=auth.authenticate();}catch(Exception ignored){}
                    final boolean ok=(engineOrigin+enginePath).equals(checked);
                    activity.runOnUiThread(()->{
                        if(closed||ticket!=verificationEpoch)return;
                        if(!ok||!engineUrl(view.getUrl())){broken.run();return;}
                        activateEngineView();view.setVisibility(View.VISIBLE);
                    });
                },"artwork-page-proof").start();
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e){
                if(!closed&&r.isForMainFrame())broken.run();
            }
            @Override public void onReceivedHttpError(WebView w,WebResourceRequest r,WebResourceResponse e){if(!closed&&r.isForMainFrame())broken.run();}
            @Override public boolean onRenderProcessGone(WebView w,RenderProcessGoneDetail d){
                if(!closed)broken.run();return true;
            }
        });
        panel.addView(view,new FrameLayout.LayoutParams(-1,-1));
        ArtworkBackButton.attach(activity,panel,activity.getString(R.string.engine_view_back),back);
        parent.addView(panel,new FrameLayout.LayoutParams(-1,-1));
        java.util.concurrent.ExecutorService worker=java.util.concurrent.Executors.newSingleThreadExecutor();
        worker.execute(()->{
            if(auth!=null){
                String address=null;try{address=auth.authenticate();}catch(Exception ignored){}
                final String verified=address;
                activity.runOnUiThread(()->{
                    if(closed)return;
                    if(verified==null||!auth.live()){broken.run();return;}
                    enginePath="/"+auth.id+"/";engineOrigin=verified.substring(0,verified.length()-enginePath.length());
                    CookieManager.getInstance().setCookie(verified,ArtworkAuthWire.cookie(auth.secret,auth.id),ok->{
                        if(closed||!auth.live()) {CookieManager.getInstance().setCookie(verified,ArtworkAuthWire.expiredCookie(auth.id));return;}
                        if(!ok){broken.run();return;}
                        view.loadUrl(verified);
                    });
                });
                worker.shutdown();return;
            }
            // Explicit existing legacy v1 compatibility. Not authenticated.
            java.net.HttpURLConnection connection=null;
            String result=null;
            try{
                connection=(java.net.HttpURLConnection)new java.net.URL(engineOrigin+"/engine-display").openConnection(java.net.Proxy.NO_PROXY);
                connection.setConnectTimeout(1500);connection.setReadTimeout(1500);connection.setInstanceFollowRedirects(false);
                if(connection.getResponseCode()!=200)throw new IOException("Engine display unavailable");
                java.io.ByteArrayOutputStream data=new java.io.ByteArrayOutputStream();
                try(InputStream input=connection.getInputStream()){
                    byte[] buffer=new byte[512];int count;
                    while((count=input.read(buffer))!=-1){if(data.size()+count>4096)throw new IOException("Display descriptor too large");data.write(buffer,0,count);}
                }
                String candidate=new JSONObject(data.toString("UTF-8")).getString("url");
                if(!candidate.startsWith(engineOrigin+"/")||!candidate.substring(engineOrigin.length()).matches("/[A-Za-z0-9_-]{20,}/"))throw new IOException("Invalid engine display URL");
                result=candidate;
            }catch(Exception unavailable){}finally{if(connection!=null)connection.disconnect();}
            final String address=result;
            activity.runOnUiThread(()->{if(closed)return;if(address==null)broken.run();else view.loadUrl(address);});
            worker.shutdown();
        });
    }

    private void activateEngineView(){loaded=true;installHeritageMoveCallback();visibleSignal();if(last!=null)snapshot(last);}

    /** Exact numeric origin; v2 additionally requires exact session path and a live lease. */
    private boolean engineUrl(String text){
        if(closed||text==null||engineOrigin.isEmpty())return false;
        if(auth!=null&&(!auth.live()||enginePath.isEmpty()))return false;
        try{Uri u=Uri.parse(text),o=Uri.parse(engineOrigin);
            if(!"http".equals(u.getScheme())||!o.getHost().equals(u.getHost())||o.getPort()!=u.getPort()||u.getUserInfo()!=null)return false;
            String path=u.getEncodedPath();
            if(path==null||!path.startsWith(auth==null?"/":enginePath))return false;
            if(auth!=null&&(path.contains("%")||path.contains("\\")||java.util.Arrays.asList(path.split("/",-1)).contains("..")))return false;
            return true;
        }catch(RuntimeException invalid){return false;}
    }

    /** Own-origin explicit user gesture, never a JS interface or a network call. */
    static JSONObject heritageMoveRequest(Uri uri){
        if(!"https".equals(uri.getScheme())||!HOST.equals(uri.getHost())||uri.getPort()!=-1
                ||uri.getUserInfo()!=null||!"/pico-game/heritage-move".equals(uri.getPath())
                ||uri.getFragment()!=null||uri.toString().length()>1024)return null;
        try{
            java.util.Set<String> keys=new java.util.HashSet<>(java.util.Arrays.asList("session","generation","fen","move"));
            if(!keys.equals(uri.getQueryParameterNames()))return null;
            for(String key:keys)if(uri.getQueryParameters(key).size()!=1)return null;
            String session=uri.getQueryParameter("session"),generation=uri.getQueryParameter("generation");
            String fen=uri.getQueryParameter("fen"),move=uri.getQueryParameter("move");
            if(session==null||!session.matches("[A-Za-z0-9_-]{32}")||generation==null||!generation.matches("[0-9]{1,14}")
                    ||fen==null||fen.length()>160||move==null||!move.matches("[a-h][1-8][a-h][1-8][qrbn]?"))return null;
            return new JSONObject().put("session",session).put("generation",Long.parseLong(generation)).put("fen",fen).put("move",move);
        }catch(Exception invalid){return null;}
    }
    private void installHeritageMoveCallback(){
        // The gallery remains blocked unless explicitly bound by its trusted
        // host. The one in-flight request is resolved by the authenticated
        // backend acknowledgement; board position always comes from PicoChess.
        view.evaluateJavascript("(function(){let pending=null;window.__picoHeritageAck=function(ok){if(pending){let p=pending;pending=null;p(!!ok);}};window.PicoHeritageGallery?.bindTrustedMoveHandler(req=>new Promise(resolve=>{if(pending){resolve(false);return;}pending=resolve;let q=new URLSearchParams({session:req.session,generation:String(req.generation),fen:req.fen,move:req.move});location.href='https://engine-view.invalid/pico-game/heritage-move?'+q.toString();setTimeout(()=>{if(pending===resolve){pending=null;resolve(false);}},3000);}));})()",null);
    }
    void heritageMoveResult(boolean accepted){
        if(!closed&&loaded)view.evaluateJavascript("window.__picoHeritageAck?.("+accepted+")",null);
    }

    static String assetPath(Uri uri) {
        if (!"https".equals(uri.getScheme()) || !HOST.equals(uri.getHost()) ||
                uri.getPort()!=-1 || uri.getUserInfo()!=null || uri.getEncodedQuery()!=null) return null;
        String raw=uri.getEncodedPath();
        if(raw==null||raw.length()>280||!raw.matches("/[A-Za-z0-9_./-]+"))return null;
        for(String part:raw.substring(1).split("/",-1))
            if(part.isEmpty()||part.equals(".")||part.equals(".."))return null;
        return raw.substring(1);
    }
    private static String mime(String path) {
        if (path.endsWith(".html")) return "text/html";
        if (path.endsWith(".js")) return "text/javascript";
        if (path.endsWith(".css")) return "text/css";
        if (path.endsWith(".json")) return "application/json";
        if (path.endsWith(".ogg")) return "audio/ogg";
        if (path.endsWith(".wav")) return "audio/wav";
        if (path.endsWith(".png")) return "image/png";
        if (path.endsWith(".jpg")||path.endsWith(".jpeg")) return "image/jpeg";
        if (path.endsWith(".svg")) return "image/svg+xml";
        if (path.endsWith(".webp")) return "image/webp";
        if(path.endsWith(".bin"))return "application/octet-stream";
        return null;
    }
    private static WebResourceResponse reject(int code,String why){
        return new WebResourceResponse("text/plain","utf-8",code,why,Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
    }

    boolean ready(){return loaded&&showing()&&!sessionPaused&&(auth==null||auth.live());}
    private boolean sessionPaused;
    void setSessionPaused(boolean paused){
        if(closed)return;
        sessionPaused=paused;
        if(paused){
            if(loaded)view.evaluateJavascript("window.PicoEngineView?.setVisible(false)",null);
            view.onPause();
        }else{
            view.onResume();visibleSignal();
        }
    }

    boolean showing(){return !closed && panel.getVisibility()==View.VISIBLE;}
    void show(boolean visible) {
        if(closed)return;
        panel.setVisibility(visible?View.VISIBLE:View.GONE);
        if(visible)panel.bringToFront();
        visibleSignal();
    }
    private void visibleSignal() {
        if(!closed&&loaded)view.evaluateJavascript("window.PicoEngineView?.setVisible("+(showing()&&!sessionPaused)+")",null);
    }
    void snapshot(JSONObject state){
        last=state;
        if(!closed&&loaded&&showing()&&!sessionPaused) {
            String body=JSONObject.quote(state.toString());
            view.evaluateJavascript((engineOwned?"window.PicoEngineHostAuthority?.update(":"window.PicoEngineView?.update(")+"JSON.parse("+body+"))",null);
        }
    }
    void close(){
        if(closed)return;
        if(filePicker!=null)filePicker.cancel();
        closed=true;verificationEpoch++;
        if(auth!=null&&!engineOrigin.isEmpty())CookieManager.getInstance().setCookie(engineOrigin+enginePath,ArtworkAuthWire.expiredCookie(auth.id));
        parent.removeView(panel);
        panel.removeView(view);
        try{view.destroy();}catch(RuntimeException ignored){}
    }
}
