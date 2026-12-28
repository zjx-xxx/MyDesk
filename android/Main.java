package net.mywindow.desk;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.graphics.drawable.*;
import android.os.*;
import android.text.*;
import android.view.*;
import android.view.inputmethod.InputMethodManager;
import android.view.inputmethod.EditorInfo;
import android.widget.*;
import java.util.concurrent.TimeUnit;
import org.json.*;
import okhttp3.*;
import okio.ByteString;

public final class Main extends Activity {
    private static final int BG=0xfff7f9f7, PANEL=0xffffffff, LINE=0xffe4ece9, MINT=0xff006d62,
        TEXT=0xff152f31, DIM=0xff506466, INK=0xffffffff, RED=0xffa4342e;
    private static final int FILL=-1, WRAP=-2;
    private final OkHttpClient client=new OkHttpClient.Builder().pingInterval(15,TimeUnit.SECONDS)
            .connectTimeout(10,TimeUnit.SECONDS).readTimeout(15,TimeUnit.SECONDS)
            .followRedirects(false).followSslRedirects(false).build();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private FrameLayout root;
    private Button connect, toggle, drag;
    private Button sharing;
    private EditText address;
    private String host="",pin="";
    private boolean direct;
    private Updater updater;
    private String ticket="", pendingSecret="";
    private boolean allowInput;
    private final Runnable shareStatus = new Runnable() {
        @Override public void run() {
            if (sharing!=null) {
                String text=Share.running()?"停止共享":"共享手机";
                if(!text.contentEquals(sharing.getText())) sharing.setText(text);
            }
            handler.postDelayed(this,500);
        }
    };
    private TextView state, error;
    private EditText secret;
    private CheckBox remember;
    private Screen screen;
    private HorizontalScrollView tools;
    private WebSocket session;
    private boolean live, background;
    private LinearLayout aiPage;
    private TextView aiState, aiLog;
    private EditText aiInput;
    private Button aiStart, aiStop, aiProject;
    private String aiId="", selectedProject="";
    private final java.util.Map<String,String> aiDrafts=new java.util.HashMap<>();
    private AlertDialog projectDialog;
    private AlertDialog chatsDialog;
    private HorizontalScrollView chatTools;
    private Button historyButton, newButton, earlierButton, latestButton;
    private Button liveButton, operateButton;
    private String activeTurn="";
    private JSONArray runningChats=new JSONArray();
    private String conversation="", draftKey="";
    private boolean submitted, supportsAI;
    private String device;
    private int quality=1;
    private AlertDialog typing;
    private Toast toast;
    private final Runnable deadline = () -> {if (!live && session!=null) leave(direct?
            "连接超时，请检查蒲公英组网、电脑虚拟 IP 和防火墙":"连接超时，请检查两端的 Tailscale");};

