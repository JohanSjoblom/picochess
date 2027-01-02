package de.molli.picochess.original;

import android.app.Activity;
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
    private boolean closed, sessionPaused, polling, interactiveOptIn;
    private long pollEpoch;
    private OexCatalog.ViewerAssets packageAssets;
    private String current="";
    private String resolved="";
    private String currentSession="";
    private String currentRevision="";
    private final ArtworkViewEpoch viewEpoch=new ArtworkViewEpoch();
    private boolean legacyNotice,resumeCheck,resumeVisible;
    private String pausedIdentity="";
    private JSONObject last;
    private ExternalEngineView view;

    EngineViewFeed(Activity host,Handler timer,FrameLayout parent,int port,String secret,Runnable changed) {
        this.host=host;this.timer=timer;this.parent=parent;this.changed=changed;this.secret=secret;
        this.catalog=new OexCatalog(host.getApplicationContext());
        this.origin="http://127.0.0.1:"+port;
        timer.post(tick);
    }
    boolean available(){return !closed&&packageAssets!=null&&packageAssets.root.permitsVisibleArtwork(interactiveOptIn)&&(packageAssets.authVersion!=2||ArtworkAuthWire.session(currentSession));}
    boolean showing(){return !closed&&view!=null&&view.showing();}
    void hide(){if(view!=null)try{view.show(false);}catch(RuntimeException optionalFailure){disableViewer();}}
    void show(){
        if(!available())return;
        try {
            if(view==null){
                ArtworkSessionStore auth=null;
                if(packageAssets.authVersion==2)auth=ArtworkSessionStore.open(host,currentSession,current,currentRevision,secret);
                final String identity=resolved;final long epoch=viewEpoch.next();
                if(packageAssets.authVersion==1&&!legacyNotice){legacyNotice=true;android.widget.Toast.makeText(host,host.getString(R.string.engine_view_legacy_connection),android.widget.Toast.LENGTH_SHORT).show();}
                view=new ExternalEngineView(host,parent,packageAssets,auth,()->{if(viewEpoch.owns(epoch))hide();},()->{if(viewEpoch.owns(epoch)&&identity.equals(resolved)){destroyView();changed.run();if(packageAssets!=null&&packageAssets.authVersion==2)android.widget.Toast.makeText(host,host.getString(R.string.engine_view_auth_unavailable),android.widget.Toast.LENGTH_SHORT).show();}},v->{if(viewEpoch.owns(epoch))setOwnBook(v);},v->{if(viewEpoch.owns(epoch))gameAction(v);},v->{if(viewEpoch.owns(epoch))heritageMove(v);});
            }
            else view.show(true);
            if(last!=null)view.snapshot(last);
        } catch(IOException|RuntimeException optionalFailure) {
            if(packageAssets!=null&&packageAssets.authVersion==2){destroyView();changed.run();android.widget.Toast.makeText(host,host.getString(R.string.engine_view_auth_unavailable),android.widget.Toast.LENGTH_SHORT).show();}
            else disableViewer();
        }
    }
    boolean toggle(String provider){
        if(!available()||!current.equals(provider))return false;
        if(showing())hide();
        else show();
        return true;
    }
    private void destroyView(){
        viewEpoch.revoke();ExternalEngineView previous=view;view=null;
        if(previous!=null)try{previous.close();}catch(RuntimeException ignored){}
    }
    private void disableViewer(){
        // A missing asset, WebView crash or rendering failure affects the
        // optional overlay only. The PicoChess board and UCI stay active.
        destroyView(); packageAssets=null; last=null; changed.run();
    }
    void setSessionPaused(boolean value){
        if(closed||sessionPaused==value)return;
        sessionPaused=value;pollEpoch++;
        if(value&&packageAssets!=null&&packageAssets.authVersion==2){
            pausedIdentity=resolved;resumeVisible=showing();resumeCheck=true;
            destroyView();packageAssets=null;last=null;resolved="";currentSession="";currentRevision="";
        }
        timer.removeCallbacks(tick);
        if(view!=null)try{view.setSessionPaused(value);}catch(RuntimeException optionalFailure){disableViewer();}
        if(!value&&!polling)timer.post(tick);
    }
    private void poll(){
        if(closed||sessionPaused||polling)return;
        polling=true;final long requestEpoch=pollEpoch;
        final boolean wasVisible=showing()&&available();
        final String oldId=resolved;
        final String visible="";
        worker.execute(()->{
            JSONObject response=read(visible);
            String id=response==null?"":response.optString("provider","");
            String sid=response==null?"":response.optString("artworkSession","");
            String revision=response==null?"":response.optString("artworkRevision","");
            String identity=id+"|"+sid+"|"+revision;
            // Session/revision, not just provider name, changes on same-ID restart.
            OexCatalog.ViewerAssets candidate=resolveOptionalViewer(id,identity,oldId);
            timer.post(()-> {
                polling=false;
                if(closed)return;
                if(requestEpoch!=pollEpoch||sessionPaused){if(!sessionPaused)timer.post(tick);return;}
                if(response==null&&packageAssets!=null&&packageAssets.authVersion==2){
                    // No authenticated current core feed means no current lease.
                    pausedIdentity=resolved;resumeVisible=showing();resumeCheck=true;
                    destroyView();packageAssets=null;last=null;resolved="";currentSession="";currentRevision="";changed.run();
                }
                if(response!=null){
                    // Like the MAME artwork: a newly loaded engine brings its
                    // own artwork to the front, once per load.
                    boolean bringToFront=false;
                    boolean previousOptIn=interactiveOptIn;
                    interactiveOptIn=response.optBoolean("showArtwork",false);
                    boolean identityChanged=!identity.equals(resolved);
                    if(identityChanged){
                        destroyView();
                        current=id;
                        resolved=identity;currentSession=sid;currentRevision=revision;
                        packageAssets=candidate;
                        bringToFront=available();
                        if(resumeCheck){if(identity.equals(pausedIdentity))bringToFront=bringToFront&&resumeVisible;resumeCheck=false;}
                        changed.run();
                    } else if(previousOptIn!=interactiveOptIn){
                        if(!available())destroyView();
                        else if(!previousOptIn&&interactiveOptIn)bringToFront=true;
                        changed.run();
                    }
                    if(available()){
                        response.remove("artworkSession");response.remove("artworkRevision");
                        response.remove("provider");
                        response.remove("available");
                        // Heritage receives only the explicitly filtered
                        // canonical board projection, never telemetry/options.
                        last=packageAssets.root.readOnly&&!packageAssets.root.engineOwned?response.optJSONObject("heritageBoard"):response;
                        if(view!=null)try{view.snapshot(last==null?new JSONObject():last);}catch(RuntimeException optionalFailure){disableViewer();}
                        if(bringToFront)show();
                    } else last=null;
                }
                if(!sessionPaused)timer.postDelayed(tick,wasVisible?250:1250);
            });
        });
    }
    private OexCatalog.ViewerAssets resolveOptionalViewer(String id,String identity,String oldId){
        try {
            return !id.isEmpty()&&!identity.equals(oldId)?catalog.viewerAssets(id):null;
        }catch(RuntimeException ignored){return null;}
    }
    private void heritageMove(JSONObject request){
        ExternalEngineView owner=view;
        String provider=current;final String identity=resolved,session=currentSession;
        if(owner==null||!owner.ready())return;
        JSONObject authority=last==null?null:(packageAssets.root.interactive||packageAssets.root.engineOwned)?last.optJSONObject("heritageBoard"):last;
        if(sessionPaused||!available()||!(packageAssets.root.readOnly||packageAssets.root.interactive||packageAssets.root.engineOwned)||!showing()||authority==null
                ||!"no-eboard".equals(authority.optString("inputMode"))||!authority.optBoolean("yourMove")
                ||!authority.isNull("pendingMove")||!authority.optString("session").equals(request.optString("session"))
                ||authority.optLong("generation",-1)!=request.optLong("generation",-2)
                ||!authority.optString("fen").equals(request.optString("fen"))){
            owner.heritageMoveResult(false);return;
        }
        // Verify against the last filtered legal list as well; the backend
        // re-reads current state and consumes a one-use input lease.
        org.json.JSONArray legal=authority.optJSONArray("legalMoves");
        boolean found=false;
        if(legal!=null)for(int n=0;n<legal.length();n++)
            if(request.optString("move").equals(legal.optString(n))){found=true;break;}
        if(!found){owner.heritageMoveResult(false);return;}
        worker.execute(()->{
            HttpURLConnection conn=null;boolean accepted=false;
            try{
                JSONObject input=new JSONObject().put("provider",provider).put("heritageMove",request);
                if(!session.isEmpty())input.put("artworkSession",session);
                byte[] payload=input.toString().getBytes(StandardCharsets.UTF_8);
                conn=(HttpURLConnection)new URL(origin+"/android/engine-view/state").openConnection(Proxy.NO_PROXY);
                conn.setRequestProperty("Cookie","pico_session="+secret);
                conn.setConnectTimeout(700);conn.setReadTimeout(700);conn.setInstanceFollowRedirects(false);
                conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setRequestProperty("Content-Type","application/json");
                conn.setFixedLengthStreamingMode(payload.length);
                try(java.io.OutputStream out=conn.getOutputStream()){out.write(payload);}
                accepted=conn.getResponseCode()==200;
            }catch(Exception ignored){}
            finally{if(conn!=null)conn.disconnect();}
            final boolean result=accepted;
            timer.post(()->{if(!closed&&view==owner&&identity.equals(resolved))try{owner.heritageMoveResult(result);}catch(RuntimeException ignored){}});
        });
    }
    private void gameAction(String action){
        if(sessionPaused||!available()||packageAssets.root.readOnly||view==null||!view.ready()||last==null||!last.has("userBlack"))return;
        sendCommand("gameAction",action);
    }
    private void setOwnBook(boolean enabled){
        if(sessionPaused||!available()||packageAssets.root.readOnly||view==null||!view.ready()||last==null||!last.has("ownBook"))return;
        sendCommand("ownBook",enabled);
    }
    private void sendCommand(String key,Object value){
        String provider=current;final String identity=resolved,session=currentSession;
        worker.execute(()->{
            HttpURLConnection conn=null;
            try{
                JSONObject input=new JSONObject().put("provider",provider).put(key,value);
                if(!session.isEmpty())input.put("artworkSession",session);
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
                    if(closed||!identity.equals(resolved)||last==null||view==null||!view.ready())return;
                    try{last.put("ownBook",value);view.snapshot(last);}catch(Exception ignored){}
                });
            }catch(Exception ignored){}
            finally{if(conn!=null)conn.disconnect();}
        });
    }
    private JSONObject read(String visible){
        HttpURLConnection conn=null;
        try{
            conn=(HttpURLConnection)new URL(origin+"/android/engine-view/state?visible="+java.net.URLEncoder.encode(visible,"UTF-8")).openConnection(Proxy.NO_PROXY);
            conn.setRequestProperty("Cookie","pico_session="+secret);
            conn.setConnectTimeout(700);conn.setReadTimeout(700);conn.setInstanceFollowRedirects(false);
            if(conn.getResponseCode()!=200)return null;
            byte[] buf=new byte[4096];ByteArrayOutputStream data=new ByteArrayOutputStream();
            try(InputStream in=conn.getInputStream()){
                int n;
                while((n=in.read(buf))!=-1) {
                    if(data.size()+n>600000)throw new IOException("Engine view snapshot too large");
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
