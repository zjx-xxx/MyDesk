"""Offline release checks. The installer test swaps data files in a temporary directory."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
import updates


def swap_test(change):
    with tempfile.TemporaryDirectory(prefix="MyDesk 测试 ") as tmp:
        target=Path(tmp)/"test.exe"
        package=Path(tmp)/"test.download"
        target.write_bytes(b"old")
        package.write_bytes(b"new")
        digest=hashlib.sha256(package.read_bytes()).hexdigest()
        with patch.object(sys,"executable",str(target)),patch.object(sys,"frozen",True,create=True), \
                patch.object(subprocess,"Popen") as mock:
            updates.install(package,digest)
        args=mock.call_args.args[0]
        opts=mock.call_args.kwargs
        opts["env"]["DESK_PID"]="9999999"
        if change:
            Path(opts["env"]["DESK_NEXT"]).write_bytes(b"modified")
        # Keep the real PowerShell integrity check and replacement. Do not launch any file.
        args[-1]="\n".join(line for line in args[-1].splitlines() if "Start-Process" not in line)
        code=subprocess.run(args,**opts,timeout=20).returncode
        assert code==int(change)
        assert target.read_bytes()==(b"old" if change else b"new")


if __name__=="__main__":
    folder=Path(".build/release")
    raw=(folder/"update.json").read_bytes()
    data=updates.verify(raw)
    for name,digest in data["sha256"].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest
    payload=json.loads(raw)
    payload["payload"]="e30="
    try:
        updates.verify(json.dumps(payload))
    except InvalidSignature:
        pass
    else:
        raise AssertionError("Modified index accepted")
    swap_test(False)
    swap_test(True)
    print("Signed index, both hashes, file replacement and tamper rejection OK")
