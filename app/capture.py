"""Pictures of a part of the screen, kept in memory only. Sends nothing to the game."""
import ctypes
from ctypes import wintypes as w

from . import winapi

user32 = winapi.user32
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

SRCCOPY = 0x00CC0020
HIDE_FROM_CAPTURE = 0x11  # WDA_EXCLUDEFROMCAPTURE, Windows 10 2004 and later


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                ("biClrImportant", w.DWORD)]


for _dll, _name, _res, *_args in [
    (user32, "IsIconic", w.BOOL, w.HWND),
    (user32, "GetClientRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)),
    (user32, "ClientToScreen", w.BOOL, w.HWND, ctypes.POINTER(w.POINT)),
    (user32, "GetDC", w.HDC, w.HWND),
    (user32, "ReleaseDC", ctypes.c_int, w.HWND, w.HDC),
    (user32, "SetWindowDisplayAffinity", w.BOOL, w.HWND, w.DWORD),
    (gdi32, "CreateCompatibleDC", w.HDC, w.HDC),
    (gdi32, "DeleteDC", w.BOOL, w.HDC),
    (gdi32, "CreateDIBSection", w.HBITMAP, w.HDC, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p),
     w.HANDLE, w.DWORD),
    (gdi32, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ),
    (gdi32, "DeleteObject", w.BOOL, w.HGDIOBJ),
    (gdi32, "BitBlt", w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HDC,
     ctypes.c_int, ctypes.c_int, w.DWORD),
    (gdi32, "GdiFlush", w.BOOL),
]:
    winapi._declare(_dll, _name, _res, *_args)


class CaptureError(Exception):
    """The message is shown to the user."""


def area(hwnd):
    """(left, top, width, height) of the inside of a window on the screen, or None when nothing of it shows."""
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    rect, corner = w.RECT(), w.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    user32.ClientToScreen(hwnd, ctypes.byref(corner))
    return (corner.x, corner.y, rect.right, rect.bottom) if rect.right >= 640 and rect.bottom >= 360 else None


def leave_out(hwnd):
    """Keeps a window out of every picture of the screen. False on Windows older than 10 version 2004."""
    return bool(user32.SetWindowDisplayAffinity(hwnd, HIDE_FROM_CAPTURE))


def grab(left, top, width, height):
    """4 bytes per pixel: blue, green, red, unused."""
    screen = user32.GetDC(None)
    memory = bitmap = old = None
    try:
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
        bits = ctypes.c_void_p()
        memory = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not memory or not bitmap:
            raise CaptureError("Windows couldn't make room for the picture.")
        old = gdi32.SelectObject(memory, bitmap)
        if not gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, SRCCOPY):
            raise CaptureError("Windows didn't allow a picture of the screen.")
        gdi32.GdiFlush()
        return ctypes.string_at(bits, width * height * 4)
    finally:
        if old:
            gdi32.SelectObject(memory, old)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory:
            gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
