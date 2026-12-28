"""Read the local Codex turn projection. Never write to the Codex store."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
import pywintypes

import codex_history as chats

LABELS = {"commandExecution":"执行命令", "fileChange":"修改文件", "webSearch":"搜索资料",
          "mcpToolCall":"调用工具", "dynamicToolCall":"调用工具",
          "collabAgentToolCall":"协作任务", "imageGeneration":"生成图片",
          "plan":"更新计划", "agentMessage":"回复中", "userMessage":"已收到消息"}


def connect():
    home = Path(os.getenv("CODEX_HOME") or Path.home()/".codex")
    path = home/"thread_history_1.sqlite"
    db = sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=.25)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def latest(db, tid):
    return db.execute("SELECT turn_id,status,started_at,completed_at FROM thread_turns "
                      "WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1", (tid,)).fetchone()


def current(tid):
    if not tid:
        return None
    try:
        with closing(connect()) as db:
            return latest(db, tid)
    except sqlite3.Error:
        return None


def running():
    with closing(connect()) as db:
        rows = db.execute("SELECT thread_id, turn_id, started_at FROM thread_turns "
                          "WHERE status='inProgress' AND completed_at IS NULL "
                          "ORDER BY started_at DESC LIMIT 100").fetchall()
        result = {}
        for tid, turn, started in rows:
            if tid in result or not chats.ID.fullmatch(tid) or latest(db, tid)[0] != turn:
                continue
            stamp = db.execute("SELECT MAX(created_at_ms) FROM thread_items WHERE "
                               "thread_id=? AND turn_id=?", (tid, turn)).fetchone()[0]
            # A desktop crash can leave old rows marked inProgress.
            if max(started or 0, (stamp or 0)//1000) > time.time()-86400:
                result[tid] = turn
        return result


def read(tid):
    """Only retrieve message text and coarse activity types, never tool output or reasoning."""
    with closing(connect()) as db:
        row = latest(db, tid)
        if not row:
            return None
        turn, status, started, completed = row
        rows = db.execute("""
            SELECT item_type, CASE WHEN item_type IN ('userMessage','agentMessage')
                 THEN item_json END, completed_at_ms
            FROM thread_items WHERE thread_id=? AND turn_id=? AND item_type IN ("""
            + ",".join("?" for _ in LABELS) + ") ORDER BY rollout_ordinal DESC LIMIT 250",
            (tid,turn,*LABELS)).fetchall()
        messages, detail, actions = [], "处理中", 0
        for kind, raw, ended in reversed(rows):
            detail = LABELS[kind]
            if not raw:
                actions += 1
                if ended:
                    detail = "已完成"+detail
                continue
            msg = json.loads(raw)
            if kind == "agentMessage":
                text = msg.get("text","").strip()
                if text:
                    messages.append("Codex\n"+text)
            else:
                text = "\n".join(c["text"] for c in msg["content"] if c["type"]=="text").strip()
                messages.append("你\n"+(text or "（非文字消息）"))
        if actions:
            detail = f"{detail} · {actions} 次操作"
        return dict(turn=turn, state=status, started=started, detail=detail,
                    text="\n\n".join(messages)[-40000:], completed=completed)


async def poll(ai, call):
    """Join turn IDs with account-filtered and project-authorized metadata before reading text."""
    stamp = (ai.task_id, ai.selected, ai.chat["tid"], ai.chat["older"])
    grants = {Path(p["path"]):key for key,p in ai.projects.items() if p.get("conversations")}
    active = await asyncio.to_thread(running)
    active = {tid:turn for tid,turn in active.items() if turn not in ai.stopped_turns}
    tid = stamp[2] if not stamp[3] and ai.chat_allowed and not ai.worker else ""
    ids = list(dict.fromkeys(([tid] if tid else []) + list(active)))[:100]
    matches = {}
    if ids:
        data = await call("thread/list", includedThreadIds=ids, limit=100, **chats.filters())
        for item in data["data"]:
            folder = Path(item["cwd"])
            key = grants.get(folder)
            if (item["id"] in ids and key and key in ai.projects and ai._valid(key)
                    and chats.visible(item,folder)):
                matches[item["id"]] = (key, item)
    rows = []
    for thread, turn in active.items():
        if thread not in matches or (ai.worker and thread == ai.chat["tid"]):
            continue
        key, item = matches[thread]
        rows.append(dict(chats.summary(item), project=key, name=ai.projects[key]["name"], turn=turn))
    chosen = tid and tid in matches and matches[tid][0] == stamp[1]
    state = await asyncio.to_thread(read, tid) if chosen else None
    if stamp != (ai.task_id, ai.selected, ai.chat["tid"], ai.chat["older"]):
        return
    if rows != ai.running:
        ai.running = rows
        ai.revision += 1
    if tid and not ai.worker:
        if not chosen:
            ai.sync_state(None)
        elif state and state["turn"] not in ai.stopped_turns:
            ai.sync_state(state)


async def watch(ai, enabled, executable):
    while True:
        def needed():
            return (enabled() or ai.pending) and any(p.get("conversations") for p in ai.projects.values())
        if not needed():
            await asyncio.sleep(.5)
            continue
        try:
            async with chats.reader(executable(), ai.attach_job, 305) as call:
                for _ in range(120):
                    if not needed():
                        break
                    async with asyncio.timeout(10):
                        await poll(ai, call)
                    if ai.sync_error:
                        ai.sync_error = False
                        ai.revision += 1
                    await asyncio.sleep(1.3)
        except (ValueError, KeyError, OSError, sqlite3.Error, TypeError, RuntimeError,
                AttributeError, OverflowError, pywintypes.error):
            if not ai.sync_error:
                ai.sync_error = True
                ai.revision += 1
            await asyncio.sleep(5)
