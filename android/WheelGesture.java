package net.mywindow.desk;

// Distances are density-independent, time is in milliseconds. Lock one remote
// axis per gesture so a diagonal swipe won't scroll both panes of a spreadsheet.
final class WheelGesture {
    private float x0, y0, x1, y1, last, remainder, speed;
    private long stamp, end;
    private int quantum;
    boolean locked, horizontal, coasting;

    void begin(float ax,float ay,float bx,float by,long now,boolean fine) {
        x0=ax; y0=ay; x1=bx; y1=by;
        stamp=now;
        quantum=fine ? 15 : 120;
        last=remainder=speed=0;
        locked=coasting=false;
    }

    int move(float ax,float ay,float bx,float by,long now) {
        float dx=(ax-x0+bx-x1)/2, dy=(ay-y0+by-y1)/2;
        if (!locked) {
            horizontal=Math.abs(dx)>Math.abs(dy)*1.25f;
            float a=horizontal ? ax-x0 : ay-y0, b=horizontal ? bx-x1 : by-y1;
            if (Math.abs(a+b)<12 || a*b<=0 || Math.min(Math.abs(a),Math.abs(b))<2) return 0;
            locked=true;
        }
        float position=horizontal ? -dx : dy, distance=position-last;
        long dt=Math.max(1,now-stamp);
        float v=distance/Math.max(8,dt);
        speed=dt>80 || speed*v<0 ? v : .55f*speed+.45f*v;
        last=position;
        stamp=now;
        return consume(distance);
    }

    private int consume(float distance) {
        // 32 dp per notch. Retain sub-step motion between frames.
        remainder+=distance*120/32;
        int delta=(int)(remainder/quantum)*quantum;
        remainder-=delta;
        return Math.max(-1200,Math.min(1200,delta));
    }

    boolean release(long now) {
        coasting=locked && now-stamp<70 && Math.abs(speed)>.42f && Math.abs(last)>=22;
        speed=Math.max(-1.6f,Math.min(1.6f,speed));
        stamp=now;
        end=now+300;
        return coasting;
    }

    int tick(long now) {
        if (!coasting || now>=end || now-stamp>80) {
            coasting=false;
            return 0;
        }
        float decay=(float)Math.exp(-(now-stamp)/82.);
        stamp=now;
        float distance=speed*82*(1-decay);
        speed*=decay;
        if (Math.abs(speed)<.05f) coasting=false;
        return consume(distance);
    }
}
