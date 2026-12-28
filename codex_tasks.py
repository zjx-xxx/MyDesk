"""Opt-in, one-task-at-a-time bridge to the local Codex CLI."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tomllib

import pywintypes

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


def project_identity(folder):
    if (not folder.is_absolute() or folder == folder.parent or not folder.is_dir()
            or folder.resolve(strict=True) != folder or not (folder / ".git").exists()):
        raise ValueError("请选择可信的 Git 项目根目录（含 .git）。")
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

    def _activate(self, key):
        if self.selected in self.projects:
            self.history[self.selected] = (self.status, self.prompt, self.output)
        self.selected = key
        p = self.projects[key]
        self.folder = Path(p["path"])
        self.writable = p["writable"]
        self.status, self.prompt, self.output = self.history.get(key, ("等待任务", "", ""))
        # A fresh id also invalidates any send queued for the previous project.
        self.task_id = secrets.token_hex(8)
        self.revision += 1

    def _valid(self, key):
        p = self.projects[key]
        try:
            return project_identity(Path(p["path"])) == p["identity"]
        except (OSError, RuntimeError, ValueError):
            return False

    def enable(self, path, writable=False):
        if self.worker:
            raise ValueError("请先结束当前任务")
        folder = Path(path).resolve(strict=True)
        identity = project_identity(folder)
        if any(Path(p["path"]) == folder for p in self.projects.values()):
            raise ValueError("项目已授权。如需更改权限，请先移除再添加。")
        if len(self.projects) >= 40:
            raise ValueError("最多可授权 40 个项目，请先移除不再使用的项目。")
        self.exe = find_codex()
        key = secrets.token_hex(12)
        label = folder.name
        used = {p["name"].casefold() for p in self.projects.values()}
        n = 1
        while label.casefold() in used:
            n += 1
            label = f"{folder.name} ({n})"
        project = dict(path=str(folder), writable=writable, identity=identity, name=label)
        self._save({**self.projects, key: project}, key)
        self._activate(key)

    def remove(self, key):
        if self.worker:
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
        self.projects = {}
        self.history.clear()
        self.selected = ""
        self.folder = self.exe = None
        self.writable = False
        self.status = "未开启"
        self.output = self.prompt = self.task_id = ""
        self.revision += 1

    def cancel(self):
        if self.worker and not self.stopping:
            self.stopping = True
            self.status = "正在停止"
            self.revision += 1
            if self.job:
                self.job.Close()
                self.job = None

    def snapshot(self):
        choices = [dict(key=k, name=p["name"], writable=p["writable"])
                   for k,p in self.projects.items()]
        return dict(project=self.projects[self.selected]["name"] if self.selected else "",
                    choices=choices, selected=self.selected, writable=self.writable,
                    busy=bool(self.worker), status=self.status, output=self.output,
                    prompt=self.prompt, id=self.task_id)

    def command(self, data):
        if not self.folder:
            return "请先在电脑端「Codex 项目」中添加项目"
        if data.get("id") != self.task_id:
            return "任务已更新，请核对后重试"
        if data.get("op") == "aiStop":
            self.cancel()
            return ""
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
        if data.get("op") != "aiStart" or self.worker:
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
        self.prompt = prompt.strip()
        self.output = ""
        self.task_id = secrets.token_hex(8)
        self.status = "启动中"
        self.stopping = False
        self.revision += 1
        self.worker = asyncio.create_task(self.run())
        return ""

    def argv(self):
        sandbox = "workspace-write" if self.writable else "read-only"
        return [str(self.exe), "exec", "--json", "--ephemeral", "--ignore-user-config",
                "--sandbox", sandbox, "-c", "approval_policy=\"never\"",
                *sandbox_options(), "--cd", str(self.folder), "-"]

    def event(self, event):
        # Forward only public assistant text. Tool arguments, logs and reasoning stay local.
        if self.stopping:
            return
        kind = event.get("type")
        if kind == "turn.started":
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
        try:
            if self.stopping:
                return
            if not self._valid(self.selected):
                result = "项目路径已变更，请重新选择"
                return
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
                    if event.get("type") == "turn.completed":
                        completed = True
                if await proc.wait() == 0 and completed:
                    result = "已完成" if self.output else "已完成，未返回文字"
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
                self.status = "已停止" if self.stopping else result
            self.worker = None
            self.revision += 1
