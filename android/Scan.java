package net.mywindow.desk;

import android.app.Activity;
import android.content.Intent;
import android.graphics.*;
import android.hardware.Camera;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

@SuppressWarnings("deprecation")
public final class Scan extends Activity implements TextureView.SurfaceTextureListener {
    private TextureView preview;
    private Camera camera;
    private boolean active;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root=new FrameLayout(this);
        preview=new TextureView(this);
        preview.setSurfaceTextureListener(this);
        root.addView(preview);
        TextView label=new TextView(this);
        label.setText("将电脑端的配对二维码放在画面中央\n返回可改用密钥");
        label.setTextSize(17);label.setGravity(Gravity.CENTER);
        label.setBackgroundColor(0xbc0c151e); label.setTextColor(Color.WHITE);
        label.setPadding(24,64,24,80);
        root.addView(label,new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM));
        setContentView(root);
    }

    private void open() {
        if(!active || !preview.isAvailable() || camera!=null) return;
        try {
            camera=Camera.open();
            Camera.Parameters p=camera.getParameters();
            Camera.Size best=null;
            for(Camera.Size s:p.getSupportedPreviewSizes()) {
                if(best==null || Math.abs(1280-s.width)<Math.abs(1280-best.width)) best=s;
            }
            p.setPreviewSize(best.width,best.height);
            p.setPreviewFormat(ImageFormat.NV21);
            if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            camera.setParameters(p);
            camera.setDisplayOrientation(90);
            camera.setPreviewTexture(preview.getSurfaceTexture());
            camera.startPreview();
            next();
        } catch(Exception e) {
            close();
            Toast.makeText(this,"相机不可用，请输入密钥",Toast.LENGTH_SHORT).show();
            finish();
        }
    }
    private void next() {
        if(camera==null) return;
        camera.setOneShotPreviewCallback((data,c)->{
            if(c!=camera || data==null) return;
            Camera.Size s=c.getParameters().getPreviewSize();
            worker.execute(()->{
                try {
                    PlanarYUVLuminanceSource src=new PlanarYUVLuminanceSource(data,s.width,s.height,
                            0,0,s.width,s.height,false);
                    Result result=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src)));
                    runOnUiThread(()->{
                        if(camera!=c) return;
                        setResult(RESULT_OK,new Intent().putExtra("qr",result.getText()));
                        finish();
                    });
                } catch(Exception ignored) {
                    preview.postDelayed(()->{if(camera==c) next();},120);
                }
            });
        });
    }
    private void close() {
        if(camera!=null) {camera.stopPreview();camera.release();camera=null;}
    }
    @Override protected void onResume(){super.onResume();active=true;open();}
    @Override protected void onPause(){active=false;close();super.onPause();}
    @Override protected void onDestroy(){worker.shutdownNow();super.onDestroy();}
    public void onSurfaceTextureAvailable(SurfaceTexture s,int w,int h){open();}
    public boolean onSurfaceTextureDestroyed(SurfaceTexture s){close();return true;}
    public void onSurfaceTextureSizeChanged(SurfaceTexture s,int w,int h){}
    public void onSurfaceTextureUpdated(SurfaceTexture s){}
}
