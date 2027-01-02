package de.molli.picochess.original;
import java.io.File;
import java.io.IOException;

/** Only generated MAME scratch tickets; caller proves the worker is absent. */
final class RetroScratch {
    static void retire(File root,long now,boolean workerAbsent)throws IOException{
        if(!workerAbsent)return;
        File canonical=new File(root.getParentFile().getCanonicalFile(),root.getName());
        if(!root.getCanonicalFile().equals(canonical))return;
        root=canonical;
        File[] runs=root.listFiles();
        if(runs==null)return;
        long threshold=now-24L*60*60*1000;
        for(File run:runs){
            if(!run.getName().matches("[a-f0-9]{32}")||!run.isDirectory()
                ||!run.getCanonicalFile().equals(run.getAbsoluteFile()))continue;
            File lease=new File(run,"session/lease");
            long modified=Math.max(run.lastModified(),lease.lastModified());
            boolean finished=new File(run,"returned").isFile()||new File(run,"session/closed").isFile();
            if(finished||modified>0&&modified<threshold)delete(run);
        }
    }
    private static void delete(File node)throws IOException{
        if(!node.getCanonicalFile().equals(node.getAbsoluteFile())){
            if(!node.delete())throw new IOException("Cannot remove scratch link");
            return;
        }
        File[] entries=node.listFiles();
        if(entries!=null)for(File entry:entries)delete(entry);
        if(!node.delete()&&node.exists())throw new IOException("Cannot remove abandoned Retro scratch");
    }
}
