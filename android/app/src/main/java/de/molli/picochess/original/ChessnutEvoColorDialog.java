package de.molli.picochess.original;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import java.util.Locale;

/** Local settings only: preview is drawn on the screen, never sent to the board. */
final class ChessnutEvoColorDialog {
    private static final String[] TYPES={"Empty Square","White Piece","Black Piece"};
    private static final String[] NAMES={"Green","White","Red","Orange","Yellow","Mint","Cyan","Blue","Purple","Pink"};
    private static final int[] RGB={0x00A000,0xFFFFFF,0xFF0000,0xDF7000,0xD6B900,
        0x00CB78,0x00BFCE,0x0000FF,0x9C55DD,0xDF53B0};

    static AlertDialog create(Activity activity,ChessnutEvoBridge bridge){
        LinearLayout rows=new LinearLayout(activity);
        rows.setOrientation(LinearLayout.VERTICAL);
        int inset=dp(activity,22);
        rows.setPadding(inset,dp(activity,8),inset,dp(activity,6));
        ScrollView scroll=new ScrollView(activity);
        scroll.addView(rows);
        int[] pending={bridge.colorPreference(0),bridge.colorPreference(1),bridge.colorPreference(2)};
        for(int i=0;i<TYPES.length;i++){
            int category=i;
            Button row=new Button(activity);
            row.setAllCaps(false);
            row.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            row.setMinHeight(dp(activity,56));
            row.setCompoundDrawablePadding(dp(activity,12));
            rows.addView(row,new LinearLayout.LayoutParams(-1,-2));
            showValue(activity,row,category,pending[category]);
            row.setOnClickListener(v->choose(activity,row,category,pending));
        }
        TextView brightnessLabel=new TextView(activity);
        brightnessLabel.setPadding(0,dp(activity,12),0,0);
        brightnessLabel.setTextSize(16);
        SeekBar brightness=new SeekBar(activity);
        brightness.setId(android.view.View.generateViewId());
        brightness.setMax(10);
        brightness.setProgress(bridge.brightnessPreference());
        brightness.setContentDescription("LED Brightness");
        brightnessLabel.setLabelFor(brightness.getId());
        rows.addView(brightnessLabel);
        rows.addView(brightness,new LinearLayout.LayoutParams(-1,dp(activity,48)));
        brightnessLabel.setText(brightnessText(brightness.getProgress()));
        brightness.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            @Override public void onProgressChanged(SeekBar bar,int value,boolean user){
                brightnessLabel.setText(brightnessText(value));
            }
            @Override public void onStartTrackingTouch(SeekBar bar){}
            @Override public void onStopTrackingTouch(SeekBar bar){}
        });
        return new AlertDialog.Builder(activity).setTitle("LED Colors")
            .setView(scroll).setNegativeButton(android.R.string.cancel,null)
            .setPositiveButton("Save",(dialog,which)->bridge.setColorPreferences(pending,brightness.getProgress())).create();
    }

    private static void choose(Activity activity,Button row,int type,int[] pending){
        // Use large, individually named swatches instead of color-only controls.
        LinearLayout choices=new LinearLayout(activity);
        choices.setOrientation(LinearLayout.VERTICAL);
        int pad=dp(activity,22);
        choices.setPadding(pad,dp(activity,6),pad,dp(activity,6));
        ScrollView scroller=new ScrollView(activity);
        scroller.addView(choices);
        AlertDialog picker=new AlertDialog.Builder(activity).setTitle(TYPES[type])
            .setView(scroller).setNegativeButton(android.R.string.cancel,null).create();
        for(int i=0;i<RGB.length;i++){
            int option=i;
            Button button=new Button(activity);
            button.setAllCaps(false);
            button.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            button.setMinHeight(dp(activity,48));
            button.setCompoundDrawablePadding(dp(activity,12));
            boolean current=pending[type]==RGB[option];
            button.setText(NAMES[option]+" · "+hex(RGB[option])+(current?" · Selected":""));
            applySwatch(activity,button,RGB[option]);
            choices.addView(button,new LinearLayout.LayoutParams(-1,-2));
            button.setOnClickListener(v->{
                pending[type]=RGB[option];
                showValue(activity,row,type,pending[type]);
                picker.dismiss();
            });
        }
        picker.show();
    }

    private static void showValue(Activity activity,Button row,int type,int color){
        String label=hex(color);
        for(int i=0;i<RGB.length;i++)if(RGB[i]==color){label=NAMES[i]+" · "+label;break;}
        row.setText(TYPES[type]+"\n"+label);
        applySwatch(activity,row,color);
    }

    private static void applySwatch(Activity activity,Button row,int color){
        GradientDrawable swatch=new GradientDrawable();
        swatch.setColor(color|Color.BLACK);
        swatch.setStroke(dp(activity,1),0xFF747474);
        swatch.setCornerRadius(dp(activity,4));
        swatch.setBounds(0,0,dp(activity,32),dp(activity,26));
        row.setCompoundDrawablesRelative(null,null,swatch,null);
    }

    private static int dp(Activity activity,int dp){
        return Math.round(dp*activity.getResources().getDisplayMetrics().density);
    }

    private static String brightnessText(int value){
        return "LED Brightness: "+value+" / 10"+(value==0?" (Off)":"");
    }

    private static String hex(int color){return String.format(Locale.ROOT,"#%06X",color);}
    private ChessnutEvoColorDialog(){}
}
