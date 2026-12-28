"""Local Windows panel and notification-area controls."""
import asyncio
import ctypes
import sys
from queue import SimpleQueue
from threading import Thread
import updates
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import qrcode
from PIL import ImageTk
from server import APK, ROOT, Access, Desk, identity
from phone_view import PhoneWindow
import desk_tray

BG, CARD, FG, DIM, GREEN = "#0e1721", "#192735", "#eef6fb", "#afc0cd", "#68dfc4"
FONT = "Microsoft YaHei UI"


class Panel:
    def __init__(self, root, desk, tray=None):
        self.root, self.desk = root, desk
        self.tray = tray
        self.background = False
        self.shown_hint = False
        self.last_connections = (None, None, False, None, False)
        self.reset_deadline = 0
        self.installing = False
        if (ROOT / "desk.ico").is_file():
            root.iconbitmap(str(ROOT / "desk.ico"))
        root.configure(bg=BG)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.to_tray)
        outer = tk.Frame(root, bg=BG, padx=24, pady=20)
        outer.pack(fill="both", expand=True)

        def label(parent, text, size=10, color=FG, bold=False):
            widget = tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                              font=(FONT, size, "bold" if bold else "normal"), anchor="w")
            widget.pack(fill="x", pady=3)
            return widget

        def button(parent, text, fn, primary=False):
            widget = tk.Button(parent, text=text, command=fn, borderwidth=0, padx=12, pady=7,
                               cursor="hand2", bg=GREEN if primary else "#2b4054",
                               fg=BG if primary else FG, font=(FONT, 10), activebackground="#bae8df")
            widget.pack(side="left", padx=(0, 6))
            return widget

        label(outer, "小窗   /   双向远程桌面    "+updates.VERSION, 16, bold=True)
        self.mobile = PhoneWindow(root, desk)
        self.status = label(outer, "正在启动…", 11, GREEN, True)
        label(outer, "在手机上打开小窗，或用浏览器访问下方地址", color=DIM)
        url = tk.Entry(outer, font=("Consolas", 11), width=max(44, len(desk.url)+1),
                       readonlybackground=CARD, fg=FG, relief="flat")
        url.insert(0, desk.url)
        url.configure(state="readonly")
        url.pack(ipady=8, fill="x", pady=(2, 10))

        self.area = tk.Frame(outer, bg=CARD, padx=12, pady=9)
        self.qr = tk.Label(self.area, bg=CARD)
        self.qr.pack()
        self.info = label(self.area, "", 9, DIM)
        self.key = tk.Entry(self.area, justify="center", font=("Consolas", 14, "bold"),
                            readonlybackground=CARD, fg=GREEN, relief="flat")
        self.key.pack(fill="x", ipady=5)
        self.actions = tk.Frame(outer, bg=BG)
        self.actions.pack(fill="x", pady=5)
        self.show = button(self.actions, "扫码 / 查看密钥", self.toggle, True)
        self.install = button(self.actions, "安装手机端", self.download)
        if not APK.is_file():
            self.install.pack_forget()
        self.drop = button(self.actions, "断开设备", desk.disconnect)
        self.reset = button(self.actions, "重置密钥", self.rotate)
        label(outer, "从电脑控制手机", 12, bold=True)
        mobile_row = tk.Frame(outer, bg=BG)
        mobile_row.pack(fill="x", pady=5)
        self.view_phone = button(mobile_row, "打开手机屏幕", self.mobile.open, True)
        self.end_phone = button(mobile_row, "断开手机共享", self.mobile.close)
        self.mobile_status = label(outer, "", color=DIM)
        ai_row = tk.Frame(outer, bg=BG)
        ai_row.pack(fill="x", pady=(8, 2))
        self.manager = None
        self.ai_button = button(ai_row, "Codex 项目", self.manage_ai, True)
        self.ai_stop = button(ai_row, "停止任务", desk.ai.cancel)
        self.revoke = button(ai_row, "撤销全部授权", self.revoke_ai)
        self.ai_status = label(outer, "", 9, DIM)
        self.ai_status.configure(wraplength=420, justify="left")
        self.ai_revision = -1
        bottom = tk.Frame(outer, bg=BG)
        bottom.pack(fill="x", pady=(12, 5))
        self.minimize = button(bottom, "后台运行", self.to_tray, True)
        self.update_button = button(bottom, "检查更新", self.update_click)
        self.update_results = SimpleQueue()
        self.pending = None
        self.next_check = time.monotonic()+5 if getattr(sys,"frozen",False) else float("inf")
        button(bottom, "停止服务并退出", self.stop)
        self.hint = label(outer, "", color=DIM)
        self.tray_state = None
        self.refresh_tray_state()
        label(outer, "仅共享主屏幕。睡眠、锁屏或系统安全提示期间无法操作。", 9, DIM)
        root.update_idletasks()
        self.hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        root.bind("<Unmap>", lambda e: self.hide() if e.widget is root else None)
        root.bind("<Escape>", lambda e: self.hide())
        self.hide()

    def revoke_ai(self):
        ai = self.desk.ai
        if not ai.projects:
            return
        if messagebox.askokcancel("撤销 Codex 授权",
                "停止当前任务并清除所有项目授权？电脑文件和设备配对会保留。", parent=self.root):
            try:
                ai.revoke_all()
                self.close_manager()
            except ValueError as error:
                messagebox.showerror("无法撤销", str(error), parent=self.root)

    def close_manager(self):
        if self.manager:
            self.manager.destroy()
            self.manager = None

    def manage_ai(self):
        ai = self.desk.ai
        if self.desk.viewer or ai.worker:
            return
        if self.manager:
            self.manager.lift()
            return
        self.hide()
        win = self.manager = tk.Toplevel(self.root)
        win.title("Codex 项目")
        win.transient(self.root)
        win.configure(bg=BG, padx=20, pady=18)
        win.protocol("WM_DELETE_WINDOW", self.close_manager)
        win.bind("<Escape>", lambda _: self.close_manager())
        tk.Label(win, text="授权一次，手机和网页随时切换", fg=GREEN, bg=BG,
                 font=(FONT, 14, "bold")).pack(anchor="w")
        tk.Label(win, text="请选择可信的 Git 项目。授权保存在本机，重启小窗仍有效。\n"
                 "所有配对设备都可调用本机 Codex，使用账号额度，项目内容可能发送给模型。",
                 justify="left", fg=DIM, bg=BG, font=(FONT, 10)).pack(anchor="w", pady=(6,14))
        box = tk.Listbox(win, height=7, width=62, bg=CARD, fg=FG, font=(FONT, 10),
                         relief="flat", selectbackground="#31556b", exportselection=False)
        box.pack(fill="both", expand=True)
        bar = tk.Scrollbar(win, orient="horizontal", command=box.xview)
        box.config(xscrollcommand=bar.set)
        bar.pack(fill="x")
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", pady=(14, 0))

        def refresh():
            box.delete(0, "end")
            for i, (key, project) in enumerate(ai.projects.items()):
                mode = "可修改" if project["writable"] else "只读"
                box.insert("end", f'  {project["name"]}   ·   {mode}   ·   {project["path"]}')
                if key == ai.selected:
                    box.selection_set(i)
                    box.see(i)
            if not ai.projects:
                box.insert("end", "  还没有项目。点击下方按钮添加第一个项目。")
            remove_button.config(state="normal" if ai.projects else "disabled")

        def change(write=None):
            if self.desk.viewer or ai.worker:
                return
            try:
                if write is None:
                    if not box.curselection() or not ai.projects:
                        return
                    ai.remove(list(ai.projects)[box.curselection()[0]])
                else:
                    mode = "允许修改" if write else "只读"
                    path = filedialog.askdirectory(parent=win, mustexist=True,
                            title=f"选择 Git 项目并持续授权 · {mode}")
                    if not path or self.desk.viewer:
                        return
                    ai.enable(path, writable=write)
                refresh()
            except (ValueError, OSError, RuntimeError) as error:
                messagebox.showerror("无法更新项目", str(error), parent=win)

        def action(text, command, primary=False):
            b = tk.Button(row, text=text, command=command, bg=GREEN if primary else "#2b4054",
                          fg=BG if primary else FG, font=(FONT, 10), relief="flat", padx=12, pady=6)
            b.pack(side="left", padx=(0, 7))
            return b
        action("添加只读项目", lambda: change(False), True)
        action("添加可修改项目", lambda: change(True))
        remove_button = action("移除选中", change)
        action("完成", self.close_manager)
        refresh()

    def update_click(self):
        if self.pending:
            if self.desk.ai.worker:
                self.update_button.config(text="等待任务结束后更新")
                return
            if self.desk.viewer or self.desk.phone:
                self.update_button.config(text="先断开连接再更新")
                return
            try:
                updates.install(*self.pending[1:])
            except Exception:
                self.update_button.config(text="更新失败，点击重试")
                self.pending = None
                return
            self.stop()
            return
        self.next_check = float("inf")
        self.update_button.config(state="disabled", text="正在检查…")
        def worker():
            try:
                self.update_results.put(updates.check())
            except Exception:
                self.update_results.put(False)
        Thread(target=worker,daemon=True).start()

    def poll_update(self):
        if time.monotonic() >= self.next_check:
            self.update_click()
        if self.update_results.empty():
            return
        result = self.update_results.get()
        if result and getattr(sys,"frozen",False):
            self.pending = result
            text = "重启更新 "+result[0]
            if self.tray and self.background:
                self.tray.update(self.tray.status,self.tray.connected,"新版已下载并校验，打开小窗即可重启更新。")
        else:
            self.next_check = time.monotonic()+21600
            text = "检查失败，重试" if result is False else "发现新版" if result else "已是最新版"
        self.update_button.config(text=text, state="normal")

    def refresh_tray_state(self):
        available = bool(self.tray and self.tray.available)
        if available == self.tray_state:
            return
        self.tray_state = available
        self.minimize.config(state="normal" if available else "disabled")
        if available:
            self.hint.config(text="点 × 收到系统托盘。单击托盘图标或再次打开软件可恢复。")
        else:
            self.hint.config(text="系统托盘暂不可用。可最小化运行，点 × 会退出。")
            if self.background:
                self.restore()

    def to_tray(self):
        self.close_manager()
        if not self.tray or not self.tray.available:
            self.stop()
            return
        self.hide()
        self.reset_deadline = 0
        self.background = True
        self.root.withdraw()
        self.mobile.win.withdraw()
        self.mobile.contact = None
        if self.mobile.enabled:
            self.mobile.switch()
        if not self.shown_hint:
            self.shown_hint = True
            self.tray.update(self.tray.status, self.tray.connected,
                             "已在后台运行。单击托盘图标恢复窗口，右键可停止服务。")

    def restore(self):
        if self.desk.stop:
            return
        self.background = False
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
        if self.desk.phone is not None:
            self.mobile.open()

    def poll_tray(self):
        self.refresh_tray_state()
        if not self.tray:
            return
        while not self.tray.actions.empty():
            action = self.tray.actions.get_nowait()
            if action == desk_tray.OPEN:
                self.restore()
            elif action == desk_tray.DISCONNECT:
                self.mobile.close()
                self.desk.disconnect()
            elif action == desk_tray.QUIT:
                self.stop()
                return
        d = self.desk
        status = []
        if d.viewer:
            status.append("Codex 任务页" if d.ai_open else "电脑正被控制" if d.control else "电脑屏幕共享中")
        if d.ai.worker:
            status.append("Codex 执行中")
        if d.phone:
            status.append("手机已连接")
        description = " · ".join(status) or "服务已开启，等待连接"
        previous = self.last_connections
        self.last_connections = (d.viewer, d.phone, d.control, bool(d.ai.worker), d.ai_open)
        notify = ""
        if self.background and status and self.last_connections != previous:
            notify = description + "。单击打开小窗，右键可断开连接。"
        self.tray.update(description, bool(status), notify)

    def stop(self):
        self.desk.stop = True
        self.mobile.close()
        self.desk.disconnect()
        self.root.withdraw()

    def rotate(self):
        if time.monotonic() < self.reset_deadline:
            self.close_manager()
            self.mobile.close()
            self.desk.disconnect()
            self.hide()
            self.desk.access.reset()
            self.desk.ai.disable()
            self.reset_deadline = 0
            self.status.config(text="已重置，所有设备需重新配对")
        else:
            self.reset_deadline = time.monotonic() + 6
            self.reset.config(text="确认重置")
            self.status.config(text="再次点击将撤销全部设备并更换密钥")

    def hide(self):
        self.installing = False
        self.install.config(text="安装手机端")
        self.desk.access.hide()
        self.area.pack_forget()
        self.show.config(text="扫码 / 查看密钥")
        self.key.config(state="normal")
        self.key.delete(0, "end")
        self.key.config(state="readonly")
        self.qr.configure(image="")
        self.picture = None
        self.root.update_idletasks()
        ctypes.windll.user32.SetWindowDisplayAffinity(self.hwnd, 0)

    def download(self):
        was_open = self.installing
        self.hide()
        if was_open:
            return
        self.installing = True
        self.install.config(text="收起二维码")
        self.info.config(text="手机连接 Tailscale 后，用系统相机扫码下载 APK")
        self.key.pack_forget()
        self.display_qr(self.desk.url + "/MyDesk.apk")

    def toggle(self):
        if self.desk.viewer:
            return
        if self.desk.access.showing:
            return self.hide()
        self.hide()
        if self.reset_deadline:
            self.reset_deadline = 0
        ctypes.windll.user32.SetWindowDisplayAffinity(self.hwnd, 0x11)
        link = self.desk.url + "/#" + self.desk.access.reveal()
        self.key.pack(fill="x", ipady=5)
        self.key.config(state="normal")
        self.key.insert(0, self.desk.access.keys["master"])
        self.key.config(state="readonly")
        self.show.config(text="隐藏密钥")
        self.display_qr(link)

    def display_qr(self, link):
        img = qrcode.make(link, box_size=5, border=4).get_image()
        self.picture = ImageTk.PhotoImage(img)
        self.qr.configure(image=self.picture)
        self.area.pack(fill="x", before=self.actions)
        self.root.update_idletasks()
        if self.root.winfo_y()+self.root.winfo_reqheight() > self.root.winfo_screenheight()-80:
            self.root.geometry("+%d+30" % max(0, self.root.winfo_x()))

    def tick(self):
        d = self.desk
        self.poll_tray()
        if d.stop:
            return
        self.poll_update()
        self.mobile.tick(show=not self.background)
        if self.background:
            self.root.update()
            return
        shared = d.phone is not None
        for b in (self.view_phone, self.end_phone):
            b.config(state="normal" if shared else "disabled")
        self.mobile_status.config(text=("手机已连接  ·  " + ("允许操作" if d.phone_gestures else "仅查看"))
                                  if shared else "在手机 App 点「共享手机」，同意后将自动打开手机窗口。")
        now = time.monotonic()
        if self.picture and not self.installing:
            if not d.access.showing or d.viewer or now >= d.access.expiry:
                self.hide()
            else:
                self.info.config(text=f"用小窗 App 扫码（{int(d.access.expiry-now)} 秒）或输入下方长期密钥")
        live = d.viewer is not None
        if live:
            self.close_manager()
        ai = d.ai
        if self.ai_revision != (ai.revision, live):
            self.ai_revision = (ai.revision, live)
            count = len(ai.projects)
            self.ai_button.config(text=f"Codex 项目 ({count})" if count else "Codex 项目",
                                  state="disabled" if live or ai.worker else "normal")
            self.revoke.config(state="normal" if count else "disabled")
            self.ai_stop.config(state="normal" if ai.worker and not ai.stopping else "disabled")
            mode = "允许修改" if ai.writable else "只读"
            self.ai_status.config(text=(f'{ai.projects[ai.selected]["name"]} · {mode} · {ai.status}' if count else
                "请断开设备后在本机添加项目。" if live else "首次添加后，直接在手机或网页上切换项目。"),
                fg=GREEN if ai.folder else DIM)
        self.drop.config(state="normal" if live else "disabled")
        self.show.config(state="disabled" if live else "normal")
        if now >= self.reset_deadline:
            self.reset_deadline = 0
            self.reset.config(text="重置密钥")
            message = ("Codex 任务页" if d.ai_open else "远程控制中" if d.control else "正在查看") + "  " + d.peer if live else "服务已开启  ·  等待连接"
            self.status.config(text="●  " + message, fg="#ffbe91" if live else GREEN)
        self.root.update()


def main():
    root = tk.Tk()
    root.withdraw()
    title = "小窗 · 远程桌面服务"
    root.title(title)
    mutex_api = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex_api.CreateMutexW.restype = ctypes.c_void_p
    mutex = mutex_api.CreateMutexW(None, False, "Local\\MyDeskPanel9443")
    if not mutex or ctypes.get_last_error() == 183:
        if not desk_tray.restore_existing():
            messagebox.showinfo(title, "服务已在运行，请从任务栏打开“小窗”。", parent=root)
        root.destroy()
        return
    tray = None
    try:
        desk = Desk(*identity(), Access())
        tray = desk_tray.Tray(ROOT / "desk.ico")
        panel = Panel(root, desk, tray)
        if "--tray" in sys.argv and tray.available:
            panel.to_tray()
        else:
            root.deiconify()
        root.update()
        asyncio.run(desk.run(panel.tick))
    except Exception as error:
        messagebox.showerror(title, "远程桌面已停止。\n" + str(error), parent=root)
    finally:
        if tray:
            tray.close()
        root.destroy()


if __name__ == "__main__":
    main()
