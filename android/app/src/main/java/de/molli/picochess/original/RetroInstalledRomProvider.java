package de.molli.picochess.original;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * A name-only ACTION_VIEW source for a ROM which MAME4droid already owns.
 * It hands the selected filename to that app and never opens or copies ROMs.
 */
public final class RetroInstalledRomProvider extends ContentProvider {
    static final String INDEX="retro-installed-index.json";
    static final String MAME="com.seleuco.mame4d2024";
    private static final String SUFFIX=".retro-installed-rom";
    public static boolean validName(String name){
        return name!=null&&name.matches("[A-Za-z0-9_]{1,48}\\.(?i:zip|7z)");
    }
    static String authority(Context context){return context.getPackageName()+SUFFIX;}
    static Uri uri(Context context,String name){
        if(!validName(name))throw new IllegalArgumentException("Invalid MAME filename");
        return new Uri.Builder().scheme("content").authority(authority(context)).appendPath(name).build();
    }
    static List<String> indexedNames(Context context){
        List<String> names=new ArrayList<>();
        File index=new File(context.getFilesDir(),INDEX);
        if(!index.isFile()||index.length()>262144)return names;
        try(java.io.InputStream in=new java.io.FileInputStream(index)){
            java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream();
            byte[] buf=new byte[4096];int n;
            while((n=in.read(buf))!=-1) {
                if(out.size()+n>262144) return names;
                out.write(buf,0,n);
            }
            JSONObject root=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
            JSONArray arr=root.getJSONArray("roms");
            if(root.optInt("schema")!=1||!MAME.equals(root.optString("package"))||arr.length()>8500)return names;
            for(int i=0;i<arr.length();i++){
                String name=arr.optString(i);
                if(validName(name))names.add(name);
            }
        }catch(Exception ignored){}
        return names;
    }
    private String checked(Uri uri){
        List<String> parts=uri.getPathSegments();
        if(!authority(getContext()).equals(uri.getAuthority())||parts.size()!=1||
          uri.getQuery()!=null||uri.getFragment()!=null)return null;
        String name=parts.get(0);
        // Only the intended emulator (or same-UID diagnostics) receives file labels.
        String remote=getCallingPackage();
        if(remote!=null&&!MAME.equals(remote)&&!getContext().getPackageName().equals(remote))return null;
        return indexedNames(getContext()).contains(name)?name:null;
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){
        String name=checked(uri);
        if(name==null)return null;
        return name.toLowerCase(Locale.ROOT).endsWith(".7z")?"application/x-7z-compressed":"application/zip";
    }
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] args,String sort){
        String[] columns=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
        MatrixCursor response=new MatrixCursor(columns,1);
        String name=checked(uri);
        if(name!=null){
            Object[] row=new Object[columns.length];
            for(int i=0;i<columns.length;i++) if(OpenableColumns.DISPLAY_NAME.equals(columns[i]))row[i]=name;
            response.addRow(row);
        }
        return response;
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException {
        throw new FileNotFoundException("ROM is not shared by PicoChess; it must be installed in MAME4droid");
    }
    @Override public Uri insert(Uri uri,ContentValues value){throw new UnsupportedOperationException();}
    @Override public int update(Uri uri,ContentValues value,String selector,String[] args){throw new UnsupportedOperationException();}
    @Override public int delete(Uri uri,String selector,String[] args){throw new UnsupportedOperationException();}
}
