package net.mywindow.desk;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.graphics.*;
import android.hardware.display.*;
import android.media.*;
import android.media.projection.*;
import android.os.*;
import android.util.DisplayMetrics;
import android.view.*;
import android.widget.Toast;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.*;
import okhttp3.*;
import okio.ByteString;

/** One user-confirmed projection. No reconnect or automatic restart. */
public final class Share extends Service {
    private static Share active;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final OkHttpClient client=new OkHttpClient.Builder()
        .connectTimeout(10,TimeUnit.SECONDS).pingInterval(8,TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build();
    private final HandlerThread thread=new HandlerThread("Phone frames");
    private Handler encoder;
    private MediaProjection projection;
    private VirtualDisplay display;
    private volatile ImageReader reader;
    private volatile WebSocket socket;
    private volatile int epoch;
    private int width,height;
    private String host;
    private boolean control,authenticated,ending;
    private final AtomicBoolean waiting=new AtomicBoolean();
    private long lastFrame;
    private boolean retry;
    private Bitmap pixels;
    private ByteBuffer packed;
    private final BroadcastReceiver off=new BroadcastReceiver(){
        @Override public void onReceive(Context c, Intent i) {finish("屏幕关闭，共享已停止");}
    };
    private final Runnable monitor=new Runnable(){
        @Override public void run() {
            if(ending) return;
            if(locked()) {finish("手机已锁定，共享已停止"); return;}
            if(control && !Touch.available()) revoke();
            if(authenticated) {
                try {resize();}
                catch (RuntimeException e) {finish("屏幕尺寸变化，请重新共享");return;}
            }
            main.postDelayed(this,450);
        }
    };

    static boolean running(){return active!=null && !active.ending;}
    static boolean permitted(){return running() && active.control && active.authenticated && !active.locked();}
    static void revoke(){
        if(running() && active.control) {
            active.control=false;
            if(active.socket!=null) active.socket.send("view-only");
            active.notifyStatus();
        }
    }
    private boolean locked(){
        return getSystemService(KeyguardManager.class).isKeyguardLocked()
                || !getSystemService(PowerManager.class).isInteractive();
    }
    @Override public IBinder onBind(Intent i){return null;}
    @Override public void onCreate(){
        super.onCreate();
        active=this;
        IntentFilter f=new IntentFilter(Intent.ACTION_SCREEN_OFF);
        if(Build.VERSION.SDK_INT>=33) registerReceiver(off,f,RECEIVER_NOT_EXPORTED);
        else registerReceiver(off,f);
        thread.start();
        encoder=new Handler(thread.getLooper());
    }

    private void notifyStatus() {
        NotificationManager nm=getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("sharing","手机屏幕共享",NotificationManager.IMPORTANCE_LOW));
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,Share.class).setAction("stop"),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent open=PendingIntent.getActivity(this,2,new Intent(this,Main.class)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP),PendingIntent.FLAG_IMMUTABLE);
        Notification n=new Notification.Builder(this,"sharing")
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle(control?"手机屏幕共享中 · 允许远程操作":"手机屏幕共享中 · 仅查看")
            .setContentText(host+"  ·  点此返回小窗")
            .setOngoing(true).setOnlyAlertOnce(true).setContentIntent(open)
            .addAction(new Notification.Action.Builder(null,"停止共享",stop).build()).build();
        if(Build.VERSION.SDK_INT>=29) startForeground(42,n,ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        else startForeground(42,n);
    }

    @Override public int onStartCommand(Intent i,int flags,int id) {
        if(i==null || "stop".equals(i.getAction())) {finish("已停止共享");return START_NOT_STICKY;}
        if(projection!=null || ending) return START_NOT_STICKY;
        host=i.getStringExtra("host");
        control=i.getBooleanExtra("gestures",false) && Touch.available();
        try {
            notifyStatus();
            Intent grant=i.getParcelableExtra("permission");
            projection=getSystemService(MediaProjectionManager.class).getMediaProjection(Activity.RESULT_OK,grant);
            projection.registerCallback(new MediaProjection.Callback(){
                @Override public void onStop(){finish("系统已结束共享");}
                @Override public void onCapturedContentResize(int w,int h){
                    if(ending || !authenticated) return;
                    DisplayMetrics m=metrics();
                    if(w==m.widthPixels && h==m.heightPixels) {
                        try {resize();} catch(RuntimeException e){finish("请重新共享");}
                    }
                }
            },main);
            connect(i.getStringExtra("secret"),i.getStringExtra("ticket"),i.getStringExtra("pin"));
            main.postDelayed(()->{if(!authenticated) finish("电脑连接超时");},15000);
            main.post(monitor);
        } catch(RuntimeException e) {finish("无法开始共享，请重新授权");}
        return START_NOT_STICKY;
    }

    private void connect(String key,String ticket,String pin) {
        Request request=new Request.Builder().url("wss://"+host+"/phone")
                .header("Origin","https://"+host).build();
        socket=PrivateLink.client(client,host,pin).newWebSocket(request,new WebSocketListener(){
            @Override public void onOpen(WebSocket ws,Response r) {
                try {
                    ws.send(new JSONObject().put("secret",key).put("ticket",ticket)
                            .put("gestures",control).toString());
                } catch(JSONException e){main.post(()->finish("无法登录"));}
            }
            @Override public void onClosing(WebSocket ws,int code,String reason){
                ws.close(1000,null);
                main.post(()->finish(code==4001?"密钥过期或错误，请重新配对":
                        code==4009?"已有手机共享":code==4008?"尝试过多，请稍后重试":"电脑已结束共享"));
            }
            @Override public void onFailure(WebSocket ws,Throwable t,Response r){
                main.post(()->finish("共享已断开，请检查电脑端和组网连接"));
            }
            @Override public void onMessage(WebSocket ws,String data){
                if(data.length()>2048) return;
                main.post(()->{
                    if(ending || socket!=ws) return;
                    try {
                        JSONObject o=new JSONObject(data);
                        if(!authenticated && o.optBoolean("ok")) {
                            authenticated=true;
                            if(!control) ws.send("view-only");
                            resize();
                            Toast.makeText(Share.this,"已共享到电脑，可在小窗或通知栏停止",Toast.LENGTH_LONG).show();
                        } else if(o.optBoolean("ack")) waiting.set(false);
                        else if(permitted() && o.optInt("epoch",-1)==epoch) {
                            DisplayMetrics m=metrics();
                            if(m.widthPixels==width && m.heightPixels==height) Touch.perform(o,width,height);
                        }
                    } catch(JSONException ignored){}
                    catch(RuntimeException e){finish("共享异常，已停止");}
                });
            }
        });
    }

    @SuppressWarnings("deprecation")
    private DisplayMetrics metrics(){
        DisplayMetrics m=new DisplayMetrics();
        getSystemService(WindowManager.class).getDefaultDisplay().getRealMetrics(m);
        return m;
    }

    private void resize(){
        DisplayMetrics m=metrics();
        if(width==m.widthPixels && height==m.heightPixels) return;
        width=m.widthPixels; height=m.heightPixels;
        float scale=Math.min(1,1440f/Math.max(width,height));
        int w=Math.max(2,Math.round(width*scale)),h=Math.max(2,Math.round(height*scale));
        ImageReader old=reader;
        final int version=++epoch;
        ImageReader next=ImageReader.newInstance(w,h,PixelFormat.RGBA_8888,3);
        reader=next;
        next.setOnImageAvailableListener(src->encode(src,version),encoder);
        if(display==null) {
            display=projection.createVirtualDisplay("小窗 · 手机共享",w,h,m.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,next.getSurface(),null,main);
            if(display==null) throw new IllegalStateException();
        } else {
            display.resize(w,h,m.densityDpi);
            display.setSurface(next.getSurface());
        }
        if(old!=null) encoder.post(old::close);
    }

    private void encode(ImageReader src,int version) {
        if(reader!=src) return;
        long now=SystemClock.elapsedRealtime();
        if(waiting.get() || now-lastFrame<85) {
            if(!retry) {
                retry=true;
                encoder.postDelayed(()->{retry=false; ImageReader current=reader;
                    if(current!=null) encode(current,epoch);},45);
            }
            return;
        }
        try(Image im=src.acquireLatestImage()) {
            if(im==null || reader!=src) return;
            lastFrame=now;
            Image.Plane plane=im.getPlanes()[0];
            int w=im.getWidth(),h=im.getHeight(),stride=plane.getRowStride();
            ByteBuffer bytes=plane.getBuffer();
            if(pixels==null || pixels.getWidth()!=w || pixels.getHeight()!=h) {
                if(pixels!=null) pixels.recycle();
                pixels=Bitmap.createBitmap(w,h,Bitmap.Config.ARGB_8888);
                packed=null;
            }
            Bitmap image=pixels;
            {
                if(stride==w*4) image.copyPixelsFromBuffer(bytes);
                else {
                    if(packed==null) packed=ByteBuffer.allocateDirect(w*h*4);
                    ByteBuffer tight=packed;
                    tight.clear();
                    for(int y=0;y<h;y++){
                        bytes.limit(y*stride+w*4); bytes.position(y*stride); tight.put(bytes);
                    }
                    tight.rewind(); image.copyPixelsFromBuffer(tight);
                }
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                out.write(ByteBuffer.allocate(4).putInt(version).array(),0,4);
                image.compress(Bitmap.CompressFormat.JPEG,68,out);
                WebSocket ws=socket;
                if(version==epoch && ws!=null) {
                    waiting.set(true);
                    if(!ws.send(ByteString.of(out.toByteArray()))) main.postDelayed(()->finish("共享连接已结束"),500);
                }
            }
        } catch(RuntimeException e) {
            if(reader==src) main.post(()->finish("无法采集手机画面"));
        }
    }

    private void finish(String reason) {
        if(ending) return;
        ending=true;
        control=false;
        Toast.makeText(this,reason,Toast.LENGTH_LONG).show();
        stopSelf();
    }

    @Override public void onDestroy(){
        ending=true;
        active=null;
        unregisterReceiver(off);
        main.removeCallbacksAndMessages(null);
        WebSocket ws=socket; socket=null;
        if(ws!=null) ws.close(1000,"Stop");
        client.dispatcher().executorService().shutdown();
        if(display!=null) display.release();
        ImageReader old=reader; reader=null;
        if(old!=null) encoder.post(old::close);
        encoder.post(()->{if(pixels!=null) pixels.recycle();pixels=null;packed=null;});
        thread.quitSafely();
        if(projection!=null) projection.stop();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
