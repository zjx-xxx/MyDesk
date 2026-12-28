"""Opt-in, one-task-at-a-time bridge to the local Codex CLI."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tomllib
import time

import pywintypes
import codex_history as chats
import codex_live as live

LIMIT = 30 * 60
MAX_OUTPUT = 24000


def sandbox_options():
    # Keep the local Windows sandbox backend without importing user hooks or MCP servers.
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    config = home / "config.toml"
    values = tomllib.loads(config.read_text("utf-8-sig")) if config.is_file() else {}
    backend = values.get("windows", {}).get("sandbox")
    args = []
    if backend in ("elevated", "unelevated"):
        args += ["-c", "windows.sandbox=" + backend]
    mxc = values.get("features", {}).get("prefer_mxc")
    if isinstance(mxc, bool):
        args += ["-c", "features.prefer_mxc=" + str(mxc).lower()]
    return args


def find_codex():
    # Never resolve an executable relative to the selected project or current directory.
    default = Path(os.environ["LOCALAPPDATA"]) / "Programs/CodexCLI/bin/codex.exe"
    if default.is_file():
        return default
    for folder in os.get_exec_path():
        if Path(folder).is_absolute():
            candidate = Path(folder) / "codex.exe"
            if candidate.is_file():
                return candidate.resolve()
    raise ValueError("未找到 codex.exe。请安装新版 Codex CLI，运行 codex login 后重启小窗。")


def project_identity(folder, git_only=True):
    if (not folder.is_absolute() or folder == folder.parent or not folder.is_dir()
            or folder.resolve(strict=True) != folder or not chats.local_folder(folder)
            or (git_only and not (folder / ".git").exists())):
        raise ValueError("请选择可信的本地项目目录。")
    info = folder.stat()
    if not info.st_ino:
        raise ValueError("该文件系统无法识别项目目录，请选择其他本地项目。")
    return [info.st_dev, info.st_ino, info.st_birthtime_ns]


class CodexTasks:
    def __init__(self, attach_job, access=None, scope=None):
        self.attach_job = attach_job
        self.folder = self.exe = self.worker = self.job = None
        self.writable = self.stopping = False
        self.status = "未开启"
        self.output = self.prompt = self.task_id = ""
        self.revision = 0
        self.access, self.scope = access, scope
        self.projects, self.history = {}, {}
        self.running = []
        self.stopped_turns = set()
        self.pending = None
        self.sync_error = self.monitor_open = False
        self.expected = ""
        self._clear_chat()
        self.selected = ""
        saved = access.keys.get("codex", {}) if access else {}
        if scope and saved.get("scope") == scope:
            self.projects = saved["projects"]
            if self.projects:
                self._activate(saved["selected"])

    def _save(self, projects, selected):
        if self.access:
            value = dict(scope=self.scope, projects=projects, selected=selected)
            try:
                self.access.save(dict(self.access.keys, codex=value))
            except (OSError, pywintypes.error) as exc:
                raise ValueError("无法保存项目授权，请检查电脑端存储权限。") from exc
        self.projects = projects
        self.running = [row for row in self.running if row["project"] in projects]

    def _activate(self, key):
        if self.selected in self.projects:
            self.history[self.selected] = (self.status, self.prompt, self.output, self.chat)
        self.selected = key
        p = self.projects[key]
        self.folder = Path(p["path"])
        self.writable = p["writable"]
        self._clear_chat()
        self.status, self.prompt, self.output, self.chat = self.history.get(key, ("等待任务", "", "", self.chat))
        # A fresh id also invalidates any send queued for the previous project.
        self.task_id = secrets.token_hex(8)
        self.revision += 1

    def _valid(self, key):
        p = self.projects[key]
        try:
            return project_identity(Path(p["path"]), p.get("git", True)) == p["identity"]
        except (OSError, RuntimeError, ValueError):
            return False

    def enable(self, path, writable=False):
        self.add_many([path], writable)

    def add_many(self, paths, writable=False):
        if self.worker or self.pending:
            raise ValueError("请先结束当前任务")
        if not paths or len(self.projects)+len(paths)>100:
            raise ValueError("请选择项目，最多可授权 100 个目录。")
        self.exe = find_codex()
        projects = self.projects.copy()
        used = {p["name"].casefold() for p in self.projects.values()}
        for path in paths:
            folder = Path(path).resolve(strict=True)
            git = (folder/".git").exists()
            identity = project_identity(folder, git)
            if any(Path(p["path"]) == folder for p in projects.values()):
                raise ValueError("项目已授权。如需更改权限，请先移除再添加。")
            key = secrets.token_hex(12)
            label = folder.name
            n = 1
            while label.casefold() in used:
                n += 1
                label = f"{folder.name} ({n})"
            used.add(label.casefold())
            projects[key] = dict(path=str(folder), writable=writable, identity=identity,
                                 name=label, git=git, conversations=True)
        self._save(projects, key)
        self._activate(key)

    def allow_history(self, keys):
        if self.worker or not keys or not all(k in self.projects and self._valid(k) for k in keys):
            raise ValueError("请先结束任务并检查项目路径")
        self._save({k: dict(p, conversations=True) if k in keys else p
                    for k,p in self.projects.items()}, self.selected)
        self.revision += 1

    def remove(self, key):
        if self.worker or self.pending:
            raise ValueError("请先结束当前任务")
        projects = self.projects.copy()
        del projects[key]
        selected = self.selected if self.selected in projects else next(iter(projects), "")
        self._save(projects, selected)
        self.history.pop(key, None)
        if not selected:
            self.disable()
        elif self.selected != selected:
            self._activate(selected)
        else:
            self.revision += 1

    def revoke_all(self):
        self._save({}, "")
        self.disable()

    def disable(self):
        self.cancel()
        self.running.clear()
        self._clear_chat()
        self.projects = {}
        self.history.clear()
        self.selected = ""
        self.folder = self.exe = None
        self.writable = False
        self.status = "未开启"
        self.output = self.prompt = self.task_id = ""
        self.revision += 1

    def cancel(self):
        if self.pending:
            self.pending = None
            self.revision += 1
        if self.worker and not self.stopping:
            self.stopping = True
            self.status = "正在停止"
            self.revision += 1
            if self.job:
                self.job.Close()
                self.job = None

    def _clear_chat(self):
        self.chat = dict(tid="", title="", past="", cursor=None, older=False)
        self.persist = False

    @property
    def watching(self):
        return self.chat.get("active","") if not self.chat["older"] else ""

    def sync_state(self, state):
        """Apply a verified desktop turn. Only dispatch a follow-up to that exact completed turn."""
        if not state:
            self.cancel()
            self._clear_chat()
            self.prompt = self.output = ""
            self.status = "对话不再可用，请重新选择"
            self.task_id = secrets.token_hex(8)
            self.revision += 1
            return
        turn, phase = state["turn"], state["state"]
        if self.pending:
            q = self.pending
            if (turn != q["turn"] or self.selected != q["project"] or self.chat["tid"] != q["tid"]
                    or phase not in ("inProgress","completed") or time.monotonic() >= q["until"]):
                self.cancel()
            elif phase == "completed":
                if "settle" not in q:
                    q["settle"] = time.monotonic()+3
                elif time.monotonic() >= q["settle"]:
                    self.pending = None
                    self.revision += 1
                    error = self.command(dict(op="aiStart",id=self.task_id,project=self.selected,
                                              conversation=self.chat["tid"],prompt=q["text"]))
                    if not error:
                        self.expected = turn
                    else:
                        self.status = error
                    return
        previous = self.chat.get("last")
        if not previous and phase != "inProgress":
            self.chat["last"] = turn
            return
        if previous == turn and not self.watching and phase != "inProgress":
            return
        if previous != turn:
            before = self.chat["past"]
            if self.prompt:
                before += "\n\n你\n"+self.prompt+"\n\nCodex\n"+self.output
            # The history API may already include the opening user message.
            opening = state["text"].split("\n\nCodex\n",1)[0]
            if opening and before.endswith(opening):
                before = before[:-len(opening)]
            self.chat.update(last=turn, before=before.strip()[-40000:])
            self.prompt = self.output = ""
        active = turn if phase == "inProgress" else ""
        text = (self.chat.get("before","")+"\n\n"+state["text"]).strip()[-60000:]
        status = ("电脑运行中 · "+state["detail"] if active else
                  {"completed":"电脑端已完成","failed":"电脑端执行失败"}.get(phase,"电脑端已停止"))
        if (active, text, status) != (self.watching, self.chat["past"], self.status):
            self.chat.update(active=active, past=text)
            self.status = status
            self.revision += 1

    def open_desktop(self, data):
        tid = self.chat["tid"]
        if (not self.chat_allowed or data.get("id") != self.task_id or not chats.ID.fullmatch(tid)
                or data.get("project") != self.selected or data.get("conversation") != tid
                or not self._valid(self.selected)):
            raise chats.HistoryError("请重新选择已授权对话")
        os.startfile("codex://threads/"+tid)

    @property
    def chat_allowed(self):
        return bool(self.projects.get(self.selected, {}).get("conversations"))

    async def browse(self, data):
        op = data["op"]
        key = self.selected
        if op == "aiFollow":
            match = next((r for r in self.running if r["id"]==data.get("conversation")), None)
            if not match:
                raise chats.HistoryError("任务已结束或项目已变更，请刷新列表")
            key = match["project"]
        if (not self.projects.get(key,{}).get("conversations") or data.get("id") != self.task_id
                or self.worker or self.pending or data.get("project") != self.selected or not self._valid(key)):
            raise chats.HistoryError("请检查项目授权，并等待当前任务结束")
        folder = Path(self.projects[key]["path"])
        if op != "aiNew":
            async with chats.reader(find_codex(), self.attach_job) as call:
                if op == "aiThreads":
                    result = await chats.conversations(call, folder)
                else:
                    tid = data.get("conversation") if op in ("aiRead","aiFollow") else self.chat["tid"]
                    cursor = self.chat["cursor"] if op == "aiEarlier" else None
                    title, past, more = await chats.read_page(call, folder, tid, cursor)
            if (data["id"] != self.task_id or self.worker or self.pending or key not in self.projects
                    or data["project"] != self.selected or not self._valid(key)):
                raise chats.HistoryError("项目状态已更新，请重试")
            if op == "aiThreads":
                ids = {row["id"] for row in self.running}
                for item in result:
                    item["active"] = item["id"] in ids
                result.sort(key=lambda x:not x["active"])
                return result
            if self.selected != key:
                self._save(self.projects,key)
                self._activate(key)
        self._clear_chat()
        if op != "aiNew":
            self.chat.update(tid=tid, title=title, past=past, cursor=more, older=bool(cursor))
        self.status = "继续对话" if self.chat["tid"] else "等待任务"
        self.prompt = self.output = ""
        if self.chat["tid"] and not self.chat["older"]:
            row = live.current(self.chat["tid"])
            if row and row[1] == "inProgress" and row[0] not in self.stopped_turns:
                self.chat["active"] = row[0]
                self.status = "电脑运行中 · 正在同步"
            elif row:
                self.chat["last"] = row[0]
        self.task_id = secrets.token_hex(8)
        self.revision += 1

    def snapshot(self):
        choices = [dict(key=k, name=p["name"], writable=p["writable"])
                   for k,p in self.projects.items()]
        return dict(project=self.projects[self.selected]["name"] if self.selected else "",
                    choices=choices, selected=self.selected, writable=self.writable,
                    busy=bool(self.worker), status=self.status, output=self.output,
                    running=self.running, activeTurn=self.watching, liveSync=True,
                    syncError=self.sync_error, queued=self.pending["text"] if self.pending else "",
                    prompt=self.prompt, id=self.task_id, chatAllowed=self.chat_allowed,
                    conversation=self.chat["tid"], title=self.chat["title"],
                    past=self.chat["past"], earlier=bool(self.chat["cursor"]), older=self.chat["older"])

    def command(self, data):
        if not self.folder:
            return "请先在电脑端「Codex 项目」中添加项目"
        if data.get("id") != self.task_id:
            return "任务已更新，请核对后重试"
        if data.get("op") == "aiStop":
            self.cancel()
            return ""
        if self.pending:
            return "请先撤回待发送消息"
        if data.get("op") == "aiSelect":
            if self.worker:
                return "任务运行中，请等待完成或先停止"
            key = data.get("project")
            if not isinstance(key, str) or key not in self.projects:
                return "该项目未授权，请重新选择"
            if not self._valid(key):
                return "项目目录已变更，请在电脑端重新授权"
            if key != self.selected:
                try:
                    self._save(self.projects, key)
                except ValueError as error:
                    return str(error)
                self._activate(key)
            return ""
        if data.get("op") not in ("aiStart","aiQueue") or self.worker:
            return "请等待当前任务结束"
        if data.get("project", self.selected) != self.selected:
            return "项目已切换，请核对后重新发送"
        if not self._valid(self.selected):
            return "项目目录已变更，请在电脑端重新授权"
        if not self.exe:
            try:
                self.exe = find_codex()
            except ValueError as error:
                return str(error)
        prompt = data.get("prompt")
        if (not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000
                or "\0" in prompt or any(0xD800 <= ord(c) <= 0xDFFF for c in prompt)):
            return "请填写 1 至 2000 字的任务"
        if data.get("conversation","") != self.chat["tid"] or self.chat["older"]:
            return "请先回到最新对话并核对后发送"
        current = live.current(self.chat["tid"])
        if data["op"] == "aiQueue":
            if (not self.watching or data.get("turn") != self.watching or not current
                    or current[:2] != (self.watching,"inProgress") or not self.chat_allowed):
                return "任务状态已更新，请核对后重试"
            self.pending = dict(turn=self.watching, tid=self.chat["tid"], text=prompt.strip(),
                                project=self.selected, until=time.monotonic()+LIMIT)
            self.revision += 1
            return ""
        if self.watching or (current and current[1] == "inProgress" and current[0] not in self.stopped_turns):
            return "该对话仍在电脑运行，请使用「完成后发送」或「操作 Codex」"
        self.expected = ""
        self.persist = self.chat_allowed and "conversation" in data
        if self.chat["tid"] and self.prompt:
            self.chat["past"] = (self.chat["past"] + "\n\n你\n" + self.prompt +
                                 "\n\nCodex\n" + self.output).strip()[-60000:]
        elif not self.chat["tid"]:
            self.chat["title"] = prompt.strip()[:60] if self.persist else ""
        self.prompt = prompt.strip()
        self.chat.pop("last",None)
        self.chat.pop("before",None)
        self.output = ""
        self.task_id = secrets.token_hex(8)
        self.status = "启动中"
        self.stopping = False
        self.revision += 1
        self.worker = asyncio.create_task(self.run())
        return ""

    def argv(self):
        sandbox = "workspace-write" if self.writable else "read-only"
        args = [str(self.exe), "exec", "--json", "--ignore-user-config",
                "--sandbox", sandbox, "-c", "approval_policy=\"never\"",
                *sandbox_options(), "--cd", str(self.folder)]
        if not self.persist:
            args.append("--ephemeral")
        if not self.projects[self.selected].get("git", True):
            # The Windows user explicitly selected this non-Git folder in the local panel.
            args.append("--skip-git-repo-check")
        if self.chat["tid"]:
            args += ["resume", self.chat["tid"]]
        return args+["-"]

    def event(self, event):
        # Forward only public assistant text. Tool arguments, logs and reasoning stay local.
        if self.stopping:
            return
        kind = event.get("type")
        if kind == "thread.started" and self.persist:
            tid = event["thread_id"]
            if not chats.ID.fullmatch(tid) or self.chat["tid"] not in ("", tid):
                raise chats.HistoryError("Codex 返回了不同的对话，已停止")
            self.chat["tid"] = tid
        elif kind == "turn.started":
            self.status = "处理中"
        elif kind == "item.started":
            self.status = {"command_execution": "执行项目命令", "file_change": "修改文件",
                           "web_search": "搜索中"}.get(event["item"]["type"], "处理中")
        elif kind == "item.completed" and event["item"]["type"] == "agent_message":
            message = event["item"]["text"]
            self.output = (self.output + "\n\n" + message).strip()
            if len(self.output) > MAX_OUTPUT:
                self.output = "（仅显示末尾内容）\n" + self.output[-MAX_OUTPUT:]
            self.status = "处理中"
        elif kind == "error":
            self.status = "连接异常，等待 Codex 响应"
        else:
            return
        self.revision += 1

    async def run(self):
        result = "执行失败，请检查电脑端 Codex 版本、登录、网络及沙箱设置"
        proc = None
        current = None
        started_here = False
        try:
            if self.stopping:
                return
            if not self._valid(self.selected):
                result = "项目路径已变更，请重新选择"
                return
            if self.chat["tid"]:
                async with chats.reader(self.exe, self.attach_job) as call:
                    await chats.verify(call, self.folder, self.chat["tid"])
                if self.stopping or not self.chat_allowed or not self._valid(self.selected):
                    return
                current = live.current(self.chat["tid"])
                if current and current[1] == "inProgress" and current[0] not in self.stopped_turns:
                    raise chats.HistoryError("电脑端正在执行，未重复启动")
                if self.expected and (not current or current[:2] != (self.expected,"completed")):
                    raise chats.HistoryError("原任务状态已改变，已取消后续发送")
            proc = await asyncio.create_subprocess_exec(
                *self.argv(), cwd=self.folder, creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=4*1024*1024)
            self.job = self.attach_job(proc)
            if self.stopping:
                return
            async with asyncio.timeout(LIMIT):
                proc.stdin.write(self.prompt.encode("utf8"))
                await proc.stdin.drain()
                proc.stdin.close()
                completed = False
                async for line in proc.stdout:
                    event = json.loads(line)
                    self.event(event)
                    if event.get("type") == "turn.started":
                        started_here = True
                    if event.get("type") == "turn.completed":
                        completed = True
                if await proc.wait() == 0 and completed:
                    result = "已完成" if self.output else "已完成，未返回文字"
        except chats.HistoryError as error:
            result = str(error)
        except TimeoutError:
            result = "已超时，任务已停止"
        except (OSError, ValueError, KeyError, TypeError, AttributeError, pywintypes.error):
            pass
        finally:
            if self.job:
                self.job.Close()
                self.job = None
            if proc and proc.returncode is None:
                with contextlib.suppress(OSError):
                    proc.kill()
                with contextlib.suppress(OSError, TimeoutError):
                    await asyncio.wait_for(proc.communicate(), 5)
            if self.folder:
                if started_here and (self.stopping or "超时" in result):
                    last = live.current(self.chat["tid"])
                    if last and last[1] == "inProgress" and (not current or current[0] != last[0]):
                        self.stopped_turns.add(last[0])
                self.status = "已停止" if self.stopping else result
            self.worker = None
            self.revision += 1
