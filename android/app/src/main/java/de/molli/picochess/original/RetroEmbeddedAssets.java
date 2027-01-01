package de.molli.picochess.original;

import android.net.Uri;
import java.io.*;
import java.util.*;
import java.util.regex.*;
import java.util.zip.*;

/** Read-only SAF sources staged under one disposable, app-private MAME session. */
final class RetroEmbeddedAssets {
    private static final long ROM_MAX=128L<<20, ARCHIVE_MAX=64L<<20, ART_MAX=16L<<20;
    private static final int XML_MAX=1<<20, MAX_FILES=768, MAX_DEPTH=8;
    private static final Pattern FILE_ATTR=Pattern.compile("\\bfile\\s*=\\s*(?:\"([^\"]+)\"|'([^']+)')");
    private static final Pattern ROM_NAME=Pattern.compile("[a-z0-9_]{1,48}\\.(?:zip|7z)");
    static final class Paths {
        final File roms, artwork;
        Paths(File r,File a){roms=r; artwork=a;}
    }

    static Paths stage(RetroFolders folders, String machine,String artworkMachine, Map<String,Uri> sources,
            RetroFolders.Node art, File session, boolean artworkEnabled) throws IOException {
        if(!machine.matches("[a-z0-9_]{1,48}"))throw new IOException("Invalid Retro machine");
        if(sources==null||sources.isEmpty())
            throw new IOException("Choose a readable ROM folder in Retro setup");
        File roms=new File(session,"roms"), artwork=new File(session,"artwork");
        mkdir(roms); mkdir(artwork);
        Stage s=new Stage(folders);
        for(Map.Entry<String,Uri> item:sources.entrySet()){
            if(!ROM_NAME.matcher(item.getKey()).matches())throw new IOException("Invalid Retro ROM filename");
            s.copy(item.getValue(),new File(roms,item.getKey()),ROM_MAX);
        }
        if(artworkEnabled&&art!=null){
            long start=android.os.SystemClock.elapsedRealtime();
            // The validated original artwork can be supplied under its original
            // profile/parent name; MAME looks for the actual driver's name.
            String source=s.get(art,artworkMachine+".zip")!=null||s.get(art,artworkMachine)!=null?artworkMachine:machine;
            s.artwork(art,artwork,source);
            if(!source.equals(machine))for(String suffix:new String[]{".zip",""}){
                File from=new File(artwork,source+suffix);
                if(from.exists()&&!from.renameTo(new File(artwork,machine+suffix)))throw new IOException("Cannot stage variant artwork");
            }
            android.util.Log.i("PicoRetroArtwork",machine+" prepared in "+
                (android.os.SystemClock.elapsedRealtime()-start)+" ms");
        }
        return new Paths(roms,artwork);
    }

    private static void mkdir(File folder)throws IOException{
        if(!folder.isDirectory()&&!folder.mkdirs())throw new IOException("Cannot create private Retro session folder");
    }

    private static final class Stage {
        final RetroFolders folders;
        final Map<String,Map<String,RetroFolders.Node>> listing=new HashMap<>();
        long remaining=384L<<20;
        int files;
        Stage(RetroFolders f){folders=f;}
        Map<String,RetroFolders.Node> children(RetroFolders.Node n)throws IOException{
            Map<String,RetroFolders.Node> m=listing.get(n.uri.toString());
            if(m==null){m=folders.children(n); listing.put(n.uri.toString(),m);}
            return m;
        }
        RetroFolders.Node get(RetroFolders.Node parent,String name)throws IOException{
            return children(parent).get(name.toLowerCase(Locale.ROOT));
        }
        void copy(Uri uri,File dest,long limit)throws IOException{
            try(InputStream in=folders.resolver.openInputStream(uri)){copy(in,dest,limit);}
            catch(SecurityException e){throw new IOException("Android denied reading a Retro file",e);}
        }
        void copy(InputStream in,File dest,long limit)throws IOException{
            if(in==null)throw new IOException("Cannot read Retro file");
            if(++files>MAX_FILES)throw new IOException("Too many Retro session files");
            mkdir(dest.getParentFile());
            File tmp=File.createTempFile(".part","",dest.getParentFile());
            try {
                try(OutputStream out=new FileOutputStream(tmp)){
                    byte[] bytes=new byte[32768]; int n; long total=0;
                    while((n=in.read(bytes))!=-1){
                        total+=n; remaining-=n;
                        if(total>limit||remaining<0)throw new IOException("Retro session size limit exceeded");
                        out.write(bytes,0,n);
                    }
                }
                if(!tmp.renameTo(dest))throw new IOException("Cannot publish private Retro session file");
            }finally{tmp.delete();}
        }

