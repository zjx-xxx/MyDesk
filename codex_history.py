"""Read-only project and conversation queries over a private Codex stdio connection."""
import asyncio
import contextlib
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess

ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
SOURCES = ["cli", "vscode", "appServer", "exec"]


class HistoryError(ValueError):
    pass


@contextlib.asynccontextmanager
async def reader(exe, attach_job, lifetime=25):
    async with asyncio.timeout(lifetime):
        proc = await asyncio.create_subprocess_exec(
            str(exe), "app-server", "--stdio", cwd=Path.home(),
            creationflags=subprocess.CREATE_NO_WINDOW, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=32*1024*1024)
        job = None
        try:
            job = attach_job(proc)
            serial = 0

            async def call(method, **params):
                nonlocal serial
                serial += 1
                wire = json.dumps(dict(id=serial, method=method, params=params))
                proc.stdin.write(wire.encode()+b"\n")
                await proc.stdin.drain()
                while raw := await proc.stdout.readline():
                    msg = json.loads(raw)
                    if msg.get("id") == serial and "method" not in msg:
                        if "error" in msg:
                            raise HistoryError("Codex 无法读取记录，请刷新或更新电脑上的 Codex CLI")
                        return msg["result"]
                raise HistoryError("Codex 已退出，请检查本机 CLI")

            await call("initialize", clientInfo=dict(name="mydesk", version="2.5"),
                       capabilities=dict(experimentalApi=True))
            proc.stdin.write(b'{"method":"initialized"}\n')
            yield call
        finally:
            if job:
                job.Close()
            if proc.returncode is None:
                with contextlib.suppress(OSError):
                    proc.kill()
                with contextlib.suppress(OSError, TimeoutError):
                    await asyncio.wait_for(proc.communicate(), 3)


async def pages(call, method, **params):
    cursor = None
    while True:
        result = await call(method, cursor=cursor, limit=100, **params)
        for row in result["data"]:
            yield row
        next_cursor = result.get("nextCursor")
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor


def filters():
    return dict(currentAccountOnly=True, archived=False, modelProviders=[],
                useStateDbOnly=True, sourceKinds=SOURCES, sortKey="updated_at")


def local_folder(value):
    p = Path(value)
    return p.is_absolute() and p != p.parent and not p.drive.startswith("\\\\")


async def discover(exe, attach_job):
    roots = {}
    async with reader(exe, attach_job) as call:
        with contextlib.suppress(HistoryError):
            async for item in pages(call, "project/list"):
                for root in item["roots"]:
                    if local_folder(root["path"]):
                        roots[Path(root["path"])] = item.get("name") or ""
        counts = {}
        async for thread in pages(call, "thread/list", **filters()):
            if local_folder(thread["cwd"]) and not thread.get("parentThreadId"):
                path = Path(thread["cwd"])
                counts[path] = counts.get(path, 0)+1
                roots.setdefault(path, "")
    projects = []
    for p, name in roots.items():
        with contextlib.suppress(OSError, RuntimeError):
            if p.is_dir() and p.resolve(strict=True) == p:
                projects.append((p, name or p.name, counts.get(p, 0)))
    return projects


def visible(thread, folder):
    return (Path(thread["cwd"]) == folder and ID.fullmatch(thread["id"])
            and not thread.get("ephemeral") and not thread.get("parentThreadId"))


def summary(thread):
    title = " ".join((thread.get("name") or thread.get("preview") or "未命名对话").split())
    return dict(id=thread["id"], title=title[:96],
                date=datetime.fromtimestamp(thread["updatedAt"]).strftime("%Y-%m-%d %H:%M"))


async def conversations(call, folder):
    return [summary(t) async for t in pages(call, "thread/list", cwd=str(folder), **filters())
            if visible(t, folder)]


async def verify(call, folder, tid, *, reading=False):
    if isinstance(tid, str) and ID.fullmatch(tid):
        result = await call("thread/list", cwd=str(folder), includedThreadIds=[tid], **filters())
        for item in result["data"]:
            if item["id"] == tid and visible(item, folder):
                if not reading and item.get("status", {}).get("type") == "active":
                    raise HistoryError("该对话正在运行，请稍后再试")
                return summary(item)
    raise HistoryError("该对话不在当前项目中，或已归档，请刷新列表")


def messages(turns):
    rows = []
    for turn in reversed(turns):
        for item in turn["items"]:
            if item["type"] == "userMessage":
                text = "\n".join(c["text"] for c in item["content"] if c["type"] == "text")
                rows.append("你\n"+(text.strip() or "（非文字消息）"))
            elif item["type"] == "agentMessage" and item.get("phase") != "commentary":
                rows.append("Codex\n"+item["text"].strip())
    text = "\n\n".join(rows)
    return text if len(text) <= 60000 else "（本页内容过长，显示末尾部分）\n"+text[-60000:]


async def read_page(call, folder, tid, cursor=None):
    info = await verify(call, folder, tid, reading=True)
    result = await call("thread/turns/list", threadId=tid, itemsView="summary",
                        sortDirection="desc", limit=10, cursor=cursor)
    return info["title"], messages(result["data"]), result.get("nextCursor")
