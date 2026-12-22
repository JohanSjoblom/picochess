package de.molli.picochess.original;

/** One link's monochrome LED arbitration. All methods run on the Activity looper. */
final class ChessnutGoLeds {
    static final long FLASH_MS=450, LIFT_MS=2400;
    static final class Command {
        final long link, revision;
        final String squares;
        Command(long link,long revision,String squares){this.link=link;this.revision=revision;this.squares=squares;}
    }
    static final class Paint {
        final String owner, squares;
        Paint(String owner,String squares){this.owner=owner;this.squares=squares;}
    }
    private final long link;
    private long coreRevision, usedPreview, usedConfirm, previewScan, flashScan, previewUntil, flashUntil;
    private String guide="", lift="", target="";
    private String painted;
    ChessnutGoLeds(long link){this.link=link;}
    private boolean matches(Command c){return c!=null&&c.link==link&&c.revision>0;}

    Paint tick(long now,long scan,long position,boolean atStablePosition,
               Command core,Command confirmation,Command preview){
        if(previewScan!=scan||now>=previewUntil)previewUntil=0;
        if(flashScan!=scan||now>=flashUntil)flashUntil=0;
        if(matches(core)&&core.revision>coreRevision){
            coreRevision=core.revision;
            if(!core.squares.isEmpty()||!guide.isEmpty()){
                // An engine/correction command invalidates all local feedback from
                // the same scan, even if a clear arrives on the following tick.
                guide=core.squares;previewUntil=flashUntil=0;
                usedPreview=Math.max(usedPreview,scan);
                usedConfirm=Math.max(usedConfirm,position);
            }
        }
        if(matches(confirmation)&&confirmation.revision==position&&confirmation.revision>usedConfirm){
            usedConfirm=position;
            if(guide.isEmpty()&&atStablePosition&&!confirmation.squares.isEmpty()){
                target=confirmation.squares;flashScan=scan;flashUntil=now+FLASH_MS;
                previewUntil=0;usedPreview=Math.max(usedPreview,scan);
            }
        }
        if(matches(preview)&&preview.revision==scan&&preview.revision>usedPreview){
            usedPreview=scan;
            if(guide.isEmpty()&&flashUntil==0&&!preview.squares.isEmpty()){
                lift=preview.squares;previewScan=scan;previewUntil=now+LIFT_MS;
            }
        }
        String desired=guide, owner="core";
        if(desired.isEmpty()&&flashUntil!=0){desired=target;owner="target";}
        if(desired.isEmpty()&&previewUntil!=0){desired=lift;owner="lift";}
        if(desired.isEmpty())owner="clear";
        if(desired.equals(painted))return null;
        painted=desired;
        return new Paint(owner,desired);
    }
}
