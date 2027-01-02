package de.molli.picochess.original;

import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import android.util.Log;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/** One app-private UCI mailbox and native MAME session per engine instance. */
public final class RetroUciProcess {
    static final String START="de.molli.picochess.original.RETRO_LAUNCH";
    static final String SESSION_PAUSE="de.molli.picochess.original.RETRO_SESSION_PAUSE";
    static final String CLOSE="de.molli.picochess.original.RETRO_CLOSE";
    static final String TOGGLE_ARTWORK="de.molli.picochess.original.RETRO_TOGGLE_ARTWORK";
    static final int TIMEOUT_MS=150000;
    private static final String NEXT_VIEW="setoption name View value next";
    private static final byte[] EOF=new byte[0];
    private final RetroFolders folders;
    private final RetroFolders.Entry entry;
    private final String secret;
    private final String revision;
    private final boolean artwork, sound;
    private final Runnable forgot;
    private final BlockingQueue<String> commands=new LinkedBlockingQueue<>(128);
    private final BlockingQueue<byte[]> replies=new LinkedBlockingQueue<>(1024);
    private final CountDownLatch ended=new CountDownLatch(1);
    private final Thread worker;
    private volatile boolean stopping, stopSearch;
    private volatile int exitCode;
    private volatile Mailbox artworkMailbox;
    private volatile boolean hasArtworkView;
    public boolean hasArtworkView(){return artwork && hasArtworkView && alive() && !stopping;}
    private String position="position startpos";

    RetroUciProcess(RetroFolders f, RetroFolders.Entry e, String secret,boolean artwork,boolean sound,Runnable forgot) {
        folders=f;entry=e;this.secret=secret;this.artwork=artwork;this.sound=sound;this.forgot=forgot;
        revision=folders.packageRevision(e.machine);
        worker=new Thread(this::run,"retro-uci-"+e.machine);
    }
    void start(){worker.start();}
    boolean alive(){return ended.getCount()!=0;}
    boolean sessionPaused(){Mailbox m=artworkMailbox;return m!=null&&RetroSessionTime.isPaused(m.pauseSnapshot());}
    boolean requestSessionPause(boolean paused){
        Mailbox m=artworkMailbox;
        if(m==null||stopping||!alive())return false;
        Intent i=new Intent(SESSION_PAUSE).setPackage(folders.context.getPackageName())
            .putExtra("secret",secret).putExtra("ticket",m.ticket).putExtra("paused",paused);
        folders.context.sendBroadcast(i);
        return true;
    }
    public String engineRevision(){return revision;}
    boolean toggleArtwork(){
        Mailbox session=artworkMailbox;
        if(!artwork||stopping||!alive()||session==null)return false;
        session.artworkToggle();
        return true;
    }


    public byte[] read(int fd)throws IOException,InterruptedException{
        if(fd==2){ended.await();return null;}
        if(fd!=1)throw new IOException("Invalid Retro UCI stream");
        while(true){
            byte[] line=replies.poll(150,TimeUnit.MILLISECONDS);
            if(line!=null)return line==EOF?null:line;
            if(!alive())return null;
        }
    }

    public void writeUtf8(String text)throws IOException {
        if(text.length()>65536)throw new IOException("Retro UCI input too large");
        for(String line:text.split("[\r\n]+")){
            if(line.isEmpty())continue;
            if("stop".equals(line)){stopSearch=true;continue;}
            if("quit".equals(line)){stop(false);return;}
            if(stopping)throw new IOException("Retro engine is closed");
            if(line.equals("go")||line.startsWith("go "))stopSearch=false;
            if(!commands.offer(line))throw new IOException("Retro UCI queue overloaded");
        }
    }

    public int waitForExit()throws InterruptedException{ended.await();return exitCode;}
    public void stop(boolean force){
        stopping=true;
        commands.offer("quit");
        // Do not interrupt document publication while the native run is closing.
        // The worker checks this flag while polling and pushes quit in order.
    }

    private void emit(String line)throws IOException{
        if(!replies.offer((line+"\n").getBytes(StandardCharsets.UTF_8)))
            throw new IOException("Retro UCI output queue overloaded");
    }

