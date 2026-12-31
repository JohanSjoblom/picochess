package de.molli.picochess.original;

import java.util.Set;

/** Layout plus verified capabilities from signed OEX metadata. No arbitrary path
 * provided by the APK; only the validated native filename. */
final class ViewerAssetRoot {
    final String prefix;
    final boolean readOnly, historical, pioneer, turk, explicitOptIn;
    private static final String BASE="pico-engine-view/";
    private ViewerAssetRoot(String prefix,boolean readOnly,Set<String> capabilities){
        this.prefix=prefix;this.readOnly=readOnly;
        this.historical=readOnly&&capabilities.contains("historical-trace-v1");
        this.pioneer=!readOnly&&capabilities.contains("heritage-renderer-v1");
        this.turk=readOnly&&capabilities.contains("presentation-order-v1");
        this.explicitOptIn=capabilities.contains("explicit-artwork-opt-in-v1");
    }
    boolean permitsVisibleArtwork(boolean optIn){return explicitOptIn?optIn:(readOnly||optIn);}
    static ViewerAssetRoot resolve(String filename,String layout,Set<String> capabilities){
        if(filename==null||capabilities==null||!filename.matches("lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\\.so"))return null;
        if("web-v1".equals(layout))return new ViewerAssetRoot(BASE,false,capabilities);
        if("heritage-v1".equals(layout))return new ViewerAssetRoot(BASE+filename+"/",true,capabilities);
        return null;
    }
}
