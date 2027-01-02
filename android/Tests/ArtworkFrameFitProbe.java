package de.molli.picochess.original;

public final class ArtworkFrameFitProbe {
    private static void expect(long image, int w, int h, int expectedW, int expectedH) {
        long fit=ArtworkFrameFit.contain(image,w,h);
        if (ArtworkFrameFit.width(fit)!=expectedW || ArtworkFrameFit.height(fit)!=expectedH)
            throw new AssertionError(w+"x"+h+": got "+ArtworkFrameFit.width(fit)+"x"+ArtworkFrameFit.height(fit));
    }
    public static void main(String[] args) {
        long boris=ArtworkFrameFit.visible(282,480,282,480);
        expect(boris,1860,2480,1457,2480); // BOOX portrait
        expect(boris,2480,1860,1093,1860); // BOOX landscape rotation
        expect(boris,640,1440,640,1089);  // tall Evo portrait
        expect(ArtworkFrameFit.visible(640,480,512,256),1000,1000,1000,500); // visible, not backing buffer
        expect(ArtworkFrameFit.visible(640,480,0,0),800,600,800,600); // old callback fallback
        expect(ArtworkFrameFit.size(4,3),500,600,500,375); // landscape layout on portrait screen
        expect(ArtworkFrameFit.size(0,0),200,400,200,400); // waiting for first native callback
        System.out.println("PASS Artwork FIT_CENTER: BOOX / Evo, portrait / landscape, visible bounds and startup.");
    }
}
