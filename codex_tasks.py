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


class CodexTasks:
    def __init__(self, attach_job):
        self.attach_job = attach_job
        self.folder = self.exe = self.worker = self.job = None
        self.writable = self.stopping = False
        self.status = "未开启"
        self.output = self.prompt = self.task_id = ""
        self.revision = 0

    def enable(self, path, writable=False):
        if self.worker or self.folder:
            raise ValueError("请先关闭原项目")
        folder = Path(path).resolve(strict=True)
        if not folder.is_dir() or folder == folder.parent or not (folder / ".git").exists():
            raise ValueError("请选择可信的 Git 项目根目录（含 .git）。")
        self.exe = find_codex()
        self.folder = folder
        self.writable = writable
        self.status = "等待任务"
        self.task_id = secrets.token_hex(8)
        self.revision += 1

    def disable(self):
        self.cancel()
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
        return dict(project=self.folder.name if self.folder else "", writable=self.writable,
                    busy=bool(self.worker), status=self.status, output=self.output,
                    prompt=self.prompt, id=self.task_id)

    def command(self, data):
        if not self.folder:
            return "请先在电脑端开启 Codex 任务"
        if data.get("id") != self.task_id:
            return "任务已更新，请核对后重试"
        if data.get("op") == "aiStop":
            self.cancel()
            return ""
        if data.get("op") != "aiStart" or self.worker:
            return "请等待当前任务结束"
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
            if self.folder.resolve(strict=True) != self.folder or not (self.folder / ".git").exists():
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