    private void run() {
        Mailbox mailbox=null;
        try {
            List<String> identity=null;
            boolean abandoned=false;
            while(!stopping){
                if(mailbox!=null)mailbox.heartbeat();
                String line=commands.poll(1,TimeUnit.SECONDS);
                if(line==null)continue;
                if(line.equals("quit"))break;
                if(mailbox==null){
                    mailbox=new Mailbox();
                    mailbox.send("uci");
                    mailbox.launch();
                    identity=new ArrayList<>();
                    mailbox.until("uciok",65000,identity,false);
                    // An app-private native capability, not a UCI engine name or option.
                    hasArtworkView = identity.remove("id picoartwork yes");
                    identity.remove("id picoartwork no");
                    // Stop offering the native startup acknowledgement as soon
                    // as the emulator's UCI Lua worker is actually responsive.
                    try { new File(mailbox.session,"ui-ready").createNewFile(); }
                    catch(IOException ignored) {}
                    artworkMailbox=mailbox;
                }
                if(line.equals("uci")){
                    for(String reply:identity)emit(reply);
                }else if(line.equals("isready")){
                    mailbox.send(line);
                    mailbox.until("readyok",10000,null,false);
                    emit("readyok");
                }else if(line.startsWith("setoption name ")){
                    mailbox.send(line);
                }else if(line.startsWith("position ")){
                    // Only send on go: a device like Boris starts answering when
                    // the physical move is entered, before a later go arrives.
                    position=line;
                }else if(line.equals("ucinewgame")){
                    position="position startpos";
                    mailbox.send(line);
                    if(abandoned){
                        // The old search may still have moved before MAME reset.
                        // Everything up to readyok belongs to it and is dropped.
                        mailbox.send("isready");
                        mailbox.until("readyok",TIMEOUT_MS,null,false);
                        abandoned=false;
                    }
                }else if(line.equals("go")||line.startsWith("go ")){
                    if(line.startsWith("go ponder")||line.contains(" infinite"))
                        throw new IOException("Android Retro does not run ponder searches");
                    mailbox.send(position);
                    mailbox.send(line);
                    String result=mailbox.until("bestmove ",TIMEOUT_MS,null,true);
                    if(result==null)abandoned=true;
                    else if(!stopping)emit(result);
                }
            }
        } catch(Exception e) {
            if(!stopping) {
                exitCode=1;
                Log.w("PicoRetro","Internal MAME session failed: "+e.getMessage());
                try{emit("info string Android Retro: "+String.valueOf(e.getMessage()).replaceAll("[\\r\\n]+"," "));}
                catch(IOException ignored){}
            }
        } finally{
            artworkMailbox=null;
            if(mailbox!=null)mailbox.close();
            replies.offer(EOF);
            ended.countDown();
            forgot.run();
        }
    }

    /** Core startup has no new Retro worker yet. Never clean if Android
     * cannot verify the absence of the app's disposable native worker. */
    static void retireAbandonedRuns(Context context){
        try{
            android.app.ActivityManager am=(android.app.ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);
            if(am==null)return;
            java.util.List<android.app.ActivityManager.RunningAppProcessInfo> processes=am.getRunningAppProcesses();
            if(processes==null||processes.isEmpty())return;
            boolean foundSelf=false;
            for(android.app.ActivityManager.RunningAppProcessInfo process:processes){
                if(process.pid==android.os.Process.myPid())foundSelf=true;
                if((context.getPackageName()+":retro").equals(process.processName))return;
            }
            if(!foundSelf)return;
            RetroScratch.retire(new File(context.getFilesDir(),"retro-runs"),System.currentTimeMillis(),true);
        }catch(IOException|RuntimeException e){Log.w("PicoRetro","Old scratch cleanup deferred",e);}
    }

    static File control(Context c,String ticket){
        if(ticket==null||!ticket.matches("[a-f0-9]{32}"))throw new IllegalArgumentException("Invalid Retro launch token");
        return new File(new File(c.getFilesDir(),"retro-runs"),ticket);
    }

    static String cliPath(String path){
        if(path.indexOf(' ')<0)return path;
        return "'"+path+"'";
    }

