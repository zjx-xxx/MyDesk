"""Windows interactive desktop. Only the primary monitor is shared."""
import ctypes as c
from ctypes import wintypes as w
import io
import time

import mss
from PIL import Image, ImageDraw
import win32api

user = c.WinDLL("user32", use_last_error=True)
user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
user.OpenInputDesktop.restype = w.HANDLE
user.CloseDesktop.argtypes = [w.HANDLE]


def available():
    # Only capture when the interactive desktop belongs to this session.
    handle = user.OpenInputDesktop(0, False, 0x0001)
    if not handle:
        return False
    try:
        name, size = c.create_unicode_buffer(256), w.DWORD()
        return bool(user.GetUserObjectInformationW(
            w.HANDLE(handle), 2, name, c.sizeof(name), c.byref(size)
        )) and name.value.lower() == "default"
    finally:
        user.CloseDesktop(handle)


class Keyboard(c.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", c.c_size_t)]


class Mouse(c.Structure):
    _fields_ = [("x", w.LONG), ("y", w.LONG), ("data", w.DWORD),
                ("flags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t)]


class Event(c.Union):
    _fields_ = [("key", Keyboard), ("mouse", Mouse)]


class Input(c.Structure):
    _fields_ = [("kind", w.DWORD), ("event", Event)]


def emit(events):
    if events:
        batch = (Input * len(events))(*events)
        if user.SendInput(len(events), batch, c.sizeof(Input)) != len(events):
            raise OSError("Windows 拒绝了输入")


def key(vk, up=False, scan=0):
    flags = (4 if scan else int(vk in EXTENDED)) | (2 if up else 0)
    return Input(1, Event(key=Keyboard(vk, scan, flags)))


EXTENDED = {33, 34, 35, 36, 37, 38, 39, 40, 45, 46, 91}
KEYS = dict(Backspace=8, Tab=9, Enter=13, Escape=27, Space=32, PageUp=33,
            PageDown=34, End=35, Home=36, ArrowLeft=37, ArrowUp=38,
            ArrowRight=39, ArrowDown=40, Insert=45, Delete=46, MetaLeft=91,
            Minus=189, Equal=187, Comma=188, Period=190, Slash=191,
            Semicolon=186, Quote=222, BracketLeft=219, BracketRight=221,
            Backslash=220, Backquote=192)
KEYS.update({f"Key{chr(i)}": i for i in range(65, 91)})
KEYS.update({f"Digit{i}": i + 48 for i in range(10)})
KEYS.update({f"F{i}": i + 111 for i in range(1, 13)})


class Controls:
    dragging = False
    last_move = 0

    def release(self):
        if self.dragging:
            self.dragging = False
            emit([Input(0, Event(mouse=Mouse(flags=4)))])

    def apply(self, data):
        if not available():
            raise OSError("桌面不可用")
        op = data["op"]
        if op == "text":
            text = data["text"]
            if not isinstance(text, str) or not 1 <= len(text) <= 500:
                raise ValueError()
            units = memoryview(text.encode("utf-16-le")).cast("H")
            emit([key(0, up, unit) for unit in units if unit >= 32 for up in (False, True)])
        elif op == "key":
            code = KEYS[data["code"]]
            mods = [vk for label, vk in (("ctrl", 17), ("alt", 18), ("shift", 16))
                    if data.get(label) is True]
            keys = mods + [code]
            emit([key(v) for v in keys] + [key(v, True) for v in reversed(keys)])
        elif op == "wheel":
            if "delta" in data:
                if type(data["delta"]) is not int:
                    raise ValueError()
                delta = max(-1200, min(1200, data["delta"]))
            else:
                delta = max(-10, min(10, int(data["steps"]))) * 120
            flags = 0x1000 if data.get("horizontal") is True else 0x800
            if delta:
                emit([Input(0, Event(mouse=Mouse(data=delta, flags=flags)))])
        elif op in ("move", "down", "up", "click", "right", "double"):
            coords = []
            for i, field in enumerate(("x", "y")):
                value = float(data[field])
                if not 0 <= value <= 1:
                    raise ValueError()
                coords.append(round(value * (user.GetSystemMetrics(i) - 1)))
            win32api.SetCursorPos(tuple(coords))
            self.last_move = time.monotonic()
            if op == "move":
                return
            self.release()
            flags = {"down": [2], "up": [], "click": [2, 4],
                     "right": [8, 16], "double": [2, 4, 2, 4]}[op]
            emit([Input(0, Event(mouse=Mouse(flags=f))) for f in flags])
            self.dragging = op == "down"
        else:
            raise ValueError()


class Camera:
    def __init__(self):
        self.source = None

    def frame(self, quality):
        if not available():
            raise OSError("桌面不可用")
        if self.source is None:
            self.source = mss.MSS()
        width, height = (user.GetSystemMetrics(i) for i in (0, 1))
        shot = self.source.grab((0, 0, width, height))
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        limit, q = [(960, 45), (1536, 65), (2560, 82)][quality]
        if width > limit:
            image = image.resize((limit, round(height * limit / width)), Image.Resampling.BILINEAR)
        x, y = win32api.GetCursorPos()
        x, y = round(x * image.width / width), round(y * image.height / height)
        draw = ImageDraw.Draw(image)
        draw.polygon([(x, y), (x+2, y+22), (x+8, y+16), (x+17, y+15)],
                     fill="white", outline="black", width=2)
        output = io.BytesIO()
        image.save(output, "JPEG", quality=q)
        return output.getvalue()

    def close(self):
        if self.source:
            self.source.close()
            self.source = None
