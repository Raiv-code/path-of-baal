"""Prices on the stash in the game: finding the open tab, which slots are filled, and the labels. The pictures are drawn here."""
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from app import capture, live_prices, ninja, stash_watch, winapi
from app.config import Config

LINE, DARK, EMPTY, GROUND, ITEM, WALL = (70, 90, 100), (8, 9, 9), (20, 22, 24), (55, 14, 14), (180, 220, 240), (30, 40, 34)
PAGES = [(ident, number) for ident, number, _page in stash_watch._pages()]


def draw(ident, number, filled=(), height=1080, dx=0, dy=0, cover=None, width=None):
    """Shot of a game with this tab open. cover: a box in the game window with a tooltip on it."""
    width = width or height * 16 // 9
    left, top, w, h = stash_watch.region(width, height)
    data, s = bytearray(bytes([*WALL, 0]) * (w * h)), height / stash_watch.HEIGHT

    def fill(x0, y0, x1, y1, colour):
        x0, y0, x1, y1 = max(0, round(x0) - left), max(0, round(y0) - top), min(w, round(x1) - left), min(h, round(y1) - top)
        for y in range(y0, y1):
            data[(y * w + x0) * 4:(y * w + x1) * 4] = bytes([*colour, 0]) * max(0, x1 - x0)
    page = next(p for i, n, p in stash_watch._pages() if (i, n) == (ident, number))
    for index, (_name, cx, cy, sw, sh, hidden) in enumerate(stash_watch._boxes(page, dx, dy)):
        if hidden and index not in filled:
            continue
        for grow, colour in ((4.5, LINE), (0, DARK), (-5, GROUND if index in filled else EMPTY)):
            fill((cx - sw / 2 - grow) * s, (cy - sh / 2 - grow) * s, (cx + sw / 2 + grow) * s, (cy + sh / 2 + grow) * s, colour)
        if index in filled:
            fill((cx - sw * .2) * s, (cy - sh * .2) * s, (cx + sw * .2) * s, (cy + sh * .2) * s, ITEM)
    if cover:
        fill(*cover, (6, 6, 6))
    return stash_watch.Shot(left, top, w, h, bytes(data), (width, height))


def book(**prices):
    return ninja.PriceBook("L", {"Currency": {"time": time.time(), "rates": {"exalted": 100.0}, "rows": [
        [name.replace("_", " "), value, 1000] for name, value in prices.items()]}})


class Finding(unittest.TestCase):
    def test_every_tab(self):
        for ident, number in PAGES:
            shot = draw(ident, number, {0, 3, 5})
            tab = stash_watch.find(shot)
            self.assertIsNotNone(tab, (ident, number))
            self.assertEqual(tab.same, (ident, number, 0, 0))
            slots = stash_watch.read(shot, tab)
            self.assertEqual({i for i, s in enumerate(slots) if s.filled}, {0, 3, 5}, (ident, number))
            self.assertFalse(any(s.covered for s in slots), (ident, number))

    def test_sizes_folder_and_controller(self):
        for height in (900, 1440, 2160):
            self.assertEqual(stash_watch.find(draw("currency", 0, {1}, height)).same, ("currency", 0, 0, 0), height)
        self.assertEqual(stash_watch.find(draw("ritual", 0, {1}, dy=stash_watch.FOLDER)).dy, stash_watch.FOLDER)
        self.assertEqual(stash_watch.find(draw("breach", 0, {1}, 1440, *stash_watch.CONTROLLER)).dx, stash_watch.CONTROLLER[0])
        wide = stash_watch.find(draw("abyss", 0, {1}, 1440, 298 + 440, 55, width=3440))
        self.assertEqual(wide.dx, 298 + 440)

    def test_nothing_open(self):
        shot = draw("currency", 0)
        for colour in (WALL, (255, 255, 255), (0, 0, 0)):
            shot.data = bytes([*colour, 0]) * (shot.width * shot.height)
            self.assertIsNone(stash_watch.find(shot))

    def test_tooltip(self):
        everything = set(range(51))
        whole = draw("currency", 0, everything)
        tab = stash_watch.find(whole)
        box = stash_watch.read(whole, tab)[24].box
        shot = draw("currency", 0, everything, cover=(box[0] - 5, box[1] - 5, box[0] + 330, box[1] + 260))
        self.assertEqual(stash_watch.find(shot, tab).same, tab.same)
        slots = stash_watch.read(shot, tab)
        self.assertFalse(slots[24].filled and not slots[24].covered)
        self.assertTrue(slots[0].filled and not slots[0].covered)