    static boolean hasSavedArtworkView(File config) {
        if (!config.exists()) return false;
        // An unknown/unreadable config is not permission to override a choice.
        long length=config.length();
        if (!config.isFile() || length > (1<<20)) return true;
        try (InputStream input=new FileInputStream(config)) {
            byte[] data=new byte[(int)length]; int offset=0,n;
            while (offset<data.length && (n=input.read(data,offset,data.length-offset))>0) offset+=n;
            if(offset!=data.length || input.read()!=-1) return true;
            String saved=new String(data,StandardCharsets.UTF_8);
            return java.util.regex.Pattern.compile("<target\\b[^>]*\\bview\\s*=",java.util.regex.Pattern.CASE_INSENSITIVE)
                .matcher(saved).find();
        } catch (IOException|SecurityException e) {return true;}
    }

    private static File directory(File parent,String name)throws IOException {
        File dir=new File(parent,name);
        if(!dir.isDirectory()&&!dir.mkdirs())throw new IOException("Cannot create internal MAME directory");
        return dir;
    }
    private void asset(String name,File file)throws IOException{
        try(InputStream in=folders.context.getAssets().open("retro/"+name);
            OutputStream out=new FileOutputStream(file)){
            byte[] buf=new byte[8192];int count;
            while((count=in.read(buf))!=-1)out.write(buf,0,count);
        }
    }
    private void copyInterfaces(File target)throws IOException{
        // Original plugin already chooses the actual driver or its MAME parent.
        // Stage the same complete 292-module interface set as the iOS 0.289 runtime;
        // load_interface() resolves its transitive dependencies itself.
        String path="retro/picochessbridge/interfaces";
        String[] files=folders.context.getAssets().list(path);
        if(files==null||files.length==0||files.length>512)throw new IOException("Invalid Retro interface set");
        long total=0;
        for(String name:files){
            if(!name.matches("[a-z0-9_]{1,48}\\.lua"))throw new IOException("Invalid Retro interface filename");
            File dest=new File(target,name);
            asset("picochessbridge/interfaces/"+name,dest);
            total+=dest.length();
            if(dest.length()>196608||total>(16L<<20))throw new IOException("Retro Lua interfaces exceed bounds");
        }

    }

    private final class Mailbox implements AutoCloseable {
        final String ticket=UUID.randomUUID().toString().replace("-","");
        final File control=control(folders.context,ticket);
        final File session;
        final String cli;
        int tx=1,rx=1;
        boolean launched;
        long lastHeartbeat;

