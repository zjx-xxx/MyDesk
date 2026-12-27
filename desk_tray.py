"""Windows notification icon and menu. Never run Tk or networking on the menu thread."""
from contextlib import suppress
from queue import SimpleQueue
from threading import Event, Thread

import win32api
import win32con as wc
import win32gui as gui

CLASS = "MyDesk.Tray.9443"
ICON_EVENT = wc.WM_APP + 10
RESTORE = wc.WM_APP + 11
BALLOON_CLICK = wc.WM_USER + 5
OPEN, DISCONNECT, QUIT = 101, 102, 103


def restore_existing():
    hwnd = gui.FindWindow(CLASS, None)
    if not hwnd:
        return False
    try:
        gui.PostMessage(hwnd, RESTORE, 0, 0)
        return True
    except gui.error:
        return False


class Tray:
    def __init__(self, icon):
        self.path = str(icon)
        self.actions = SimpleQueue()
        self.hwnd = self.icon = None
        self.status = "正在启动"
        self.connected = self.available = self.closing = False
        self.ready = Event()
        self.thread = Thread(target=self._run, name="MyDesk tray", daemon=True)
        self.thread.start()
        self.ready.wait(3)

    def _run(self):
        instance = win32api.GetModuleHandle(None)
        atom = None
        try:
            self.recreated = gui.RegisterWindowMessage("TaskbarCreated")
            cls = gui.WNDCLASS()
            cls.hInstance = instance
            cls.lpszClassName = CLASS
            cls.lpfnWndProc = self._message
            atom = gui.RegisterClass(cls)
            self.hwnd = gui.CreateWindow(atom, "小窗 · 托盘", 0, 0, 0, 0, 0, 0, 0, instance, None)
            self.icon = gui.LoadImage(0, self.path, wc.IMAGE_ICON, 0, 0,
                                      wc.LR_LOADFROMFILE | wc.LR_DEFAULTSIZE)
            self._add()
            self.ready.set()
            if not self.closing:
                gui.PumpMessages()
        except (gui.error, OSError):
            pass
        finally:
            self.available = False
            self.ready.set()
            if self.hwnd and gui.IsWindow(self.hwnd):
                with suppress(gui.error):
                    gui.DestroyWindow(self.hwnd)
            if self.icon:
                gui.DestroyIcon(self.icon)
            if atom:
                with suppress(gui.error):
                    gui.UnregisterClass(CLASS, instance)

    def _add(self):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        item = (self.hwnd, 1, flags, ICON_EVENT, self.icon, "小窗 · " + self.status)
        try:
            gui.Shell_NotifyIcon(gui.NIM_ADD, item)
        except gui.error:
            gui.Shell_NotifyIcon(gui.NIM_MODIFY, item)
        self.available = True

    def update(self, status, connected, notify=""):
        if not self.available or (status == self.status and not notify):
            return
        self.status, self.connected = status, connected
        tip = "小窗 · " + status
        try:
            gui.Shell_NotifyIcon(gui.NIM_MODIFY, (self.hwnd, 1, gui.NIF_TIP, 0, 0, tip))
        except gui.error:
            self.available = False
            return
        if notify:
            with suppress(gui.error, TypeError):
                gui.Shell_NotifyIcon(gui.NIM_MODIFY,
                    (self.hwnd, 1, gui.NIF_INFO, 0, 0, tip, notify, 6000, "小窗远程桌面", gui.NIIF_INFO))

    def _menu(self):
        menu = gui.CreatePopupMenu()
        try:
            gui.AppendMenu(menu, wc.MF_GRAYED, 0, self.status)
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(menu, wc.MF_STRING, OPEN, "打开小窗")
            gui.AppendMenu(menu, wc.MF_STRING if self.connected else wc.MF_GRAYED,
                           DISCONNECT, "断开全部连接")
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(menu, wc.MF_STRING, QUIT, "停止服务并退出")
            x, y = gui.GetCursorPos()
            with suppress(gui.error):
                gui.SetForegroundWindow(self.hwnd)
            gui.TrackPopupMenu(menu, wc.TPM_RIGHTBUTTON, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, wc.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)

    def _message(self, hwnd, msg, wp, lp):
        if msg == self.recreated:
            with suppress(gui.error):
                self._add()
        elif msg == RESTORE:
            self.actions.put(OPEN)
        elif msg == ICON_EVENT:
            if lp in (wc.WM_LBUTTONUP, wc.WM_LBUTTONDBLCLK, BALLOON_CLICK):
                self.actions.put(OPEN)
            elif lp == wc.WM_RBUTTONUP:
                self._menu()
        elif msg == wc.WM_COMMAND:
            self.actions.put(wp & 0xffff)
        elif msg == wc.WM_DESTROY:
            with suppress(gui.error):
                gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
            gui.PostQuitMessage(0)
        else:
            return gui.DefWindowProc(hwnd, msg, wp, lp)
        return 0

    def close(self):
        self.closing = True
        if self.hwnd and gui.IsWindow(self.hwnd):
            with suppress(gui.error):
                gui.PostMessage(self.hwnd, wc.WM_CANCELMODE, 0, 0)
                gui.PostMessage(self.hwnd, wc.WM_CLOSE, 0, 0)
        self.thread.join(2)
