package de.molli.picochess.original;

import android.app.Activity;
import android.content.Context;
import android.os.Handler;
import android.widget.FrameLayout;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/** Private bridge between PicoChess' authenticated game snapshot and a signed provider's assets. */
final class EngineViewFeed {
    static final String TOGGLE_ARTWORK="de.molli.picochess.original.OEX_TOGGLE_ARTWORK";
    private final Activity host;
    private final Handler timer;
    private final FrameLayout parent;
    private final Runnable changed;
    private final String origin;
    private final String secret;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final OexCatalog catalog;
    private final Runnable tick=this::poll;
    private boolean closed, sessionPaused, polling;
    private Context packageContext;
    private String current="";
    private String resolved="";
    private JSONObject last;
    private ExternalEngineView view;

    EngineViewFeed(Activity host,Handler timer,FrameLayout parent,int port,String secret,Runnable changed) {
        this.host=host;this.timer=timer;this.parent=parent;this.changed=changed;this.secret=secret;
        this.catalog=new OexCatalog(host.getApplicationContext());
        this.origin="http://127.0.0.1:"+port;
        timer.post(tick);
    }
    boolean available(){return !closed&&packageContext!=null;}
    boolean showing(){return !closed&&view!=null&&view.showing();}
    void hide(){if(view!=null)view.show(false);}
    void show(){
        if(!available())return;
        if(view==null)view=new ExternalEngineView(host,parent,packageContext,this::hide,this::destroyView,this::setOwnBook,this::gameAction);
        else view.show(true);
        if(last!=null)view.snapshot(last);
    }
    boolean toggle(String provider){
        if(!available()||!current.equals(provider))return false;
        if(showing())hide();
        else show();
        return true;
    }
    private void destroyView(){
        if(view!=null){view.close();view=null;}
    }
    void setSessionPaused(boolean value){
        if(closed||sessionPaused==value)return;
        sessionPaused=value;
        timer.removeCallbacks(tick);
        if(view!=null)view.setSessionPaused(value);
        if(!value&&!polling)timer.post(tick);
    }
    private void poll(){
        if(closed||sessionPaused||polling)return;
        polling=true;
        final boolean wasVisible=showing();
        final String oldId=resolved;
        worker.execute(()->{
            JSONObject response=read();
            String id=response==null?"":response.optString("provider","");
            // Only resolve on a changed identity or after a fresh core launch.
            Context candidate=!id.isEmpty()&&!id.equals(oldId)?catalog.viewerContext(id):null;
            timer.post(()-> {
                polling=false;
                if(closed||sessionPaused)return;
                if(response!=null){
                    if(!id.equals(current)){
                        destroyView();
                        current=id;
                        resolved=id;
                        packageContext=candidate;
                        changed.run();
                    }
                    if(available()){
                        response.remove("provider");
                        response.remove("available");
                        last=response;
                        if(view!=null)view.snapshot(response);
                    } else last=null;
                }
                if(!sessionPaused)timer.postDelayed(tick,wasVisible?250:1250);
            });
        });
    }
    private void gameAction(String action){
        if(sessionPaused||!available()||!showing()||last==null||!last.has("userBlack"))return;
        sendCommand("gameAction",action);
    }
    private void setOwnBook(boolean enabled){
        if(sessionPaused||!available()||!showing()||last==null||!last.has("ownBook"))return;
        sendCommand("ownBook",enabled);
    }
    private void sendCommand(String key,Object value){
        String provider=current;
        worker.execute(()->{
            HttpURLConnection conn=null;
            try{
                JSONObject input=new JSONObject().put("provider",provider).put(key,value);
                byte[] payload=input.toString().getBytes(StandardCharsets.UTF_8);
                conn=(HttpURLConnection)new URL(origin+"/android/engine-view/state").openConnection(Proxy.NO_PROXY);
                conn.setRequestProperty("Cookie","pico_session="+secret);
                conn.setConnectTimeout(700);conn.setReadTimeout(700);
                conn.setInstanceFollowRedirects(false);
                conn.setRequestMethod("POST");conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type","application/json");
                conn.setFixedLengthStreamingMode(payload.length);
                try(java.io.OutputStream out=conn.getOutputStream()){out.write(payload);}
                if(conn.getResponseCode()!=200||!"ownBook".equals(key))return;
                timer.post(()->{
                    if(closed||!provider.equals(current)||last==null||view==null)return;
                    try{last.put("ownBook",value);view.snapshot(last);}catch(Exception ignored){}
                });
            }catch(Exception ignored){}
            finally{if(conn!=null)conn.disconnect();}
        });
    }
    private JSONObject read(){
        HttpURLConnection conn=null;
        try{
            conn=(HttpURLConnection)new URL(origin+"/android/engine-view/state").openConnection(Proxy.NO_PROXY);
            conn.setRequestProperty("Cookie","pico_session="+secret);
            conn.setConnectTimeout(700);conn.setReadTimeout(700);conn.setInstanceFollowRedirects(false);
            if(conn.getResponseCode()!=200)return null;
            byte[] buf=new byte[4096];ByteArrayOutputStream data=new ByteArrayOutputStream();
            try(InputStream in=conn.getInputStream()){
                int n;
                while((n=in.read(buf))!=-1) {
                    if(data.size()+n>100000)throw new IOException("Engine view snapshot too large");
                    data.write(buf,0,n);
                }
            }
            return new JSONObject(new String(data.toByteArray(),StandardCharsets.UTF_8));
        }catch(Exception ignored){return null;}
        finally{if(conn!=null)conn.disconnect();}
    }
    void close(){
        closed=true;
        timer.removeCallbacks(tick);
        worker.shutdownNow();
        destroyView();
    }
}
