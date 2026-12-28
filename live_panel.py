"""Windows companion window for the conversation currently selected in MyDesk."""
import asyncio
import tkinter as tk

BG, CARD, FG, MINT = "#f7f9f7", "#ffffff", "#152f31", "#006d62"
FONT = ("Microsoft YaHei UI", 10)


class LivePanel:
    def __init__(self, root, ai):
        self.root, self.ai = root, ai
        self.win = None
        self.request = None

    def close(self):
        self.ai.monitor_open = False
        if self.request:
            self.request.cancel()
        if self.win:
            self.win.destroy()
            self.win = None

    def open(self):
        if self.win:
            self.win.lift()
            return
        self.ai.monitor_open = True
        self.rev = self.draft = None
        w = self.win = tk.Toplevel(self.root, bg=BG, padx=16, pady=14)
        w.title("小窗 · Codex 实时对话")
        w.geometry("590x590")
        w.minsize(480,380)
        w.protocol("WM_DELETE_WINDOW", self.close)
        top = tk.Frame(w,bg=BG)
        top.pack(fill="x")

        def button(parent, label, fn):
            b = tk.Button(parent,text=label,command=fn,padx=10,pady=6,font=FONT,
                          bg="#e4ece9",fg=FG,relief="flat",cursor="hand2")
            b.pack(side="left",padx=(0,6))
            return b

        self.running = button(top,"进行中",self.pick)
        self.desktop = button(top,"在 Codex 中打开",self.launch)
        self.stop = button(top,"停止任务",self.ai.cancel)
        self.name = tk.Label(w,bg=BG,fg=MINT,font=FONT,anchor="w",justify="left",wraplength=530)
        self.name.pack(fill="x",pady=8)
        self.log = tk.Text(w,bg=CARD,fg=FG,wrap="word",width=50,height=8,state="disabled",
                           relief="flat",padx=12,pady=12,font=FONT)
        self.log.pack(fill="both",expand=True)
        self.hint = tk.Label(w,bg=BG,fg="#506466",font=FONT,anchor="w",wraplength=530)
        self.hint.pack(fill="x",pady=7)
        self.entry = tk.Text(w,bg=CARD,fg=FG,insertbackground=FG,font=FONT,relief="flat",
                             height=3,width=50,padx=8,pady=6,wrap="word")
        self.entry.pack(fill="x")
        self.send = tk.Button(w,text="发送",command=self.submit,bg=MINT,fg=BG,font=FONT,
                              padx=18,pady=6,relief="flat")
        self.send.pack(anchor="e",pady=(8,0))
        self.tick()

    def pick(self):
        menu = tk.Menu(self.win,tearoff=False)
        for row in self.ai.running:
            menu.add_command(label=row["name"]+" · "+row["title"][:48],
                             command=lambda tid=row["id"]:self.follow(tid))
        menu.tk_popup(self.running.winfo_rootx(), self.running.winfo_rooty()+35)

    def data(self, op):
        return dict(op=op, id=self.ai.task_id, project=self.ai.selected,
                    conversation=self.ai.chat["tid"], turn=self.ai.watching)

    def launch(self):
        try:
            self.ai.open_desktop(self.data("aiOperate"))
        except (OSError, ValueError):
            self.hint.config(text="无法打开，请检查 Codex 桌面端")

    def follow(self, tid):
        async def load():
            try:
                await self.ai.browse(data)
            except (ValueError, OSError, KeyError):
                if self.win:
                    self.hint.config(text="任务已变化，请重新选择")
            finally:
                self.request = None
                self.rev = None
        if not self.request:
            data = self.data("aiFollow")
            data["conversation"] = tid
            self.hint.config(text="正在同步…")
            self.request = asyncio.create_task(load())

    def submit(self):
        if self.ai.revision != self.rev:
            self.tick()
            return
        data = self.data("aiQueue" if self.ai.watching else "aiStart")
        error = self.ai.command(dict(data,prompt=self.entry.get("1.0","end-1c")))
        if error:
            self.hint.config(text=error)
        else:
            self.entry.delete("1.0","end")

    def tick(self):
        ai = self.ai
        if not self.win or self.rev == ai.revision:
            return
        self.rev = ai.revision
        s = ai.snapshot()
        key = (ai.selected,ai.chat["tid"])
        if key != self.draft:
            self.entry.delete("1.0","end")
            self.draft = key
        blocked = bool(ai.pending or ai.worker)
        self.name.config(text=" · ".join(x for x in [s["project"],s["title"][:56],s["status"]] if x))
        text = s["past"]
        if s["prompt"]:
            text += "\n\n你\n"+s["prompt"]+"\n\nCodex\n"+s["output"]
        if not text.strip():
            text = "选择「进行中」查看电脑任务，或在手机上打开对话。"
        follow = self.log.yview()[1] >= .98
        pos = self.log.yview()[0]
        self.log.config(state="normal")
        self.log.delete("1.0","end")
        self.log.insert("1.0",text.strip())
        self.log.config(state="disabled")
        if follow:
            self.log.see("end")
        else:
            self.log.yview_moveto(pos)
        self.hint.config(text=("待发送 · "+s["queued"][:70] if ai.pending else
                         "同步暂时中断，正在重试" if ai.sync_error else
                         "与手机同步 · 电脑任务可在 Codex 中停止或补充指令"))
        self.running.config(text=f"进行中 ({len(ai.running)})",
                            state="normal" if ai.running and not blocked else "disabled")
        self.desktop.config(state="normal" if key[1] else "disabled")
        self.stop.config(text="撤回消息" if ai.pending else "停止任务",
                         state="normal" if blocked else "disabled")
        self.send.config(text="完成后发送" if ai.watching else "发送",
                         state="disabled" if blocked or not ai.folder or s["older"] else "normal")
