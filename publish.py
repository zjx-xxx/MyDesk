"""Build and sign on the owner's Windows PC. No signing secret is sent to Actions."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import win32crypt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from updates import BUILD, VERSION, REPO, PUBLIC, verify

ROOT = Path(__file__).resolve().parent
OUT = ROOT/".build"/"release"
FILES = ("MyDesk.apk","MyDesk.exe")
ASSETS = FILES+("SHA256SUMS.txt","update.json")


def sign():
    folder = Path(os.environ["LOCALAPPDATA"])/"MyDesk"/"signing"
    password = win32crypt.CryptUnprotectData((folder/"password.dpapi").read_bytes(),None,None,None,1)[1]
    key, cert, _ = load_key_and_certificates((folder/"MyDesk.p12").read_bytes(),password)
    if cert.public_key().public_numbers()!=serialization.load_pem_public_key(PUBLIC.read_bytes()).public_numbers():
        raise RuntimeError("Release key mismatch")
    digests={name:hashlib.sha256((OUT/name).read_bytes()).hexdigest() for name in FILES}
    message=json.dumps(dict(project=REPO,version=VERSION,build=BUILD,sha256=digests),
                       sort_keys=True,separators=(",",":")).encode()
    signature=key.sign(message,padding.PKCS1v15(),hashes.SHA256())
    envelope=json.dumps({"payload":base64.b64encode(message).decode(),
                         "signature":base64.b64encode(signature).decode()}).encode()
    verify(envelope)
    (OUT/"update.json").write_bytes(envelope)
    (OUT/"SHA256SUMS.txt").write_bytes("".join(f"{digest}  {name}\n" for name,digest in digests.items()).encode())


def git(*args,env=None):
    return subprocess.check_output(["git",*args],cwd=ROOT,env=env).decode().strip()


def publish():
    tag="v"+VERSION
    if git("remote","get-url","origin") not in (f"git@github.com:{REPO}.git",f"https://github.com/{REPO}.git"):
        raise RuntimeError("Unexpected remote")
    if git("status","--porcelain") or git("branch","--show-current")!="main":
        raise RuntimeError("Commit all changes to main first")
    if git("ls-remote","origin","refs/tags/"+tag,"refs/heads/publish/"+tag):
        raise RuntimeError("Release already exists")
    info=verify((OUT/"update.json").read_bytes())
    if info["version"]!=VERSION or info["build"]!=BUILD:
        raise RuntimeError("Build version mismatch")
    for name in FILES:
        if hashlib.sha256((OUT/name).read_bytes()).hexdigest()!=info["sha256"][name]:
            raise RuntimeError("Artifact hash mismatch")
    source=git("rev-parse","HEAD")
    git("push","origin","HEAD:refs/heads/main")
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        env=dict(os.environ,GIT_INDEX_FILE=str(Path(tmp)/"index"))
        git("read-tree",source,env=env)
        for name in ASSETS:
            obj=git("hash-object","-w","--no-filters",str(OUT/name))
            git("update-index","--add","--cacheinfo","100644",obj,"release/"+name,env=env)
        tree=git("write-tree",env=env)
        commit=git("commit-tree",tree,"-p",source,"-m","Stage signed release "+tag)
    git("push","--atomic","origin",source+":refs/tags/"+tag,commit+":refs/heads/publish/"+tag)
    print(f"https://github.com/{REPO}/actions")


if __name__=="__main__":
    os.chdir(ROOT)
    parser=argparse.ArgumentParser()
    parser.add_argument("--push",action="store_true",help="Publish signed packages using GitHub Actions")
    parser.add_argument("--prepared",action="store_true",help="Use already signed and inspected packages")
    parser.add_argument("--built",action="store_true",help="Sign existing packages in .build/release")
    args=parser.parse_args()
    if not args.prepared:
        if not args.built:
            subprocess.run([sys.executable,"build.py"],env=dict(os.environ,MYDESK_OUT=str(OUT)),check=True)
        sign()
    if args.push:
        publish()
