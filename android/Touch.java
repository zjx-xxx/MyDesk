package net.mywindow.desk;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.view.accessibility.AccessibilityEvent;
import org.json.*;

public final class Touch extends AccessibilityService {
    private static Touch instance;
    static boolean available() { return instance != null; }
    @Override protected void onServiceConnected() { instance=this; }
    @Override public void onInterrupt() { }
    @Override public void onAccessibilityEvent(AccessibilityEvent e) { }
    @Override public void onDestroy() {
        if (instance==this) {
            instance=null;
            Share.revoke();
        }
        super.onDestroy();
    }

    private static float coord(JSONObject o, String name, int size) throws JSONException {
        double v=o.getDouble(name);
        if (!(v>=0 && v<=1)) throw new JSONException("invalid position");
        return (float)v*(size-1);
    }

    static void perform(JSONObject o, int w, int h) throws JSONException {
        Touch t = instance;
        if (t==null || !Share.permitted()) return;
        switch(o.getString("op")) {
            case "back": t.performGlobalAction(GLOBAL_ACTION_BACK); break;
            case "home": t.performGlobalAction(GLOBAL_ACTION_HOME); break;
            case "recent": t.performGlobalAction(GLOBAL_ACTION_RECENTS); break;
            case "gesture":
                Path path = new Path();
                path.moveTo(coord(o,"x",w),coord(o,"y",h));
                path.lineTo(coord(o,"u",w),coord(o,"v",h));
                int ms=Math.min(1700,Math.max(50,o.getInt("ms")));
                GestureDescription.StrokeDescription stroke =
                    new GestureDescription.StrokeDescription(path,0,ms);
                t.dispatchGesture(new GestureDescription.Builder().addStroke(stroke).build(),null,null);
                break;
        }
    }
}
