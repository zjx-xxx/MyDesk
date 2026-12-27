"""Windows smoke test with a disposable profile. Stop the normal service before use."""
import asyncio
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import websockets
import win32con as wc
import win32gui as gui
from PIL import Image

import desk_tray as tray
from server import Access, identity, tailscale, PORT


def wait_for(predicate, timeout=12):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        result=predicate()
        if result:
            return result
        time.sleep(.1)
    raise TimeoutError(str(predicate))


def tray_window():
    return gui.FindWindow(tray.CLASS, None)


def panel_window():
    return gui.FindWindow("TkTopLevel","小窗 · 远程桌面服务")


def phone_visible():
    window=gui.FindWindow("TkTopLevel","小窗  ·  手机屏幕")
    return bool(window and gui.IsWindowVisible(window))


def sharing():
    return any(str(PORT) in config.get("TCP", {})
               for config in tailscale("serve","status").get("Foreground",{}).values())


async def test():
    exe=Path(sys.argv[1] if len(sys.argv)>1 else "dist/MyDesk.exe").resolve()
    host=identity()[0]
    if sharing() or tray_window() or panel_window():
        raise SystemExit("Stop the normal service before running the tray test.")
    with tempfile.TemporaryDirectory() as tmp:
        access=Access(Path(tmp)/"MyDesk/access.dpapi")
        env=dict(os.environ,LOCALAPPDATA=tmp)
        process=subprocess.Popen([exe],env=env)
        try:
            icon=wait_for(tray_window)
            wait_for(sharing)
            hwnd=wait_for(lambda:panel_window() if gui.IsWindowVisible(panel_window()) else 0)
            async with websockets.connect("wss://"+host+"/session",origin="https://"+host,
                                          proxy=None,max_size=5000000) as ws:
                await ws.send(json.dumps({"secret":access.keys["master"]}))
                assert json.loads(await ws.recv())["ok"]
                assert (await ws.recv()).startswith(b"\xff\xd8")
                gui.PostMessage(hwnd,wc.WM_CLOSE,0,0)
                wait_for(lambda:not gui.IsWindowVisible(hwnd))
                for _ in range(3):
                    await ws.send('{"op":"ack"}')
                    assert (await asyncio.wait_for(ws.recv(),4)).startswith(b"\xff\xd8")
                print("Window withdrawn and JPEG streaming active",flush=True)
                gui.PostMessage(icon,tray.ICON_EVENT,1,wc.WM_LBUTTONUP)
                wait_for(lambda:gui.IsWindowVisible(hwnd))
                gui.PostMessage(hwnd,wc.WM_CLOSE,0,0)
                wait_for(lambda:not gui.IsWindowVisible(hwnd))
                subprocess.run([exe],env=env,timeout=12,check=True)
                wait_for(lambda:gui.IsWindowVisible(hwnd))
                assert tray_window()==icon and panel_window()==hwnd
                gui.PostMessage(icon,wc.WM_COMMAND,tray.DISCONNECT,0)
                await asyncio.wait_for(ws.wait_closed(),5)
                assert ws.close_code==4003
                print("Tray click, single instance restore and disconnect OK",flush=True)
            assert sharing()
        finally:
            if tray_window():
                gui.PostMessage(tray_window(),wc.WM_COMMAND,tray.QUIT,0)
            assert process.wait(timeout=10)==0
        wait_for(lambda:not sharing())
        assert not tray_window() and not panel_window()
        print("Clean shutdown OK")
        process=subprocess.Popen([exe,"--tray"],env=env)
        try:
            icon=wait_for(tray_window)
            wait_for(sharing)
            assert not gui.IsWindowVisible(panel_window())
            async with websockets.connect("wss://"+host+"/phone",origin="https://"+host,
                                          proxy=None) as ws:
                await ws.send(json.dumps({"secret":access.keys["master"],"gestures":False}))
                assert json.loads(await ws.recv())["ok"]
                data=io.BytesIO()
                Image.new("RGB",(160,320),"#163142").save(data,"JPEG")
                packet=(1).to_bytes(4,"big")+data.getvalue()
                await ws.send(packet)
                assert json.loads(await ws.recv())["ack"]
                time.sleep(.3)
                assert not phone_visible()
                assert tray.restore_existing()
                wait_for(phone_visible)
                gui.PostMessage(panel_window(),wc.WM_CLOSE,0,0)
                wait_for(lambda:not phone_visible())
                await ws.send(packet)
                assert json.loads(await ws.recv())["ack"]
                print("Tray startup, incoming phone stream, restore and hide OK")
        finally:
            if tray_window():
                gui.PostMessage(tray_window(),wc.WM_COMMAND,tray.QUIT,0)
            assert process.wait(timeout=10)==0
        wait_for(lambda:not sharing())


if __name__=="__main__":
    asyncio.run(test())
