"""Local-only endpoint selection. Never guess which interface belongs to the user."""
import tkinter as tk
import webbrowser
import private_link

DOWNLOAD = "https://pgy.oray.com/download/"
BG, CARD, MINT, FG = "#0e1721", "#192735", "#68dfc4", "#eef6fb"


def choose(root, apply, reason=""):
    w = tk.Toplevel(root, bg=BG, padx=22, pady=18)
    w.title("选择连接方式")
    w.resizable(False,False)
    if root.winfo_viewable():
        w.transient(root)

    def label(text, color=FG, size=10):
        item = tk.Label(w,text=text,bg=BG,fg=color,font=("Microsoft YaHei UI",size),
                        justify="left",anchor="w",wraplength=470)
        item.pack(fill="x",pady=4)
        return item

    def button(parent, text, action, primary=False):
        item = tk.Button(parent,text=text,command=action,relief="flat",padx=13,pady=7,
                         cursor="hand2",font=("Microsoft YaHei UI",10),
                         bg=MINT if primary else CARD,fg=BG if primary else FG)
        item.pack(side="left",padx=(0,8))
        return item

    def use(route):
        if apply(route):
            w.destroy()

    label("蒲公英 / 内网直连",MINT,14)
    label("电脑和安卓手机加入同一蒲公英网络。在下方选择与蒲公英客户端显示一致的电脑虚拟 IP。也可选可信局域网地址。")
    choices = tk.Listbox(w,width=51,height=5,bg=CARD,fg=FG,highlightthickness=0,
                         relief="flat",selectbackground=MINT,selectforeground=BG,
                         font=("Microsoft YaHei UI",10),exportselection=False)
    choices.pack(fill="x",pady=6)
    rows = []

    def refresh():
        rows[:] = private_link.interfaces()
        choices.delete(0,tk.END)
        for name,ip in rows:
            choices.insert(tk.END, f"  {ip}     {name}")
        go.config(state="disabled")
        info.config(text="请选择与虚拟 IP 一致的地址。" if rows else "未找到内网地址。请先连接蒲公英，然后刷新。")

    def confirm():
        selection=choices.curselection()
        if selection:
            use(rows[selection[0]])

    row=tk.Frame(w,bg=BG)
    row.pack(fill="x",pady=4)
    go=button(row,"使用选中地址",confirm,True)
    choices.bind("<<ListboxSelect>>",lambda _:go.config(state="normal" if choices.curselection() else "disabled"))
    button(row,"刷新",refresh)
    button(row,"下载蒲公英",lambda:webbrowser.open(DOWNLOAD))
    label("只在选中地址开放加密连接（TCP 9444）。用安卓小窗扫码配对。两种方式分别管理密钥和 Codex 项目。", "#afc0cd")
    label("Tailscale",MINT,13)
    row=tk.Frame(w,bg=BG)
    row.pack(fill="x",pady=4)
    button(row,"使用 Tailscale",lambda:use(None))
    button(row,"取消",w.destroy)
    info=label("", "#ffbe91")
    refresh()
    if reason:
        info.config(text=reason[:220])
    w.bind("<Escape>",lambda _:w.destroy())
    w.grab_set()
    w.lift()
    return w
