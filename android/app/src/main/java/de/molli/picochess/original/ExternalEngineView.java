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
    private boolean closed;
    private boolean loaded;
    private JSONObject last;

    ExternalEngineView(Activity activity, FrameLayout parent, OexCatalog.ViewerAssets provider, Runnable back, Runnable broken, Consumer<Boolean> ownBook, Consumer<String> game, Consumer<JSONObject> heritageMove, Consumer<Integer> historicRelease, Consumer<JSONObject> turkCommand) {
        this.parent = parent;
        final AssetManager assets = provider.context.getAssets();
        final boolean readOnly = provider.root.readOnly;
        panel = new FrameLayout(activity);
        panel.setBackgroundColor(Color.BLACK);
        view = new WebView(activity);
        view.setBackgroundColor(Color.BLACK);
        view.getSettings().setJavaScriptEnabled(true);
        if(provider.root.historical)view.addJavascriptInterface(new HistoricRelease(historicRelease),"PicoHistoricNative");
        if (provider.isTurk()) {
            view.addJavascriptInterface(new TurkOrderNative(turkCommand), "PicoTurkOrderNative");
            view.addJavascriptInterface(new TurkQuality(activity), "PicoTurkNative");
        }
        view.getSettings().setDomStorageEnabled(!readOnly||provider.root.historical);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setSupportMultipleWindows(false);
        view.getSettings().setJavaScriptCanOpenWindowsAutomatically(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(view, false);
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                String target=request.getUrl().toString();
                if((readOnly||provider.root.pioneer)&&request.isForMainFrame()&&request.hasGesture()&&loaded&&showing()&&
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
                if(provider.root.historical&&!request.isForMainFrame()&&assetPath(request.getUrl())!=null)return false;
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
                    headers.put("Content-Security-Policy", provider.root.historical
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
                if(readOnly||provider.root.pioneer)installHeritageMoveCallback();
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
        Button button = new Button(activity);
        button.setText("↩");
        button.setTextSize(21);
        button.setContentDescription(activity.getString(R.string.engine_view_back));
        float density = activity.getResources().getDisplayMetrics().density;
        int size = Math.round(54*density);
        int edge = Math.round(4*density);
        button.setTextColor(0xffeeeeee);
        StateListDrawable background = new StateListDrawable();
        for (boolean focused : new boolean[]{true, false}) {
            GradientDrawable fill = new GradientDrawable();
            fill.setColor(0xe0303030);
            fill.setCornerRadius(10*density);
            if (focused) fill.setStroke(Math.max(1,Math.round(2*density)),0xff999999);
            background.addState(focused ? new int[]{android.R.attr.state_focused} : new int[0],fill);
        }
        button.setBackgroundTintList(null);
        button.setBackground(background);
        FrameLayout.LayoutParams box = new FrameLayout.LayoutParams(size,size,Gravity.TOP|Gravity.END);
        box.topMargin=edge; box.rightMargin=edge;
        panel.addView(button,box);
        button.setOnClickListener(v -> back.run());
        parent.addView(panel,new FrameLayout.LayoutParams(-1,-1));
        try { view.loadUrl(ENTRY); }
        catch(RuntimeException failure){
            parent.removeView(panel);panel.removeView(view);view.destroy();throw failure;
        }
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

    private final class HistoricRelease {
        final Consumer<Integer> callback;
        HistoricRelease(Consumer<Integer> cb){callback=cb;}
        @android.webkit.JavascriptInterface public void release(int key){view.post(()->{if(!closed&&loaded&&showing()&&!sessionPaused&&key>=0)callback.accept(key);});}
    }
    /** Synchronously persist the risky-session marker before WebGL can start. */
    private static final class TurkQuality {
        final android.content.SharedPreferences prefs;
        final boolean knownBad;
        boolean intentionalReload, recovered;
        TurkQuality(Context context){
            prefs=context.getSharedPreferences("turk-graphics-quality-v1",Context.MODE_PRIVATE);
            String model=android.os.Build.MODEL==null?"":android.os.Build.MODEL;
            knownBad=model.toLowerCase(java.util.Locale.ROOT).contains("noteair4c") || model.toLowerCase(java.util.Locale.ROOT).contains("boox");
        }
        private boolean valid(String tier){return "low".equals(tier)||"medium".equals(tier)||"high".equals(tier);}
        @android.webkit.JavascriptInterface public synchronized String getQuality(){
            String tier=prefs.getString("quality",knownBad?"low":"high");
            if(!valid(tier))tier=knownBad?"low":"high";
            if(knownBad&&prefs.getBoolean("risky_pending",false)&&!intentionalReload){
                // A new viewer/process following an unacknowledged GPU attempt
                // always starts Low, even on abnormal native process death.
                tier="low";recovered=true;prefs.edit().putString("quality","low").putBoolean("risky_pending",false).commit();
            }
            intentionalReload=false;return tier;
        }
        @android.webkit.JavascriptInterface public synchronized boolean setQuality(String tier){
            if(!valid(tier))return false;
            boolean ok=prefs.edit().putString("quality",tier).putBoolean("risky_pending",knownBad&&!"low".equals(tier)).commit();
            intentionalReload=ok;return ok;
        }
        @android.webkit.JavascriptInterface public synchronized boolean beginRisk(String tier){
            if(!valid(tier)||"low".equals(tier))return false;
            return !knownBad||prefs.edit().putBoolean("risky_pending",true).commit();
        }
        @android.webkit.JavascriptInterface public synchronized boolean wasRecovered(){return recovered;}
        @android.webkit.JavascriptInterface public boolean knownBadGpu(){return knownBad;}
    }

    private final class TurkOrderNative {
        final Consumer<JSONObject> callback;
        TurkOrderNative(Consumer<JSONObject> cb){callback=cb;}
        private void command(String key,Object value){view.post(()->{if(!closed&&loaded&&(ready()||"turkVisibility".equals(key)&&Boolean.FALSE.equals(value)))try{callback.accept(new JSONObject().put(key,value));}catch(Exception ignored){}});}
        @android.webkit.JavascriptInterface public void setOrder(boolean on){command("turkOrder",on);}
        @android.webkit.JavascriptInterface public void setVisible(boolean on){command("turkVisibility",on);}
        @android.webkit.JavascriptInterface public void release(int id){if(id>=0)command("turkRelease",id);}
    }
    boolean ready(){return loaded&&showing()&&!sessionPaused;}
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
            view.evaluateJavascript("window.PicoEngineView?.update(JSON.parse("+body+"))",null);
        }
    }
    void close(){
        if(closed)return;
        closed=true;
        parent.removeView(panel);
        panel.removeView(view);
        try{view.destroy();}catch(RuntimeException ignored){}
    }
}
