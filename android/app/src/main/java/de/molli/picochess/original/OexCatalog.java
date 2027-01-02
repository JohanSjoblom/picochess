package de.molli.picochess.original;

import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.PackageInfo;
import android.content.pm.ResolveInfo;
import android.content.res.XmlResourceParser;
import android.os.Build;
import org.xmlpull.v1.XmlPullParser;
import java.io.File;
import java.io.InputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.io.FileInputStream;
import java.io.IOException;
import java.util.*;

final class OexCatalog {
    private static final String PROVIDER="intent.chess.provider.ENGINE";
    private static final String ACTIVATION="intent.chess.provider.ACTIVATION";
    private final PackageManager manager;
    private final Context context;
    private final EngineRevision.FileCache viewerRevisionCache=new EngineRevision.FileCache();
    OexCatalog(Context app) {context=app;manager=app.getPackageManager();}
    static final class Entry {
        final String id, name, pkg, error;
        final File executable;
        Entry(String id, String label, String pkg, File executable, String error) {
            this.id=id;this.name=label;this.pkg=pkg;this.executable=executable;this.error=error;
        }
    }
    List<Entry> scan() {return scan(null);}
    private List<Entry> scan(String packageFilter) {
        Intent activation=new Intent(ACTIVATION),provider=new Intent(PROVIDER);
        if(packageFilter!=null){activation.setPackage(packageFilter);provider.setPackage(packageFilter);}
        Map<String,Entry> entries=new LinkedHashMap<>();
        Set<String> license=new HashSet<>();
        for(ResolveInfo ri: manager.queryIntentActivities(activation,0))
            if(ri!=null&&ri.activityInfo!=null)license.add(ri.activityInfo.packageName);
        for(ResolveInfo ri: manager.queryIntentActivities(provider,PackageManager.GET_META_DATA)){
            if(entries.size()>=256)break;
            ActivityInfo info=ri==null?null:ri.activityInfo;
            if(info==null || !info.exported || info.metaData==null || info.applicationInfo==null)continue;
            String pkg=info.packageName;
            if(pkg==null || pkg.isEmpty())continue;
            try {
                String authority=info.metaData.getString("chess.provider.engine.authority");
                if(authority==null || authority.trim().isEmpty())continue;
                android.content.res.Resources res=manager.getResourcesForApplication(info.applicationInfo);
                int rid=res.getIdentifier("enginelist","xml",pkg);
                if(rid==0)continue;
                Map<String,Entry> pack=new LinkedHashMap<>();
                try(XmlResourceParser xml=res.getXml(rid)){
                    int scanned=0;
                    for(int t=xml.getEventType();t!=XmlPullParser.END_DOCUMENT && scanned++<4096 && pack.size()<128;t=xml.next()){
                        if(t!=XmlPullParser.START_TAG || !"engine".equalsIgnoreCase(xml.getName()))continue;
                        String file=xml.getAttributeValue(null,"filename"),name=xml.getAttributeValue(null,"name"),
                            target=xml.getAttributeValue(null,"target");
                        if(file==null || !file.matches("lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so"))continue;
                        if(name==null || name.isEmpty())name=file;
                        if(name.length()>512)name=name.substring(0,512);
                        name=name.replaceAll("[\\p{Cntrl}\\p{Cf}]"," ").trim();
                        if(name.isEmpty())name=file;
                        if(name.length()>90)name=name.substring(0,90);
                        String id="oex:"+pkg+":"+file;
                        String why=null;
                        File executable=null;
                        Set<String> targets=new HashSet<>();
                        if(target!=null&&target.length()<=512)for(String abi:target.split("\\|"))targets.add(abi.trim());
                        if(license.contains(pkg))why=context.getString(R.string.oex_license);
                        else if(Collections.disjoint(targets,Arrays.asList(Build.SUPPORTED_ABIS)))why=context.getString(R.string.oex_abi);
                        else if(info.applicationInfo.nativeLibraryDir==null)why=context.getString(R.string.oex_no_dir);
                        else try {
                            File base=new File(info.applicationInfo.nativeLibraryDir).getCanonicalFile();
                            File elf=new File(base,file).getCanonicalFile();
                            if(!base.equals(elf.getParentFile()) || !elf.getName().equals(file) || !elf.isFile() || !elf.canExecute())
                                why=context.getString(R.string.oex_no_program);
                            else {
                                String abi=elfAbi(elf);
                                if(abi==null || !targets.contains(abi) || !Arrays.asList(Build.SUPPORTED_ABIS).contains(abi))
                                    why=context.getString(R.string.oex_wrong_abi);
                                else executable=elf;
                            }
                        } catch(IOException | SecurityException ex){
                            why=context.getString(R.string.oex_unreadable);
                        }
                        if(entries.size()+pack.size()>=256)break;
                        Entry previous=pack.get(id);
                        if(previous==null || (previous.executable==null && executable!=null))
                            pack.put(id,new Entry(id,name,pkg,executable,why));
                    }
                }
                for(Entry e:pack.values()){
                    Entry old=entries.get(e.id);
                    if(old==null || (old.executable==null && e.executable!=null))entries.put(e.id,e);
                }
            } catch(Exception ignored) { /* one bad/uninstalled package must not hide the rest */ }
        }
        List<Entry> result=new ArrayList<>(entries.values());
        Collections.sort(result,(a,b)->{
            int available=Boolean.compare(a.executable==null,b.executable==null);
            return available!=0?available:String.CASE_INSENSITIVE_ORDER.compare(a.name,b.name);
        });
        return result;
    }
    Entry find(String id) {
        // Refresh only the selected app's records. An unrelated provider or the
        // merged catalog limit cannot change the identity of the selected engine.
        if(id==null)return null;
        String[] parts=id.split(":",3);
        if(parts.length!=3||!parts[0].equals("oex")||parts[1].isEmpty())return null;
        for(Entry e:scan(parts[1]))if(e.id.equals(id))return e;
        return null;
    }
    static final class ViewerAssets {
        final Context context;
        final ViewerAssetRoot root;
        final Set<String> capabilities;
        final int enginePort,authVersion;
        ViewerAssets(Context context,ViewerAssetRoot root,Set<String> capabilities,int enginePort,int authVersion){this.context=context;this.root=root;this.capabilities=capabilities;this.enginePort=enginePort;this.authVersion=authVersion;}
    }
    ViewerAssets viewerAssets(String id) {
        Entry entry=find(id);
        if(entry==null||entry.executable==null)return null;
        // A provider may opt in from its own engine record. Do not execute code
        // from arbitrary installed packages inside PicoChess' WebView.
        if(manager.checkSignatures(context.getPackageName(),entry.pkg)!=PackageManager.SIGNATURE_MATCH)return null;
        try {
        // Bind legacy permission to an exact installed executable
        // and version, and reject a package-update race.
        PackageInfo before=manager.getPackageInfo(entry.pkg,0);
        final long version=Build.VERSION.SDK_INT>=28?before.getLongVersionCode():before.versionCode;
        final long updated=before.lastUpdateTime, size=entry.executable.length(), modified=entry.executable.lastModified();
        if(before.applicationInfo==null||before.applicationInfo.nativeLibraryDir==null||
            !new File(before.applicationInfo.nativeLibraryDir).getCanonicalFile().equals(entry.executable.getParentFile())||
            !entry.executable.equals(entry.executable.getCanonicalFile())||!entry.executable.isFile())return null;
        final String installation=EngineRevision.digest(id,entry.pkg,Long.toString(version),Long.toString(updated),entry.executable.getPath(),Long.toString(size),Long.toString(modified));
            Context owner=context.createPackageContext(entry.pkg,0);
            int rid=owner.getResources().getIdentifier("enginelist","xml",entry.pkg);
            if(rid==0)return null;
            try(XmlResourceParser xml=owner.getResources().getXml(rid)){
                int count=0;
                for(int t=xml.getEventType();t!=XmlPullParser.END_DOCUMENT&&count++<4096;t=xml.next()){
                    if(t==XmlPullParser.START_TAG&&"engine".equalsIgnoreCase(xml.getName())&&
                            entry.executable.getName().equals(xml.getAttributeValue(null,"filename"))){
                        String executable=entry.executable.getName(),layout=xml.getAttributeValue(null,"viewer");
                        ViewerAssetRoot root=ViewerAssetRoot.resolve(executable,layout,Collections.emptySet());
                        if(root==null)return null;
                        int enginePort=0,authVersion=0;
                        if(root.engineOwned){
                            byte[] config=ViewerCapabilities.optional(owner.getAssets()::open,root.prefix+"viewer.json",4096);
                            if(config==null)return null;
                            org.json.JSONObject descriptor=new org.json.JSONObject(new String(config,StandardCharsets.UTF_8));
                            enginePort=descriptor.getInt("port");
                            if(descriptor.getInt("version")!=1||enginePort<1024||enginePort>65535)return null;
                            String auth=descriptor.optString("auth","");
                            if(!auth.isEmpty()&&!"hmac-cookie-v2".equals(auth))return null;
                            authVersion=auth.isEmpty()?1:2;
                        }else try(java.io.InputStream in=owner.getAssets().open(root.prefix+"index.html")){
                            if(in.read()<0)return null;
                        }
                        Set<String> capabilities=ViewerCapabilities.resolve(owner.getAssets()::open,context.getAssets()::open,id,version,root.prefix,executable,
                            ()->viewerRevisionCache.contentRevision(id,entry.pkg,entry.executable,installation));
                        PackageInfo after=manager.getPackageInfo(entry.pkg,0);
                        long afterVersion=Build.VERSION.SDK_INT>=28?after.getLongVersionCode():after.versionCode;
                        if(afterVersion!=version||after.lastUpdateTime!=updated||after.applicationInfo==null||after.applicationInfo.nativeLibraryDir==null||
                            !new File(after.applicationInfo.nativeLibraryDir).getCanonicalFile().equals(entry.executable.getParentFile())||
                            !entry.executable.equals(entry.executable.getCanonicalFile())||!entry.executable.isFile()||!entry.executable.canExecute()||
                            entry.executable.length()!=size||entry.executable.lastModified()!=modified||
                            manager.checkSignatures(context.getPackageName(),entry.pkg)!=PackageManager.SIGNATURE_MATCH)return null;
                        root=ViewerAssetRoot.resolve(executable,layout,capabilities);
                        return root==null?null:new ViewerAssets(owner,root,capabilities,enginePort,authVersion);
                    }
                }
            }
        } catch(Exception ignored) {}
        return null;
    }
    String viewerLevelConfig(String id) {
        ViewerAssets owner=viewerAssets(id);
        if(owner==null)return null;
        String executable=id.substring(id.lastIndexOf(':')+1);
        try(InputStream in=owner.context.getAssets().open(owner.root.prefix+executable+".uci")){
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            byte[] buf=new byte[512];
            for(int n;(n=in.read(buf))!=-1;){
                if(out.size()+n>4096)return null;
                out.write(buf,0,n);
            }
            return new String(out.toByteArray(),StandardCharsets.UTF_8);
        }catch(IOException ignored){return null;}
    }
    String viewerCapabilities(String id) {
        ViewerAssets owner=viewerAssets(id);
        return owner==null?"":android.text.TextUtils.join(",",owner.capabilities);
    }
    boolean viewerIsHeritage(String id) {
        ViewerAssets owner=viewerAssets(id);
        return owner!=null&&(owner.root.readOnly||owner.root.interactive||owner.root.engineOwned);
    }
    boolean viewerNeedsTelemetry(String id) {
        ViewerAssets owner=viewerAssets(id);
        return owner!=null&&!owner.root.readOnly&&!owner.root.engineOwned;
    }
    // Signed provider metadata; unlike viewer assets, no artwork opt-in needed.
    String providerPresetConfig(String id) {
        Entry entry=find(id);
        if(entry==null||entry.executable==null||entry.error!=null)return null;
        if(manager.checkSignatures(context.getPackageName(),entry.pkg)!=PackageManager.SIGNATURE_MATCH)return null;
        try {
            Context owner=context.createPackageContext(entry.pkg,0);
            try(InputStream in=owner.getAssets().open("pico-engine-presets/"+entry.executable.getName()+".json")){
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                byte[] buf=new byte[1024];
                for(int n;(n=in.read(buf))!=-1;){
                    if(out.size()+n>65536)return null;
                    out.write(buf,0,n);
                }
                return new String(out.toByteArray(),StandardCharsets.UTF_8);
            }
        } catch(Exception ignored) {return null;}
    }
    static String elfAbi(File file) {
        try(FileInputStream in=new FileInputStream(file)){
            byte[] b=new byte[20];int n=0,r;
            while(n<b.length && (r=in.read(b,n,b.length-n))>0)n+=r;
            if(n!=b.length || b[0]!=127 || b[1]!='E' || b[2]!='L' || b[3]!='F' || b[5]!=1)return null;
            int machine=(b[18]&255)|((b[19]&255)<<8);
            if(machine==183 && b[4]==2)return "arm64-v8a";
            if(machine==40 && b[4]==1)return "armeabi-v7a";
            if(machine==62 && b[4]==2)return "x86_64";
            if(machine==3 && b[4]==1)return "x86";
            if(machine==243 && b[4]==2)return "riscv64";
        } catch(IOException ignored){}
        return null;
    }
}
