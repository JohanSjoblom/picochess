package de.molli.picochess.original;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import java.util.function.BooleanSupplier;

/** One user-selected document for a trusted package artwork; no engine semantics. */
final class ArtworkFilePicker extends WebChromeClient {
    private static final int REQUEST=7107;
    private static ArtworkFilePicker pending;
    private final Activity activity;
    private final BooleanSupplier allowed;
    private ValueCallback<Uri[]> callback;
    static boolean isPending(){return pending!=null;}
    ArtworkFilePicker(Activity activity,BooleanSupplier allowed){this.activity=activity;this.allowed=allowed;}
    @Override public boolean onShowFileChooser(WebView view,ValueCallback<Uri[]> result,FileChooserParams params){
        if(!allowed.getAsBoolean()||pending!=null||params.isCaptureEnabled()||params.getMode()!=FileChooserParams.MODE_OPEN)return false;
        Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
        String[] types=params.getAcceptTypes();
        if(types!=null&&types.length>0&&types[0]!=null&&types[0].contains("/"))pick.putExtra(Intent.EXTRA_MIME_TYPES,types);
        pending=this;callback=result;
        try{activity.startActivityForResult(pick,REQUEST);}catch(RuntimeException failure){cancel();}
        return true;
    }
    static boolean result(int request,int status,Intent data){
        if(request!=REQUEST)return false;
        ArtworkFilePicker owner=pending;
        if(owner==null)return true;
        ValueCallback<Uri[]> result=owner.callback;owner.callback=null;pending=null;
        Uri uri=data==null?null:data.getData();
        boolean accepted=status==Activity.RESULT_OK&&uri!=null&&"content".equals(uri.getScheme())&&owner.allowed.getAsBoolean();
        if(result!=null)result.onReceiveValue(accepted?new Uri[]{uri}:null);
        return true;
    }
    void cancel(){if(pending==this)pending=null;ValueCallback<Uri[]> prior=callback;callback=null;if(prior!=null)prior.onReceiveValue(null);}
}
