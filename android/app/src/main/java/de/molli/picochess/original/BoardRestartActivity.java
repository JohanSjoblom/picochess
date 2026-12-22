package de.molli.picochess.original;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.widget.TextView;

/** Foreground handoff while the old UI process releases the one-use MAME runtime. */
public final class BoardRestartActivity extends Activity {
    static final String PREVIOUS_PID = "previous-ui-pid";
    private final Handler timer=new Handler(Looper.getMainLooper());
    private int previous;
    private long deadline;
    private TextView status;

    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        previous=getIntent().getIntExtra(PREVIOUS_PID,0);
        status=new TextView(this);
        status.setText(R.string.board_wait_restart);
        status.setGravity(android.view.Gravity.CENTER);
        status.setTextSize(17);
        setContentView(status);
    }

    private boolean previousExited(){
        if(previous<=0||previous==android.os.Process.myPid())return false;
        try{Os.kill(previous,0);return false;}
        catch(ErrnoException error){return error.errno==OsConstants.ESRCH;}
    }

    private final Runnable check=new Runnable(){
        @Override public void run(){
            if(isFinishing()||isDestroyed())return;
            if(previousExited()){
                startActivity(new Intent(BoardRestartActivity.this,MainActivity.class));
                finish();
            }else if(SystemClock.elapsedRealtime()<deadline){
                timer.postDelayed(this,100);
            }else status.setText(R.string.board_restart_timeout);
        }
    };

    @Override protected void onResume(){
        super.onResume();
        deadline=SystemClock.elapsedRealtime()+8000;
        timer.post(check);
    }

    @Override protected void onPause(){
        timer.removeCallbacks(check);
        super.onPause();
    }
}
