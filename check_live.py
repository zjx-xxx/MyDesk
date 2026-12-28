"""Isolated Codex desktop turn simulator. Never modifies the user's Codex history."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

import codex_history as chats
import codex_live as live
from check_codex import THREAD, fake_cli, history_fixture
from server import CodexTasks, proxy_job

OTHER = THREAD[:-1]+"e"


@contextmanager
def simulator(folder):
    path = folder/"thread_history_1.sqlite"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE thread_turns(thread_id,turn_id,started_at,status,completed_at,rollout_ordinal);
        CREATE TABLE thread_items(thread_id,turn_id,item_type,item_json,created_at_ms,completed_at_ms,rollout_ordinal);
    """)
    def start(tid,turn):
        db.execute("INSERT INTO thread_turns VALUES(?,?,?,'inProgress',NULL,?)",
                   (tid, turn, int(time.time()), int(turn)))
        for i,(kind,fields) in enumerate([
            ("userMessage",dict(content=[dict(type="text",text="Demo task")])),
            ("agentMessage",dict(text="Working now",phase="commentary")),
            ("reasoning",dict(text="private")),
            ("commandExecution",dict(command="private",aggregatedOutput="private"))]):
            db.execute("INSERT INTO thread_items VALUES(?,?,?,?,?,NULL,?)",
                       (tid,turn,kind,json.dumps(fields),int(time.time()*1000),i))
        db.commit()

    def end(turn, state="completed"):
        db.execute("UPDATE thread_turns SET status=?,completed_at=? WHERE turn_id=?",
                   (state,int(time.time()),turn))
        db.execute("INSERT INTO thread_items VALUES(?,?,?,?,?,NULL,?)",
                   (THREAD,turn,"agentMessage",json.dumps(dict(text="Task done")),int(time.time()*1000),5))
        db.commit()

    try:
        start(THREAD,"1")
        start(OTHER,"1")
        with patch.dict("os.environ", CODEX_HOME=str(folder)), \
             patch.object(chats,"reader",history_fixture(folder)):
            yield start,end
    finally:
        db.close()


async def verify():
    with tempfile.TemporaryDirectory() as tmp, patch("codex_tasks.find_codex",return_value=Path(sys.executable)):
        folder=Path(tmp)
        with simulator(folder) as (start,end):
            ai=CodexTasks(proxy_job)
            ai.enable(folder)
            other=folder/"elsewhere"
            other.mkdir()
            ai.enable(other)
            def message(op, **args):
                return dict(op=op,project=ai.selected,id=ai.task_id,conversation=THREAD,**args)
            async with chats.reader(None,None) as call:
                await live.poll(ai,call)
                assert [r["id"] for r in ai.running] == [THREAD]
                await ai.browse(message("aiFollow"))
                assert ai.folder==folder
                await live.poll(ai,call)
                assert ai.watching and "Working now" in ai.chat["past"] and "private" not in str(ai.snapshot())
                assert ai.command(message("aiStart",prompt="bad")) and not ai.worker
                with patch("os.startfile") as launch:
                    ai.open_desktop(message("aiOperate"))
                    launch.assert_called_once_with("codex://threads/"+THREAD)
                    try:
                        ai.open_desktop(dict(message("aiOperate"),conversation=OTHER))
                    except chats.HistoryError:
                        pass
                    else:
                        raise AssertionError("foreign deep link")
                q=message("aiQueue",turn="1",prompt="continue testing")
                assert not ai.command(q) and ai.pending
                assert not ai.command(message("aiStop")) and not ai.pending
                assert not ai.command(q)
                end("1","interrupted")
                await live.poll(ai,call)
                assert not ai.pending and not ai.worker and not ai.watching
                start(THREAD,"2")
                await live.poll(ai,call)
                assert ai.command(q)
                assert not ai.command(message("aiQueue",turn="2",prompt="next"))
                end("2")
                await live.poll(ai,call)
                assert "Task done" in ai.chat["past"] and not ai.watching
                ai.pending["settle"]=0
                ai.argv=fake_cli
                await live.poll(ai,call)
                assert ai.worker and not ai.pending
                await asyncio.wait_for(ai.worker,5)
                assert ai.output=="OK next"
                print("Desktop live updates, scope, deep link, no duplicate run, retract, interrupt and follow-up OK")


if __name__ == "__main__":
    asyncio.run(verify())
