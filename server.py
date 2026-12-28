"""Authenticated desktop sessions over Tailscale Serve or a selected private interface."""
import asyncio
from base64 import b32encode
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

import websockets
import win32api
import win32con
import win32crypt
import win32job
import pywintypes
import codex_history
import codex_live
import private_link
from desktop import Camera, Controls
from codex_tasks import CodexTasks, find_codex

PORT = 9443
TS = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "MyDesk"
KEYFILE = DATA / "access.dpapi"
APK = ROOT / "MyDesk.apk"
if not APK.exists():
    APK = ROOT / "dist" / "MyDesk.apk"
NO_WINDOW = subprocess.CREATE_NO_WINDOW


def tailscale(*args):
    return json.loads(subprocess.check_output(
        [TS, *args, "--json"], timeout=6, creationflags=NO_WINDOW))


def proxy_job(proxy):
    # Windows also tears down this foreground Serve session on a panel crash.
    job = win32job.CreateJobObject(None, "MyDesk-" + secrets.token_hex(16))
    kind = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, kind)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, kind, limits)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                                  False, proxy.pid)
    win32job.AssignProcessToJobObject(job, handle)
    return job


def identity():
    status = tailscale("status")
    if status.get("BackendState") != "Running":
        raise RuntimeError("请先连接 Tailscale")
    node = status["Self"]
    host = node["DNSName"].rstrip(".") + f":{PORT}"
    user = status["User"][str(node["UserID"])]["LoginName"]
    if not user or not host.endswith(f".ts.net:{PORT}"):
        raise RuntimeError("未找到 Tailscale 账号或域名")
    return host, user


class Access:
    def __init__(self, path=KEYFILE):
        self.path = path
        self.pair = ""
        self.expiry = 0
        self.showing = False
        if path.exists():
            self.keys = json.loads(win32crypt.CryptUnprotectData(
                path.read_bytes(), None, None, None, 1)[1])
        else:
            self.reset()

    def save(self, keys):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".new")
        tmp.write_bytes(win32crypt.CryptProtectData(
            json.dumps(keys).encode(), None, None, None, None, 1))
        tmp.replace(self.path)
        self.keys = keys

    def reset(self):
        self.save({"master": b32encode(secrets.token_bytes(15)).decode(), "devices": {}})
        self.hide()

    def hide(self):
        self.pair = ""
        self.showing = False

    def reveal(self):
        self.pair = secrets.token_urlsafe(24)
        self.expiry = time.monotonic() + 120
        self.showing = True
        return self.pair

    def authenticate(self, data):
        supplied = data.get("secret", "")
        if not isinstance(supplied, str) or not supplied.isascii() or not supplied:
            return None
        device = self.keys["devices"].get(supplied, 0) > time.time()
        master = secrets.compare_digest(supplied.upper().replace(" ", "").replace("-", ""),
                                        self.keys["master"])
        paired = time.monotonic() < self.expiry and secrets.compare_digest(supplied, self.pair)
        if not (device or master or paired):
            return None
        self.hide()
        if device or data.get("remember") is not True:
            return ""
        token = secrets.token_urlsafe(32)
        now = time.time()
        devices = {k: v for k, v in self.keys["devices"].items() if v > now}
        if len(devices) >= 20:
            del devices[min(devices, key=devices.get)]
        devices[token] = now + 30 * 86400
        self.save(dict(self.keys, devices=devices))
        return token


