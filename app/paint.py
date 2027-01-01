"""Draws pictures, smooth lines and circles into one picture for Tk, with GDI+ that comes with Windows."""
import ctypes
import functools
import tkinter as tk
from ctypes import byref, c_float, c_int, c_void_p

ARGB, PIXELS, SMOOTH, BICUBIC = 0x26200A, 2, 4, 7


@functools.cache
def _gdip():
    dll, token = ctypes.WinDLL("gdiplus"), c_void_p()

    class Startup(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("callback", c_void_p), ("no_thread", c_int), ("no_codecs", c_int)]
    if dll.GdiplusStartup(byref(token), byref(Startup(1, None, 0, 0)), None):
        raise OSError("GDI+ did not start")
    return dll


def _call(name, *args):
    status = getattr(_gdip(), name)(*args)
    if status:
        raise OSError("%s failed with %d" % (name, status))


def _colour(text, alpha=255):
    return ctypes.c_uint32(alpha << 24 | int(text[1:], 16))


@functools.lru_cache(None)
def _picture(path):
    """(image, width, height), kept for as long as the app runs."""
    image, width, height = c_void_p(), ctypes.c_uint32(), ctypes.c_uint32()
    _call("GdipCreateBitmapFromFile", ctypes.c_wchar_p(str(path)), byref(image))
    _call("GdipGetImageWidth", image, byref(width))
    _call("GdipGetImageHeight", image, byref(height))
    return image, width.value, height.value


@functools.lru_cache(None)
def _brightness(light):
    """Settings that make a picture darker or lighter."""
    attributes, matrix = c_void_p(), (c_float * 25)(*[light if i in (0, 6, 12) else 1.0 if i in (18, 24) else 0.0 for i in range(25)])
    _call("GdipCreateImageAttributes", byref(attributes))
    _call("GdipSetImageAttributesColorMatrix", attributes, 1, 1, byref(matrix), None, 0)
    return attributes


_scaled = {}        # {(path, width, height, light, round): image}: shrinking is the slow part, so a redraw uses these again


def _shrunk(path, width, height, light, round_):
    key = path, width, height, light, round_
    if key not in _scaled:
        if len(_scaled) > 250:                          # the window was resized many times
            for old in _scaled.values():
                _gdip().GdipDisposeImage(old)
            _scaled.clear()
        image, w, h = _picture(path)
        small, graphics, clip = c_void_p(), c_void_p(), c_void_p()
        _call("GdipCreateBitmapFromScan0", width, height, 0, ARGB, None, byref(small))
        _call("GdipGetImageGraphicsContext", small, byref(graphics))
        _call("GdipSetInterpolationMode", graphics, BICUBIC)
        _call("GdipSetPixelOffsetMode", graphics, 4)
        if round_:
            _call("GdipCreatePath", 0, byref(clip))
            _call("GdipAddPathEllipse", clip, c_float(0), c_float(0), c_float(width), c_float(height))
            _call("GdipSetClipPath", graphics, clip, 0)
            _gdip().GdipDeletePath(clip)
        _call("GdipDrawImageRectRect", graphics, image, c_float(0), c_float(0), c_float(width), c_float(height),
              c_float(0), c_float(0), c_float(w), c_float(h), PIXELS, _brightness(light), None, None)
        _gdip().GdipDeleteGraphics(graphics)
        _scaled[key] = small
    return _scaled[key]


class Painting:
    """with Painting(width, height, colour) as p: ...; then p.photo(widget)"""

    def __init__(self, width, height, colour):
        self.width, self.height = width, height
        self.pixels = ctypes.create_string_buffer(width * height * 4)
        self.bitmap, self.graphics = c_void_p(), c_void_p()
        _call("GdipCreateBitmapFromScan0", width, height, width * 4, ARGB, self.pixels, byref(self.bitmap))
        _call("GdipGetImageGraphicsContext", self.bitmap, byref(self.graphics))
        _call("GdipSetSmoothingMode", self.graphics, SMOOTH)
        _call("GdipGraphicsClear", self.graphics, _colour(colour))

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        _gdip().GdipDeleteGraphics(self.graphics)
        _gdip().GdipDisposeImage(self.bitmap)

    def picture(self, path, x, y, width, light=1.0, round_=False):
        """Centred on x, y. round_: only the circle that fits in it."""
        _image, w, h = _picture(path)
        width, height = max(1, round(width)), max(1, round(width * h / w))
        _call("GdipDrawImageRectI", self.graphics, _shrunk(path, width, height, light, round_), round(x - width / 2), round(y - height / 2), width, height)

    def line(self, points, colour, width, alpha=255):
        pen, flat = c_void_p(), [v for point in points for v in point]
        _call("GdipCreatePen1", _colour(colour, alpha), c_float(width), 2, byref(pen))
        _call("GdipDrawLines", self.graphics, pen, (c_float * len(flat))(*flat), len(points))
        _gdip().GdipDeletePen(pen)

    def circle(self, x, y, size, colour, alpha=255):
        brush = c_void_p()
        _call("GdipCreateSolidFill", _colour(colour, alpha), byref(brush))
        _call("GdipFillEllipse", self.graphics, brush, c_float(x - size / 2), c_float(y - size / 2), c_float(size), c_float(size))
        _gdip().GdipDeleteBrush(brush)

    def photo(self, widget):
        _call("GdipFlush", self.graphics, 1)
        raw, rgb = self.pixels.raw, bytearray(self.width * self.height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]
        return tk.PhotoImage(master=widget, data=b"P6 %d %d 255 " % (self.width, self.height) + bytes(rgb), format="ppm")
