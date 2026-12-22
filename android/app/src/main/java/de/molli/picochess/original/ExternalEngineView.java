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

    ExternalEngineView(Activity activity, FrameLayout parent, Context provider, Runnable back, Runnable broken, Consumer<Boolean> ownBook, Consumer<String> game) {
        this.parent = parent;
        final AssetManager assets = provider.getAssets();
        panel = new FrameLayout(activity);
        panel.setBackgroundColor(Color.BLACK);
        view = new WebView(activity);
        view.setBackgroundColor(Color.BLACK);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(true);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setSupportMultipleWindows(false);
        view.getSettings().setJavaScriptCanOpenWindowsAutomatically(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(view, false);
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                String target=request.getUrl().toString();
                if(request.isForMainFrame() && request.hasGesture() && loaded && showing() &&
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
                return !ENTRY.equals(target);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest request) {
                String path = assetPath(request.getUrl());
                if (path == null || !"GET".equals(request.getMethod())) return reject(403, "Blocked");
                String mime = mime(path);
                if (mime == null) return reject(403, "Blocked");
                try {
                    InputStream in = assets.open("pico-engine-view/" + path, AssetManager.ACCESS_STREAMING);
                    Map<String,String> headers = new HashMap<>();
                    headers.put("X-Content-Type-Options","nosniff");
                    headers.put("Content-Security-Policy","default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'");
                    return new WebResourceResponse(mime, mime.startsWith("text/")||mime.equals("application/json") ? "utf-8" : null, 200,"OK",headers,in);
                } catch (IOException e) { return reject(404, "Not Found"); }
            }
            @Override public void onPageFinished(WebView w,String url) {
                if (closed || !ENTRY.equals(url)) return;
                loaded = true;
                visibleSignal();
                if (last != null) snapshot(last);
            }
            @Override public boolean onRenderProcessGone(WebView w,RenderProcessGoneDetail detail) {
                broken.run(); return true;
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
        view.loadUrl(ENTRY);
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
        if (path.endsWith(".svg")) return "image/svg+xml";
        if (path.endsWith(".webp")) return "image/webp";
        return null;
    }
    private static WebResourceResponse reject(int code,String why){
        return new WebResourceResponse("text/plain","utf-8",code,why,Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
    }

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
        show(false);
        closed=true;
        parent.removeView(panel);
        panel.removeView(view);
        view.destroy();
    }
}
