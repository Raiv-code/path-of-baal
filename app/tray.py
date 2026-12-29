"""The icon beside the clock (Windows puts it under "Show hidden icons"). Runs on its own thread."""
import ctypes
import threading
import traceback
from ctypes import wintypes as w
from pathlib import Path

from .winapi import APP_NAME, LRESULT, _declare, kernel32, user32

ICON = Path(__file__).with_name("icon.ico")
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
WM_DESTROY, WM_CLOSE, WM_CONTEXTMENU, WM_LBUTTONUP, WM_RBUTTONUP = 0x02, 0x10, 0x7B, 0x202, 0x205
WM_TRAY = 0x8001
ADD, MODIFY, DELETE = 0, 1, 2


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HANDLE), ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
                ("uCallbackMessage", w.UINT), ("hIcon", w.HANDLE), ("szTip", w.WCHAR * 128), ("dwState", w.DWORD),
                ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64),
                ("dwInfoFlags", w.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HANDLE)]


for _name, _res, *_args in [
    ("DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
    ("RegisterClassW", w.WORD, ctypes.POINTER(WNDCLASS)),
    ("UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE),
    ("RegisterWindowMessageW", w.UINT, w.LPCWSTR),
    ("GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT),
    ("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
    ("PostQuitMessage", None, ctypes.c_int),
    ("LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT),
    ("DestroyIcon", w.BOOL, w.HANDLE),
    ("GetSystemMetrics", ctypes.c_int, ctypes.c_int),
    ("CreatePopupMenu", w.HMENU),
    ("AppendMenuW", w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR),
    ("TrackPopupMenu", w.BOOL, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID),
    ("DestroyMenu", w.BOOL, w.HMENU),
    ("GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT)),
    ("SetForegroundWindow", w.BOOL, w.HWND),
]:
    _declare(user32, _name, _res, *_args)
_declare(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATA))
_declare(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)


class Tray(threading.Thread):
    """menu: [(label, callback)], None for a line. Callbacks run on this thread."""

    def __init__(self, menu, on_click, tip=APP_NAME, icon=ICON):
        super().__init__(name="tray", daemon=True)
        self.menu, self.on_click, self.tip, self.icon = menu, on_click, tip, icon
        self.hwnd, self.added, self.ready = None, False, threading.Event()

    def stop(self, timeout=2):
        self.ready.wait(timeout)
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout)

    def run(self):
        module, name = kernel32.GetModuleHandleW(None), "poe2-overlay-tray-%d" % id(self)
        self._proc = WNDPROC(self._message)  # kept: Windows calls it for as long as the window lives
        self._taskbar = user32.RegisterWindowMessageW("TaskbarCreated")
        kind = WNDCLASS(lpfnWndProc=self._proc, hInstance=module, lpszClassName=name)
        user32.RegisterClassW(ctypes.byref(kind))
        # A normal hidden window, because message-only windows are not told when the taskbar restarts.
        self.hwnd = user32.CreateWindowExW(0x80, name, self.tip, 0x80000000, 0, 0, 0, 0, None, None, module, None)
        small = user32.GetSystemMetrics(49), user32.GetSystemMetrics(50)
        self._icon = user32.LoadImageW(None, str(self.icon), 1, *small, 0x10)  # IMAGE_ICON, from a file
        self._notify(ADD)
        self.ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnregisterClassW(name, module)
        if self._icon:
            user32.DestroyIcon(self._icon)

    def _notify(self, action):
        data = NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), hWnd=self.hwnd, uID=1, uFlags=1 | 2 | 4,
                              uCallbackMessage=WM_TRAY, hIcon=self._icon, szTip=self.tip)
        self.added = bool(shell32.Shell_NotifyIconW(action, ctypes.byref(data))) and action != DELETE

    def _message(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_TRAY:
                if lparam == WM_LBUTTONUP:
                    self.on_click()
                elif lparam in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu()
                return 0
            if message == self._taskbar:  # Explorer restarted and forgot every icon
                self._notify(ADD)
                return 0
            if message == WM_DESTROY:
                self._notify(DELETE)
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            traceback.print_exc()
            return 0
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)  # WM_CLOSE destroys the window

    def _show_menu(self):
        menu, at = user32.CreatePopupMenu(), w.POINT()
        for number, entry in enumerate(self.menu, 1):
            user32.AppendMenuW(menu, 0 if entry else 0x800, number if entry else 0, entry[0] if entry else None)
        user32.GetCursorPos(ctypes.byref(at))
        user32.SetForegroundWindow(self.hwnd)  # or the menu stays open when the user clicks elsewhere
        chosen = user32.TrackPopupMenu(menu, 0x100 | 0x02, at.x, at.y, 0, self.hwnd, None)  # RETURNCMD, RIGHTBUTTON
        user32.DestroyMenu(menu)
        if chosen:
            self.menu[chosen - 1][1]()
