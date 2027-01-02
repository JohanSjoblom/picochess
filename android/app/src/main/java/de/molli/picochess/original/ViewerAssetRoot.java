package de.molli.picochess.original;

import java.util.Set;

/** Layout plus verified capabilities from signed OEX metadata. No arbitrary path
 * provided by the APK; only the validated native filename. */
final class ViewerAssetRoot {
    final String prefix;
    final boolean readOnly, interactive, engineOwned, explicitOptIn;
    private static final String BASE="pico-engine-view/";
    private ViewerAssetRoot(String prefix,boolean readOnly,boolean engineOwned,Set<String> capabilities){
        this.prefix=prefix;this.readOnly=readOnly;
        this.interactive=!readOnly&&capabilities.contains("heritage-renderer-v1");
        this.engineOwned=engineOwned;
        this.explicitOptIn=capabilities.contains("explicit-artwork-opt-in-v1");
    }
    boolean permitsVisibleArtwork(boolean optIn){return engineOwned?optIn:explicitOptIn?optIn:(readOnly||optIn);}
    static ViewerAssetRoot resolve(String filename,String layout,Set<String> capabilities){
        if(filename==null||capabilities==null||!filename.matches("lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so"))return null;
        if("web-v1".equals(layout))return new ViewerAssetRoot(BASE,false,false,capabilities);
        if("heritage-v1".equals(layout))return new ViewerAssetRoot(BASE+filename+"/",true,false,capabilities);
        if("engine-http-v1".equals(layout))return new ViewerAssetRoot(BASE+filename+"/",false,true,capabilities);
        return null;
    }
}
