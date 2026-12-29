"""Windows plumbing: hotkeys, clipboard, foreground detection, monitors.

Logic (parse_hotkey, copy_item, clamp_rect, HotkeyService) talks to an `api` object, so tests
can use a fake and never touch the real game or clipboard.
"""
import ctypes
import ntpath
import threading
import time
from ctypes import wintypes as w

APP_NAME = "Path of Ba'al"
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)


def _declare(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, argtypes


for _name, _res, *_args in [
    ("GetForegroundWindow", w.HWND),
    ("GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)),
    ("GetWindowTextW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int),
    ("GetAncestor", w.HWND, w.HWND, w.UINT),
    ("IsWindowVisible", w.BOOL, w.HWND),
    ("ShowWindow", w.BOOL, w.HWND, ctypes.c_int),
    ("SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT),
    ("RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT),
    ("UnregisterHotKey", w.BOOL, w.HWND, ctypes.c_int),
    ("PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT),
    ("DispatchMessageW", LRESULT, ctypes.POINTER(w.MSG)),
    ("MsgWaitForMultipleObjects", w.DWORD, w.DWORD, ctypes.c_void_p, w.BOOL, w.DWORD, w.DWORD),
    ("CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID),
    ("DestroyWindow", w.BOOL, w.HWND),
    ("SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int),
    ("MapVirtualKeyW", w.UINT, w.UINT, w.UINT),
    ("GetAsyncKeyState", ctypes.c_short, ctypes.c_int),
    ("OpenClipboard", w.BOOL, w.HWND),
    ("CloseClipboard", w.BOOL),
    ("EmptyClipboard", w.BOOL),
    ("GetClipboardData", w.HANDLE, w.UINT),
    ("SetClipboardData", w.HANDLE, w.UINT, w.HANDLE),
    ("IsClipboardFormatAvailable", w.BOOL, w.UINT),
    ("GetClipboardSequenceNumber", w.DWORD),
    ("RegisterClipboardFormatW", w.UINT, w.LPCWSTR),
    ("EnumDisplayMonitors", w.BOOL, w.HDC, ctypes.POINTER(w.RECT), MONITORENUMPROC, w.LPARAM),
    ("GetMonitorInfoW", w.BOOL, w.HMONITOR, ctypes.POINTER(MONITORINFO)),
    ("MessageBoxW", ctypes.c_int, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT),
]:
    _declare(user32, _name, _res, *_args)

for _name, _res, *_args in [
    ("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD),
    ("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)),
    ("CloseHandle", w.BOOL, w.HANDLE),
    ("GetCurrentProcessId", w.DWORD),
    ("GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t),
    ("GlobalFree", w.HGLOBAL, w.HGLOBAL),
    ("GlobalLock", w.LPVOID, w.HGLOBAL),
    ("GlobalUnlock", w.BOOL, w.HGLOBAL),
    ("GlobalSize", ctypes.c_size_t, w.HGLOBAL),
    ("CreateEventW", w.HANDLE, w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR),
    ("SetEvent", w.BOOL, w.HANDLE),
    ("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD),
]:
    _declare(kernel32, _name, _res, *_args)

CF_UNICODETEXT = 13
VK_SHIFT, VK_CONTROL, VK_MENU, VK_C = 0x10, 0x11, 0x12, 0x43
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 1, 2, 4, 0x4000
WM_HOTKEY = 0x0312
QS_ALLINPUT = 0x04FF
HWND_MESSAGE = -3
ERROR_ALREADY_EXISTS = 183
ERROR_HOTKEY_ALREADY_REGISTERED = 1409


class ClipboardBusy(Exception):
    """Another program kept the clipboard open."""


# ---------------------------------------------------------------- hotkey names

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT}
_KEYS = {"space": 0x20, "tab": 0x09, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
         "pageup": 0x21, "pagedown": 0x22, "`": 0xC0}
_KEYS.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
_KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})


def parse_hotkey(text):
    """'ctrl+d' -> (modifier flags, virtual key). Raises ValueError with a readable reason."""
    parts = [p.strip().lower() for p in str(text).split("+")]
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in _MODS:
            raise ValueError(f"Unknown modifier '{m}' in '{text}'. Use ctrl, alt or shift.")
        flags |= _MODS[m]
    if key not in _KEYS:
        raise ValueError(f"Unknown key in '{text}'. Try something like ctrl+d or f5.")
    is_f = key[0] == "f" and len(key) > 1
    if not is_f and not flags & (MOD_CONTROL | MOD_ALT):
        raise ValueError(f"'{text}' needs ctrl or alt, or it would block normal typing.")
    if flags == MOD_CONTROL and _KEYS[key] == VK_C:
        raise ValueError("ctrl+c is what the game uses to copy items, pick another key.")
    return flags, _KEYS[key]


# ---------------------------------------------------------------- game detection

GAME_EXES = {"pathofexile.exe", "pathofexile_x64.exe", "pathofexilesteam.exe", "pathofexile_x64steam.exe",
             "pathofexileegs.exe", "pathofexile_x64egs.exe"}


def is_poe2(exe_path, title):
    """PoE1 ships the same exe names, so the install folder or window title must also say 2."""
    if ntpath.basename(exe_path or "").lower() not in GAME_EXES:
        return False
    folder = ntpath.dirname(exe_path).lower().replace(" ", "")
    return "pathofexile2" in folder or (title or "").strip().lower() == "path of exile 2"


# ---------------------------------------------------------------- monitors

def clamp_rect(x, y, width, height, monitors):
    """Fit a window rect fully inside the best matching monitor. monitors: [(l, t, r, b)]."""
    if not monitors:
        return x, y, width, height

    def score(m):
        l, t, r, b = m
        overlap = max(0, min(x + width, r) - max(x, l)) * max(0, min(y + height, b) - max(y, t))
        dx, dy = x + width / 2 - (l + r) / 2, y + height / 2 - (t + b) / 2
        return overlap, -(dx * dx + dy * dy)

    l, t, r, b = max(monitors, key=score)
    width, height = min(width, r - l), min(height, b - t)
    return max(l, min(x, r - width)), max(t, min(y, b - height)), width, height


def monitor_work_areas():
    areas = []

    def each(handle, _dc, _rect, _data):
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcWork
            areas.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(each), 0)
    return areas


def set_dpi_aware():
    """System DPI aware: Tk 8.6 cannot rescale itself when moved between monitors."""
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.restype, fn.argtypes = w.BOOL, [w.HANDLE]
        if fn(-2):
            return
    except AttributeError:
        pass
    user32.SetProcessDPIAware()


# ---------------------------------------------------------------- overlay window

def top_hwnd(widget):
    return user32.GetAncestor(widget.winfo_id(), 2)


def show_no_activate(hwnd):
    """Show on top without taking keyboard focus from the game."""
    user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # TOPMOST, NOSIZE|NOMOVE|NOACTIVATE


def hide(hwnd):
    user32.ShowWindow(hwnd, 0)


def is_visible(hwnd):
    return bool(user32.IsWindowVisible(hwnd))


def message_box(text, title=APP_NAME):
    user32.MessageBoxW(None, text, title, 0x10 | 0x10000)


class SingleInstance:
    """Named event. A second launch signals the first one to show itself, then exits."""

    def __init__(self, name="Local\\poe2-overlay-show"):
        self.handle = kernel32.CreateEventW(None, False, False, name)
        self.is_first = ctypes.get_last_error() != ERROR_ALREADY_EXISTS
        if not self.is_first:
            kernel32.SetEvent(self.handle)

    def signalled(self):
        return kernel32.WaitForSingleObject(self.handle, 0) == 0

    def close(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


# ---------------------------------------------------------------- real API

class Win32Api:
    """Create and use on one thread: hotkeys and the clipboard window belong to it."""

    now = staticmethod(time.monotonic)

    def __init__(self):
        self.hwnd = None
        self._exe_cache = (None, None)

    def open(self):
        # EmptyClipboard needs a real owner window, or SetClipboardData fails.
        self.hwnd = user32.CreateWindowExW(0, "STATIC", "poe2-overlay", 0, 0, 0, 0, 0,
                                           HWND_MESSAGE, None, None, None)

    def close(self):
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None

    # -- foreground
    def foreground(self):
        """'game', 'overlay' or None."""
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == kernel32.GetCurrentProcessId():
            return "overlay"
        key = (hwnd, pid.value)
        if self._exe_cache[0] != key:
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            self._exe_cache = (key, is_poe2(self._exe_path(pid.value), title.value))
        return "game" if self._exe_cache[1] else None

    @staticmethod
    def _exe_path(pid):
        process = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not process:
            return ""
        try:
            size = w.DWORD(32768)
            buf = ctypes.create_unicode_buffer(size.value)
            ok = kernel32.QueryFullProcessImageNameW(process, 0, buf, ctypes.byref(size))
            return buf.value if ok else ""
        finally:
            kernel32.CloseHandle(process)

    # -- hotkeys
    def register(self, ident, flags, vk):
        """0 on success, otherwise the Windows error code."""
        if user32.RegisterHotKey(None, ident, flags | MOD_NOREPEAT, vk):
            return 0
        return ctypes.get_last_error() or -1

    def unregister(self, ident):
        user32.UnregisterHotKey(None, ident)

    def poll_hotkeys(self, timeout):
        """Wait up to timeout seconds, return the ids of hotkeys pressed."""
        user32.MsgWaitForMultipleObjects(0, None, False, int(timeout * 1000), QS_ALLINPUT)
        msg, pressed = w.MSG(), []
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            if msg.message == WM_HOTKEY:
                pressed.append(int(msg.wParam))
            else:
                user32.DispatchMessageW(ctypes.byref(msg))
        return pressed

    def sleep(self, seconds):
        """Sleep but keep answering sent messages.

        After we restore the clipboard we own it, so when the game empties it Windows *sends* us
        WM_DESTROYCLIPBOARD and the game waits for the reply. A plain sleep would freeze the game.
        """
        end = time.monotonic() + seconds
        msg = w.MSG()
        while True:
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # delivers sent messages
            left = end - time.monotonic()
            if left <= 0:
                return
            user32.MsgWaitForMultipleObjects(0, None, False, max(1, int(left * 1000)), QS_ALLINPUT)

    # -- keyboard
    def ctrl_down(self):
        return bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)

    def other_modifier_down(self):
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_SHIFT, VK_MENU))

    def send_copy(self):
        """One Ctrl+C. If the player already holds Ctrl, only C is sent so Ctrl stays held."""
        keys = [(VK_C, 0), (VK_C, 2)]
        if not self.ctrl_down():
            keys = [(VK_CONTROL, 0), *keys, (VK_CONTROL, 2)]
        events = (INPUT * len(keys))()
        for event, (vk, flags) in zip(events, keys):
            event.type = 1
            event.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
        return user32.SendInput(len(keys), events, ctypes.sizeof(INPUT)) == len(keys)

    # -- clipboard
    def clipboard_seq(self):
        return user32.GetClipboardSequenceNumber()

    def _open_clipboard(self):
        for _ in range(15):
            if user32.OpenClipboard(self.hwnd):
                return
            self.sleep(0.01)
        raise ClipboardBusy

    def get_text(self):
        """Clipboard text, or None when it holds no text. Raises ClipboardBusy."""
        self._open_clipboard()
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            pointer = kernel32.GlobalLock(handle) if handle else None
            if not pointer:
                return None
            try:
                raw = ctypes.string_at(pointer, kernel32.GlobalSize(handle) // 2 * 2)
                return raw.decode("utf-16-le", "replace").split("\0", 1)[0]
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def set_text(self, text):
        self._open_clipboard()
        try:
            user32.EmptyClipboard()
            ok = self._put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le", "replace"))
            # The restored text may have been a password: keep it out of clipboard history and sync.
            for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory",
                         "CanUploadToCloudClipboard"):
                self._put(user32.RegisterClipboardFormatW(name), b"\0\0\0\0")
            return ok
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _put(fmt, data):
        memory = kernel32.GlobalAlloc(0x0002, len(data))
        if not memory:
            return False
        ctypes.memmove(kernel32.GlobalLock(memory), data, len(data))
        kernel32.GlobalUnlock(memory)
        if user32.SetClipboardData(fmt, memory):
            return True  # Windows owns the memory now
        kernel32.GlobalFree(memory)
        return False


# ---------------------------------------------------------------- copy flow

NO_ITEM = ("Nothing was copied. Point at an item and try again. If the game runs as administrator, "
           "the overlay must too.")
BUSY = "Another program is using the clipboard, try again."


def copy_item(api, timeout=0.5, modifier_timeout=1.0):
    """Copy the hovered item from the game. Returns (text, error); exactly one is None.

    Sends at most one Ctrl+C and puts the previous clipboard text back.
    """
    if api.foreground() != "game":
        return None, "Point at an item in the game, then press the price key."
    end = api.now() + modifier_timeout
    while api.other_modifier_down():  # Alt or Shift held would change what Ctrl+C means
        if api.now() >= end:
            return None, "Let go of Alt and Shift to price check."
        api.sleep(0.01)
    try:
        previous = api.get_text()
    except ClipboardBusy:
        return None, BUSY
    if api.foreground() != "game":
        return None, "The game lost focus, try again."

    before = api.clipboard_seq()
    if not api.send_copy():
        return None, NO_ITEM
    text, busy, end = None, False, api.now() + timeout
    while text is None and api.now() < end:
        api.sleep(0.01)
        if api.clipboard_seq() == before:
            continue
        try:
            text, busy = api.get_text() or None, False
        except ClipboardBusy:
            busy = True
    after = api.clipboard_seq()
    if after == before:
        return None, NO_ITEM
    # Skip the restore if something else was copied in the meantime.
    if previous is not None and api.clipboard_seq() == after:
        try:
            api.set_text(previous)
        except ClipboardBusy:
            pass
    if text is None:
        return None, BUSY if busy else NO_ITEM
    return text, None


# ---------------------------------------------------------------- hotkey thread

class HotkeyService(threading.Thread):
    """Owns the hotkeys and their message loop.

    bindings: {"price": "ctrl+d", "guide": "ctrl+g", "scan": "ctrl+shift+s"}. Callbacks run on this thread:
    on_item(text), on_guide(), on_scan(), on_error(text), on_show(), on_copying(active, clipboard sequence number).
    """

    NAMES = ("price", "guide", "scan")

    def __init__(self, bindings, on_item, on_guide, on_error, on_show=None, on_copying=None, instance=None, api_factory=Win32Api,
                 on_scan=None):
        super().__init__(name="hotkeys", daemon=True)
        self._bindings = dict(bindings)
        self._changed = threading.Event()
        self._halt = threading.Event()
        self._on_item, self._on_guide = on_item, on_guide
        self._on_error, self._on_show = on_error, on_show
        self._on_scan = on_scan
        self._on_copying = on_copying or (lambda active, seq: None)
        self._instance = instance
        self._api_factory = api_factory
        self._registered = []
        self._reported = set()

    def rebind(self, bindings):
        self._bindings = dict(bindings)
        self._changed.set()

    def stop(self, timeout=2):
        self._halt.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout)

    def run(self):
        api = self._api_factory()
        api.open()
        try:
            while not self._halt.is_set():
                self.step(api)
        finally:
            self._unregister(api)
            api.close()

    def step(self, api):
        if self._instance and self._on_show and self._instance.signalled():
            self._on_show()
        if self._changed.is_set():
            self._changed.clear()
            self._reported.clear()
            self._unregister(api)
            self._active = False
        want = api.foreground() is not None
        if want and not getattr(self, "_active", False):
            self._register(api)
        elif not want and getattr(self, "_active", False):
            self._unregister(api)
        self._active = want
        for ident in api.poll_hotkeys(0.1):
            self._pressed(api, ident)

    def _register(self, api):
        for ident, name in enumerate(self.NAMES, 1):
            text = self._bindings.get(name)
            if name == "scan" and not (text and self._on_scan):
                continue
            try:
                code = api.register(ident, *parse_hotkey(text))
            except ValueError as exc:
                self._report(name, str(exc))
                continue
            if code == 0:
                self._registered.append(ident)
                self._reported.discard(name)
            elif code == ERROR_HOTKEY_ALREADY_REGISTERED:
                self._report(name, f"{text} is already used by another program. Pick another {name} key in Settings.")
            else:
                self._report(name, f"Windows refused the {name} key {text} (error {code}).")

    def _report(self, name, message):
        if name not in self._reported:  # once, not on every alt-tab
            self._reported.add(name)
            self._on_error(message)

    def _unregister(self, api):
        for ident in self._registered:
            api.unregister(ident)
        self._registered = []

    def _pressed(self, api, ident):
        if ident == 2:
            self._on_guide()
        elif ident == 3:
            self._on_scan()
        elif ident == 1:
            self._on_copying(True, api.clipboard_seq())
            try:
                text, error = copy_item(api)
            finally:
                self._on_copying(False, api.clipboard_seq())
            if error:
                self._on_error(error)
            else:
                self._on_item(text)
