package de.molli.picochess.original;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.UriPermission;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.os.Build;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import android.util.AtomicFile;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.json.*;

/** SAF grants are per app. Only the user's chosen documents are indexed. */
final class RetroFolders {
    static final String PKG="com.seleuco.mame4d2024";
    static final String ACTIVITY="com.seleuco.mame4droid.MAME4droid";
    static final String AUTHORITY="com.android.externalstorage.documents";
    static final String DIR=DocumentsContract.Document.MIME_TYPE_DIR;
    static final int READ=Intent.FLAG_GRANT_READ_URI_PERMISSION, WRITE=Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
    static final String INSTALL="installation", ROMS="roms", ARTWORK="artwork", WORK="workspace";
    private static final String WORK_PARENT_ID="primary:Documents";
    private static final String WORK_ID=WORK_PARENT_ID+"/PicoChess";
    private static final String WORK_RELATIVE_PATH=Environment.DIRECTORY_DOCUMENTS+"/PicoChess/";
    private static final String[] COLS={
        DocumentsContract.Document.COLUMN_DOCUMENT_ID,
        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
        DocumentsContract.Document.COLUMN_MIME_TYPE,
        DocumentsContract.Document.COLUMN_SIZE,
        DocumentsContract.Document.COLUMN_LAST_MODIFIED
    };
    /** ROM checksums by file, size and date: a menu refresh or engine start need not reread them. */
    private static final Map<String,Set<Integer>> ROM_INDEX=new HashMap<>();

    static final class Node {
        final Uri tree,uri;
        final String id,name;
        final boolean directory;
        String version;  // size and date where the provider reports both
        Node(Uri tree,String id,String name,boolean directory) {
            this.tree=tree; this.id=id; this.name=name; this.directory=directory;
            uri=DocumentsContract.buildDocumentUriUsingTree(tree,id);
        }
    }

    static final class Entry {
        final String machine, driver, artworkMachine;
        final List<String> launchArgs;
        final Node root;
        final String artwork;
        final SortedSet<String> extraRomPaths;
        final Map<String,Uri> embeddedRoms;
        final Node embeddedArtwork;
        Entry(String m,String driver,List<String> args,String artName,Map<String,Uri> roms,Node art){
            machine=m; this.driver=driver; launchArgs=Collections.unmodifiableList(new ArrayList<>(args));
            artworkMachine=artName;
            root=null; artwork=null; extraRomPaths=Collections.unmodifiableSortedSet(new TreeSet<String>());
            embeddedRoms=Collections.unmodifiableMap(new LinkedHashMap<>(roms));
            embeddedArtwork=art;
        }
    }

    static final class Result {
        boolean installed,configured,hasArtworkFolder;
        String status="choose-roms", source="none";
        final Map<String,Entry> entries=new TreeMap<>();
        final Map<String,List<String>> missing=new TreeMap<>();
        String json() throws JSONException {
            return new JSONObject().put("installed",installed).put("configured",configured)
                .put("status",status).put("source",source).put("needsRomFolder",!configured)
                .put("hasArtworkFolder",hasArtworkFolder)
                .put("available",new JSONArray(entries.keySet())).put("missing",new JSONObject(missing))
                .put("detail",configured?"Missing ROM files for "+missing.size()+" profiles":"").toString();
        }
    }

    final Context context;
    final ContentResolver resolver;
    private final AtomicFile settings;

    RetroFolders(Context ctx){
        context=ctx;
        resolver=ctx.getContentResolver();
        settings=new AtomicFile(new File(ctx.getFilesDir(),"retro-saf.json"));
    }

    JSONObject read(){
        try{return new JSONObject(new String(settings.readFully(),StandardCharsets.UTF_8));}
        catch(IOException|JSONException e){return new JSONObject();}
    }

    Uri previous(String key){
        String value=read().optString(key);
        return value.isEmpty()?null:Uri.parse(value);
    }

    static Uri workspaceParentUri(){
        return DocumentsContract.buildDocumentUri(AUTHORITY,WORK_PARENT_ID);
    }

