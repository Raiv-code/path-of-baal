"""Widgets shared by the panels."""
import tkinter as tk

from . import theme as t


class DarkScrollbar(tk.Canvas):
    """Drop-in vertical scrollbar. Windows ignores colours on tk.Scrollbar, which stays white."""

    def __init__(self, parent, command=None, orient="vertical", **_ignored):
        super().__init__(parent, width=10, bg=t.PANEL, highlightthickness=0, bd=0, takefocus=0)
        self._command = command
        self._range = (0.0, 1.0)
        self._grab = None
        self._thumb = self.create_rectangle(0, 0, 0, 0, fill=t.BORDER, outline="")
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda _e: self._release())

    def configure(self, cnf=None, **kw):
        if "command" in kw:
            self._command = kw.pop("command")
        return super().configure(cnf, **kw) if cnf or kw else None

    config = configure

    def set(self, first, last):
        self._range = (float(first), float(last))
        self._draw()

    def get(self):
        return self._range

    def _span(self):
        """Thumb top and height in pixels, never too small to grab."""
        height = max(1, self.winfo_height())
        first, last = self._range
        size = min(height, max(24, (last - first) * height))
        free = 1 - (last - first)
        return (first / free * (height - size) if free > 0 else 0), size

    def _draw(self):
        top, size = self._span()
        hidden = self._range[0] <= 0 and self._range[1] >= 1
        self.coords(self._thumb, 2, top, max(3, self.winfo_width() - 2), top + size)
        self.itemconfigure(self._thumb, state="hidden" if hidden else "normal")

    def _press(self, event):
        top, size = self._span()
        # A click beside the thumb jumps there and keeps dragging from its middle.
        self._grab = event.y - top if top <= event.y <= top + size else size / 2
        self.itemconfigure(self._thumb, fill=t.ACCENT)
        self._drag(event)

    def _drag(self, event):
        if self._grab is None or not self._command:
            return
        first, last = self._range
        _top, size = self._span()
        room = max(1, self.winfo_height() - size)
        fraction = min(1.0, max(0.0, (event.y - self._grab) / room)) * (1 - (last - first))
        self._command("moveto", fraction)

    def _release(self):
        self._grab = None
        self.itemconfigure(self._thumb, fill=t.BORDER)