        void artwork(RetroFolders.Node art,File dest,String machine)throws IOException{
            RetroFolders.Node pack=get(art,machine+".zip"), loose=get(art,machine);
            Set<String> dependencies=new LinkedHashSet<>();
            if(pack!=null&&!pack.directory){
                File zip=new File(dest,machine+".zip");
                copy(pack.uri,zip,ARCHIVE_MAX);
                if("robotadv".equals(machine))NovagLayoutCompat.patchExactKnownLayout(folders.context,dest);
                try(ZipFile z=new ZipFile(zip)){
                    Enumeration<? extends ZipEntry> it=z.entries();
                    int checked=0;
                    while(it.hasMoreElements()){
                        if(++checked>4096)throw new IOException("Too many artwork archive entries");
                        ZipEntry e=it.nextElement();
                        if(!e.isDirectory()&&e.getName().toLowerCase(Locale.ROOT).endsWith(".lay")){
                            List<String> logical=resolve(machine,e.getName());
                            if(logical!=null&&machine.equals(logical.get(0)))
                                try(InputStream in=z.getInputStream(e)){collect(in,logical,dependencies);}
                        }
                    }
                }
            }else if(loose!=null&&loose.directory){
                copyLoose(loose,new File(dest,machine),machine,dependencies,0);
            }
            Map<String,File> siblings=new HashMap<>();
            for(String dep:dependencies){
                String[] parts=dep.split("/");
                if(parts[0].equalsIgnoreCase(machine))continue; // already inside selected machine artwork.
                File target=new File(dest,dep);
                RetroFolders.Node cur=art;
                for(String part:parts){
                    if(cur==null||!cur.directory){cur=null;break;}
                    cur=get(cur,part);
                }
                if(cur!=null&&!cur.directory){copy(cur.uri,target,ART_MAX); continue;}
                if(parts.length<2)continue;
                RetroFolders.Node archive=get(art,parts[0]+".zip");
                if(archive==null||archive.directory)continue;
                File local=siblings.get(archive.name);
                if(local==null){
                    local=new File(dest,parts[0]+".zip");
                    copy(archive.uri,local,ARCHIVE_MAX);
                    siblings.put(archive.name,local);
                }
                try(ZipFile z=new ZipFile(local)){
                    ZipEntry e=z.getEntry(dep.substring(parts[0].length()+1));
                    if(e==null)e=z.getEntry(dep);
                    if(e!=null&&!e.isDirectory())
                        try(InputStream in=z.getInputStream(e)){copy(in,target,ART_MAX);}
                }
            }
            if(pack!=null&&!pack.directory&&!dependencies.isEmpty())
                localizeArchive(new File(dest,machine+".zip"),dest,machine);
            chessPieces(art,dest);
        }

        // MAME's internal layouts draw their pieces from chess/*.svg in the art path.
        // No external layout refers to them, so they are not found as a dependency.
        void chessPieces(RetroFolders.Node art,File dest)throws IOException{
            File zip=new File(dest,"chess.zip");
            if(zip.isFile())return;
            RetroFolders.Node pack=get(art,"chess.zip"), loose=get(art,"chess");
            if(pack!=null&&!pack.directory)copy(pack.uri,zip,ARCHIVE_MAX);
            else if(loose!=null&&loose.directory)
                copyLoose(loose,new File(dest,"chess"),"chess",new LinkedHashSet<>(),0);
        }

        // MAME does not resolve a parent-directory path out of an artwork ZIP.
        // Rewrite only the private working ZIP; keep the source and its layout untouched.
        void localizeArchive(File archive,File artwork,String machine)throws IOException{
            File tmp=File.createTempFile(".art-",".zip",artwork);
            Map<String,File> linked=new LinkedHashMap<>();
            Set<String> names=new HashSet<>();
            try {
                try(ZipFile input=new ZipFile(archive);
                    ZipOutputStream output=new ZipOutputStream(new FileOutputStream(tmp))){
                    Enumeration<? extends ZipEntry> entries=input.entries();
                    while(entries.hasMoreElements()){
                        ZipEntry e=entries.nextElement();
                        if(e.isDirectory())continue;
                        String name=e.getName();
                        List<String> logical=resolve(machine,name);
                        if(logical==null||!android.text.TextUtils.join("/",logical).equals(machine+"/"+name)||!names.add(name))
                            throw new IOException("Invalid artwork ZIP entry");
                        output.putNextEntry(new ZipEntry(name));
                        try(InputStream in=input.getInputStream(e)){
                            if(name.toLowerCase(Locale.ROOT).endsWith(".lay")){
                                ByteArrayOutputStream data=new ByteArrayOutputStream();
                                transfer(in,data,XML_MAX);
                                String xml=localizeLayout(data.toString("UTF-8"), logical, artwork, machine, linked);
                                output.write(xml.getBytes("UTF-8"));
                            }else transfer(in,output,ART_MAX);
                        }
                        output.closeEntry();
                    }
                    for(Map.Entry<String,File> e:linked.entrySet()){
                        if(!names.add(e.getKey()))throw new IOException("Artwork dependency name collision");
                        output.putNextEntry(new ZipEntry(e.getKey()));
                        try(InputStream in=new FileInputStream(e.getValue())){transfer(in,output,ART_MAX);}
                        output.closeEntry();
                    }
                }
                if(!linked.isEmpty()&&!tmp.renameTo(archive))throw new IOException("Cannot publish private artwork ZIP");
            }finally{tmp.delete();}
        }

