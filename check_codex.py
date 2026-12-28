"""Test Codex control with an isolated local fixture. No model calls or API keys."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import codex_tasks
from server import CodexTasks, proxy_job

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


async def check():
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
