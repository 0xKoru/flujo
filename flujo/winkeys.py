"""Minimal Windows keyboard I/O via ctypes: global low-level hook + SendInput.

The unmaintained `keyboard` package fails silently on recent Python builds,
so flujo talks to user32 directly. Windows-only by design (v0.1).
"""

import ctypes
import ctypes.wintypes as w
import threading
import time

user32 = ctypes.windll.user32

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_KEYUP, WM_SYSKEYUP = 0x0101, 0x0105
LLKHF_INJECTED = 0x10

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, w.DWORD]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, w.WPARAM, w.LPARAM]
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]

VK = {
    "ctrl": 0x11, "left ctrl": 0xA2, "right ctrl": 0xA3,
    "shift": 0x10, "left shift": 0xA0, "right shift": 0xA1,
    "alt": 0x12, "left alt": 0xA4, "right alt": 0xA5,
    "caps lock": 0x14, "esc": 0x1B, "space": 0x20, "tab": 0x09,
    "pause": 0x13, "scroll lock": 0x91, "insert": 0x2D, "home": 0x24, "end": 0x23,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}


def vk_of(name: str) -> int:
    name = str(name).strip().lower()
    if name in VK:
        return VK[name]
    if name.startswith("0x"):
        return int(name, 16)
    if len(name) == 1:
        code = user32.VkKeyScanW(ord(name))
        if code != -1:
            return code & 0xFF
    raise ValueError(f"unknown key {name!r} — use a name from flujo/winkeys.py VK, "
                     f"a single character, or a hex virtual-key code like 0xA3")


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class Listener:
    """Global keyboard hook watching specific virtual-key codes.

    Callbacks run on the hook thread — keep them tiny (e.g. queue.put).
    Injected (synthetic) events are ignored by default so flujo's own
    ctrl+v paste can never re-trigger the hotkey.
    """

    def __init__(self, ignore_injected: bool = True):
        self._watch: dict[int, tuple] = {}   # vk -> (on_down, on_up, suppress)
        self._ignore_injected = ignore_injected
        self._hook = None
        self._thread = None
        self._proc = HOOKPROC(self._callback)  # keep a reference alive
        self._started = threading.Event()

    def watch(self, key: str, on_down=None, on_up=None, suppress: bool = False):
        self._watch[vk_of(key)] = (on_down, on_up, suppress)

    def _callback(self, n_code, w_param, l_param):
        if n_code >= 0:
            ks = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (self._ignore_injected and ks.flags & LLKHF_INJECTED):
                entry = self._watch.get(ks.vkCode)
                if entry is not None:
                    on_down, on_up, suppress = entry
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN) and on_down:
                        on_down()
                    elif w_param in (WM_KEYUP, WM_SYSKEYUP) and on_up:
                        on_up()
                    if suppress:
                        return 1
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="flujo-hook")
        self._thread.start()
        if not self._started.wait(timeout=3.0) or not self._hook:
            raise OSError("could not install the global keyboard hook")

    def _run(self):
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        self._started.set()
        if not self._hook:
            return
        msg = w.MSG()
        while self._hook:
            if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.01)

    def stop(self):
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None


# ---- key injection (SendInput) ----

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUT(ctypes.Structure):
    # The union must be padded to MOUSEINPUT's 32 bytes: SendInput rejects the
    # whole batch (returns 0) if cbSize is not exactly 40 on x64.
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _U)]


def _send(events: list[tuple[int, int, int]]) -> int:
    """events: list of (wVk, wScan, dwFlags). Sent as one atomic batch."""
    if not events:
        return 0
    array = (_INPUT * len(events))()
    for i, (vk, scan, flags) in enumerate(events):
        array[i].type = INPUT_KEYBOARD
        array[i].ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    return user32.SendInput(len(events), array, ctypes.sizeof(_INPUT))


# Keys whose hardware scancode carries the extended bit; without it the
# injected event surfaces as a different key (e.g. right ctrl -> left ctrl).
_EXTENDED_VKS = {0xA3, 0xA5, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
                 0x2D, 0x2E, 0x90}


def send_key(key: str, up: bool = False) -> int:
    vk = vk_of(key)
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
    return _send([(vk, scan, flags)])


def send_paste():
    """Ctrl+V as one atomic input batch."""
    ctrl, v = VK["left ctrl"], ord("V")
    _send([(ctrl, 0, 0), (v, 0, 0), (v, 0, KEYEVENTF_KEYUP), (ctrl, 0, KEYEVENTF_KEYUP)])


def type_text(text: str, chunk: int = 40):
    """Type arbitrary unicode text into the focused window."""
    for start in range(0, len(text), chunk):
        events = []
        for ch in text[start:start + chunk]:
            units = ch.encode("utf-16-le")
            for i in range(0, len(units), 2):
                scan = int.from_bytes(units[i:i + 2], "little")
                events.append((0, scan, KEYEVENTF_UNICODE))
                events.append((0, scan, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        _send(events)
        time.sleep(0.01)