        Mailbox()throws IOException {
            session=directory(control,"session");
            try {
                heartbeat();
                RetroEmbeddedAssets.Paths files=RetroEmbeddedAssets.stage(folders,entry.driver,entry.artworkMachine,
                    entry.embeddedRoms,entry.embeddedArtwork,session,artwork);
                File plugins=directory(session,"plugins");
                boolean robotLayout="robotadv".equals(entry.driver)&&artwork;
                if(robotLayout){
                    File layoutPlugin=directory(plugins,"layout");
                    asset("layout/init.lua",new File(layoutPlugin,"init.lua"));
                    asset("layout/plugin.json",new File(layoutPlugin,"plugin.json"));
                }
                File plugin=directory(plugins,"picochessbridge");
                asset("boot.lua",new File(plugins,"boot.lua"));
                asset("picochessbridge/init.lua",new File(plugin,"init.lua"));
                asset("picochessbridge/artwork_board.lua",new File(plugin,"artwork_board.lua"));
                if("robotadv".equals(entry.driver)&&artwork&&sound)
                    asset("picochessbridge/novag_mechanical.lua",new File(plugin,"novag_mechanical.lua"));
                asset("picochessbridge/plugin.json",new File(plugin,"plugin.json"));
                copyInterfaces(directory(plugin,"interfaces"));
                File own=directory(folders.context.getFilesDir(),"mame-state");
                File resources=RetroEmbeddedSupport.ensure(folders.context,own);
                // Do not let a headless launch serialize over the saved artwork view.
                File cfg=directory(own,artwork?"cfg":"cfg-headless"), nvram=directory(own,"nvram");
                // Module/slot variants sharing a physical driver must not share saved BIOS/slot state.
                if(!entry.machine.equals(entry.driver)||!entry.launchArgs.isEmpty()){
                    cfg=directory(directory(cfg,"variants"),entry.machine);
                    nvram=directory(directory(nvram,"variants"),entry.machine);
                }
                if (artwork) {
                    File choice=new File(cfg,entry.driver+".pico-artwork-choice");
                    try (OutputStream out=new FileOutputStream(new File(plugin,"view-choice-path"))) {
                        out.write(choice.getAbsolutePath().getBytes(StandardCharsets.UTF_8));
                    }
                    if (!choice.exists() && !hasSavedArtworkView(new File(cfg,entry.driver+".cfg")))
                        new File(plugin,"prefer-realistic-artwork").createNewFile();
                }
                File sta=directory(own,"sta"),snap=directory(own,"snap");
                File ini=directory(own,"ini");
                File settings=new File(ini,"ui.ini");
                if(!settings.exists())try(OutputStream out=new FileOutputStream(settings)){
                    out.write("skip_warnings 1\n".getBytes(StandardCharsets.US_ASCII));
                }
                for(String dir:new String[]{"diff","comments","input","memcard","scores","samples","hash","language","cheat"})
                    directory(own,dir);
                cli=android.text.TextUtils.join(" ",entry.launchArgs)+" -skip_gameinfo -plugins -plugin picochessbridge"+(robotLayout?",layout":"")+(sound?"":" -sound none")+
                    (artwork || "smondialb".equals(entry.driver) ? "" : " -video none")+
                    " -pluginspath "+cliPath(plugins.getAbsolutePath())+
                    " -rompath "+cliPath(files.roms.getAbsolutePath())+
                    " -artpath "+cliPath(files.artwork.getAbsolutePath())+
                    " -inipath "+cliPath(ini.getAbsolutePath()+";"+new File(resources,"ini").getAbsolutePath())+
                    " -cfg_directory "+cliPath(cfg.getAbsolutePath())+
                    " -nvram_directory "+cliPath(nvram.getAbsolutePath())+
                    " -state_directory "+cliPath(sta.getAbsolutePath())+
                    " -snapshot_directory "+cliPath(snap.getAbsolutePath())+
                    " -diff_directory "+cliPath(new File(own,"diff").getAbsolutePath())+
                    " -input_directory "+cliPath(new File(own,"input").getAbsolutePath())+
                    " -comment_directory "+cliPath(new File(own,"comments").getAbsolutePath())+
                    " -samplepath "+cliPath(new File(own,"samples").getAbsolutePath())+
                    " -hashpath "+cliPath(new File(resources,"hash").getAbsolutePath())+
                    " -languagepath "+cliPath(new File(resources,"language").getAbsolutePath())+
                    " -ctrlrpath "+cliPath(new File(resources,"ctrlr").getAbsolutePath())+
                    " -homepath "+cliPath(own.getAbsolutePath());
            }catch(RuntimeException|IOException e){delete(control);throw e;}
        }

        private void event(String action){
            Intent i=new Intent(action).setPackage(folders.context.getPackageName())
                .putExtra("secret",secret).putExtra("ticket",ticket)
                .putExtra("machine",entry.driver).putExtra("cli",cli)
                .putExtra("artwork",artwork).putExtra("sound",sound);
            folders.context.sendBroadcast(i);
        }

        void artworkToggle(){
            Intent intent=new Intent(TOGGLE_ARTWORK).setPackage(folders.context.getPackageName())
                .putExtra("secret",secret).putExtra("ticket",ticket);
            folders.context.sendBroadcast(intent);
        }

        void launch()throws IOException,InterruptedException{
            if(stopping)throw new IOException("Retro closed before start");
            heartbeat();
            event(START);
            launched=true;
            long deadline=SystemClock.elapsedRealtime()+8000;
            while(SystemClock.elapsedRealtime()<deadline&&!stopping){
                if(marked("returned"))throw new IOException("Could not start the internal MAME engine");
                if(marked("accepted"))return;
                Thread.sleep(100);
            }
            throw new IOException("Open PicoChess to start internal MAME");
        }

        void heartbeat()throws IOException{
            long now=SystemClock.elapsedRealtime();
            if(lastHeartbeat!=0&&now-lastHeartbeat<4000)return;
            File stage=new File(session,"lease.tmp");
            try(OutputStream out=new FileOutputStream(stage)){
                out.write(Long.toString(System.currentTimeMillis()/1000).getBytes(StandardCharsets.US_ASCII));
            }
            if(!stage.renameTo(new File(session,"lease")))throw new IOException("Cannot refresh internal MAME lease");
            lastHeartbeat=now;
        }

