package de.molli.picochess.original;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;

/** One unchanged MAME-style return control for every Android artwork surface. */
final class ArtworkBackButton {
    static ImageButton attach(Activity activity, FrameLayout root, String description, Runnable back) {
        float density=activity.getResources().getDisplayMetrics().density;
        java.util.function.IntUnaryOperator dp=n->Math.round(n*density);
        ImageButton button=new ImageButton(activity);
        button.setImageResource(android.R.drawable.ic_menu_revert);
        button.setContentDescription(description);
        if(android.os.Build.VERSION.SDK_INT>=26)button.setTooltipText(description);
        button.setColorFilter(Color.WHITE);
        int padding=dp.applyAsInt(11);
        button.setPadding(padding,padding,padding,padding);
        button.setScaleType(ImageView.ScaleType.FIT_CENTER);
        GradientDrawable background=new GradientDrawable();
        background.setColor(0xe0303030);
        background.setCornerRadius(dp.applyAsInt(10));
        button.setBackground(background);
        FrameLayout.LayoutParams box=new FrameLayout.LayoutParams(dp.applyAsInt(52),dp.applyAsInt(52),Gravity.TOP|Gravity.END);
        int edge=dp.applyAsInt(4);
        box.setMargins(edge,edge,edge,edge);box.setMarginEnd(edge);
        root.addView(button,box);
        button.setOnClickListener(v->back.run());
        return button;
    }
    private ArtworkBackButton(){}
}
