"""Writes what one of each item is worth onto the open stash tab in the game.

It only looks at the screen: no key, click or anything else is sent to the game, and no picture is saved or sent anywhere.
"""
import ctypes
import threading
import tkinter as tk
import traceback

from . import capture, stash_watch, winapi
from .stash_view import layouts, number

LOOKING, FOLLOWING = .4, .25                # seconds between two looks: no tab open, tab open
CLEAR = "#010203"                           # this colour is see-through and lets clicks pass
PLATE = "#0c0a0b"
LOW, NORMAL, HIGH, TOP = "#a9a39a", "#f4efe6", "#f2d45c", "#f0923a"     # below .02, .2 and 1 divine, and above
BEST = "#7fe07a"                            # the most valuable item of the tab
GWL_EXSTYLE = -20
STYLE = 0x20 | 0x80 | 0x80000 | 0x8000000   # clicks go through, not in the taskbar, see-through, never takes the focus

for _name, _res, *_args in [("GetWindowLongW", ctypes.c_long, ctypes.c_void_p, ctypes.c_int),
                            ("SetWindowLongW", ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_long)]:
    winapi._declare(winapi.user32, _name, _res, *_args)


def price_text(divine, rate):
    """'3.3 ex', from one divine on '1.2 div'."""
    if divine >= 1 or not rate:
        return number(divine) + " div"
    return number(divine * rate) + " ex" if divine * rate >= .01 else "<0.01 ex"


def labels(slots, book):
    """[(box, text, colour)] for the slots with something in them that can be seen."""
    found, rate = [], book.exalted_rate
    for slot in slots:
        if slot.filled and not slot.covered and slot.name:
            quote, _reason = book.quote({"name": slot.name, "base": slot.name, "rarity": "Currency", "class": "", "group": "Currency",
                                         "identified": True, "corrupted": False, "special": "", "text": ""})
            found.append((slot.box, quote.low if quote else None))
    best = max((v for _box, v in found if v is not None), default=None)
    rows = []
    for box, value in found:
        if value is None:
            rows.append((box, "?", LOW))
        else:
            colour = BEST if value == best and len(found) > 1 else LOW if value < .02 else NORMAL if value < .2 else HIGH if value < 1 else TOP
            rows.append((box, price_text(value, rate), colour))
    return rows


class Watcher(threading.Thread):
    """Looks for the stash. on_view(None) or on_view((area of the game, Tab, [Slot])) is called when something changed."""

    def __init__(self, on_view, on_problem, game=None, grab=capture.grab, trust_covered=True):
        """game: returns the game's area on the screen, or None while it isn't in front. game and grab are test seams."""
        super().__init__(daemon=True, name="stash-watch")
        self.on_view, self.on_problem = on_view, on_problem
        self.game, self.grab, self.trust_covered = game or self._game, grab, trust_covered
        self.stopped = threading.Event()
        self._api, self._hwnd = winapi.Win32Api(), None
        self._data = self._view = None

    def _game(self):
        front = self._api.foreground()
        if front == "game":
            self._hwnd = winapi.user32.GetForegroundWindow()
        return capture.area(self._hwnd) if front else None      # stays while you click on the overlay

    def look(self):
        """One look. Returns the view."""
        area = self.game()
        if not area:
            self._data = None
            return None
        left, top, width, height = stash_watch.region(*area[2:])
        data = self.grab(area[0] + left, area[1] + top, width, height)
        if data == self._data:
            return self._view
        self._data = data
        shot = stash_watch.Shot(left, top, width, height, data, area[2:])
        tab = stash_watch.find(shot, self._view[1] if self._view else None)
        if not tab:
            return None
        slots = stash_watch.read(shot, tab)
        if not self.trust_covered:
            slots = [stash_watch.Slot(s.name, s.box, s.filled, False) for s in slots]
        return area, tab, slots

    def run(self):
        failed = 0
        while not self.stopped.wait(FOLLOWING if self._view else LOOKING):
            try:
                view = self.look()
                failed = 0
            except Exception as problem:
                view, failed = None, failed + 1
                if failed == 5:             # once can happen, for example while the screen is locked
                    if not isinstance(problem, capture.CaptureError):
                        traceback.print_exc()
                    self.on_problem(str(problem) if isinstance(problem, capture.CaptureError) else "Couldn't read the screen.")
            key = view and (view[0], view[1].same, view[2])
            if key != (self._view and (self._view[0], self._view[1].same, self._view[2])) and not self.stopped.is_set():
                self.on_view(view)
            self._view = view


class LivePrices:
    def __init__(self, parent, ctx, on_state, watcher=Watcher):
        self.ctx, self.on_state = ctx, on_state
        self.book = self.view = None
        self.closed = False
        self.window = tk.Toplevel(parent, bg=CLEAR)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True, "-transparentcolor", CLEAR)
        self.canvas = tk.Canvas(self.window, bg=CLEAR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.window.update_idletasks()
        self.hwnd = winapi.top_hwnd(self.window)
        winapi.user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, winapi.user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE) | STYLE)
        hidden = capture.leave_out(self.hwnd)       # or the next look would see our own labels
        self.watcher = watcher(lambda view: self._post(lambda: self._show(view)),
                               lambda text: self._post(lambda: self.on_state("problem: " + text)), trust_covered=hidden)
        self.watcher.start()

    def _post(self, fn):
        self.ctx.post(lambda: None if self.closed else fn())

    def use(self, book):
        self.book = book
        self._show(self.view)

    def _show(self, view):
        self.view = view
        self.canvas.delete("all")
        if not view:
            winapi.hide(self.hwnd)
            return self.on_state("wait")
        (left, top, width, height), tab, slots = view
        for (x, y, w, h), text, colour in labels(slots, self.book) if self.book else ():
            size = max(9, round(h * .215))
            item = self.canvas.create_text(x + w / 2, y + h - 2, text=text, fill=colour, anchor="s", font=("Segoe UI", -size, "bold"))
            x0, y0, x1, y1 = self.canvas.bbox(item)
            self.canvas.tag_lower(self.canvas.create_rectangle(x0 - 1, y0 + size // 5, x1 + 1, y1 - 1, fill=PLATE, outline=PLATE), item)
        self.window.geometry("%dx%d%+d%+d" % (width, height, left, top))
        self.window.update_idletasks()
        if not winapi.is_visible(self.hwnd):
            winapi.show_no_activate(self.hwnd)
        winapi.user32.SetWindowPos(self.hwnd, winapi.top_hwnd(self.ctx.root) if hasattr(self.ctx, "root") else -1, 0, 0, 0, 0,
                                   0x1 | 0x2 | 0x10)      # right behind the overlay, so prices never cover it
        self.on_state(next(x["title"] for x in layouts() if x["id"] == tab.ident))

    def close(self):
        self.closed = True
        self.watcher.stopped.set()
        self.window.destroy()
