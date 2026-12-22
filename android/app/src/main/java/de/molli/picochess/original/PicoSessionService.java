package de.molli.picochess.original;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/** Keeps the UI process (and its bound board/core workers) eligible while a
 * user's local chess session is temporarily in the background. Never starts
 * PicoChess itself, and never restarts after an explicit task removal. */
public final class PicoSessionService extends Service {
    private static final String CHANNEL="picochess_session";
    private static final int NOTICE=6154;

    @Override public int onStartCommand(Intent intent,int flags,int startId){
        NotificationManager manager=getSystemService(NotificationManager.class);
        if(Build.VERSION.SDK_INT>=26 && manager!=null)
            manager.createNotificationChannel(new NotificationChannel(CHANNEL,getString(R.string.session_channel),
                NotificationManager.IMPORTANCE_LOW));
        Intent back=new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent open=PendingIntent.getActivity(this,0,back,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder builder=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,CHANNEL):new Notification.Builder(this);
        Notification notice=builder.setSmallIcon(android.R.drawable.ic_media_pause).setContentTitle("PicoChess")
            .setContentText(getString(R.string.session_notification)).setContentIntent(open)
            .setOngoing(true).setOnlyAlertOnce(true).build();
        if(Build.VERSION.SDK_INT>=34)
            startForeground(NOTICE,notice,ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(NOTICE,notice);
        return START_NOT_STICKY;
    }
    @Override public IBinder onBind(Intent intent){return null;}
    @Override public void onDestroy(){stopForeground(true);super.onDestroy();}
}