        String localizeLayout(String xml,List<String> layout,File artwork,String machine,Map<String,File> linked){
            String base=android.text.TextUtils.join("/",layout.subList(0,layout.size()-1));
            String relativeParent=base.length()>machine.length()?base.substring(machine.length()+1)+"/":"";
            Matcher m=FILE_ATTR.matcher(xml);
            StringBuffer b=new StringBuffer();
            while(m.find()){
                String val=(m.group(1)!=null?m.group(1):m.group(2)).replace("&amp;","&");
                List<String> path=resolve(base,val);
                if(path==null||machine.equals(path.get(0)))continue;
                File src=new File(artwork,android.text.TextUtils.join("/",path));
                if(!src.isFile())continue;
                String newPath="__pico_shared_assets/"+android.text.TextUtils.join("/",path);
                linked.put(relativeParent+newPath,src);
                String quote=m.group(1)!=null?"\"":"'";
                m.appendReplacement(b,Matcher.quoteReplacement("file="+quote+newPath.replace("&","&amp;")+quote));
            }
            m.appendTail(b);
            return b.toString();
        }

        void transfer(InputStream in,OutputStream out,long limit)throws IOException{
            byte[] buf=new byte[32768];int n;long total=0;
            while((n=in.read(buf))!=-1){
                total+=n;remaining-=n;
                if(total>limit||remaining<0)throw new IOException("Artwork ZIP exceeds size limit");
                out.write(buf,0,n);
            }
        }

        void copyLoose(RetroFolders.Node root,File dest,String path,Set<String> deps,int depth)throws IOException{
            if(depth>MAX_DEPTH)throw new IOException("Artwork folders are nested too deeply");
            for(RetroFolders.Node n:children(root).values()){
                if(!safe(n.name))continue;
                File p=new File(dest,n.name);
                if(n.directory){copyLoose(n,p,path+"/"+n.name,deps,depth+1);continue;}
                copy(n.uri,p,ART_MAX);
                if(n.name.toLowerCase(Locale.ROOT).endsWith(".lay")){
                    try(InputStream in=new FileInputStream(p)){
                        collect(in,Arrays.asList((path+"/"+n.name).split("/")),deps);
                    }
                }
            }
        }
        void collect(InputStream in,List<String> layout,Set<String> deps)throws IOException{
            ByteArrayOutputStream data=new ByteArrayOutputStream();
            byte[] buf=new byte[4096]; int n;
            while((n=in.read(buf))!=-1){
                if(data.size()+n>XML_MAX)throw new IOException("Artwork layout exceeds size limit");
                data.write(buf,0,n);
            }
            String base=android.text.TextUtils.join("/",layout.subList(0,layout.size()-1));
            String xml=data.toString("UTF-8");
            Matcher m=FILE_ATTR.matcher(xml);
            while(m.find()){
                String val=(m.group(1)!=null?m.group(1):m.group(2)).replace("&amp;","&");
                List<String> path=resolve(base,val);
                if(path!=null){
                    deps.add(android.text.TextUtils.join("/",path));
                    if(deps.size()>MAX_FILES)throw new IOException("Too many artwork dependencies");
                }
            }
        }
    }

    private static boolean safe(String part){
        return !part.isEmpty()&&part.length()<=160&&!part.equals(".")&&!part.equals("..")
            &&!part.matches(".*[\\\\/:;\\p{Cntrl}].*");
    }
    private static List<String> resolve(String base,String relative) {
        if(relative.startsWith("/")||relative.indexOf('\\')>=0)return null;
        List<String> parts=new ArrayList<>(Arrays.asList(base.split("/")));
        for(String part:relative.split("/",-1)){
            if(part.equals("."))continue;
            if(part.equals("..")){
                if(parts.isEmpty())return null;
                parts.remove(parts.size()-1);
            }else{
                if(!safe(part))return null;
                parts.add(part);
            }
        }
        return parts.isEmpty()||parts.size()>MAX_DEPTH?null:parts;
    }
}