class Labels(unittest.TestCase):
    def test_text(self):
        for divine, text in ((2.5, "2.5 div"), (1, "1 div"), (.5, "50 ex"), (.0123, "1.23 ex"), (.00001, "<0.01 ex")):
            self.assertEqual(live_prices.price_text(divine, 100), text)
        self.assertEqual(live_prices.price_text(.5, None), "0.5 div")

    def test_colours_and_left_out_slots(self):
        def slot(name, filled=True, covered=False):
            return stash_watch.Slot(name, (0, 0, 52, 52), filled, covered)
        rows = live_prices.labels([slot("Low"), slot("Normal"), slot("High"), slot("Top"), slot("Best"), slot("Unknown"), slot(""),
                                   slot("Best", covered=True), slot("Best", filled=False)],
                                  book(Low=.01, Normal=.1, High=.5, Top=2, Best=9))
        self.assertEqual([(text, colour) for _box, text, colour in rows],
                         [("1 ex", live_prices.LOW), ("10 ex", live_prices.NORMAL), ("50 ex", live_prices.HIGH), ("2 div", live_prices.TOP),
                          ("9 div", live_prices.BEST), ("?", live_prices.LOW)])


class Watching(unittest.TestCase):
    def test_look(self):
        shot = draw("currency", 0, {0, 1})
        area, pictures, taken = [(100, 50, 1920, 1080)], [shot.data], []

        def grab(*where):
            taken.append(where)
            return pictures[0]
        watcher = live_prices.Watcher(None, None, lambda: area[0], grab)
        where, tab, slots = watcher._view = watcher.look()
        self.assertEqual((where, tab.ident, sum(s.filled for s in slots)), (area[0], "currency", 2))
        self.assertEqual(taken[0], (100, 50 + shot.top, shot.width, shot.height))
        self.assertIs(watcher.look(), watcher._view, "the same picture isn't read again")
        area[0] = None
        self.assertIsNone(watcher.look())
        self.assertEqual(len(taken), 2, "no picture is taken while the game isn't in front")

    def test_problem_is_told_once(self):
        told, seen = [], []

        def broken(*_where):
            seen.append(1)
            raise capture.CaptureError("No picture.")
        watcher = live_prices.Watcher(lambda v: None, told.append, lambda: (0, 0, 1920, 1080), broken)
        with mock.patch.object(live_prices, "LOOKING", .01):
            watcher.start()
            end = time.time() + 5
            while len(seen) < 9 and time.time() < end:
                time.sleep(.01)
            watcher.stopped.set()
            watcher.join(2)
        self.assertEqual(told, ["No picture."])


class Context:
    def __init__(self, root, path):
        self.root, self.config, self.queue = root, Config(path), []

    def post(self, fn):
        self.queue.append(fn)


class Window(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.geometry("200x200+0+0")
        self.ctx = Context(self.root, Path(folder.name) / "settings.json")
        self.root.update()

    def settle(self, until=lambda: True, seconds=4):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            while self.ctx.queue:
                self.ctx.queue.pop(0)()
            if until():
                return
            time.sleep(.01)

    def test_labels_over_the_game(self):
        shot, states, area = draw("currency", 0, {0, 14}), [], [(0, 0, 1920, 1080)]
        live = live_prices.LivePrices(self.root, self.ctx, states.append, lambda *a, **kw: live_prices.Watcher(
            *a, game=lambda: area[0], grab=lambda *_w: shot.data, **kw))
        self.addCleanup(lambda: live.closed or live.close())
        live.use(book(Orb_of_Transmutation=.002, Divine_Orb=1))
        self.settle(lambda: winapi.is_visible(live.hwnd))
        texts = [live.canvas.itemcget(i, "text") for i in live.canvas.find_all() if live.canvas.type(i) == "text"]
        self.assertEqual((texts, states[-1]), (["0.2 ex", "1 div"], "Currency"))
        style = winapi.user32.GetWindowLongW(live.hwnd, live_prices.GWL_EXSTYLE)
        self.assertEqual(style & live_prices.STYLE, live_prices.STYLE, "clicks must go through to the game")
        self.assertNotEqual(winapi.user32.GetForegroundWindow(), live.hwnd)
        area[0] = None
        self.settle(lambda: not winapi.is_visible(live.hwnd))
        self.assertEqual((winapi.is_visible(live.hwnd), states[-1]), (False, "wait"))
        live.close()
        live.watcher.join(2)
        self.assertFalse(live.watcher.is_alive())

    def test_labels_are_not_in_our_own_pictures(self):
        over = tk.Toplevel(self.root, bg="#ff0000")
        over.overrideredirect(True)
        over.attributes("-topmost", True)
        over.geometry("100x100+20+60")
        over.update()
        hwnd = winapi.top_hwnd(over)
        winapi.show_no_activate(hwnd)
        self.settle(lambda: False, .5)
        self.assertGreater(capture.grab(20, 60, 100, 100).count(b"\x00\x00\xff"), 5000)
        self.assertTrue(capture.leave_out(hwnd))
        self.settle(lambda: False, .5)
        self.assertLess(capture.grab(20, 60, 100, 100).count(b"\x00\x00\xff"), 100)


if __name__ == "__main__":
    unittest.main()
