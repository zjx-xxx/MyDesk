"""Local Windows panel and notification-area controls."""
import asyncio
import ctypes
import sys
from queue import SimpleQueue
from pathlib import Path
from codex_tasks import find_codex
from codex_history import discover
from threading import Thread
import updates
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import qrcode
from PIL import ImageTk
from server import APK, ROOT, DATA, Access, Desk, identity
import private_link
import link_picker
from phone_view import PhoneWindow
import desk_tray
from live_panel import LivePanel

BG, CARD, FG, DIM, GREEN = "#f7f9f7", "#ffffff", "#152f31", "#506466", "#006d62"
FONT = "Microsoft YaHei UI"
ROUTE = DATA / "connection.json"


class Panel:
    def __init__(self, root, desk, tray=None):
        self.root, self.desk = root, desk
        self.switching = False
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
        self.mobile = PhoneWindow(root, desk)
        self.monitor = LivePanel(root, desk.ai)
        self.manager = None
        self.ai_revision = -1
        self.update_results = SimpleQueue()
        self.pending = None
        self.next_check = time.monotonic()+5 if getattr(sys,"frozen",False) else float("inf")
        self.tray_state = None
        rail = "#103437"
        scale = root.winfo_fpixels('1i')/96
        unit = lambda v: round(v*scale)
        side = tk.Frame(root,bg=rail,padx=unit(12),pady=unit(18))
        side.pack(side="left",fill="y")
        body = tk.Frame(root,bg=BG,padx=unit(28),pady=unit(20))
        body.pack(side="left",fill="both",expand=True)

        def row(parent,margin=0):
            w=tk.Frame(parent,bg=parent["bg"])
            w.pack(fill="x",pady=margin)
            return w

        def label(parent,text,size=10,color=FG,bold=False):
            w=tk.Label(parent,text=text,bg=parent["bg"],fg=color,justify="left",
                       font=(FONT,size,"bold" if bold else "normal"),anchor="w",
                       wraplength=unit(446))
            w.pack(fill="x",pady=3)
            return w

        def button(parent,text,fn,primary=False,danger=False):
            w=tk.Button(parent,text=text,command=fn,bd=0,relief="flat",padx=unit(13),pady=unit(8),
                        bg=GREEN if primary else "#e4ece9",cursor="hand2",takefocus=True,
                        fg="#fff" if primary else "#a4342e" if danger else FG,
                        activebackground="#00564f" if primary else "#d4e5df",
                        activeforeground="#fff" if primary else FG,disabledforeground="#c3ded6" if primary else "#637571",
                        font=(FONT,10))
            w.pack(side="left",padx=(0,unit(7)))
            return w

        brand=row(side,(0,unit(28)))
        tk.Label(brand,text=chr(0xe7f4),font=("Segoe MDL2 Assets",18),fg="#79e1bd",bg=rail).pack(side="left",padx=6)
        label(brand,"MyDesk",15,"white",True)
        self.pages={}
        self.nav={}
        self.status=label(body,"正在启动…",10,GREEN,True)
        tk.Frame(body,bg="#d4dfdc",height=1).pack(fill="x",pady=(6,12))
        content=tk.Frame(body,bg=BG,width=unit(454),height=unit(404))
        content.pack(fill="both",expand=True)
        content.pack_propagate(False)
        for key,title,glyph in [('connect','本机连接',0xe7f4),('phone','手机投屏',0xe8ea),
                                ('codex','Codex',0xe943),('settings','设置',0xe713)]:
            nav=row(side,2)
            icon=tk.Label(nav,text=chr(glyph),font=("Segoe MDL2 Assets",12),padx=unit(11))
            icon.pack(side="left",fill="y")
            btn=tk.Button(nav,text=title,font=(FONT,11),relief="flat",bd=0,cursor="hand2",
                          width=10,anchor="w",pady=unit(9),activebackground="#245053",
                          activeforeground="white",command=lambda k=key:self.navigate(k))
            btn.pack(fill="x")
            icon.bind("<Button-1>",lambda e,b=btn:b.invoke())
            icon.configure(cursor="hand2")
            self.nav[key]=(nav,icon,btn)
            pane=self.pages[key]=tk.Frame(content,bg=BG)
            label(pane,title if key!='codex' else 'Codex 工作区',17,FG,True)
        tk.Label(side,text="v"+updates.VERSION,font=(FONT,9),fg="#acd1c9",bg=rail).pack(side="bottom",pady=(12,0))
        self.minimize=tk.Button(side,text="后台运行",font=(FONT,10),relief="flat",bd=0,
                                bg="#21494a",fg="white",pady=7,command=self.to_tray,cursor="hand2")
        self.minimize.pack(side="bottom",fill="x")
        home=self.pages['connect']
        self.summary=tk.Frame(home,bg=BG)
        self.summary.pack(fill="x")
        device=row(self.summary,unit(20))
        art=tk.Canvas(device,width=unit(134),height=unit(96),bg=BG,highlightthickness=0)
        art.pack(side="left",padx=(0,unit(18)))
        def draw(method,coords,fill):
            method(*map(unit,coords),fill=fill,outline="")
        rect=lambda a,c:draw(art.create_rectangle,a,c)
        rect([53,70,73,87],rail)
        rect([33,86,93,90],rail)
        rect([1,3,125,75],rail)
        rect([6,8,120,67],"#bbebd9")
        draw(art.create_oval,[78,15,99,36],"#ffb65f")
        draw(art.create_polygon,[6,51,40,24,98,67,6,67],"#56ad98")
        draw(art.create_polygon,[6,58,38,47,60,55,93,38,120,45,120,67,6,67],GREEN)
        rect([99,32,132,94],rail)
        rect([102,36,129,89],"#88d6bb")
        draw(art.create_polygon,[102,70,129,53,129,89,102,89],"#218775")
        label(device,"蒲公英 / 内网" if desk.link else "Tailscale",13,FG,True)
        label(device,"安卓小窗扫码连接" if desk.link else "支持安卓小窗和浏览器",10,DIM)
        button(row(device,4),"连接方式",self.choose_link)
        label(self.summary,"地址及证书指纹" if desk.link else "本机地址",10,DIM)
        link=desk.link.address if desk.link else desk.url
        address=row(self.summary,4)
        def copy():
            root.clipboard_clear()
            root.clipboard_append(link)
            copy_btn.config(text="已复制")
            copy_btn.after(1600,lambda:copy_btn.config(text="复制"))
        copy_btn=button(address,"复制",copy)
        copy_btn.pack_configure(side="right",padx=(6,0))
        url=tk.Entry(address,font=("Consolas",11),readonlybackground=CARD,fg=FG,relief="flat",
                     highlightbackground="#c9dad5",highlightthickness=1)
        url.insert(0,link)
        url.configure(state="readonly")
        url.pack(ipady=unit(8),fill="x",expand=True)
        label(self.summary,"首次连接请用小窗扫码，或在受信任的设备上输入访问密钥。",10,DIM)
        self.area=tk.Frame(home,bg=CARD)
        self.qr=tk.Label(self.area,bg=CARD,bd=0)
        self.qr.pack()
        self.info=label(self.area,"",9,DIM)
        self.info.config(anchor="center")
        self.key=tk.Entry(self.area,justify="center",font=("Consolas",13,"bold"),
                          readonlybackground=CARD,fg=GREEN,relief="flat")
        self.actions=row(home,unit(6))
        self.show=button(self.actions,"扫码 / 查看密钥",self.toggle,True)
        self.install=button(self.actions,"安装手机端",self.download)
        if not APK.is_file():
            self.install.pack_forget()
        self.drop=button(self.actions,"断开设备",desk.disconnect,danger=True)
        phone=self.pages['phone']
        label(phone,"在手机上打开小窗，选择「共享手机」并确认共享范围。",color=DIM)
        self.mobile_status=label(phone,"",12,GREEN,True)
        actions=row(phone,16)
        self.view_phone=button(actions,"打开手机屏幕",self.mobile.open,True)
        self.end_phone=button(actions,"断开手机共享",self.mobile.close,danger=True)
        label(phone,"需要远程操作时，在手机上允许操作，再到预览窗口开启控制。手机锁屏会结束共享。",color=DIM)
        ai=self.pages['codex']
        label(ai,"在已授权项目中查看进度，继续手机上的对话。",color=DIM)
        self.ai_status=label(ai,"",11,GREEN,True)
        actions=row(ai,16)
        button(actions,"实时对话",self.monitor.open,True)
        self.ai_button=button(actions,"Codex 项目",self.manage_ai)
        self.ai_stop=button(actions,"停止任务",desk.ai.cancel,danger=True)
        label(ai,"项目可设为只读或允许修改。启用对话后，配对设备可查看历史消息。",color=DIM)
        settings=self.pages['settings']
        label(settings,"软件更新",11,FG,True)
        self.update_button=button(row(settings,6),"检查更新",self.update_click)
        label(settings,"设备与项目权限",11,FG,True)
        label(settings,"重置密钥会断开当前设备，并清除当前连接方式的配对与项目授权。",color=DIM)
        actions=row(settings,6)
        self.reset=button(actions,"重置密钥",self.rotate,danger=True)
        self.revoke=button(actions,"撤销全部授权",self.revoke_ai,danger=True)
        label(settings,"退出后无法远程访问这台电脑。需要保持连接时请选择后台运行。",color=DIM)
        button(row(settings,6),"停止服务并退出",self.stop,danger=True)
        tk.Frame(body,bg="#d4dfdc",height=1).pack(fill="x",pady=6)
        self.hint=label(body,"",9,DIM)
        self.refresh_tray_state()
        root.update_idletasks()
        self.hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        root.bind("<Unmap>", lambda e: self.hide() if e.widget is root else None)
        root.bind("<Escape>", lambda e: self.hide())
        self.navigate("connect")

    def navigate(self, key):
        self.hide()
        self.reset_deadline=0
        self.reset.configure(text="重置密钥")
        for name,frame in self.pages.items():
            frame.pack_forget()
            nav,icon,btn=self.nav[name]
            bg="#255451" if name==key else "#103437"
            nav.config(bg=bg)
            for w in (icon,btn):
                w.config(bg=bg,fg="#a2f1d4" if name==key else "#deebe8")
        self.pages[key].pack(fill="both",expand=True)

    def choose_link(self):
        def change(route):
            d = self.desk
            if d.viewer or d.phone or d.ai.worker or d.ai.pending:
                messagebox.showinfo("连接方式","请先断开设备，并等待小窗任务及待发消息结束。",parent=self.root)
                return False
            if route == (d.link.route if d.link else None):
                return True
            try:
                private_link.select(ROUTE,route)
            except OSError as error:
                messagebox.showerror("无法保存",str(error),parent=self.root)
                return False
            self.switching=True
            self.stop()
            return True
        self.hide()
        link_picker.choose(self.root,change)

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
            if getattr(self.manager, "loading", None):
                self.manager.loading.cancel()
            self.manager.destroy()
            self.manager = None

    def manage_ai(self):
        ai = self.desk.ai
        if self.desk.viewer or ai.worker or ai.pending:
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
        tk.Label(win, text="从 Codex 添加项目", fg=GREEN, bg=BG,
                 font=(FONT, 14, "bold")).pack(anchor="w")
        tk.Label(win, text="点选一个或多个可信目录，再选择权限。授权保存在本机，重启后仍有效。\n"
                 "配对设备可以查看及续聊这些项目的历史对话。任务使用本机额度，内容可能发给模型。",
                 justify="left", fg=DIM, bg=BG, font=(FONT, 10)).pack(anchor="w", pady=(6,14))
        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", pady=(0,6))
        tk.Label(top, text="搜索", fg=DIM, bg=BG, font=(FONT,10)).pack(side="left")
        query = tk.StringVar()
        tk.Entry(top, textvariable=query, font=(FONT,10), width=24, bg=CARD, fg=FG,
                 insertbackground=FG).pack(side="left", padx=6)
        info = tk.Label(top, text="", fg=GREEN, bg=BG, font=(FONT,9))
        info.pack(side="left")
        def listing(height):
            frame = tk.Frame(win, bg=BG)
            frame.pack(fill="both", expand=True)
            widget = tk.Listbox(frame, height=height, width=78, bg=CARD, fg=FG, font=(FONT,10),
                               relief="flat", selectbackground="#31556b", exportselection=False,
                               selectmode="multiple")
            scroll = tk.Scrollbar(frame, command=widget.yview)
            scroll.pack(side="right", fill="y")
            widget.config(yscrollcommand=scroll.set)
            widget.pack(fill="both", expand=True)
            x = tk.Scrollbar(win, orient="horizontal", command=widget.xview)
            widget.config(xscrollcommand=x.set)
            x.pack(fill="x")
            return widget

        available = listing(8)
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", pady=(7, 12))
        tk.Label(win, text="已授权项目", fg=GREEN, bg=BG, font=(FONT,11,"bold")).pack(anchor="w")
        box = listing(4)
        candidates, visible, selected = [], [], set()

        def selection(event=None):
            selected.difference_update(visible)
            selected.update(visible[i] for i in available.curselection())
            info.config(text=f"可添加 {len(visible)} 个  ·  已选 {len(selected)} 个")

        def filter_rows(*args):
            visible.clear()
            available.delete(0, "end")
            existing = {Path(p["path"]) for p in ai.projects.values()}
            selected.difference_update(existing)
            for path, name, count in candidates:
                if path in existing or query.get().strip().casefold() not in f"{name} {path}".casefold():
                    continue
                visible.append(path)
                available.insert("end", f"  {name}   ·   {count} 个对话   ·   {path}")
                if path in selected:
                    available.selection_set(len(visible)-1)
            selection()

        async def fetch():
            try:
                data = await discover(find_codex(), ai.attach_job)
                if self.manager is win:
                    candidates[:] = data
                    filter_rows()
            except Exception:
                if self.manager is win:
                    info.config(text="读取失败，可刷新或手动添加")
            finally:
                if self.manager is win:
                    reload_button.config(state="normal")

        def reload():
            info.config(text="正在读取本机 Codex…")
            reload_button.config(state="disabled")
            win.loading = asyncio.create_task(fetch())

        reload_button = tk.Button(top, text="刷新列表", command=reload, bg="#e4ece9", fg=FG, relief="flat")
        reload_button.pack(side="right")
        available.bind("<<ListboxSelect>>", selection)
        query.trace_add("write", filter_rows)

        def refresh():
            box.delete(0, "end")
            for i, (key, project) in enumerate(ai.projects.items()):
                mode = "可修改" if project["writable"] else "只读"
                history = "含对话" if project.get("conversations") else "仅独立任务"
                box.insert("end", f'  {project["name"]}   ·   {mode}   ·   {history}   ·   {project["path"]}')
            if not ai.projects:
                box.insert("end", "  还没有项目。点击下方按钮添加第一个项目。")
            remove_button.config(state="normal" if ai.projects else "disabled")
            filter_rows()

        def change(write=None):
            if self.desk.viewer or ai.worker or ai.pending:
                return
            try:
                if write in (None, "history"):
                    if not box.curselection() or not ai.projects:
                        return
                    keys = [list(ai.projects)[i] for i in box.curselection()]
                    if write == "history":
                        ai.allow_history(keys)
                    else:
                        for key in keys:
                            ai.remove(key)
                else:
                    paths = [p for p,_,_ in candidates if p in selected]
                    if not paths:
                        mode = "允许修改" if write else "只读"
                        path = filedialog.askdirectory(parent=win, mustexist=True,
                                title=f"手动添加项目及历史对话 · {mode}")
                        if not path or self.desk.viewer:
                            return
                        paths = [path]
                    ai.add_many(paths, writable=write)
                refresh()
            except (ValueError, OSError, RuntimeError) as error:
                messagebox.showerror("无法更新项目", str(error), parent=win)

        def action(text, command, primary=False):
            b = tk.Button(row, text=text, command=command, bg=GREEN if primary else "#e4ece9",
                          fg=BG if primary else FG, font=(FONT, 10), relief="flat", padx=12, pady=6)
            b.pack(side="left", padx=(0, 7))
            return b
        action("添加为只读", lambda: change(False), True)
        action("添加为可修改", lambda: change(True))
        tk.Label(row, text="未选中时可手动选择目录", bg=BG, fg=DIM, font=(FONT,9)).pack(side="left")
        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", pady=(10,0))
        action("为选中项目开启对话", lambda: change("history"))
        remove_button = action("移除选中", change)
        action("完成", self.close_manager)
        refresh()
        reload()

    def update_click(self):
        if self.pending:
            if self.desk.ai.worker or self.desk.ai.pending:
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
            self.nav["settings"][2].configure(text="设置  • 更新")
            text = "重启更新 "+result[0]
            if self.tray and self.background:
                self.tray.update(self.tray.status,self.tray.connected,"新版已下载并校验，打开小窗的设置即可重启更新。")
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
        self.monitor.close()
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
        if d.ai.pending:
            status.append("有消息待发送")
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
        self.summary.pack(fill="x",before=self.actions)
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
        self.info.config(text="用系统相机扫码，从 GitHub 下载 APK" if self.desk.link else
                         "手机连接 Tailscale 后，用系统相机扫码下载 APK")
        self.key.pack_forget()
        self.display_qr(updates.BASE + "/latest/download/MyDesk.apk" if self.desk.link else
                        self.desk.url + "/MyDesk.apk")

    def toggle(self):
        if self.desk.viewer:
            return
        if self.desk.access.showing:
            return self.hide()
        self.hide()
        if self.reset_deadline:
            self.reset_deadline = 0
        ctypes.windll.user32.SetWindowDisplayAffinity(self.hwnd, 0x11)
        base = "mydesk://" + self.desk.link.address if self.desk.link else self.desk.url
        link = base + "/#" + self.desk.access.reveal()
        self.key.pack(fill="x", ipady=5)
        self.key.config(state="normal")
        self.key.insert(0, self.desk.access.keys["master"])
        self.key.config(state="readonly")
        self.show.config(text="隐藏密钥")
        self.display_qr(link)

    def display_qr(self, link):
        # Leave room for the key and actions even with a long URL or certificate pin.
        code = qrcode.QRCode(border=4)
        code.add_data(link)
        code.make(fit=True)
        scale = self.root.winfo_fpixels("1i") / 96
        limit = round(228 * scale) // (code.modules_count + 2 * code.border)
        code.box_size = max(2, min(5, round(4 * scale), limit))
        img = code.make_image().get_image()
        self.picture = ImageTk.PhotoImage(img)
        self.qr.configure(image=self.picture)
        self.summary.pack_forget()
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
        self.monitor.tick()
        shared = d.phone is not None
        for b in (self.view_phone, self.end_phone):
            b.config(state="normal" if shared else "disabled")
        self.mobile_status.config(text=("手机已连接  ·  " + ("允许操作" if d.phone_gestures else "仅查看"))
                                  if shared else "等待手机共享")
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
                                  state="disabled" if live or ai.worker or ai.pending else "normal")
            self.revoke.config(state="normal" if count else "disabled")
            self.ai_stop.config(text="撤回消息" if ai.pending else "停止任务",
                                state="normal" if ai.pending or (ai.worker and not ai.stopping) else "disabled")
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
            self.status.config(text="●  " + message, fg="#92400e" if live else GREEN)
        self.root.update()


def create_desk():
    route = private_link.selected(ROUTE)
    if route:
        link = private_link.Link(route,DATA)
        return Desk(link.host,route[0],Access(DATA/"private-access.dpapi"),link)
    return Desk(*identity(), Access())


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
    background = "--tray" in sys.argv
    while True:
        tray = None
        reason = ""
        try:
            desk = create_desk()
            tray = desk_tray.Tray(ROOT / "desk.ico")
            panel = Panel(root, desk, tray)
            if background and tray.available:
                panel.to_tray()
            else:
                root.deiconify()
            root.update()
            asyncio.run(desk.run(panel.tick))
            if not panel.switching:
                break
        except Exception as error:
            reason = ("未找到 Tailscale，可直接选择蒲公英。" if isinstance(error,FileNotFoundError)
                      else "连接不可用，请重新选择。"+str(error))
        finally:
            if tray:
                tray.close()
        background = False
        root.withdraw()
        for child in root.winfo_children():
            child.destroy()
        if reason:
            retry = False
            def save(route):
                nonlocal retry
                private_link.select(ROUTE,route)
                retry = True
                return True
            root.wait_window(link_picker.choose(root,save,reason))
            if not retry:
                break
    root.destroy()


if __name__ == "__main__":
    main()