class Desk:
    def __init__(self, host, owner, access, link=None):
        self.host, self.owner, self.access = host, owner, access
        self.link = link
        self.url = "https://" + host
        self.viewer = None
        self.ai = CodexTasks(proxy_job, access, [host, owner])
        self.ai_open = False
        self.phone = None
        self.phone_frame = None
        self.phone_gestures = False
        self.share_ticket = ""
        self.control = False
        self.peer = ""
        self.failures = deque()
        self.stop = False
        self.inputs = Controls()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.assets = {url: ((ROOT / name).read_bytes(), mime) for url, name, mime in [
            ("/", "index.html", "text/html"), ("/app.js", "app.js", "text/javascript"),
            ("/ui.css", "ui.css", "text/css")]}

    def handle_http(self, ws, request):
        h = request.headers
        if self.link:
            if (request.path in ("/session", "/phone") and
                    h.get_all("Host") == [self.host] and h.get_all("Origin") == [self.url]
                    and private_link.private(ws.remote_address[0])):
                return None
            return ws.respond(403, "Private app endpoint")
        if (h.get_all("Host") != [self.host] or
                h.get_all("Tailscale-User-Login") != [self.owner]):
            return ws.respond(403, "Access denied")
        if request.path in ("/session", "/phone") and h.get_all("Origin") == [self.url]:
            return None
        if request.path == "/MyDesk.apk" and APK.is_file():
            response = ws.respond(200, "")
            response.body = APK.read_bytes()
            for name in ("Content-Type", "Content-Length"):
                del response.headers[name]
            response.headers["Content-Type"] = "application/vnd.android.package-archive"
            response.headers["Content-Disposition"] = 'attachment; filename="MyDesk.apk"'
            response.headers["Content-Length"] = str(len(response.body))
            response.headers["Cache-Control"] = "no-store"
            return response
        if request.path not in self.assets:
            return ws.respond(404, "Not found")
        body, mime = self.assets[request.path]
        response = ws.respond(200, body.decode())
        del response.headers["Content-Type"]
        response.headers["Content-Type"] = mime + "; charset=utf-8"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; script-src 'self'; img-src blob: data:; "
            f"connect-src wss://{self.host}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        return response

    def disconnect(self, *, from_client=False):
        if not from_client:
            self.ai.cancel()
        self.ai_open = False
        ws, self.viewer = self.viewer, None
        self.share_ticket = ""
        self.control = False
        self.peer = ""
        with contextlib.suppress(OSError):
            self.inputs.release()
        if ws:
            asyncio.create_task(ws.close(4003, "Disconnected by host"))

    def drop_phone(self):
        ws, self.phone = self.phone, None
        self.phone_frame = None
        self.phone_gestures = False
        if ws:
            asyncio.create_task(ws.close(4003, "Phone sharing ended"))

    def phone_command(self, epoch, **params):
        ws = self.phone
        if ws and self.phone_gestures:
            async def send():
                if self.phone is ws:
                    with contextlib.suppress(websockets.ConnectionClosed):
                        await ws.send(json.dumps(dict(params, epoch=epoch)))
            asyncio.create_task(send())

    async def receive_phone(self, ws, data):
        if self.phone is not None:
            return await ws.close(4009, "Phone already connected")
        ticket = data.get("ticket")
        trusted = (self.share_ticket and isinstance(ticket, str) and ticket.isascii()
                   and secrets.compare_digest(ticket, self.share_ticket))
        if not trusted and self.access.authenticate({"secret": data.get("secret")}) is None:
            self.failures.append(time.monotonic())
            return await ws.close(4001, "Invalid key")
        self.phone = ws
        self.phone_gestures = data.get("gestures") is True
        try:
            await ws.send('{"ok":true}')
            async for packet in ws:
                if ws is not self.phone:
                    break
                if isinstance(packet, str) and packet == "view-only":
                    self.phone_gestures = False
                    continue
                if not isinstance(packet, bytes) or packet[4:6] != b'\xff\xd8':
                    return await ws.close(4002, "Expected JPEG")
                self.phone_frame = (int.from_bytes(packet[:4], "big"), packet[4:])
                await ws.send('{"ack":true}')
        finally:
            if self.phone is ws:
                self.drop_phone()

    async def session(self, ws):
        try:
            first = await asyncio.wait_for(ws.recv(), 10)
            if not isinstance(first, str) or len(first) > 4096:
                return
            data = json.loads(first)
            if not isinstance(data, dict):
                return
            now = time.monotonic()
            while self.failures and self.failures[0] < now - 60:
                self.failures.popleft()
            if len(self.failures) >= 8:
                return await ws.close(4008, "Try later")
            if ws.request.path == "/phone":
                return await self.receive_phone(ws, data)
            if self.viewer is not None:
                return await ws.close(4009, "Already connected")
            token = self.access.authenticate(data)
            if token is None:
                self.failures.append(now)
                return await ws.close(4001, "Invalid key")
            self.viewer = ws
            self.peer = (ws.remote_address[0] if self.link else
                         ws.request.headers.get("X-Forwarded-For", "Tailscale")[:45])
            self.share_ticket = secrets.token_urlsafe(32)
            self.ai_open = data.get("aiOnly") is True or (
                data.get("preferAI") is True and bool(self.ai.projects))
            await ws.send(json.dumps({"ok": True, "token": token, "share": self.share_ticket,
                                      "codex": True, "aiOpen": self.ai_open, "fineWheel": True}))
            # Give the local window time to hide its credentials before capture.
            await asyncio.sleep(.25)
            if self.viewer is ws:
                await self.stream(ws)
        except (websockets.ConnectionClosed, TimeoutError, ValueError, KeyError, TypeError, OverflowError):
            pass
        finally:
            if self.viewer is ws:
                self.disconnect(from_client=True)

    async def stream(self, ws):
        camera = Camera()
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        ready.set()
        quality, paused = 1, False

        async def frames():
            while self.viewer is ws:
                await ready.wait()
                ready.clear()
                if paused or self.ai_open:
                    continue
                start = time.monotonic()
                try:
                    packet = await loop.run_in_executor(self.pool, camera.frame, quality)
                except OSError:
                    self.control = False
                    with contextlib.suppress(OSError):
                        self.inputs.release()
                    await ws.send('{"locked":true}')
                    await asyncio.sleep(2)
                    ready.set()
                    continue
                if self.viewer is ws and not paused and not self.ai_open:
                    await ws.send(packet)
                await asyncio.sleep(max(0, (0.2, 0.095, 0.14)[quality] - (time.monotonic()-start)))

        async def send_ai(error=""):
            await ws.send(json.dumps(dict(ai=self.ai.snapshot(), error=error)))

        async def progress():
            revision = -1
            while self.viewer is ws:
                if self.ai_open and revision != self.ai.revision:
                    revision = self.ai.revision
                    await send_ai()
                if not self.ai_open:
                    revision = -1
                await asyncio.sleep(.25)

        async def commands():
            nonlocal quality, paused
            async for msg in ws:
                if self.viewer is not ws:
                    break
                if not isinstance(msg, str) or len(msg) > 16384:
                    break
                data = json.loads(msg)
                if not isinstance(data, dict):
                    raise ValueError()
                op = data.get("op")
                if len(msg) > 4096 and op != "aiStart":
                    break
                if op in ("aiOpen", "aiClose"):
                    self.ai_open = op == "aiOpen"
                    self.control = False
                    self.inputs.release()
                    ready.set()
                    if self.ai_open:
                        await send_ai()
                elif op == "aiOperate" and self.ai_open:
                    try:
                        self.ai.open_desktop(data)
                        await ws.send('{"operate":true}')
                    except (OSError, ValueError):
                        await send_ai("无法打开对应对话，可点「看桌面」手动打开 Codex")
                elif op in ("aiThreads", "aiRead", "aiNew", "aiEarlier", "aiLatest", "aiFollow") and self.ai_open:
                    try:
                        threads = await self.ai.browse(data)
                        if self.viewer is not ws:
                            break
                        if threads is not None:
                            await ws.send(json.dumps(dict(threads=threads, id=data["id"])))
                        else:
                            await send_ai()
                    except codex_history.HistoryError as error:
                        await send_ai(str(error))
                    except (OSError, ValueError, KeyError, TypeError, pywintypes.error):
                        await send_ai("未能读取对话，请检查电脑端 Codex CLI 后重试")
                elif op in ("aiStart", "aiStop", "aiSelect", "aiQueue") and self.ai_open:
                    await send_ai(self.ai.command(data))
                elif op == "ack":
                    ready.set()
                elif op == "quality" and data.get("value") in (0, 1, 2):
                    quality = int(data["value"])
                elif op == "pause":
                    paused = data.get("value") is True
                    self.control = False
                    self.inputs.release()
                    ready.set()
                elif op == "control":
                    self.control = not paused and not self.ai_open and data.get("value") is True
                    if not self.control:
                        self.inputs.release()
                elif self.control and not paused:
                    try:
                        self.inputs.apply(data)
                    except OSError:
                        await ws.send('{"denied":true}')

        tasks = [asyncio.create_task(fn()) for fn in (frames, commands, progress)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED, timeout=8*3600)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await loop.run_in_executor(self.pool, camera.close)

    @contextlib.asynccontextmanager
    async def transport(self):
        options = dict(origins=[self.url], process_request=self.handle_http, compression=None,
                       server_header=None, max_size=2**21, max_queue=3, close_timeout=1,
                       ping_interval=12, ping_timeout=12)
        if self.link:
            if self.link.route not in private_link.interfaces():
                raise RuntimeError("组网地址已变化，请重新选择。")
            async with websockets.serve(self.session, self.link.ip, private_link.PORT,
                                        ssl=self.link.context, ssl_handshake_timeout=8, **options):
                yield None
            return
        config = tailscale("serve", "status")
        if any(str(PORT) in c.get("TCP", {}) or c.get("AllowFunnel", {}).get(self.host)
               for c in [config, *config.get("Foreground", {}).values()]):
            raise RuntimeError("9443 端口已使用，请查看已打开的面板或 Tailscale 配置。")
        async with websockets.serve(self.session, "127.0.0.1", 0, **options) as server:
            port = server.sockets[0].getsockname()[1]
            with subprocess.Popen([TS, "serve", f"--https={PORT}", str(port)],
                                  creationflags=NO_WINDOW, stdin=subprocess.DEVNULL) as proxy:
                try:
                    job = proxy_job(proxy)
                    for attempt in range(12):
                        await asyncio.sleep(.3)
                        state = tailscale("serve", "status")
                        if any(c.get("Web", {}).get(self.host, {}).get("Handlers", {})
                               .get("/", {}).get("Proxy") == f"http://127.0.0.1:{port}"
                               and not c.get("AllowFunnel", {}).get(self.host)
                               for c in state.get("Foreground", {}).values()):
                            break
                    else:
                        raise RuntimeError("Tailscale Serve 启动失败，请检查连接后重试。")
                    yield proxy
                finally:
                    proxy.terminate()

    async def run(self, tick):
        try:
            async with self.transport() as proxy:
                monitor = asyncio.create_task(codex_live.watch(
                    self.ai, lambda:self.ai_open or self.ai.monitor_open, find_codex))
                check_at = time.monotonic()+4
                try:
                    while not self.stop:
                        if self.ai.pending and time.monotonic() >= self.ai.pending["until"]:
                            self.ai.cancel()
                        if proxy and proxy.poll() is not None:
                            raise RuntimeError("Tailscale 连接已终止，请重启服务。")
                        if self.link and time.monotonic() >= check_at:
                            if self.link.route not in await asyncio.to_thread(private_link.interfaces):
                                raise RuntimeError("所选网卡已断开或地址已变化，请重新连接组网。")
                            check_at = time.monotonic()+4
                        if self.inputs.dragging and time.monotonic() - self.inputs.last_move > 6:
                            with contextlib.suppress(OSError):
                                self.inputs.release()
                        tick()
                        await asyncio.sleep(.016)
                finally:
                    self.disconnect()
                    monitor.cancel()
                    await asyncio.gather(monitor, return_exceptions=True)
                    self.ai.disable()
                    if self.ai.worker:
                        await self.ai.worker
                    self.drop_phone()
        finally:
            self.pool.shutdown()
