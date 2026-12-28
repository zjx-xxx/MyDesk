"""Test the opt-in endpoint over loopback with a disposable identity and synthetic frames."""
import asyncio
import hashlib
import json
from pathlib import Path
import ssl
import tempfile
from unittest.mock import patch
import websockets
import win32crypt
from cryptography import x509
from cryptography.hazmat.primitives import serialization
import private_link as net
import server


async def verify(folder):
    route=("Mock private adapter","10.0.2.2")
    assert not any(net.private(ip) for ip in ("127.0.0.1","0.0.0.0","::","8.8.8.8","172.32.0.1"))
    assert all(net.private(ip) for ip in ("10.0.2.2","172.31.4.5","192.168.3.2"))
    assert not net.selected(folder/"connection.json")
    net.select(folder/"connection.json",route)
    with patch.object(net,"interfaces",return_value=[]):
        try:
            net.selected(folder/"connection.json")
            raise AssertionError("missing interface accepted")
        except ValueError:
            pass
    with patch.object(net,"interfaces",return_value=[route]):
        link=net.Link(net.selected(folder/"connection.json"),folder)
        assert link.pin==net.Link(route,folder).pin
    access=server.Access(folder/"private.dpapi")
    desk=server.Desk(link.host,route[0],access,link)
    raw=win32crypt.CryptUnprotectData((folder/"private-tls.dpapi").read_bytes(),None,None,None,1)[1]
    cert=x509.load_pem_x509_certificate(raw)
    client=ssl.create_default_context(cadata=cert.public_bytes(serialization.Encoding.PEM).decode())
    with patch.object(server,"tailscale",side_effect=AssertionError("unexpected Tailscale call")), \
         patch.object(net,"interfaces",return_value=[route]),patch.object(net,"PORT",0), \
         patch.object(server.Camera,"frame",return_value=b"\xff\xd8test"), \
         patch.object(server,"websockets",wraps=websockets) as module:
        ready=asyncio.Event()
        def listen(fn,host,port,**kwargs):
            assert host==route[1] and kwargs["ssl"] is link.context
            nonlocal serving
            serving=websockets.serve(fn,"127.0.0.1",0,**kwargs)
            return serving
        serving=None
        module.serve.side_effect=listen
        task=asyncio.create_task(desk.run(ready.set))
        try:
            await asyncio.wait_for(ready.wait(),4)
            port=serving.server.sockets[0].getsockname()[1]
            def connect(path="/session",origin=desk.url):
                return websockets.connect("wss://"+desk.host+path,host="127.0.0.1",port=port,
                    proxy=None,origin=origin,ssl=client,open_timeout=4)
            async def refused(**kwargs):
                try:
                    async with connect(**kwargs):
                        raise AssertionError("unexpected client accepted")
                except websockets.InvalidStatus:
                    pass
            await refused()
            with patch.object(net,"private",return_value=True):
                await refused(origin="https://example.org")
                await refused(path="/")
                async with connect() as ws:
                    await ws.send('{"secret":"bad"}')
                    await ws.wait_closed()
                    assert ws.close_code==4001
                pair=access.reveal()
                async with connect() as ws:
                    tls=ws.transport.get_extra_info("ssl_object")
                    assert hashlib.sha256(tls.getpeercert(True)).hexdigest()==link.pin
                    await ws.send(json.dumps(dict(secret=pair,remember=True)))
                    ok=json.loads(await ws.recv())
                    assert ok["ok"] and ok["token"]
                    assert await ws.recv()==b"\xff\xd8test"
                    async with connect("/phone") as mobile:
                        await mobile.send(json.dumps(dict(ticket=ok["share"])))
                        assert json.loads(await mobile.recv())["ok"]
                        await mobile.send(b"\0\0\0\1\xff\xd8test")
                        assert json.loads(await mobile.recv())["ack"]
                assert access.authenticate(dict(secret=pair)) is None
                assert access.authenticate(dict(secret=ok["token"]))==""
        finally:
            desk.stop=True
            await task
    print("Private TLS, saved adapter, origin, wrong key, QR, desktop and reverse sharing OK")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(verify(Path(tmp)))
