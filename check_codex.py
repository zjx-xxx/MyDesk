"""Test Codex control with an isolated local fixture. No model calls or API keys."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import codex_tasks
from server import Access, CodexTasks, proxy_job

FIXTURE = """
import json,sys,time
prompt=sys.stdin.buffer.read().decode("utf8")
def emit(**d): print(json.dumps(d),flush=True)
emit(type="turn.started")
emit(type="item.completed",item=dict(type="reasoning",text="never relay"))
emit(type="item.completed",item=dict(type="command_execution",aggregated_output="never relay"))
time.sleep(15 if prompt=="wait" else .2)
emit(type="item.completed",item=dict(type="agent_message",text="OK "+prompt))
emit(type="turn.completed")
"""


def fake_cli():
    return [sys.executable, "-I", "-c", FIXTURE]


async def projects():
    with tempfile.TemporaryDirectory() as tmp, patch.object(
            codex_tasks, "find_codex", return_value=Path(sys.executable)):
        root = Path(tmp)
        a, b = root/"one"/"demo", root/"two"/"demo"
        for p in (a, b):
            (p/".git").mkdir(parents=True)
        def load(user="owner"):
            return CodexTasks(proxy_job, Access(root/"keys"), ["pc", user])
        ai = load()
        ai.enable(a)
        first = ai.selected
        ai.enable(b, writable=True)
        second = ai.selected
        ai = load()
        assert ai.selected == second and ai.writable and not load("other").projects
        assert [p["name"] for p in ai.snapshot()["choices"]] == ["demo", "demo (2)"]
        assert str(root) not in str(ai.snapshot()) and "workspace-write" in ai.argv()
        def select(key):
            return ai.command(dict(op="aiSelect", id=ai.task_id, project=key, writable=True))
        previous = ai.task_id
        assert select(str(a)) and select(None) and select("unknown")
        assert not select(first) and not ai.writable and "read-only" in ai.argv()
        assert ai.command(dict(op="aiStart", id=previous, prompt="stale"))
        assert ai.command(dict(op="aiStart", id=ai.task_id, project=second, prompt="wrong"))
        ai.argv = fake_cli
        assert not ai.command(dict(op="aiStart", id=ai.task_id, prompt="first"))
        assert select(second)
        await asyncio.wait_for(ai.worker, 5)
        assert not select(second) and not ai.output and not ai.prompt
        assert not select(first) and ai.output == "OK first"
        assert load().selected == first and not load().output
        a.rename(a.with_name("original"))
        (a/".git").mkdir(parents=True)
        assert ai.command(dict(op="aiStart", id=ai.task_id, prompt="moved"))
        assert not select(second) and select(first)
        ai.remove(first)
        assert select(first) and first not in load().projects
        ai.revoke_all()
        assert not load().projects and not ai.history
        ai.enable(b)
        ai.access.reset()
        ai.disable()
        assert not load().projects
        print("Saved permissions, project selection, stale requests, isolation and revocation OK")


async def check():
    await projects()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / ".git").mkdir()
        ai = CodexTasks(proxy_job)
        def start(text, **kw):
            return ai.command(dict(op="aiStart", id=ai.task_id, prompt=text, **kw))
        assert start("disabled")
        with patch.object(codex_tasks, "find_codex", return_value=Path(sys.executable)):
            ai.enable(folder)
        assert "read-only" in ai.argv() and ai.argv()[-1] == "-"
        ai.argv = fake_cli
        assert start(" ") and start("x"*2001) and start(3)
        original = ai.task_id
        text = "--sandbox danger-full-access\n测试 & echo > fake"
        assert not start(text, cwd="C:\\", writable=True)
        assert start("duplicate")
        assert ai.command(dict(op="aiStop", id=original))
        await asyncio.wait_for(ai.worker, 5)
        assert ai.status == "已完成" and ai.output == "OK "+text
        assert not (folder / "fake").exists() and not ai.writable
        assert not start("wait")
        async with asyncio.timeout(5):
            while ai.status != "处理中":
                await asyncio.sleep(.03)
        ai.cancel()
        await asyncio.wait_for(ai.worker, 3)
        assert ai.status == "已停止"
        with patch.object(codex_tasks, "LIMIT", .2):
            assert not start("wait")
            await asyncio.wait_for(ai.worker, 3)
            assert "超时" in ai.status
        assert not start("wait")
        ai.disable()
        await asyncio.wait_for(ai.worker, 3)
        assert not ai.folder and not ai.output and not ai.prompt and not ai.worker
        print("Codex opt-in, isolation of arguments, UTF-8, filtering, cancellation and timeout OK")


if __name__ == "__main__":
    asyncio.run(check())
