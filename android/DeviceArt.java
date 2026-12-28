package net.mywindow.desk;

import android.content.Context;
import android.graphics.*;
import android.view.View;

/** Illustration shared by the connection and paired device views. */
final class DeviceArt extends View {
    private final Paint ink=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path mountain=new Path();
    DeviceArt(Context ctx){super(ctx);setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
    private void rect(Canvas c,int color,float l,float t,float r,float b,float corner) {
        ink.setColor(color);c.drawRoundRect(l,t,r,b,corner,corner,ink);
    }
    private void ridge(Canvas c,int color,float... pts) {
        mountain.reset();mountain.moveTo(pts[0],pts[1]);
        for(int i=2;i<pts.length;i+=2) mountain.lineTo(pts[i],pts[i+1]);
        mountain.close();ink.setColor(color);c.drawPath(mountain,ink);
    }
    @Override protected void onDraw(Canvas c) {
        float scale=Math.min(getWidth()/216f,getHeight()/130f);
        c.translate((getWidth()-216*scale)/2,(getHeight()-130*scale)/2);c.scale(scale,scale);
        int frame=0xff103437;
        rect(c,0xffcdded7,9,121,207,124,2);
        rect(c,frame,80,96,108,120,0);
        rect(c,frame,56,116,132,121,2);
        rect(c,frame,10,6,178,104,8);
        rect(c,0xffbbebd9,16,12,172,94,3);
        ink.setColor(0xffffb65f);c.drawCircle(126,36,14,ink);
        ridge(c,0xff56ad98,16,74,63,35,140,94,16,94);
        ridge(c,0xff006d62,16,83,58,66,99,78,141,51,172,65,172,94,16,94);
        rect(c,frame,148,39,198,121,7);
        rect(c,0xff88d6bb,152,44,194,116,4);
        ridge(c,0xff218775,152,92,194,67,194,112,152,112);
        rect(c,0xff218775,152,96,194,116,4);
        rect(c,frame,165,42,181,46,2);
        rect(c,0xffffffff,165,111,181,113,1);
    }
}
