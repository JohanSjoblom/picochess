package de.molli.picochess.original;
import java.util.Collections;
import java.util.HashSet;
import java.util.Arrays;
final class ViewerAssetRootProbe {
  static void check(boolean yes){if(!yes)throw new AssertionError();}
  public static void main(String[] args){
    ViewerAssetRoot newPerson=ViewerAssetRoot.resolve("libarbitrary.so","heritage-v1",Collections.singleton("explicit-artwork-opt-in-v1"));
    check(newPerson!=null&&newPerson.readOnly&&!newPerson.permitsVisibleArtwork(false)&&newPerson.permitsVisibleArtwork(true));
    ViewerAssetRoot historic=ViewerAssetRoot.resolve("libanother.so","heritage-v1",new HashSet<>(Arrays.asList("historical-trace-v1","presentation-order-v1")));
    check(historic!=null&&historic.readOnly&&historic.historical&&historic.turk&&historic.permitsVisibleArtwork(false));
    ViewerAssetRoot telemetry=ViewerAssetRoot.resolve("libgeneric.so","web-v1",Collections.singleton("heritage-renderer-v1"));
    check(telemetry!=null&&telemetry.pioneer&&!telemetry.turk&&!telemetry.permitsVisibleArtwork(false)&&telemetry.permitsVisibleArtwork(true));
    ViewerAssetRoot other=ViewerAssetRoot.resolve("libgeneric.so","web-v1",Collections.emptySet());check(other!=null&&!other.pioneer&&!other.turk&&!other.permitsVisibleArtwork(false));
    check(ViewerAssetRoot.resolve("../outside.so","heritage-v1",Collections.emptySet())==null&&ViewerAssetRoot.resolve("libgeneric.so","other",Collections.emptySet())==null);
    System.out.println("PASS signed viewer capability policy with arbitrary names: explicit artwork opt-in, heritage compatibility, telemetry, unsupported paths");
  }
}
