"""Takes a picture of the game window from the screen. Sends nothing to the game."""
import ctypes
import struct
import zlib
from ctypes import wintypes as w
from dataclasses import dataclass

from . import winapi

user32 = winapi.user32
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

ENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
SRCCOPY = 0x00CC0020
HIDE_FROM_CAPTURE = 0x11  # WDA_EXCLUDEFROMCAPTURE, Windows 10 2004 and later


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                ("biClrImportant", w.DWORD)]


for _dll, _name, _res, *_args in [
    (user32, "EnumWindows", w.BOOL, ENUMPROC, w.LPARAM),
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
    (dwmapi, "DwmFlush", ctypes.c_long),
]:
    winapi._declare(_dll, _name, _res, *_args)


class CaptureError(Exception):
    """The message is shown to the user."""


@dataclass
class Picture:
    width: int
    height: int
    rgb: bytes

    def crop(self, left, top, width, height):
        left, top = max(0, left), max(0, top)
        width, height = min(width, self.width - left), min(height, self.height - top)
        rows = [self.rgb[(y * self.width + left) * 3:(y * self.width + left + width) * 3]
                for y in range(top, top + height)]
        return Picture(width, height, b"".join(rows))

    def is_blank(self):
        """True for the black picture Windows returns when a window can't be captured."""
        return max(self.rgb[::97], default=0) < 8

    def png(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        stride = self.width * 3
        raw = b"".join(b"\0" + self.rgb[y * stride:(y + 1) * stride] for y in range(self.height))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 4)) + chunk(b"IEND", b""))


def find_game():
    """Window handle of PoE2, or None."""
    found = []

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            if title.value:
                pid = w.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if winapi.is_poe2(winapi.Win32Api._exe_path(pid.value), title.value):
                    found.append(hwnd)
                    return False
        return True
    user32.EnumWindows(ENUMPROC(each), 0)
    return found[0] if found else None


def grab_rect(left, top, width, height):
    screen = user32.GetDC(None)
    memory = bitmap = old = None
    try:
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
        bits = ctypes.c_void_p()
        memory = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not memory or not bitmap:
            raise CaptureError("Windows couldn't make room for the picture. Try again.")
        old = gdi32.SelectObject(memory, bitmap)
        if not gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, SRCCOPY):
            raise CaptureError("Windows didn't allow a picture of the screen.")
        gdi32.GdiFlush()
        bgrx = ctypes.string_at(bits, width * height * 4)
    finally:
        if old:
            gdi32.SelectObject(memory, old)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory:
            gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgrx[2::4], bgrx[1::4], bgrx[0::4]
    return Picture(width, height, bytes(rgb))


def game_picture(overlay=None):
    """The game's picture without the overlay (its window handle) in it."""
    game = find_game()
    if not game:
        raise CaptureError("Path of Exile 2 isn't running.")
    if user32.IsIconic(game):
        raise CaptureError("The game is minimised. Open your stash tab first.")
    rect, corner = w.RECT(), w.POINT(0, 0)
    user32.GetClientRect(game, ctypes.byref(rect))
    user32.ClientToScreen(game, ctypes.byref(corner))
    if rect.right < 640 or rect.bottom < 360:
        raise CaptureError("The game window is too small to read.")
    shown = bool(overlay and winapi.is_visible(overlay))
    excluded = shown and bool(user32.SetWindowDisplayAffinity(overlay, HIDE_FROM_CAPTURE))
    if shown and not excluded:
        winapi.hide(overlay)
    try:
        if shown:
            for _ in range(3):  # let the screen redraw without the overlay
                dwmapi.DwmFlush()
        picture = grab_rect(corner.x, corner.y, rect.right, rect.bottom)
    finally:
        if excluded:
            user32.SetWindowDisplayAffinity(overlay, 0)
        elif shown:
            winapi.show_no_activate(overlay)
    if picture.is_blank():
        raise CaptureError("The picture came out black. Set the game to Windowed Fullscreen and try again.")
    return picture
