"""Run with the normal panel closed. No keyboard or mouse input is sent."""
import asyncio
import json
from pathlib import Path
import tempfile
import urllib.request
from urllib.error import HTTPError
import websockets
from server import Access, Desk, identity


async def check(d, access):
    def page():
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(d.url + '/', timeout=5) as r:
            assert r.status == 200 and b'app.js' in r.read()
        try:
            op.open(d.url + '/server.py', timeout=5)
        except HTTPError as error:
            assert error.code == 404
        else:
            raise AssertionError()
    await asyncio.to_thread(page)
    uri = "wss://" + d.host + "/session"
    def connect(origin=d.url):
        return websockets.connect(uri, origin=origin, proxy=None, open_timeout=5, max_size=5000000)
    try:
        async with connect("https://example.org"):
            raise AssertionError("foreign origin accepted")
    except websockets.InvalidStatus:
        pass
    async with connect() as ws:
        await ws.send('{"secret":"invalid"}')
        await ws.wait_closed()
        assert ws.close_code == 4001
    pair = access.reveal()
    async with connect() as ws:
        await ws.send(json.dumps(dict(secret=pair, remember=True)))
        login = json.loads(await ws.recv())
        token = login["token"]
        assert token and not access.showing
        for i in range(3):
            msg = await ws.recv()
            assert isinstance(msg, bytes) and msg[:2] == b'\xff\xd8'
            await ws.send('{"op":"ack"}')
        print("HTTPS, origin, authentication and 3 JPEGs OK", flush=True)
        def phone():
            return websockets.connect("wss://"+d.host+"/phone", origin=d.url, proxy=None)
        async with phone() as denied:
            await denied.send('{"secret":"wrong"}')
            await denied.wait_closed()
            assert denied.close_code == 4001
        async with phone() as mobile:
            await mobile.send(json.dumps(dict(ticket=login["share"], gestures=True)))
            assert json.loads(await mobile.recv())["ok"]
            await mobile.send((3).to_bytes(4,"big")+msg)
            assert json.loads(await mobile.recv())["ack"]
            assert d.phone_frame == (3,msg) and d.viewer is not None
            d.phone_command(3,op="back")
            assert json.loads(await mobile.recv()) == {"epoch":3,"op":"back"}
            await mobile.send("view-only")
            await asyncio.sleep(.15)
            assert not d.phone_gestures
            d.phone_command(3,op="home")
            await mobile.send((4).to_bytes(4,"big")+msg)
            assert json.loads(await mobile.recv()) == {"ack":True}
            d.drop_phone()
            await mobile.wait_closed()
            assert d.viewer is not None and d.phone_frame is None
        async with connect() as second:
            await second.send(json.dumps(dict(secret=token)))
            await second.wait_closed()
            assert second.close_code == 4009
        await ws.send('{"op":"control","value":true}')
        await asyncio.sleep(.1)
        assert d.control
        d.disconnect()
        await ws.wait_closed()
    async with phone() as stale:
        await stale.send(json.dumps(dict(ticket=login["share"])))
        await stale.wait_closed()
        assert stale.close_code == 4001
    print("Bidirectional, gesture revocation, stale ticket rejection OK",flush=True)
    assert access.authenticate(dict(secret=pair)) is None
    assert Access(access.path).authenticate(dict(secret=token)) == ""
    access.reset()
    assert access.authenticate(dict(secret=token)) is None
    print("Exclusive session, control toggle, disconnect, DPAPI and revocation OK",flush=True)


async def main():
    with tempfile.TemporaryDirectory() as folder:
        access = Access(Path(folder)/"key")
        d = Desk(*identity(), access)
        ready = asyncio.Event()
        task = asyncio.create_task(d.run(ready.set))
        try:
            await asyncio.wait([task,asyncio.create_task(ready.wait())],return_when=asyncio.FIRST_COMPLETED)
            if not task.done():
                await asyncio.wait_for(check(d, access), 25)
        finally:
            d.stop = True
            await task


if __name__ == "__main__":
    asyncio.run(main())
