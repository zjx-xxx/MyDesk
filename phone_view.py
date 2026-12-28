"""Local viewer for an explicitly shared Android display."""
import ctypes
import io
import time
import tkinter as tk

from PIL import Image, ImageTk


class PhoneWindow:
    def __init__(self, root, desk):
        self.desk = desk
        self.win = tk.Toplevel(root, bg="#103437")
        self.win.title("小窗  ·  手机屏幕")
        self.win.geometry(f"520x{min(900, root.winfo_screenheight()-120)}")
        self.win.minsize(420, 380)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.rotation = 0
        self.contact = self.photo = self.last = self.rect = None
        self.enabled = False
        self.win.withdraw()
        row = tk.Frame(self.win, bg="#103437")
        row.pack(fill="x", padx=8, pady=7)

        def button(title, action):
            b = tk.Button(row, text=title, command=action, font=("Microsoft YaHei UI",10),
                          fg="#eff6ff", bg="#21494a", activebackground="#a2f1d4",
                          borderwidth=0, padx=9, pady=6, cursor="hand2")
            b.pack(side="left", padx=2)
            return b

        self.toggle = button("开启控制", self.switch)
        self.actions = [button(name, lambda key=key: self.command(key))
                        for name, key in [("返回", "back"), ("主页", "home"), ("最近", "recent")]]
        button("旋转", self.rotate)
        button("断开", self.close)
        self.status = tk.Label(self.win, bg="#103437", fg="#c5ded8", font=("Microsoft YaHei UI", 10))
        self.status.pack(side="bottom", pady=6)
        self.canvas = tk.Canvas(self.win, bg="#0b191c", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.item = self.canvas.create_image(0, 0)
        self.canvas.bind("<ButtonPress-1>", self.begin)
        self.canvas.bind("<ButtonRelease-1>", self.end)
        self.canvas.bind("<Button-3>", lambda e: self.command("back"))
        self.canvas.bind("<MouseWheel>", self.scroll)
        self.win.bind("<Escape>", lambda e: self.command("back"))
        self.peer = None
        self.controls()

    def open(self):
        self.win.deiconify()
        self.win.update_idletasks()
        # Keep the phone display out of the outgoing desktop when both are active.
        user = ctypes.windll.user32
        user.SetWindowDisplayAffinity(user.GetParent(self.win.winfo_id()), 0x11)
        self.win.lift()

    def close(self):
        self.desk.drop_phone()
        self.win.withdraw()
        self.clear()

    def clear(self):
        self.canvas.itemconfigure(self.item, image="")
        self.last = self.rect = self.photo = self.contact = self.peer = None
        self.enabled = False
        self.controls()

    def controls(self):
        allowed = self.desk.phone_gestures
        if not allowed:
            self.enabled = False
        self.toggle.config(state="normal" if allowed else "disabled",
                           text="停止控制" if self.enabled else "开启控制",
                           bg="#a2f1d4" if allowed else "#21494a",
                           fg="#082c28" if allowed else "#ffffff")
        for button in self.actions:
            button.config(state="normal" if self.enabled else "disabled")
        self.status.config(text="单击轻触  ·  拖动滑动  ·  按住长按  ·  右键返回" if self.enabled
                           else "仅查看  ·  点击开启控制后可操作手机" if allowed
                           else "仅查看  ·  操作需在手机端选择「允许操作」")
        self.allowed = allowed

    def switch(self):
        self.contact = None
        self.enabled = not self.enabled
        self.controls()

    def rotate(self):
        self.contact = self.rect = self.last = None
        self.rotation = (self.rotation+1) % 4

    def tick(self, show=True):
        if self.peer is not self.desk.phone:
            self.clear()
            self.peer = self.desk.phone
            if self.peer and show:
                self.open()
            else:
                self.win.withdraw()
        if self.allowed != self.desk.phone_gestures:
            self.controls()
        frame = self.desk.phone_frame
        if not show or not frame or self.win.state() != "normal":
            return
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w<2 or h<2 or (self.last and self.last[0] is frame and self.last[1:] == (w,h)):
            return
        self.last = (frame, w, h)
        epoch, data = frame
        try:
            im = Image.open(io.BytesIO(data), formats=["JPEG"])
            if max(im.size)>2048:
                raise ValueError("Frame too large")
            if self.rotation:
                im = im.transpose([None,Image.Transpose.ROTATE_270,Image.Transpose.ROTATE_180,
                                   Image.Transpose.ROTATE_90][self.rotation])
            scale = min(w/im.width, h/im.height)
            iw, ih = max(1,round(im.width*scale)), max(1,round(im.height*scale))
            self.photo = ImageTk.PhotoImage(im.resize((iw,ih), Image.Resampling.BILINEAR))
        except (OSError, ValueError, Image.DecompressionBombError):
            self.close()
            return
        rect = ((w-iw)/2, (h-ih)/2, iw, ih, epoch)
        if rect != self.rect:
            self.contact = None
        self.rect = rect
        self.canvas.coords(self.item, w/2, h/2)
        self.canvas.itemconfigure(self.item, image=self.photo)

    def command(self, op, **fields):
        if self.enabled and self.rect and self.peer is self.desk.phone:
            self.desk.phone_command(self.rect[4], op=op, **fields)

    def point(self, event, clamp=False):
        if not self.enabled or not self.rect:
            return None
        x, y, w, h, _ = self.rect
        u, v = (event.x-x)/w, (event.y-y)/h
        if not clamp and not (0<=u<=1 and 0<=v<=1):
            return None
        u, v = min(1,max(0,u)), min(1,max(0,v))
        return [(u,v),(v,1-u),(1-u,1-v),(1-v,u)][self.rotation]

    def begin(self, event):
        start = self.point(event)
        self.contact = (start, time.monotonic()) if start else None

    def end(self, event):
        if not self.contact:
            return
        (x,y), start = self.contact
        self.contact = None
        u, v = self.point(event, True)
        ms = min(1700, max(55, int((time.monotonic()-start)*1000)))
        if max(abs(u-x), abs(v-y))<.009:
            u, v = x, y
        self.command("gesture", x=x,y=y,u=u,v=v,ms=ms)

    def scroll(self, event):
        if self.point(event):
            y = .32 if event.delta>0 else .68
            self.command("gesture", x=.5,y=y,u=.5,v=1-y,ms=270)
