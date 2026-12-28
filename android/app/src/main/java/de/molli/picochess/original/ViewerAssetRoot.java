package de.molli.picochess.original;

/** Backward-compatible layout selection from signed engine metadata.
 * No arbitrary path provided by the APK; only the validated native filename. */
final class ViewerAssetRoot {
    final String prefix;
    final boolean readOnly;
    private static final String BASE="pico-engine-view/";
    private ViewerAssetRoot(String prefix,boolean readOnly){
        this.prefix=prefix; this.readOnly=readOnly;
    }
    static ViewerAssetRoot resolve(String filename,String layout){
        if(filename==null||!filename.matches("lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so"))return null;
        if("web-v1".equals(layout))return new ViewerAssetRoot(BASE,false);
        if("heritage-v1".equals(layout))return new ViewerAssetRoot(BASE+filename+"/",true);
        return null;
    }
}
