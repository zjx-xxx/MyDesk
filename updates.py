"""Verify the signed release index before downloading a newer desktop package."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

VERSION = "2.6.0"
BUILD = 27
REPO = "zjx-xxx/MyDesk"
BASE = f"https://github.com/{REPO}/releases"
PUBLIC = Path(__file__).with_name("release-key.pem")


def verify(raw):
    envelope = json.loads(raw)
    message = base64.b64decode(envelope["payload"], validate=True)
    signature = base64.b64decode(envelope["signature"], validate=True)
    key = serialization.load_pem_public_key(PUBLIC.read_bytes())
    key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
    data = json.loads(message)
    if (data["project"] != REPO or type(data["build"]) is not int or
            not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", data["version"])):
        raise ValueError("Bad release index")
    return data


def fetch(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "MyDesk/"+VERSION,
                                              "Cache-Control":"no-cache"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                if not r.url.startswith("https://") or r.status != 200:
                    raise ValueError("Invalid download")
                body = r.read(limit+1)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1+attempt)
    if not body or len(body)>limit:
        raise ValueError("Invalid size")
    return body


def check():
    info = verify(fetch(BASE+"/latest/download/update.json", 16384))
    if info["build"] <= BUILD:
        return None
    name = "MyDesk.exe"
    digest = info["sha256"][name]
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Missing digest")
    folder = Path(os.environ["LOCALAPPDATA"])/"MyDesk"/"updates"
    folder.mkdir(exist_ok=True, parents=True)
    package = folder/(digest+".exe")
    if not package.exists() or hashlib.sha256(package.read_bytes()).hexdigest() != digest:
        body = fetch(BASE+"/download/v"+info["version"]+"/"+name, 100*1024*1024)
        if hashlib.sha256(body).hexdigest() != digest:
            raise ValueError("Update hash mismatch")
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            f.write(body)
        os.replace(f.name, package)
    return info["version"], package, digest


def install(package, digest):
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Update requires a packaged executable")
    if hashlib.sha256(package.read_bytes()).hexdigest()!=digest:
        raise ValueError("Update hash mismatch")
    target = Path(sys.executable)
    # The staged executable and backup are on the same volume as the original.
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix="MyDesk-",suffix=".new",delete=False) as f:
        f.write(package.read_bytes())
    env = dict(os.environ, DESK_NEXT=f.name, DESK_EXE=str(target), DESK_EXPECT=digest,
               DESK_PID=str(os.getpid()), PYINSTALLER_RESET_ENVIRONMENT="1")
    script = r"""
$ErrorActionPreference = 'Stop'
$old = $env:DESK_EXE
$next = $env:DESK_NEXT
$backup = $next + '.bak'
$process = Get-Process -Id $env:DESK_PID -ErrorAction SilentlyContinue
if ($process -and !$process.WaitForExit(30000)) {exit 1}
try {
  $sha = [System.Security.Cryptography.SHA256]::Create()
  try {
    $hash = [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($next))).Replace('-','')
  } finally { $sha.Dispose() }
  if ($hash -ne $env:DESK_EXPECT) {throw 'Invalid package'}
  for ($n=0; $n -lt 50; $n++) {
    try {[IO.File]::Replace($next,$old,$backup); break}
    catch [IO.IOException] {Start-Sleep -Milliseconds 200}
  }
  if (![IO.File]::Exists($backup)) {throw 'File is busy'}
  Start-Process -FilePath $old -WorkingDirectory ([IO.Path]::GetDirectoryName($old)) -WindowStyle Hidden
} catch {
  if ([IO.File]::Exists($backup)) {[IO.File]::Replace($backup,$old,$next+'.failed')}
  Start-Process -FilePath $old -WorkingDirectory ([IO.Path]::GetDirectoryName($old)) -WindowStyle Hidden
  exit 1
}
[IO.File]::Delete($backup)
"""
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.Popen([ps,"-NoProfile","-NonInteractive","-Command",script],env=env,
                     creationflags=subprocess.CREATE_NO_WINDOW, cwd=target.parent)