        boolean marked(String marker){return new File(control,marker).isFile();}

        void send(String line)throws IOException{
            if(tx>65535)throw new IOException("Too many Retro commands");
            String name=String.format(Locale.ROOT,"in-%06d",tx);
            File draft=new File(session,"tmp-"+name);
            try(OutputStream out=new FileOutputStream(draft)){
                out.write((line+"\n").getBytes(StandardCharsets.UTF_8));
            }
            if(!draft.renameTo(new File(session,name)))throw new IOException("Cannot queue MAME command");
            tx++;
        }

        private String pauseSnapshot(){
            File mark=new File(session,"session-pause");
            try(FileInputStream in=new FileInputStream(mark)){
                byte[] data=new byte[128];
                int n=in.read(data);
                if(n<1||in.read()!=-1)return null;
                return new String(data,0,n,StandardCharsets.US_ASCII);
            }catch(IOException e){return null;}
        }

        /** Returns null if a new game was queued while the machine was still thinking. */
        String until(String prefix,long timeout,List<String> observed,boolean playing)throws IOException,InterruptedException{
            long deadline=RetroSessionTime.activeTime(SystemClock.elapsedRealtime(),pauseSnapshot())+timeout;
            boolean requestedStop=false;
            while(!stopping) {
                heartbeat();
                String pause=pauseSnapshot();
                if(RetroSessionTime.activeTime(SystemClock.elapsedRealtime(),pause)>=deadline)break;
                if(marked("returned")||new File(session,"closed").isFile()) {
                    String firmware = RetroFirmwareFailure.firstOnClose(entry.driver, this::next);
                    if(firmware != null) throw new IOException(firmware);
                    throw new IOException("Internal MAME closed before "+prefix.trim());
                }
                if(RetroSessionTime.isPaused(pause)){Thread.sleep(150);continue;}
                if(playing&&commands.contains("ucinewgame"))return null;
                if(playing&&stopSearch&&!requestedStop){send("stop");requestedStop=true;}
                // Original Retro View is independent of play. Never pull position,
                // speed, or other UCI settings out of their established queue order.
                if(playing && hasArtworkView() && commands.remove(NEXT_VIEW))send(NEXT_VIEW);
                String line=next();
                if(line!=null){
                    String firmware = RetroFirmwareFailure.message(entry.driver,line);
                    if(firmware != null) throw new IOException(firmware);
                    if(observed!=null)observed.add(line);
                    if(line.startsWith(prefix))return line;
                    if(playing&&line.startsWith("info "))emit(line);
                    continue;
                }
                Thread.sleep(60);
            }
            throw new IOException(stopping?"Retro engine closed":
                "No internal MAME response: "+prefix.trim()+" (open MAME view and confirm any startup notice)");
        }

        String next()throws IOException{
            File file=new File(session,String.format(Locale.ROOT,"out-%06d",rx));
            if(!file.isFile())return null;
            long size=file.length();
            if(size<1||size>4096||rx>65535)throw new IOException("Invalid Retro response");
            byte[] bytes=new byte[(int)size];
            try(DataInputStream in=new DataInputStream(new FileInputStream(file))){in.readFully(bytes);}
            if(!file.delete())throw new IOException("Could not retire Retro response");
            rx++;
            return new String(bytes,StandardCharsets.UTF_8).trim();
        }

        @Override public void close(){
            boolean closed=!launched||marked("returned")||new File(session,"closed").isFile();
            try{
                if(launched&&!closed){
                    try{send("quit");}catch(IOException ignored){}
                    long deadline=SystemClock.elapsedRealtime()+2600;
                    while(SystemClock.elapsedRealtime()<deadline){
                        closed=marked("returned")||new File(session,"closed").isFile();
                        if(closed)break;
                        Thread.sleep(70);
                    }
                }
            }catch(InterruptedException ignored){Thread.currentThread().interrupt();}
            finally{
                if(launched)event(CLOSE);
                if(closed)delete(control);
            }
        }
    }

    private static void delete(File node){
        File[] entries=node.listFiles();
        if(entries!=null)for(File file:entries)delete(file);
        node.delete();
    }
}