    /**
     * Create only a public directory via Android's Files MediaStore, not
     * unrestricted filesystem access. The temporary row is ours and is
     * removed immediately. The user must still grant the exact folder in SAF.
     */
    Uri prepareWorkspace() {
        File workspace=new File(Environment.getExternalStorageDirectory(),WORK_RELATIVE_PATH);
        try{
            if(workspace.isDirectory())
                return DocumentsContract.buildDocumentUri(AUTHORITY,WORK_ID);
        }catch(SecurityException unavailable){/* Scoped-storage provider owns the directory. */}
        if(Build.VERSION.SDK_INT<29)return workspaceParentUri();
        Uri marker=null;
        try{
            ContentValues values=new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME,"picochess-setup-"+UUID.randomUUID()+".txt");
            values.put(MediaStore.MediaColumns.MIME_TYPE,"text/plain");
            values.put(MediaStore.MediaColumns.RELATIVE_PATH,WORK_RELATIVE_PATH);
            values.put(MediaStore.MediaColumns.IS_PENDING,1);
            marker=resolver.insert(MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),values);
            if(marker!=null){
                // AOSP materializes the parent during insertion. Opening the
                // app-owned marker also covers providers which defer creation.
                try(OutputStream out=resolver.openOutputStream(marker,"w")){
                    if(out!=null){out.write(10);out.flush();}
                }
                return DocumentsContract.buildDocumentUri(AUTHORITY,WORK_ID);
            }
        }catch(IOException|RuntimeException refused){
            // Older or vendor-specific providers may deny this media collection.
            // SAF then opens Documents, where PicoChess can be created once.
        }finally{
            if(marker!=null){
                try{resolver.delete(marker,null,null);}
                catch(RuntimeException ignored){/* A pending row expires via the provider. */}
            }
        }
        return workspaceParentUri();
    }

    private static boolean overlap(Node a,Node b){
        if(a==null||b==null)return false;
        String x=a.id.toLowerCase(Locale.ROOT), y=b.id.toLowerCase(Locale.ROOT);
        return x.equals(y)||x.startsWith(y+"/")||y.startsWith(x+"/");
    }

    void select(Uri tree,int flags,String key)throws IOException {
        boolean isWork=WORK.equals(key);
        if(!isWork&&!INSTALL.equals(key)&&!ROMS.equals(key)&&!ARTWORK.equals(key))throw new IOException("Unknown folder request");
        Node root=treeRoot(tree);
        int needed=READ|(isWork?WRITE:0);
        if(root==null || (isWork && (!WORK_ID.equals(root.id)||raw(root)==null)))
            throw new IOException(isWork?"Choose Documents/PicoChess only.":"Choose a readable storage folder.");
        if(isWork&&(overlap(root,treeRoot(previous(INSTALL)))||overlap(root,treeRoot(previous(ROMS)))
            ||overlap(root,treeRoot(previous(ARTWORK)))))
            throw new IOException("Use a separate folder for PicoChess's temporary sessions.");
        if((flags&needed)!=needed)throw new IOException("Android did not grant the required folder access.");
        resolver.takePersistableUriPermission(tree,needed);
        if(!isWork){
            for(UriPermission permission:resolver.getPersistedUriPermissions())
                if(tree.equals(permission.getUri())&&permission.isWritePermission()){
                    // Old engineering builds may have requested a write grant.
                    try{resolver.releasePersistableUriPermission(tree,WRITE);}catch(SecurityException ignored){}
                    break;
                }
        }
        JSONObject state=read();
        String prior=state.optString(key);
        FileOutputStream out=null;
        try{
            state.put(key,tree.toString());
            out=settings.startWrite();
            out.write(state.toString().getBytes(StandardCharsets.UTF_8));
            settings.finishWrite(out);
            if(!prior.isEmpty()&&!prior.equals(tree.toString())
                && (INSTALL.equals(key)||!prior.equals(state.optString(INSTALL)))
                && (ROMS.equals(key)||!prior.equals(state.optString(ROMS)))
                && (ARTWORK.equals(key)||!prior.equals(state.optString(ARTWORK)))
                && (WORK.equals(key)||!prior.equals(state.optString(WORK)))){
                Uri obsolete=Uri.parse(prior);
                for(UriPermission permission:resolver.getPersistedUriPermissions())
                    if(obsolete.equals(permission.getUri())){
                        int granted=(permission.isReadPermission()?READ:0)|(permission.isWritePermission()?WRITE:0);
                        try{resolver.releasePersistableUriPermission(obsolete,granted);}catch(SecurityException ignored){}
                        break;
                    }
            }
        }catch(IOException|JSONException e){
            if(out!=null)settings.failWrite(out);
            throw new IOException("Could not save MAME folder choice",e);
        }
    }

    private boolean granted(Uri tree,boolean write){
        if(tree==null)return false;
        for(UriPermission p:resolver.getPersistedUriPermissions())
            if(tree.equals(p.getUri())&&p.isReadPermission()&&(!write||p.isWritePermission()))return true;
        return false;
    }

    static Node treeRoot(Uri u){
        try {
            if(u==null||!AUTHORITY.equals(u.getAuthority())||!"content".equals(u.getScheme())||!DocumentsContract.isTreeUri(u))
                return null;
            String id=DocumentsContract.getTreeDocumentId(u);
            int i=id.lastIndexOf('/');
            return new Node(u,id,i>=0?id.substring(i+1):id,true);
        }catch(RuntimeException e){return null;}
    }

    // Only the internal volume has a tested raw mapping for MAME's Lua mailbox.
    // No directory escapes or command-line delimiters in a derived argument.
    static String raw(Node n) {
        if(n==null||!n.id.startsWith("primary:"))return null;
        String rel=n.id.substring(8);
        if(rel.isEmpty()||rel.length()>260)return null;
        for(String s:rel.split("/",-1)){
            if(!s.matches("[\\p{L}\\p{N} ._()+=,@!-]+")||s.equals(".")||s.equals(".."))return null;
        }
        if(rel.equals("Android/data")||rel.startsWith("Android/data/")||
            rel.equals("Android/obb")||rel.startsWith("Android/obb/"))return null;
        return new File(Environment.getExternalStorageDirectory(),rel).getAbsolutePath();
    }

    Map<String,Node> children(Node parent)throws IOException{
        Map<String,Node> seen=new LinkedHashMap<>();
        Uri uri=DocumentsContract.buildChildDocumentsUriUsingTree(parent.tree,parent.id);
        try(Cursor c=resolver.query(uri,COLS,null,null,null)){
            if(c==null)throw new IOException("Android cannot read the selected folder");
            while(c.moveToNext()){
                String id=c.getString(0),name=c.getString(1);
                if(id!=null&&name!=null){
                    Node node=new Node(parent.tree,id,name,DIR.equals(c.getString(2)));
                    if(!c.isNull(3)&&!c.isNull(4))node.version=c.getLong(3)+"/"+c.getLong(4);
                    seen.putIfAbsent(name.toLowerCase(Locale.ROOT),node);
                }
                if(seen.size()>=30000)break;
            }
        }catch(RuntimeException e){throw new IOException("Android cannot read the selected folder",e);}
        return seen;
    }

    private void importRoms(Map<String,Node> children,Map<String,Node> roms){
        for(Node n:children.values()){
            if(n.directory)continue;
            String name=n.name.toLowerCase(Locale.ROOT);
            if(!name.matches("[a-z0-9_]{1,48}\\.(zip|7z)"))continue;
            String m=name.substring(0,name.lastIndexOf('.'));
            roms.putIfAbsent(m,n);
        }
    }

    boolean installed(){
        File lib=new File(context.getApplicationInfo().nativeLibraryDir);
        return new File(lib,"libMAME4droid.so").isFile()
            && new File(lib,"libmame4droid-jni.so").isFile();
    }

    String packageRevision(String machine){
        try{
            android.content.pm.PackageInfo info=context.getPackageManager().getPackageInfo(context.getPackageName(),0);
            return EngineRevision.digest("retro-embedded",machine,info.versionName,Long.toString(info.lastUpdateTime));
        }catch(android.content.pm.PackageManager.NameNotFoundException e){return null;}
    }

    private JSONObject catalog()throws IOException,JSONException {
        try(InputStream in=context.getAssets().open("retro/launch-profiles.json")){
            return new JSONObject(readBounded(in,131072));
        }
    }

    /** Checksums a clone needs from its parent archive when it has no archive of its own. */
    private JSONObject parentRoms()throws IOException,JSONException {
        try(InputStream in=context.getAssets().open("retro/parent-roms.json")){
            JSONObject index=new JSONObject(readBounded(in,65536));
            if(index.getInt("schema")!=1)throw new IOException("Unknown Retro parent ROM schema");
            return index.getJSONObject("profiles");
        }
    }

    private Set<Integer> checksums(Node archive){
        String key=archive.version==null?null:archive.uri+"|"+archive.version;
        synchronized(ROM_INDEX){
            Set<Integer> known=key==null?null:ROM_INDEX.get(key);
            if(known!=null)return known;
        }
        Set<Integer> sums=Collections.emptySet();
        // A 7z directory is compressed; such a clone still needs its own archive.
        if(archive.name.toLowerCase(Locale.ROOT).endsWith(".zip")){
            try(android.os.ParcelFileDescriptor file=resolver.openFileDescriptor(archive.uri,"r")){
                if(file==null)return sums;
                try(FileInputStream in=new FileInputStream(file.getFileDescriptor())){
                    sums=RetroRomIndex.checksums(in.getChannel());
                }
            }catch(IOException|RuntimeException unreadable){
                android.util.Log.w("PicoRetro","Cannot read the contents of "+archive.name);
                return Collections.emptySet();
            }
        }
        if(key!=null)synchronized(ROM_INDEX){
            if(ROM_INDEX.size()>=1024)ROM_INDEX.clear();
            ROM_INDEX.put(key,sums);
        }
        return sums;
    }

    /** MAME also looks for a clone's ROMs in its parent archive, by checksum. */
    private boolean parentHas(JSONArray needed,JSONArray parents,Map<String,Node> roms)throws JSONException {
        if(needed==null||needed.length()==0)return false;
        Set<Integer> present=new HashSet<>();
        for(int i=0;i<parents.length();i++){
            Node parent=roms.get(parents.getString(i));
            if(parent!=null)present.addAll(checksums(parent));
        }
        for(int i=0;i<needed.length();i++)
            if(!present.contains((int)Long.parseLong(needed.getString(i),16)))return false;
        return true;
    }

    private static String readBounded(InputStream in,int max)throws IOException{
        ByteArrayOutputStream data=new ByteArrayOutputStream();
        byte[] buf=new byte[4096];int n;
        while((n=in.read(buf))!=-1){
            if(data.size()+n>max)throw new IOException("Retro index exceeds size limit");
            data.write(buf,0,n);
        }
        return new String(data.toByteArray(),StandardCharsets.UTF_8);
    }

    private Node artworkFolder(){
        Uri chosen=previous(ARTWORK);
        try{
            if(chosen!=null){
                Node art=treeRoot(chosen);
                if(art!=null&&granted(chosen,false)){
                    children(art); // validate the persisted grant against the provider
                    return art;
                }
                return null;  // never silently switch a changed explicit choice
            }
            Uri legacy=previous(INSTALL);
            Node root=treeRoot(legacy);
            if(root!=null&&granted(legacy,false)){
                Node art=children(root).get("artwork");
                if(art!=null&&art.directory){
                    children(art);
                    return art;
                }
            }
        }catch(IOException|RuntimeException ignored){/* Artwork is optional. */}
        return null;
    }

    private List<Map<String,Node>> softwareRoots(Map<String,Node> inside)throws IOException{
        List<Map<String,Node>> roots=new ArrayList<>(); roots.add(inside);
        for(String child:new String[]{"roms","software"}){
            Node n=inside.get(child); if(n!=null&&n.directory)try{roots.add(children(n));}catch(IOException ignored){/* optional folder */}
        }
        return roots;
    }

    /** Fixed APK metadata only; never accept arbitrary user/ROM-supplied command switches. */
    static List<String> variantArgs(JSONArray values)throws IOException,JSONException{
        if(values.length()>5)throw new IOException("Too many Retro variant arguments");
        Set<String> switches=new HashSet<>(Arrays.asList("-bios","-cart","-exp","-rom"));
        List<String> args=new ArrayList<>();
        boolean awaiting=false;
        for(int i=0;i<values.length();i++){
            String arg=values.getString(i);
            if(arg.startsWith("-")){
                if(awaiting||!switches.contains(arg))throw new IOException("Invalid Retro variant option");
                awaiting=true;
            }else{
                if(!arg.matches("[A-Za-z0-9_,=+:-]{1,80}"))throw new IOException("Invalid Retro variant value");
                awaiting=false;
            }
            args.add(arg);
        }
        if(awaiting)throw new IOException("Missing Retro variant value");
        return args;
    }

    Result scan() {
        Result result=new Result();
        result.installed=installed();
        if(!result.installed){result.status="mame-missing";return result;}
        Node art=artworkFolder();
        result.hasArtworkFolder=art!=null;
        Uri romFolder=previous(ROMS);
        Node romRoot=treeRoot(romFolder);
        if(romFolder==null)return result;
        if(romRoot==null||!granted(romFolder,false)){
            result.status="storage-unavailable";
            return result;
        }
        try{
            Map<String,Node> inside=children(romRoot);
            result.configured=true;
            result.source="shared";
            Map<String,Node> roms=new HashMap<>();
            importRoms(inside,roms);
            // Old builds let the user point at a data folder containing roms/.
            Node legacyChild=inside.get("roms");
            if(legacyChild!=null&&legacyChild.directory){
                try{importRoms(children(legacyChild),roms);}catch(IOException ignored){}
            }
            JSONObject manifest=catalog();
            if(manifest.getInt("schema")!=2)throw new IOException("Unknown Retro manifest schema");
            JSONObject catalog=manifest.getJSONObject("profiles");
            JSONObject parentRoms=null;
            Iterator<String> keys=catalog.keys();
            Map<String,Map<String,Node>> nested=new HashMap<>();
            List<Map<String,Node>> softRoots=softwareRoots(inside);
            while(keys.hasNext()){
                String machine=keys.next();
                JSONObject profile=catalog.getJSONObject(machine);
                String driver=profile.getString("driver");
                String artName=profile.getString("artwork");
                if(!machine.matches("[a-z0-9_]{1,48}")||!driver.matches("[a-z0-9_]{1,48}")||
                   !artName.matches("[a-z0-9_]{1,48}"))throw new IOException("Invalid Retro profile ID");
                List<String> args=variantArgs(profile.getJSONArray("args"));
                Map<String,Uri> needed=new LinkedHashMap<>();
                List<String> missing=new ArrayList<>();
                JSONArray requirements=profile.getJSONArray("roms");
                JSONObject software=profile.getJSONObject("soft");
                for(int i=0;i<requirements.length();i++){
                    String required=requirements.getString(i);
                    if(!required.matches("[a-z0-9_]{1,48}"))throw new IOException("Invalid Retro archive ID");
                    Node dep=roms.get(required);
                    if(dep==null){
                        JSONArray lists=software.optJSONArray(required);
                        if(lists!=null)for(int n=0;n<lists.length()&&dep==null;n++){
                            String list=lists.getString(n);
                            if(!list.matches("[a-z0-9_]{1,48}"))throw new IOException("Invalid Retro software list");
                            Map<String,Node> indexed=nested.get(list);
                            if(indexed==null){
                                indexed=new HashMap<>();
                                // Exact selected folder, or its conventional roms/software children only.
                                for(Map<String,Node> parent:softRoots){
                                    Node folder=parent.get(list);
                                    if(folder!=null&&folder.directory)try{importRoms(children(folder),indexed);}catch(IOException ignored){/* optional list folder */}
                                }
                                nested.put(list,indexed);
                            }
                            dep=indexed.get(required);
                        }
                    }
                    if(dep==null&&required.equals(driver)){
                        if(parentRoms==null)parentRoms=parentRoms();
                        // The parent archive itself is handed to MAME through "optional" below.
                        if(parentHas(parentRoms.optJSONArray(machine),profile.getJSONArray("optional"),roms))continue;
                    }
                    if(dep==null){missing.add(required+".zip or .7z");continue;}
                    needed.put(dep.name.toLowerCase(Locale.ROOT),dep.uri);
                }
                JSONArray optional=profile.getJSONArray("optional");
                for(int i=0;i<optional.length();i++){
                    String name=optional.getString(i);
                    if(!name.matches("[a-z0-9_]{1,48}"))throw new IOException("Invalid Retro optional archive");
                    Node dep=roms.get(name);
                    if(dep!=null)needed.putIfAbsent(dep.name.toLowerCase(Locale.ROOT),dep.uri);
                }
                if(missing.isEmpty())result.entries.put(machine,new Entry(machine,driver,args,artName,needed,art));
                else result.missing.put(machine,missing);
            }
            result.status=result.entries.isEmpty()?"no-matches":"ready";
        }catch(IOException|RuntimeException|JSONException e){
            result.entries.clear(); result.configured=false; result.status="storage-unavailable";
        }
        return result;
    }

    Uri create(Uri parent,String mime,String name)throws IOException{
        Uri created=DocumentsContract.createDocument(resolver,parent,mime,name);
        if(created==null)throw new IOException("Cannot create Retro session document: "+name);
        return created;
    }

    Uri rename(Uri file,String name)throws IOException{
        Uri next=DocumentsContract.renameDocument(resolver,file,name);
        // MAME may have consumed it already: the returned document ID is enough.
        if(next==null||!DocumentsContract.getDocumentId(next).endsWith("/"+name))
            throw new IOException("Cannot publish Retro session document: "+name);
        return next;
    }

    void write(Uri file,InputStream data)throws IOException{
        try(OutputStream out=resolver.openOutputStream(file,"w")){
            if(out==null)throw new IOException("Cannot write Retro session document");
            byte[] buf=new byte[8192];int n;
            while((n=data.read(buf))!=-1)out.write(buf,0,n);
        }
    }

    void stage(Uri parent,String name,String asset)throws IOException{
        try(InputStream in=context.getAssets().open("retro/"+asset)){
            Uri uri=create(parent,"application/octet-stream",name);
            if(!DocumentsContract.getDocumentId(uri).endsWith("/"+name))uri=rename(uri,name);
            write(uri,in);
        }
    }

    void stageInterfaces(Uri dest,String machine)throws IOException {
        final java.util.regex.Pattern reference=java.util.regex.Pattern.compile(
            "load_interface\\(\"([a-z0-9_]{1,48})\"\\)");
        Deque<String> pending=new ArrayDeque<>();
        Set<String> seen=new HashSet<>();
        pending.add(machine);
        while(!pending.isEmpty()){
            String name=pending.remove();
            if(!seen.add(name))continue;
            if(seen.size()>40)throw new IOException("Too many Retro Lua interface dependencies");
            String asset="picochessbridge/interfaces/"+name+".lua";
            try(InputStream in=context.getAssets().open("retro/"+asset)){
                ByteArrayOutputStream data=new ByteArrayOutputStream();
                byte[] buf=new byte[4096];int n;
                while((n=in.read(buf))!=-1){
                    if(data.size()+n>196608)throw new IOException("Retro Lua interface is too large");
                    data.write(buf,0,n);
                }
                java.util.regex.Matcher m=reference.matcher(new String(data.toByteArray(),StandardCharsets.UTF_8));
                while(m.find())pending.add(m.group(1));
            }
            stage(dest,name+".lua",asset);
        }
    }

    Node child(Node parent,String name)throws IOException{
        return children(parent).get(name.toLowerCase(Locale.ROOT));
    }
}
