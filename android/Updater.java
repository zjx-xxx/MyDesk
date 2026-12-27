package net.mywindow.desk;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.provider.Settings;
import android.util.Base64;
import android.widget.Button;
import java.io.*;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.cert.CertificateFactory;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;
import okhttp3.*;

final class Updater {
    private static final String REPO="zjx-xxx/MyDesk";
    private static final String BASE="https://github.com/"+REPO+"/releases";
    private final Activity activity;
    private final PackageInfo app;
    private final OkHttpClient client=new OkHttpClient.Builder().followSslRedirects(false)
        .callTimeout(50,TimeUnit.SECONDS).build();
    final String current;
    private Button button;
    private boolean busy;
    private String version, expected;
    private String label="检查更新";

    @SuppressWarnings("deprecation")
    Updater(Activity activity) {
        this.activity=activity;
        try {
            app=activity.getPackageManager().getPackageInfo(activity.getPackageName(),PackageManager.GET_SIGNATURES);
        } catch(PackageManager.NameNotFoundException e){throw new IllegalStateException(e);}
        current=app.versionName;
    }
    void bind(Button view){button=view;render();}
    private void render(){button.setText(label);button.setEnabled(!busy);}
    void check(){
        if(busy) return;
        busy=true;label="正在检查更新…";render();
        new Thread(()->{
            String result;
            try {result=retrieve()?"安装新版 "+version:"已是最新版 · 再次检查";}
            catch(Exception e){result="更新检查失败 · 重试";}
            final String text=result;
            activity.runOnUiThread(()->{busy=false;label=text;render();});
        },"Release check").start();
    }

    private byte[] fetch(String url,int limit)throws Exception {
        for(int attempt=0; ; attempt++) {
            try {return read(url,limit);}
            catch(IOException e) {
                if(attempt>=2) throw e;
                Thread.sleep(1000L*(attempt+1));
            }
        }
    }
    private byte[] read(String url,int limit)throws Exception {
        Request req=new Request.Builder().url(url).header("Cache-Control","no-cache").build();
        try(Response r=client.newCall(req).execute()){
            if(!r.isSuccessful() || r.body()==null || r.body().contentLength()>limit) throw new IOException();
            InputStream in=r.body().byteStream();
            ByteArrayOutputStream result=new ByteArrayOutputStream();
            byte[] buffer=new byte[16384];int n;
            while((n=in.read(buffer))!=-1) {
                if(result.size()+n>limit) throw new IOException();
                result.write(buffer,0,n);
            }
            return result.toByteArray();
        }
    }
    private boolean valid(byte[] data,String hash)throws Exception{
        byte[] sum=MessageDigest.getInstance("SHA-256").digest(data);
        StringBuilder hex=new StringBuilder();
        for(byte b:sum) hex.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
        return hex.toString().equals(hash);
    }
    @SuppressWarnings("deprecation")
    private boolean retrieve()throws Exception{
        JSONObject envelope=new JSONObject(new String(fetch(BASE+"/latest/download/update.json",16384),"UTF-8"));
        byte[] message=Base64.decode(envelope.getString("payload"),Base64.DEFAULT);
        Signature verifier=Signature.getInstance("SHA256withRSA");
        verifier.initVerify(CertificateFactory.getInstance("X.509").generateCertificate(
            new ByteArrayInputStream(app.signatures[0].toByteArray())));
        verifier.update(message);
        if(!verifier.verify(Base64.decode(envelope.getString("signature"),Base64.DEFAULT)))
            throw new SecurityException();
        JSONObject index=new JSONObject(new String(message,"UTF-8"));
        if(!REPO.equals(index.getString("project"))) throw new SecurityException();
        if(index.getInt("build")<=app.versionCode) return false;
        String v=index.getString("version");
        if(!v.matches("[0-9]{1,5}\\.[0-9]{1,5}\\.[0-9]{1,5}")) throw new IOException();
        String hash=index.getJSONObject("sha256").getString("MyDesk.apk");
        File apk=ApkProvider.file(activity);
        if(!apk.isFile() || !valid(Files.readAllBytes(apk.toPath()),hash)){
            byte[] bytes=fetch(BASE+"/download/v"+v+"/MyDesk.apk",32*1024*1024);
            if(!valid(bytes,hash)) throw new SecurityException();
            File tmp=File.createTempFile("desk",".part",activity.getCacheDir());
            Files.write(tmp.toPath(),bytes);
            Files.move(tmp.toPath(),apk.toPath(),StandardCopyOption.REPLACE_EXISTING);
        }
        version=v;expected=hash;return true;
    }

    void click(){
        if(version==null){check();return;}
        try {
            if(!activity.getPackageManager().canRequestPackageInstalls()){
                activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:"+activity.getPackageName())));
                label="授权后点此安装 "+version;render();return;
            }
            if(!valid(Files.readAllBytes(ApkProvider.file(activity).toPath()),expected)) throw new IOException();
            activity.startActivity(new Intent(Intent.ACTION_VIEW)
                .setDataAndType(ApkProvider.URI,ApkProvider.MIME)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch(Exception e){version=null;label="安装未启动 · 重新检查";render();}
    }
}
