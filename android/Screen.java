package net.mywindow.desk;

import android.graphics.*;
import android.os.SystemClock;
import android.view.*;

final class Screen extends View {
    private final Main host;
    private final Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Matrix display = new Matrix(), inverse = new Matrix();
    private final int slop;
    private Bitmap frame;
    private int rotation;
    private float zoom = 1, dx, dy, startX, startY, midX, midY;
    private boolean pressed, moved, multi, holding, tracking, pan, anchored;
    private int first, second;
    private final WheelGesture wheel = new WheelGesture();
    boolean enabled, drag, fineWheel, stepped;
    float x = .5f, y = .5f;
    private final Runnable longPress = () -> {
        if (enabled && pressed && !moved && !multi && !holding) {
            pointer("right");
            performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
            pressed = false;
        }
    };

    Screen(Main main) {
        super(main);
        host = main;
        slop = ViewConfiguration.get(main).getScaledTouchSlop();
        setBackgroundColor(0xff060b10);
        setContentDescription("远程主屏幕");
    }

    void setFrame(Bitmap next) {
        frame = next;
        transform();
        invalidate();
    }

    void rotate() {
        cancel();
        rotation = (rotation + 90) % 360;
        dx = dy = 0;
        transform();
        invalidate();
        host.note("画面 " + rotation + "°");
    }

    boolean zoom() {
        cancel();
        zoom = zoom == 1 ? 2 : 1;
        dx = dy = 0;
        transform();
        invalidate();
        return zoom != 1;
    }

    @Override protected void onSizeChanged(int w,int h,int ow,int oh) {
        cancel();
        dx = dy = 0;
        transform();
    }

    private static float clamp(float v,float min,float max) {
        return Math.max(min,Math.min(v,max));
    }

    private void transform() {
        if (frame == null || getWidth()==0 || getHeight()==0) return;
        float w = frame.getWidth(), h = frame.getHeight();
        float rw = rotation%180==0 ? w : h, rh = rotation%180==0 ? h : w;
        float scale = zoom*Math.min(getWidth()/rw,getHeight()/rh);
        float maxX = Math.max(0,(rw*scale-getWidth())/2), maxY = Math.max(0,(rh*scale-getHeight())/2);
        dx = clamp(dx,-maxX,maxX);
        dy = clamp(dy,-maxY,maxY);
        display.setTranslate(-w/2,-h/2);
        display.postRotate(rotation);
        display.postScale(scale,scale);
        display.postTranslate(getWidth()/2f+dx,getHeight()/2f+dy);
        display.invert(inverse);
    }

    @Override protected void onDraw(Canvas c) {
        if (frame != null) c.drawBitmap(frame,display,paint);
    }

    private boolean locate(MotionEvent e, boolean strict) {
        return locate(e.getX(),e.getY(),strict);
    }

    private boolean locate(float px,float py,boolean strict) {
        float[] p = {px,py};
        inverse.mapPoints(p);
        float u = p[0]/frame.getWidth(), v = p[1]/frame.getHeight();
        if (strict && (u<0 || u>1 || v<0 || v>1)) return false;
        x = clamp(u,0,1);
        y = clamp(v,0,1);
        return true;
    }

    void pointer(String op) {host.send("op",op,"x",x,"y",y);}
    private void roll(int delta) {
        if (delta==0 || !enabled || (wheel.horizontal && !fineWheel)) return;
        if (!anchored) {
            pointer("move");
            anchored=true;
        }
        if (fineWheel) host.send("op","wheel","delta",delta,"horizontal",wheel.horizontal);
        else host.send("op","wheel","steps",delta/120);
    }

    private final Runnable glide = new Runnable() {
        public void run() {
            if (!enabled || !wheel.coasting) return;
            roll(wheel.tick(SystemClock.uptimeMillis()));
            if (wheel.coasting) postOnAnimation(this);
        }
    };

    private void sample(MotionEvent e,boolean begin) {
        int a=e.findPointerIndex(first), b=e.findPointerIndex(second);
        if (a<0 || b<0) return;
        float[] p={e.getX(a),e.getY(a),e.getX(b),e.getY(b)};
        Matrix unrotate=new Matrix();
        unrotate.setRotate(-rotation);
        unrotate.mapPoints(p);
        float density=getResources().getDisplayMetrics().density;
        for (int i=0;i<p.length;i++) p[i]/=density;
        if (begin) wheel.begin(p[0],p[1],p[2],p[3],e.getEventTime(),fineWheel && !stepped);
        else roll(wheel.move(p[0],p[1],p[2],p[3],e.getEventTime()));
    }

    void cancel() {
        removeCallbacks(longPress);
        removeCallbacks(glide);
        wheel.coasting=tracking=pan=anchored=false;
        if (holding) pointer("up");
        multi = pressed = holding = moved = false;
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        if (frame == null) return false;
        int action = e.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN) {
            boolean stopping=wheel.coasting;
            cancel();
            startX = e.getX();
            startY = e.getY();
            if (!stopping && enabled && locate(e,true)) {
                pressed = true;
                if (drag) {holding = true; pointer("down");}
                else postDelayed(longPress,550);
            }
        } else if (action == MotionEvent.ACTION_POINTER_DOWN) {
            cancel();
            multi = true;
            midX = (e.getX(0)+e.getX(1))/2;
            midY = (e.getY(0)+e.getY(1))/2;
            pan = zoom>1 && (!enabled || e.getPointerCount()==3);
            if (enabled && e.getPointerCount()==2 && locate(midX,midY,true)) {
                first=e.getPointerId(0);
                second=e.getPointerId(1);
                tracking=true;
                sample(e,true);
            }
        } else if (action == MotionEvent.ACTION_MOVE) {
            if (tracking && e.getPointerCount()==2) {
                sample(e,false);
            } else if (pan && e.getPointerCount()>=2) {
                float mx = (e.getX(0)+e.getX(1))/2, my = (e.getY(0)+e.getY(1))/2;
                dx += mx-midX; dy += my-midY;
                transform(); invalidate();
                midX = mx; midY = my;
            } else if (!multi && pressed) {
                if (Math.hypot(e.getX()-startX,e.getY()-startY)>slop) moved = true;
                if (moved || holding) {
                    locate(e,false);
                    pointer("move");
                }
            } else if (!multi && !enabled && zoom>1) {
                dx += e.getX()-startX; dy += e.getY()-startY;
                startX = e.getX(); startY = e.getY();
                transform(); invalidate();
            }
        } else if (action == MotionEvent.ACTION_POINTER_UP) {
            if (tracking && anchored && wheel.release(e.getEventTime())) postOnAnimation(glide);
            tracking=pan=false;
        } else if (action == MotionEvent.ACTION_UP) {
            if (multi) {multi=false; return true;}
            if (pressed && !multi) {
                locate(e,false);
                if (!holding && !moved) pointer("click");
            }
            cancel();
        } else if (action == MotionEvent.ACTION_CANCEL) cancel();
        return true;
    }
}