    private void profile(boolean useDirect) {
        direct=useDirect;
        prefs=getSharedPreferences(direct?"private_link":"private",MODE_PRIVATE);
        host=prefs.getString("host","");
        pin=direct?prefs.getString("pin",""):"";
        if(host.isEmpty()) prefs.edit().remove("device").apply();
    }
    private void switchProfile(boolean useDirect) {
        if(direct==useDirect) return;
        if(session!=null || Share.running()) {note("请先断开连接和手机共享");return;}
        profile(useDirect);
        getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean("direct",direct).apply();
        login("");
    }
    private String computer(){return direct?host.split(":")[0]:host.split("\\.")[0];}

    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        profile(getSharedPreferences("network",MODE_PRIVATE).getBoolean("direct",false));
        updater=new Updater(this);
        root=new FrameLayout(this);
        root.setBackgroundColor(BG);
        root.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),
                         i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());
            return i.consumeSystemWindowInsets();
        });
        setContentView(root);
        login("");
        updater.check();
        handler.post(shareStatus);
    }

    int dp(int n) {return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable fill(int color, int radius) {
        GradientDrawable d=new GradientDrawable();
        d.setColor(color); d.setCornerRadius(dp(radius)); return d;
    }
    private LinearLayout stack(boolean row) {
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(row?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        if(row) l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }
    private TextView label(String text,int size,int color,boolean bold) {
        TextView t=new TextView(this); t.setText(text); t.setTextSize(size);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }
    private void add(LinearLayout parent,View child,int top) {
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(FILL,WRAP);
        lp.topMargin=dp(top); parent.addView(child,lp);
    }
    private void style(Button button,boolean primary) {
        button.setTextColor(primary?INK:TEXT);
        button.setBackground(new RippleDrawable(android.content.res.ColorStateList.valueOf(0x33445566),
                fill(primary?MINT:LINE,9),null));
    }
    private Button button(String text,boolean primary,Runnable click) {
        Button b=new Button(this); b.setText(text); b.setAllCaps(false);
        b.setPadding(dp(13),dp(6),dp(13),dp(6));
        b.setMinWidth(0); b.setMinimumWidth(0); b.setMinimumHeight(dp(48));
        b.setMinHeight(dp(48)); b.setTextSize(15); b.setSingleLine();
        style(b,primary);
        b.setOnClickListener(v->click.run()); return b;
    }
    private Button tool(LinearLayout row,String title,boolean primary,Runnable click) {
        Button b=button(title,primary,click);
        b.setTextSize(14); b.setPadding(dp(10),0,dp(10),0);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(WRAP,dp(48));
        lp.rightMargin=dp(6); row.addView(b,lp); return b;
    }
    void note(String message) {
        if (toast!=null) toast.cancel();
        toast=Toast.makeText(this,message,Toast.LENGTH_SHORT); toast.show();
    }

    private void field(EditText input) {
        input.setImeOptions(input.getImeOptions() | EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_FLAG_NO_FULLSCREEN);
        GradientDrawable border=fill(PANEL,9);
        border.setStroke(dp(1),0xffaec3bc);
        input.setBackground(border);
        input.setTextColor(TEXT);input.setHintTextColor(DIM);
        input.setPadding(dp(12),dp(10),dp(12),dp(10));
        input.setMinimumHeight(dp(48));
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        input.setOnFocusChangeListener((v,focus)->border.setStroke(dp(focus?2:1),focus?MINT:0xffaec3bc));
    }
    private Button quiet(String text,Runnable click) {
        Button b=button(text,false,click);
        b.setBackground(new RippleDrawable(android.content.res.ColorStateList.valueOf(0x203d856f),null,fill(INK,9)));
        b.setTextColor(MINT);b.setTextSize(14);b.setPadding(dp(6),0,dp(6),0);
        return b;
    }
    private void login(String message) {
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root.removeAllViews();
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);
        LinearLayout page=stack(false);page.setGravity(Gravity.CENTER);
        page.setPadding(dp(22),dp(14),dp(22),dp(18));
        LinearLayout intro=stack(false), form=stack(false);
        page.addView(intro);page.addView(form);
        scroll.addView(page);root.addView(scroll);
        LinearLayout brand=stack(true);
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.icon);
        icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        brand.addView(icon,dp(30),dp(30));
        brand.addView(label("  MyDesk",19,TEXT,true),new LinearLayout.LayoutParams(0,WRAP,1));
        Button update=quiet("检查更新",()->{
            if(session!=null || Share.running()){note("请先断开连接再更新");return;}
            updater.click();
        });
        brand.addView(update);updater.bind(update);
        add(intro,brand,0);
        DeviceArt art=new DeviceArt(this);
        intro.addView(art,FILL,dp(128));
        device=Vault.load(prefs);
        boolean paired=!device.isEmpty();
        TextView title=label(paired?computer():"连接电脑",26,TEXT,true);
        title.setSingleLine();title.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        add(intro,title,12);
        TextView help=label(paired?"已配对，连接桌面后默认仅查看。":direct?
            "加入同一蒲公英网络，选择电脑的虚拟 IP 后扫码。":"两端连接同一 Tailscale 账号，扫描电脑上的配对码。",14,DIM,false);
        help.setLineSpacing(dp(2),1);add(intro,help,6);
        LinearLayout routes=stack(true);
        Button tail=button("Tailscale",!direct,()->switchProfile(false));
        Button local=button("蒲公英 / 内网",direct,()->switchProfile(true));
        tail.setSelected(!direct);local.setSelected(direct);
        routes.addView(tail,new LinearLayout.LayoutParams(0,WRAP,1));
        LinearLayout.LayoutParams second=new LinearLayout.LayoutParams(0,WRAP,1);
        second.leftMargin=dp(6);routes.addView(local,second);
        add(form,routes,16);
        remember=new CheckBox(this);remember.setText("在此设备记住 30 天");
        remember.setTextColor(TEXT);remember.setTextSize(14);remember.setMinHeight(dp(48));
        error=label(message,14,RED,false);
        error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        error.setIncludeFontPadding(false);
        if(!paired) add(form,remember,4);
        add(form,error,0);
        if(!paired) add(form,button("扫码配对",true,this::requestScan),6);
        LinearLayout manual=stack(false);
        address=new EditText(this);address.setTextSize(15);address.setSingleLine();
        address.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);
        address.setHint(direct?"粘贴地址和证书指纹":"电脑的 Tailscale 网址");
        address.setText(host+(direct && !pin.isEmpty()?"@"+pin:""));
        address.setEnabled(!paired && !Share.running());field(address);
        TextView addressTitle=label("电脑地址",14,DIM,false);
        address.setId(View.generateViewId());addressTitle.setLabelFor(address.getId());
        add(manual,addressTitle,8);add(manual,address,4);
        secret=new EditText(this);secret.setTextSize(16);secret.setSingleLine();
        secret.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        secret.setHint("输入电脑上的访问密钥");field(secret);
        secret.setOnEditorActionListener((v,id,e)->{authenticate();return true;});
        TextView keyTitle=label("访问密钥",14,DIM,false);
        secret.setId(View.generateViewId());keyTitle.setLabelFor(secret.getId());
        add(manual,keyTitle,10);add(manual,secret,4);
        if(!paired) {
            Button more=quiet("手动输入地址和密钥",()->{});
            more.setOnClickListener(v->{
                boolean expand=manual.getVisibility()!=View.VISIBLE;
                manual.setVisibility(expand?View.VISIBLE:View.GONE);
                more.setText(expand?"收起手动连接":"手动输入地址和密钥");
                if(expand) scroll.post(()->scroll.smoothScrollTo(0,form.getBottom()));
                else ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(root.getWindowToken(),0);
            });
            add(form,more,4);
            boolean retry=!message.isEmpty() && !host.isEmpty();
            manual.setVisibility(retry?View.VISIBLE:View.GONE);
            if(retry) more.setText("收起手动连接");
            add(form,manual,0);
        }
        boolean aiFirst=paired && prefs.getBoolean("lastAI",false);
        connect=button("控制电脑",!aiFirst,this::authenticate);
        Button aiConnect=button("Codex 任务",aiFirst,()->authenticate(true));
        LinearLayout actions=paired?form:manual;
        add(actions,aiFirst?aiConnect:connect,12);
        add(actions,aiFirst?connect:aiConnect,8);
        sharing=quiet(Share.running()?"停止共享":"共享手机",this::askShare);
        add(form,sharing,8);
        if(paired) {
            Button forget=quiet("清除配对",()->new AlertDialog.Builder(this).setTitle("清除这台电脑的配对？")
                .setMessage("将结束手机共享。下次连接需要重新配对。")
                .setNegativeButton("取消",null).setPositiveButton("清除配对",(d,w)->{
                    if(Share.running()) stopService(new Intent(this,Share.class));
                    prefs.edit().remove("device").remove("host").remove("lastAI").remove("pin").apply();
                    host=pin="";login("已清除当前连接方式的凭据");
                }).show());
            forget.setTextColor(RED);add(form,forget,0);
        }
        TextView version=label("MyDesk  "+updater.current,12,DIM,false);
        version.setGravity(Gravity.CENTER);add(form,version,8);
        page.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{
            int w=r-l;
            if(w<=0 || w==or-ol) return;
            boolean wide=w>=dp(660);
            page.setOrientation(wide?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
            int section=Math.min(dp(410),wide?(w-dp(76))/2:w-dp(44));
            LinearLayout.LayoutParams left=new LinearLayout.LayoutParams(section,WRAP);
            if(wide) left.rightMargin=dp(32);
            intro.setLayoutParams(left);
            form.setLayoutParams(new LinearLayout.LayoutParams(section,WRAP));
        });
    }

    private boolean selectHost(String input) {
        String value=input.trim().toLowerCase(java.util.Locale.ROOT)
                .replaceFirst("^https://","").replaceFirst("/$","");
        if(direct) {
            if(!PrivateLink.valid(value)){note("请扫描电脑上的蒲公英配对码，或粘贴完整地址和指纹");return false;}
            if(!value.equals(host+"@"+pin) && (live || Share.running() || !device.isEmpty())) {
                note("请先断开并清除当前方式的配对");return false;
            }
            String[] parts=value.split("@");
            host=parts[0]; pin=parts[1];
            address.setText(value);
            prefs.edit().putString("host",host).putString("pin",pin).apply();
            return true;
        }
        if(!value.endsWith(":9443")) value+=":9443";
        if(!value.matches("[a-z0-9][a-z0-9-]{0,62}\\.[a-z0-9][a-z0-9-]{0,62}\\.ts\\.net:9443")){
            note("请扫码或输入电脑面板上的完整 HTTPS 网址");return false;
        }
        if(!value.equals(host) && (live || Share.running() || !device.isEmpty())){
            note("切换电脑前请先断开连接并清除配对");return false;
        }
        host=value;
        address.setText(host);
        prefs.edit().putString("host",value).apply();
        return true;
    }

    private void askShare() {
        if(Share.running()) {
            stopService(new Intent(this,Share.class));
            return;
        }
        if(session!=null && !live) return;
        if(!live && !selectHost(address.getText().toString())) return;
        if(error!=null) error.setText("");
        if(ticket.isEmpty() && Vault.load(prefs).isEmpty() && secret.getText().toString().trim().isEmpty()) {
            note("请先输入电脑密钥，或扫码连接电脑");
            return;
        }
        boolean ready=Touch.available();
        new AlertDialog.Builder(this).setTitle("共享手机给 "+computer())
            .setMessage("电脑将看到手机画面，包括通知和私人内容。可在小窗或通知栏停止。远程操作请选择「整个屏幕」。\n\n"+
                (ready?"选择允许操作后，本次共享还可接受电脑的点击、滑动和系统导航。":
                "如需电脑操作手机，请到系统无障碍设置开启「小窗 · 远程触控」，返回后再次选择共享。仅看屏幕无需开启。"))
            .setNegativeButton("取消",null)
            .setNeutralButton("仅看屏幕",(d,w)->prepare(false))
            .setPositiveButton(ready?"允许操作":"无障碍设置",(d,w)->{
                if(ready) prepare(true);
                else try {startActivity(new Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS));}
                     catch(ActivityNotFoundException e){note("请在系统设置中打开无障碍设置");}
            }).show();
    }

    private void prepare(boolean gestures) {
        allowInput=gestures;
        if(Build.VERSION.SDK_INT>=33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
                !=PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},3);
        } else requestProjection();
    }

    private void requestProjection() {
        android.media.projection.MediaProjectionManager manager=getSystemService(android.media.projection.MediaProjectionManager.class);
        pendingSecret=Vault.load(prefs);
        if (pendingSecret.isEmpty()) pendingSecret=secret.getText().toString().trim();
        secret.setText("");
        Intent capture=Build.VERSION.SDK_INT>=34?manager.createScreenCaptureIntent(
            android.media.projection.MediaProjectionConfig.createConfigForDefaultDisplay()):manager.createScreenCaptureIntent();
        startActivityForResult(capture,4);
    }

    private void requestScan() {
        if(session!=null) return;
        if(checkSelfPermission(android.Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{android.Manifest.permission.CAMERA},2);
        else startActivityForResult(new Intent(this,Scan.class),1);
    }
    @Override public void onRequestPermissionsResult(int code,String[] p,int[] grants) {
        super.onRequestPermissionsResult(code,p,grants);
        if(code==3) {requestProjection();return;}
        if (code==2 && grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED) requestScan();
        else error.setText("未开启相机权限，可直接输入密钥");
    }
    @Override protected void onActivityResult(int code,int result,Intent data) {
        super.onActivityResult(code,result,data);
        if(code==4) {
            if(result==RESULT_OK && data!=null && !Share.running()) {
                Intent start=new Intent(this,Share.class).putExtra("permission",data).putExtra("host",host)
                    .putExtra("pin",pin)
                    .putExtra("secret",pendingSecret).putExtra("ticket",ticket).putExtra("gestures",allowInput);
                try {startForegroundService(start);}
                catch(RuntimeException e) {note("系统未允许共享，请回到小窗重试");}
            }
            pendingSecret="";
            return;
        }
        if(code==1 && result==RESULT_OK && data!=null) {
            String link=data.getStringExtra("qr");
            if(direct && link!=null && link.matches("mydesk://[0-9.]+:9444@[a-f0-9]{64}/#[A-Za-z0-9_-]{32}")
                    && selectHost(link.substring("mydesk://".length(),link.indexOf("/#"))))
                connect(link.substring(link.indexOf('#')+1),false,true);
            else if(!direct && link!=null && link.matches("https://[a-zA-Z0-9.-]+:9443/#[A-Za-z0-9_-]{32}")
                    && selectHost(link.substring(0,link.indexOf("/#"))))
                connect(link.substring(link.indexOf('#')+1),false,true);
            else error.setText("请选对连接方式，再扫描电脑上的配对码");
        }
    }
    private void authenticate() {
        authenticate(false);
    }
    private void authenticate(boolean aiOnly) {
        if(session!=null) return;
        if(!selectHost(address.getText().toString())) return;
        String key=device.isEmpty()?secret.getText().toString().trim():device;
        if(key.isEmpty()) {error.setText("请输入访问密钥，或选择扫码配对");return;}
        connect(key,aiOnly,false);
    }
    private static String json(Object... kv) {
        JSONObject obj=new JSONObject();
        try {for(int i=0;i<kv.length;i+=2) obj.put((String)kv[i],kv[i+1]);}
        catch(JSONException e){throw new IllegalArgumentException(e);}
        return obj.toString();
    }
    void send(Object... kv) {if(session!=null && live) session.send(json(kv));}

    private void connect(String key,boolean aiOnly,boolean scan) {
        if(session!=null) return;
        ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(root.getWindowToken(),0);
        connect.setEnabled(false); connect.setText("正在连接…"); error.setText("");
        secret.setText("");
        final boolean save=remember.isChecked();
        address.setEnabled(false);
        Request request=new Request.Builder().url("wss://"+host+"/session")
            .header("Origin","https://"+host).build();
        handler.postDelayed(deadline,15000);
        OkHttpClient transport;
        try {transport=PrivateLink.client(client,host,pin);}
        catch(RuntimeException e){leave("无法建立加密连接，请重新配对");return;}
        session=transport.newWebSocket(request,new WebSocketListener(){
            @Override public void onOpen(WebSocket ws,Response response) {
                ws.send(json("secret",key,"remember",save,"aiOnly",aiOnly,"preferAI",scan));
            }
            @Override public void onMessage(WebSocket ws,String message) {
                handler.post(()->{
                    if(session!=ws) return;
                    try {
                        JSONObject o=new JSONObject(message);
                        if(o.optBoolean("ok")) {
                            ticket=o.optString("share","");
                            handler.removeCallbacks(deadline);
                            String token=o.optString("token","");
                            if (!token.isEmpty()) {
                                try { Vault.save(prefs,token); }
                                catch (Exception e) {note("设备未能保存配对凭据");}
                            }
                            supportsAI=o.optBoolean("codex");
                            if(aiOnly && !supportsAI){leave("请升级电脑端至 2.3.0 或更高版本");return;}
                            live=true; desktop(o.optBoolean("fineWheel"));
                            if(aiOnly || o.optBoolean("aiOpen")) showAI(false);
                            else prefs.edit().putBoolean("lastAI",false).apply();
                            if(background) send("op","pause","value",true);
                        } else if(o.optBoolean("operate") && aiPage!=null && !background) {
                            backToDesktop();control(true);
                        } else if(o.has("threads") && aiPage!=null && o.optString("id").equals(aiId)) {
                            historyButton.setEnabled(true);historyButton.setText("历史对话");
                            pickChat(o.getJSONArray("threads"));
                        } else if(o.has("ai") && aiPage!=null) {
                            updateAI(o.getJSONObject("ai"),o.optString("error"));
                        } else if (o.optBoolean("locked") && live) {
                            control(false); screen.setFrame(null); state.setText("电脑已锁定或桌面不可用"); state.setVisibility(View.VISIBLE);
                        } else if(o.optBoolean("denied")) note("Windows 拒绝了本次操作");
                    } catch(JSONException e){leave("服务响应异常");}
                });
            }
            @Override public void onMessage(WebSocket ws,ByteString bytes) {
                byte[] raw=bytes.toByteArray();
                Bitmap image=BitmapFactory.decodeByteArray(raw,0,raw.length);
                handler.post(()->{
                    if(session!=ws || !live || background || aiPage!=null) return;
                    if(image!=null) {
                        screen.setFrame(image);
                        state.setVisibility(View.GONE);
                    }
                    send("op","ack");
                });
            }
            @Override public void onClosing(WebSocket ws,int code,String why) {
                ws.close(1000,null); ended(ws,code);
            }
            @Override public void onFailure(WebSocket ws,Throwable t,Response response) {
                ended(ws,direct && t instanceof javax.net.ssl.SSLException ? 495 : response==null?0:response.code());
            }
        });
    }
    private void ended(WebSocket ws,int code) {
        handler.post(()->{
            if (session!=ws) return;
            if (code==4001) prefs.edit().remove("device").apply();
            leave(code==4001?"配对码过期或密钥无效，请重试":
                code==4003?"电脑端已断开连接":code==4008?"请稍等一分钟再试":
                code==4009?"已有设备连接，请先断开原设备":
                code==495?"电脑身份验证失败。请核对电脑地址和系统时间，确认无误后重新扫码":
                code==1000?"连接已结束":direct?"请检查蒲公英组网、电脑虚拟 IP 和防火墙":
                code==403?"请检查两端 Tailscale 账号是否相同":"连接失败，请检查 Tailscale 和电脑端服务");
        });
    }
    private void leave(String message) {
        handler.removeCallbacks(deadline);
        clearAI();
        if (typing!=null) typing.dismiss();
        if(screen!=null) {screen.cancel();screen.setFrame(null);screen=null;}
        if(session!=null) {session.close(1000,"Bye");session=null;}
        live=false; ticket="";
        if(!isFinishing()&&!isDestroyed()) login(message);
    }

    private HorizontalScrollView strip(LinearLayout row) {
        HorizontalScrollView h=new HorizontalScrollView(this);
        h.setBackgroundColor(PANEL); row.setPadding(dp(6),dp(3),0,dp(3));
        h.addView(row); return h;
    }
    private void desktop(boolean fineWheel) {
        root.removeAllViews();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout page=stack(false), bar=stack(true);
        toggle=tool(bar,"开启控制",true,()->control(!screen.enabled));
        if(supportsAI) tool(bar,"Codex 任务",false,()->showAI(true));
        tool(bar,"旋转",false,()->screen.rotate());
        Button zoom=tool(bar,"放大",false,()->{});
        zoom.setOnClickListener(v->{boolean z=screen.zoom();zoom.setText(z?"适应":"放大");if(z) note(screen.enabled?"双指滚动，三指平移画面":"滑动查看放大区域");});

        sharing=tool(bar,Share.running()?"停止共享":"共享手机",false,this::askShare);
        String[] levels={"省流","均衡","高清"};
        Button q=tool(bar,levels[quality],false,()->{});
        q.setOnClickListener(v->{quality=(quality+1)%3;q.setText(levels[quality]);send("op","quality","value",quality);});
        LinearLayout dock=stack(true);dock.setBackgroundColor(PANEL);
        dock.addView(strip(bar),new LinearLayout.LayoutParams(0,WRAP,1));
        Button leave=quiet("断开",()->leave(""));leave.setTextColor(RED);
        dock.addView(leave,dp(60),dp(48));
        page.addView(dock,FILL,WRAP);
        FrameLayout middle=new FrameLayout(this);
        screen=new Screen(this); middle.addView(screen);
        screen.fineWheel=fineWheel;
        state=label("正在获取画面…",15,INK,false); state.setGravity(Gravity.CENTER);
        middle.addView(state);
        page.addView(middle,new LinearLayout.LayoutParams(FILL,0,1));
        LinearLayout keys=stack(true);
        tool(keys,"文字",false,this::text);
        drag=tool(keys,"拖动",false,()->{screen.drag=!screen.drag;style(drag,screen.drag);drag.setSelected(screen.drag);});
        tool(keys,"右键",false,()->screen.pointer("right"));
        tool(keys,"双击",false,()->screen.pointer("double"));
        Button stepped=tool(keys,"逐格滚动",false,()->{});
        stepped.setOnClickListener(v->{
            screen.cancel();
            screen.stepped=!screen.stepped;
            style(stepped,screen.stepped);stepped.setSelected(screen.stepped);
            note(screen.stepped?"已切换到整格滚轮":"已恢复平滑滚动");
        });
        if(!fineWheel) stepped.setVisibility(View.GONE);
        String[][] actions={{"回车","Enter"},{"退格","Backspace"},{"Esc","Escape"},{"Tab","Tab"},
            {"复制","KeyC","ctrl"},{"粘贴","KeyV","ctrl"},{"切换窗口","Tab","alt"},{"Win","MetaLeft"},
            {"↑","ArrowUp"},{"↓","ArrowDown"},{"←","ArrowLeft"},{"→","ArrowRight"},{"Del","Delete"}};
        for(String[] a:actions) tool(keys,a[0],false,()->{
            if(a.length==3) send("op","key","code",a[1],a[2],true);
            else send("op","key","code",a[1]);
        });
        tools=strip(keys); page.addView(tools,FILL,WRAP);
        root.addView(page); control(false);
        send("op","quality","value",quality);
    }

    private void quietExit(LinearLayout row) {
        Button b=quiet("断开",()->leave(""));b.setTextColor(RED);row.addView(b,dp(52),dp(48));
    }
    private void showAI(boolean switching) {
        if(aiPage!=null) return;
        prefs.edit().putBoolean("lastAI",true).apply();
        control(false);
        screen.setFrame(null);
        aiPage=stack(false);
        aiPage.setBackgroundColor(BG);
        aiPage.setPadding(dp(14),dp(4),dp(14),dp(6));
        LinearLayout header=stack(true);
        header.addView(label("Codex 任务",18,TEXT,true),new LinearLayout.LayoutParams(0,WRAP,1));
        operateButton=tool(header,"看桌面",false,this::backToDesktop);
        quietExit(header);
        aiPage.addView(header,FILL,WRAP);
        aiProject=button("正在获取项目…",false,()->{});
        aiProject.setEnabled(false);
        aiProject.setEllipsize(TextUtils.TruncateAt.MIDDLE);
        aiProject.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);
        aiProject.setTextColor(MINT);
        add(aiPage,aiProject,4);
        LinearLayout chats=stack(true);
        liveButton=tool(chats,"进行中",true,()->pickChat(runningChats,true));
        historyButton=tool(chats,"历史对话",false,()->browse("aiThreads",""));
        newButton=tool(chats,"新对话",false,()->browse("aiNew",""));
        earlierButton=tool(chats,"更早消息",false,()->browse("aiEarlier",""));
        latestButton=tool(chats,"回到最新",false,()->browse("aiLatest",""));
        chatTools=strip(chats);chatTools.setVisibility(View.GONE);
        LinearLayout extra=stack(false);
        add(extra,chatTools,2);
        add(aiPage,extra,0);
        aiState=label("正在获取任务…",14,MINT,false);
        aiState.setMaxLines(3);aiState.setEllipsize(TextUtils.TruncateAt.END);
        add(aiPage,aiState,6);
        ScrollView scroll=new ScrollView(this);
        aiLog=label("",16,TEXT,false);
        aiLog.setTextIsSelectable(true);aiLog.setLineSpacing(dp(3),1.05f);
        aiLog.setPadding(0,dp(10),0,dp(10));
        scroll.addView(aiLog);
        aiPage.addView(scroll,new LinearLayout.LayoutParams(FILL,0,1));
        aiInput=new EditText(this);
        aiInput.setHint("描述一个独立任务，例如：检查项目启动流程");
        aiInput.setTextSize(16);aiInput.setTextColor(TEXT);aiInput.setHintTextColor(DIM);
        aiInput.setMinLines(2);aiInput.setMaxLines(4);
        aiInput.setFilters(new InputFilter[]{new InputFilter.LengthFilter(2000)});
        field(aiInput);aiInput.setContentDescription("任务内容");
        aiInput.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        add(aiPage,aiInput,6);
        LinearLayout actions=stack(true);
        actions.addView(label("断开后继续运行\n最长 30 分钟",12,DIM,false),new LinearLayout.LayoutParams(0,WRAP,1));
        aiStop=tool(actions,"停止",false,()->send("op","aiStop","id",aiId));
        aiStart=tool(actions,"发送任务",true,()->{
            String text=aiInput.getText().toString().trim();
            if(text.isEmpty()){note("请输入任务");return;}
            submitted=true;aiStart.setEnabled(false);aiProject.setEnabled(false);
            ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(root.getWindowToken(),0);
            send("op",activeTurn.isEmpty()?"aiStart":"aiQueue","id",aiId,"project",selectedProject,
                 "conversation",conversation,"turn",activeTurn,"prompt",text);
        });
        aiStart.setEnabled(false);aiStop.setEnabled(false);
        add(aiPage,actions,4);
        aiPage.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{
            if(aiPage!=v || b-t==ob-ot) return;
            boolean compact=b-t<dp(500);
            boolean shortView=b-t<dp(310);
            aiInput.setMinLines(compact?1:2);aiInput.setMaxLines(compact?1:4);
            aiState.setMaxLines(compact?1:3);
            aiProject.setVisibility(shortView?View.GONE:View.VISIBLE);
            extra.setVisibility(shortView?View.GONE:View.VISIBLE);
            header.setVisibility(b-t<dp(180)?View.GONE:View.VISIBLE);
            aiState.setVisibility(b-t<dp(210)?View.GONE:View.VISIBLE);
        });
        root.getChildAt(0).setVisibility(View.GONE);
        root.addView(aiPage,FILL,FILL);
        if(switching) send("op","aiOpen");
    }

    private static String projectLabel(JSONObject project,String name) {
        return name+(project.optBoolean("writable")?"  ·  允许修改":"  ·  只读");
    }

    private void browse(String op,String tid) {
        historyButton.setEnabled(false);
        if(op.equals("aiThreads")) historyButton.setText("加载中…");
        else {
            aiState.setText("正在读取对话…");
            aiStart.setEnabled(false);aiProject.setEnabled(false);
            newButton.setEnabled(false);earlierButton.setEnabled(false);latestButton.setEnabled(false);
        }
        send("op",op,"id",aiId,"project",selectedProject,"conversation",tid);
    }

    private void pickChat(JSONArray list) {
        pickChat(list,false);
    }
    private void pickChat(JSONArray list,boolean running) {
        if(list.length()==0){note("当前项目还没有本地对话");return;}
        String[] rows=new String[list.length()];
        for(int i=0;i<rows.length;i++){
            JSONObject item=list.optJSONObject(i);
            rows[i]=(running?item.optString("name")+" · ":item.optBoolean("active")?"进行中 · ":"")+
                    item.optString("title")+"\n"+item.optString("date");
        }
        String id=aiId;
        ArrayAdapter<String> adapter=new ArrayAdapter<String>(this,android.R.layout.simple_list_item_1,rows){
            @Override public View getView(int pos,View old,ViewGroup parent){
                TextView line=label(rows[pos],15,TEXT,false);
                line.setBackgroundColor(PANEL);
                line.setPadding(dp(20),dp(12),dp(20),dp(12));
                return line;
            }
        };
        chatsDialog=new AlertDialog.Builder(this).setTitle((running?"进行中 · ":"历史对话 · ")+rows.length)
            .setAdapter(adapter,(d,pos)->{
                if(aiPage!=null && aiId.equals(id)) browse(running?"aiFollow":"aiRead",list.optJSONObject(pos).optString("id"));
            }).setNegativeButton("取消",null).show();
    }

    private void operateCodex() {
        String id=aiId, tid=conversation;
        new AlertDialog.Builder(this).setTitle("操作电脑上的 Codex")
            .setMessage("将打开这段对话，显示电脑主屏并开启远程控制。请核对对话后，在 Codex 中补充指令、处理确认或停止任务。")
            .setNegativeButton("取消",null).setNeutralButton("仅看桌面",(d,w)->{if(aiPage!=null) backToDesktop();})
            .setPositiveButton("开启控制",(d,w)->{
                if(aiPage!=null && id.equals(aiId) && tid.equals(conversation))
                    send("op","aiOperate","id",aiId,"project",selectedProject,"conversation",tid);
            }).show();
    }

    private void pickProject(JSONArray choices) {
        String[] labels=new String[choices.length()];
        int checked=-1;
        for(int i=0;i<labels.length;i++) {
            JSONObject item=choices.optJSONObject(i);
            labels[i]=projectLabel(item,item.optString("name"));
            if(selectedProject.equals(item.optString("key"))) checked=i;
        }
        String currentId=aiId;
        projectDialog=new AlertDialog.Builder(this).setTitle("切换项目")
            .setSingleChoiceItems(labels,checked,(dialog,index)->{
                dialog.dismiss();
                if(aiPage==null || !aiId.equals(currentId)) return;
                String key=choices.optJSONObject(index).optString("key");
                if(key.equals(selectedProject)) return;
                aiProject.setEnabled(false);aiStart.setEnabled(false);
                send("op","aiSelect","id",currentId,"project",key);
            }).setNegativeButton("取消",null).show();
    }

    private void updateAI(JSONObject task,String error) {
        String project=task.optString("project"), prompt=task.optString("prompt"), id=task.optString("id");
        String queued=task.optString("queued");
        if(submitted && error.isEmpty() && ((!id.equals(aiId) && prompt.equals(aiInput.getText().toString().trim()))
                || (!queued.isEmpty() && queued.equals(aiInput.getText().toString().trim()))))
            aiInput.setText("");
        aiId=id;submitted=false;
        boolean busy=task.optBoolean("busy");
        boolean pending=!queued.isEmpty(), blocked=busy || pending;
        activeTurn=task.optString("activeTurn");
        runningChats=task.optJSONArray("running");
        if(runningChats==null) runningChats=new JSONArray();
        JSONArray choices=task.optJSONArray("choices");
        boolean multiple=choices!=null && choices.length()>1;
        String key=task.optString("selected");
        conversation=task.optString("conversation");
        boolean operate=task.optBoolean("liveSync") && !conversation.isEmpty();
        operateButton.setText(operate?"操作 Codex":"看桌面");
        operateButton.setOnClickListener(v->{if(operate) operateCodex();else backToDesktop();});
        String draft=key+"/"+conversation;
        if(!draft.equals(draftKey)) {
            if(!draftKey.isEmpty()) aiDrafts.put(draftKey,aiInput.getText().toString());
            aiInput.setText(aiDrafts.get(draft));
            draftKey=draft;
            selectedProject=key;
            ((ScrollView)aiLog.getParent()).scrollTo(0,0);
        }
        if(project.isEmpty()) {
            aiDrafts.clear();
            if(projectDialog!=null) projectDialog.dismiss();
            if(chatsDialog!=null) chatsDialog.dismiss();
        }
        aiProject.setText(project.isEmpty()?"尚未授权项目":projectLabel(task,project)+(multiple?"    ▾":""));
        aiProject.setEnabled(multiple && !blocked);
        aiProject.setOnClickListener(multiple?v->pickProject(choices):null);
        boolean history=task.optBoolean("chatAllowed"), older=task.optBoolean("older");
        chatTools.setVisibility(history || runningChats.length()>0?View.VISIBLE:View.GONE);
        liveButton.setVisibility(runningChats.length()>0?View.VISIBLE:View.GONE);
        liveButton.setText("进行中 "+runningChats.length());
        liveButton.setEnabled(!blocked);
        historyButton.setVisibility(history?View.VISIBLE:View.GONE);
        newButton.setVisibility(history?View.VISIBLE:View.GONE);
        historyButton.setText("历史对话");
        for(Button b:new Button[]{historyButton,newButton,earlierButton,latestButton}) b.setEnabled(!blocked);
        earlierButton.setVisibility(task.optBoolean("earlier")?View.VISIBLE:View.GONE);
        latestButton.setVisibility(older?View.VISIBLE:View.GONE);
        String title=task.optString("title");
        String stateText=older?"浏览早期消息，回到最新后可继续":task.optString("status");
        if(pending) stateText="待发送 · "+queued+"\n"+stateText;
        if(task.optBoolean("syncError")) stateText="实时同步中断，重试中 · "+stateText;
        if(!title.isEmpty()) stateText+="  ·  "+title;
        if(!history && task.has("chatAllowed") && !project.isEmpty()) stateText+="  ·  历史对话需在电脑端开启";
        aiState.setText(project.isEmpty()?(choices==null?"请在电脑上开启 Codex 任务。":
            "请先断开连接，在电脑端「Codex 项目」中添加项目。"):stateText);
        if(!error.isEmpty()) note(error);
        String log=task.optString("past");
        if(!prompt.isEmpty()) log+=(log.isEmpty()?"":"\n\n")+"你\n"+prompt+"\n\nCodex\n"+task.optString("output");
        if(!log.contentEquals(aiLog.getText())) {
            ScrollView scroll=(ScrollView)aiLog.getParent();
            boolean follow=activeTurn.isEmpty() || aiLog.getHeight()-scroll.getScrollY()<=scroll.getHeight()+dp(48);
            SpannableString rich=new SpannableString(log);
            java.util.regex.Matcher m=java.util.regex.Pattern.compile("(?m)^(你|Codex)$").matcher(log);
            while(m.find()) {
                rich.setSpan(new android.text.style.StyleSpan(Typeface.BOLD),m.start(),m.end(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                rich.setSpan(new android.text.style.ForegroundColorSpan(MINT),m.start(),m.end(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
            aiLog.setText(rich);
            if(follow || older) scroll.post(()->scroll.scrollTo(0,older?0:scroll.getChildAt(0).getHeight()));
        }
        aiInput.setHint(!activeTurn.isEmpty()?"本轮正常完成后继续，最多等待 30 分钟":conversation.isEmpty()?"输入新任务":"继续这段对话…");
        aiInput.setEnabled(!older);
        aiStart.setText(!activeTurn.isEmpty()?"完成后发送":conversation.isEmpty()?"发送任务":"继续发送");
        aiStart.setEnabled(!project.isEmpty() && !blocked && !older);
        aiStop.setText(pending?"撤回":!activeTurn.isEmpty()?"操作":"停止");
        aiStop.setEnabled(blocked || !activeTurn.isEmpty());
        aiStop.setOnClickListener(v->{
            if(!pending && !activeTurn.isEmpty()) operateCodex();
            else send("op","aiStop","id",aiId);
        });
        aiStart.setAlpha(aiStart.isEnabled()?1f:.45f);
        aiStop.setAlpha(aiStop.isEnabled()?1f:.45f);
    }

    private void clearAI() {
        if(aiPage==null) return;
        if(projectDialog!=null) projectDialog.dismiss();
        if(chatsDialog!=null) chatsDialog.dismiss();
        chatsDialog=null;chatTools=null;conversation=draftKey="";
        activeTurn="";runningChats=new JSONArray();liveButton=operateButton=null;
        historyButton=newButton=earlierButton=latestButton=null;
        projectDialog=null;aiProject=null;selectedProject="";aiDrafts.clear();
        ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(root.getWindowToken(),0);
        root.removeView(aiPage);
        root.getChildAt(0).setVisibility(View.VISIBLE);
        aiPage=null;aiState=aiLog=null;aiInput=null;aiStart=aiStop=null;aiId="";submitted=false;
    }
    private void backToDesktop(){
        prefs.edit().putBoolean("lastAI",false).apply();
        clearAI();
        send("op","aiClose");
    }

    private void control(boolean value) {
        screen.cancel(); screen.enabled=value; screen.drag=false;
        style(drag,false); drag.setSelected(false); tools.setVisibility(value?View.VISIBLE:View.GONE);
        toggle.setText(value?"停止控制":"开启控制");
        send("op","control","value",value);
        if(value) note("双指滚动，轻触停下。放大后三指平移");
        else if(typing!=null) typing.dismiss();
    }
    private void text() {
        EditText input=new EditText(this);
        input.setSingleLine(); input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(500)});
        input.setHint("请先点选电脑上的输入位置");
        typing=new AlertDialog.Builder(this).setTitle("输入文字").setView(input)
            .setNegativeButton("取消",null).setPositiveButton("发送",(d,w)->{
                if(live && screen.enabled && input.length()>0) send("op","text","text",input.getText().toString());
            }).create();
        typing.show(); input.requestFocus();
        typing.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
    }

    @Override public void onBackPressed() {
        if(aiPage!=null) backToDesktop();
        else if(session!=null) leave(""); else super.onBackPressed();
    }
    @Override protected void onStop() {
        super.onStop(); background=true;
        if(live) {control(false);send("op","pause","value",true);screen.setFrame(null);}
    }
    @Override protected void onStart() {
        super.onStart(); background=false;
        if(live) send("op","pause","value",false);
    }
    @Override protected void onDestroy() {
        super.onDestroy();
        if(session!=null) session.cancel();
        session=null; handler.removeCallbacksAndMessages(null);
        client.dispatcher().executorService().shutdown();
    }
}
