"""Test Codex control with an isolated local fixture. No model calls or API keys."""
import asyncio
import contextlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import codex_tasks
import codex_history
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


THREAD = "12345678-1234-5678-1234-1234567890ab"


def history_fixture(folder):
    @contextlib.asynccontextmanager
    async def reader(*args):
        async def call(method, **params):
            if method == "thread/list":
                assert params["currentAccountOnly"] and not params["archived"]
                return dict(data=[dict(cwd=str(folder), id=THREAD, name="Demo Chat", updatedAt=1710000000),
                                  dict(cwd=str(folder.parent), id=THREAD[:-1]+"e", name="private", updatedAt=1710000000)])
            assert method == "thread/turns/list" and params["threadId"] == THREAD
            old = params.get("cursor") == "previous"
            return dict(data=[dict(items=[
                dict(type="userMessage",content=[dict(type="text",text="Hello")]),
                dict(type="reasoning",text="hidden"),
                dict(type="agentMessage",phase="commentary",text="hidden"),
                dict(type="agentMessage",text="Earlier" if old else "Demo reply")])],
                nextCursor=None if old else "previous")
        yield call
    return reader


async def conversations():
    with tempfile.TemporaryDirectory() as tmp, patch.object(
            codex_tasks, "find_codex", return_value=Path(sys.executable)):
        root = Path(tmp)
        folder = root/"demo"
        folder.mkdir()
        ai = CodexTasks(proxy_job)
        ai.add_many([root, folder])
        def msg(op, **kw):
            return dict(op=op,id=ai.task_id,project=ai.selected,**kw)
        with patch.object(codex_history, "reader", history_fixture(folder)):
            listed = await ai.browse(msg("aiThreads"))
            assert len(listed)==1 and listed[0]["id"] == THREAD
            for bad in ["--last", THREAD[:-1]+"e",None]:
                try:
                    await ai.browse(msg("aiRead", conversation=bad))
                except codex_history.HistoryError:
                    continue
                raise AssertionError("foreign thread accepted")
            await ai.browse(msg("aiRead", conversation=THREAD))
            assert "Demo reply" in ai.chat["past"] and "hidden" not in ai.chat["past"]
            await ai.browse(msg("aiEarlier"))
            assert "Earlier" in ai.chat["past"] and ai.command(msg("aiStart",prompt="no",conversation=THREAD))
            await ai.browse(msg("aiLatest"))
            assert ai.command(msg("aiStart",prompt="wrong",conversation=""))
            assert not ai.command(msg("aiStart",prompt="test",conversation=THREAD))
            assert ai.argv()[-3:]==["resume",THREAD,"-"] and "--ephemeral" not in ai.argv()
            ai.argv = fake_cli
            await ai.worker
            assert ai.output=="OK test"
            await ai.browse(msg("aiNew"))
            assert not ai.chat["tid"] and not ai.output and not ai.chat["past"]
        print("Batch add, thread isolation, paging, message filtering, resume and new chat OK")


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
        # Simulate the 2.4.0 grant format. An upgrade must not expose old messages.
        legacy = {first: {k:v for k,v in ai.projects[first].items() if k not in ("git","conversations")}}
        ai._save(legacy, first)
        ai = load()
        assert not ai.chat_allowed
        try:
            await ai.browse(dict(op="aiThreads", id=ai.task_id, project=first))
        except codex_history.HistoryError:
            pass
        else:
            raise AssertionError("History enabled without a local grant")
        ai.allow_history([first])
        assert load().chat_allowed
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
    await conversations()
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
