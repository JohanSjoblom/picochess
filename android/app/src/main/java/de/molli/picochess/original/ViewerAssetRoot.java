package de.molli.picochess.original;

/** Backward-compatible layout selection from signed engine metadata.
 * No arbitrary path provided by the APK; only the validated native filename. */
final class ViewerAssetRoot {
    final String prefix;
    final boolean readOnly, historical, pioneer;
    private static final String BASE="pico-engine-view/";
    private ViewerAssetRoot(String prefix,boolean readOnly,boolean pioneer){
        this.pioneer=pioneer;
        this.historical=prefix.matches("pico-engine-view/libpico_python_(turochamp|ajedrecista|bernstein1957|machack_dec_enhanced|machack_its|chess46)\\.so/");
        this.prefix=prefix; this.readOnly=readOnly;
    }
    static ViewerAssetRoot resolve(String filename,String layout){
        if(filename==null||!filename.matches("lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so"))return null;
        if("web-v1".equals(layout))return new ViewerAssetRoot(BASE,false,false);
        if("heritage-v1".equals(layout))return new ViewerAssetRoot(BASE+filename+"/",true,false);
        return null;
    }
}
