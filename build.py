"""Build the signed APK, then bundle the app and web client into the portable EXE."""
from pathlib import Path
import hashlib, os, secrets, shutil, subprocess, sys, tempfile, urllib.request, zipfile
import win32crypt
from server import DATA
from updates import VERSION, BUILD

os.chdir(Path(__file__).resolve().parent)
sdk = Path(os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"])/"Android/Sdk")
tools = sdk/"build-tools/35.0.0"
platform = sdk/"platforms/android-35/android.jar"
dist = Path(os.environ.get("MYDESK_OUT","dist"))
libs = Path(".build/libs")
dist.mkdir(exist_ok=True, parents=True)
libs.mkdir(parents=True,exist_ok=True)
run = lambda *args: subprocess.run([str(a) for a in args], check=True)

def android():
    jars=[]
    for dep in Path("android/deps.txt").read_text().splitlines():
        digest, remote = dep.split()
        jar = libs / Path(remote).name
        if not jar.exists():
            urllib.request.urlretrieve("https://repo.maven.apache.org/maven2/"+remote,jar)
        assert hashlib.sha256(jar.read_bytes()).hexdigest().upper()==digest
        jars.append(jar)
    with tempfile.TemporaryDirectory(dir=".build") as tmp:
        tmp=Path(tmp)
        out = tmp/"classes"
        out.mkdir()
        run(tools/"aapt2.exe","compile","--dir","android/res","-o",tmp/"res.zip")
        run(tools/"aapt2.exe","link","-I",platform,"--manifest","android/AndroidManifest.xml",
            "--version-code",BUILD,"--version-name",VERSION,"--java",tmp,"-o",tmp/"base.apk",tmp/"res.zip")
        run("javac","-encoding","UTF-8","--release","8","-cp",os.pathsep.join(map(str,[platform,*jars])),
            "-d",out,*Path("android").glob("*.java"),tmp/"net/mywindow/desk/R.java")
        run("jar","cf",tmp/"app.jar","-C",out,".")
        run(tools/"d8.bat","--min-api","26","--release","--lib",platform,"--output",tmp,
            tmp/"app.jar",*jars)
        with zipfile.ZipFile(tmp/"base.apk","a") as apk:
            for file in tmp.glob("classes*.dex"):
                apk.write(file,file.name,zipfile.ZIP_DEFLATED)
            for jar in jars:
                with zipfile.ZipFile(jar) as z:
                    for name in z.namelist():
                        if name.endswith("publicsuffixes.gz"):
                            apk.writestr(name,z.read(name))
        run(tools/"zipalign.exe","-f","4",tmp/"base.apk",tmp/"aligned.apk")
        signing = DATA/"signing"
        signing.mkdir(parents=True,exist_ok=True)
        store = signing/"MyDesk.p12"
        protected = signing/"password.dpapi"
        if not store.exists() and not protected.exists():
            protected.write_bytes(win32crypt.CryptProtectData(secrets.token_urlsafe(32).encode(),
                                  None,None,None,None,1))
        os.environ["MYDESK_PASS"]=win32crypt.CryptUnprotectData(protected.read_bytes(),None,None,None,1)[1].decode()
        try:
            if not store.exists():
                run("keytool","-genkeypair","-keystore",store,"-storetype","PKCS12","-alias","desk",
                    "-dname","CN=MyDesk Personal","-validity","10000","-keyalg","RSA","-keysize","3072",
                    "-storepass:env","MYDESK_PASS")
            run(tools/"apksigner.bat","sign","--ks",store,"--ks-pass","env:MYDESK_PASS",
                "--v4-signing-enabled","false","--out",dist/"MyDesk.apk",tmp/"aligned.apk")
        finally:
            del os.environ["MYDESK_PASS"]
        run(tools/"apksigner.bat","verify","--verbose",dist/"MyDesk.apk")

def windows():
    args=[]
    for asset in ["index.html","app.js","ui.css","desk.ico","release-key.pem",str(dist/"MyDesk.apk")]:
        args+=["--add-data",asset+";."]
    run(sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onefile","--windowed",
        "--workpath",".build/pyi","--distpath",dist,"--name","MyDesk","--icon","desk.ico","--noupx",
        "--hidden-import","websockets.asyncio.server","--collect-submodules","mss",*args,"panel.pyw")

if __name__=="__main__":
    run(sys.executable,"make_icon.py")
    if "windows" not in sys.argv: android()
    if "android" not in sys.argv: windows()
