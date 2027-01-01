"""Overlay tests. They never touch the real clipboard, keyboard or game."""
import io
import contextlib
import ctypes
import json
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import winapi  # noqa: E402
from app.config import Config  # noqa: E402
from app.ui import App  # noqa: E402


class FakeApi:
    """Simulates the game: Ctrl+C puts `item` on the clipboard after `delay` seconds."""

    def __init__(self, clip="old", item="Item Class: Rings", delay=0.03, fg="game"):
        self.clip, self.item, self.delay, self.fg = clip, item, delay, fg
        self.t, self.seq, self.copies, self.pending = 0.0, 5, 0, None
        self.busy_reads, self.other_mod_until, self.pressed = 0, 0.0, []
        self.hot, self.codes, self.after_read = {}, {}, None

    def open(self): pass
    def close(self): pass
    def now(self): return self.t
    def foreground(self): return self.fg
    def other_modifier_down(self): return self.t < self.other_mod_until

    def sleep(self, s):
        self.t += s
        if self.pending is not None and self.t >= self.pending:
            self.clip, self.pending = self.item, None
            self.seq += 2

    def clipboard_seq(self): return self.seq

    def get_text(self):
        if self.busy_reads:
            self.busy_reads -= 1
            raise winapi.ClipboardBusy
        return self.clip

    def set_text(self, text):
        self.clip = text
        self.seq += 1
        return True

    def send_copy(self):
        self.copies += 1
        if self.item is not None:
            self.pending = self.t + self.delay
        return True

    def register(self, ident, flags, vk):
        code = self.codes.get(ident, 0)
        if not code:
            self.hot[ident] = (flags, vk)
        return code

    def unregister(self, ident): self.hot.pop(ident, None)

    def poll_hotkeys(self, timeout):
        pressed, self.pressed = self.pressed, []
        return pressed


class CopyFlow(unittest.TestCase):
    def test_copies_once_and_restores(self):
        api = FakeApi()
        self.assertEqual(winapi.copy_item(api), ("Item Class: Rings", None))
        self.assertEqual((api.clip, api.copies), ("old", 1))

    def test_same_item_twice(self):
        api = FakeApi(clip="Item Class: Rings")
        self.assertEqual(winapi.copy_item(api)[0], "Item Class: Rings")

    def test_nothing_hovered(self):
        api = FakeApi(item=None)
        self.assertEqual(winapi.copy_item(api), (None, winapi.NO_ITEM))
        self.assertEqual((api.clip, api.copies, api.seq), ("old", 1, 5))

    def test_clipboard_busy_before_copy_sends_nothing(self):
        api = FakeApi()
        api.busy_reads = 1
        self.assertEqual(winapi.copy_item(api), (None, winapi.BUSY))
        self.assertEqual(api.copies, 0)

    def test_clipboard_busy_after_copy_is_retried(self):
        api = FakeApi()
        send = api.send_copy

        def send_then_busy():
            api.busy_reads = 3
            return send()
        api.send_copy = send_then_busy
        self.assertEqual(winapi.copy_item(api)[0], "Item Class: Rings")
        self.assertEqual((api.clip, api.copies), ("old", 1))

    def test_previous_non_text_is_left_alone(self):
        api = FakeApi(clip=None)
        self.assertEqual(winapi.copy_item(api)[0], "Item Class: Rings")
        self.assertEqual(api.clip, "Item Class: Rings")

    def test_only_sends_to_the_game(self):
        for fg in ("overlay", None):
            api = FakeApi(fg=fg)
            self.assertIsNone(winapi.copy_item(api)[0])
            self.assertEqual(api.copies, 0)

    def test_waits_for_alt_and_shift(self):
        api = FakeApi()
        api.other_mod_until = 0.2
        self.assertIsNotNone(winapi.copy_item(api)[0])
        api = FakeApi()
        api.other_mod_until = 99
        self.assertIsNone(winapi.copy_item(api)[0])
        self.assertEqual(api.copies, 0)


class Hotkeys(unittest.TestCase):
    def service(self, api, **bindings):
        self.log = []
        return winapi.HotkeyService({"price": "ctrl+d", "guide": "ctrl+g", **bindings},
                                    lambda x: self.log.append(("item", x)), lambda: self.log.append("guide"),
                                    lambda m: self.log.append(("error", m)), api_factory=lambda: api)

    def test_registered_only_in_foreground(self):
        api = FakeApi(fg=None)
        s = self.service(api)
        s.step(api)
        self.assertEqual(api.hot, {})
        for fg, count in (("game", 2), (None, 0), ("overlay", 2)):
            api.fg = fg
            s.step(api)
            self.assertEqual(len(api.hot), count, fg)

    def test_scan_key(self):
        api = FakeApi()
        s = self.service(api, scan="ctrl+shift+s")
        s._on_scan = lambda: self.log.append("scan")
        api.pressed = [3]
        s.step(api)
        self.assertEqual((len(api.hot), self.log, api.copies), (3, ["scan"], 0))

    def test_press(self):
        api = FakeApi()
        s = self.service(api)
        api.pressed = [1, 2]
        s.step(api)
        self.assertEqual(self.log, [("item", "Item Class: Rings"), "guide"])
        self.assertEqual(api.copies, 1)

    def test_copying_covers_every_outcome(self):
        cases = [FakeApi(), FakeApi(item=None), FakeApi(fg="overlay"), FakeApi(clip=None)]
        busy, broken = FakeApi(), FakeApi()
        busy.busy_reads = 1
        for api in cases + [busy, broken]:
            events = []
            s = self.service(api)
            s._on_copying = lambda active, seq: events.append((active, seq, api.clip))
            send, api.send_copy = api.send_copy, lambda: (self.assertEqual(len(events), 1), send())[1]
            if api is broken:
                api.send_copy = lambda: 1 / 0
                with self.assertRaises(ZeroDivisionError):
                    s._pressed(api, 1)
            else:
                s._pressed(api, 1)
            self.assertEqual([e[0] for e in events], [True, False])
            self.assertEqual(events[1][1], api.seq)
            if api.clip is not None and api is not cases[3]:
                self.assertEqual(events[1][2], "old")

    def test_conflict_reported_once_then_rebind(self):
        api = FakeApi()
        api.codes = {1: winapi.ERROR_HOTKEY_ALREADY_REGISTERED}
        s = self.service(api)
        for fg in ("game", None, "game"):
            api.fg = fg
            s.step(api)
        self.assertEqual(len(self.log), 1)
        self.assertIn("ctrl+d is already used", self.log[0][1])
        self.assertIn(2, api.hot)
        api.codes = {}
        s.rebind({"price": "f5", "guide": "ctrl+g"})
        s.step(api)
        self.assertEqual(api.hot[1], (0, 0x74))

    def test_thread_stops_and_unregisters(self):
        api = FakeApi()
        api.poll_hotkeys = lambda timeout: time.sleep(0.01) or []
        s = self.service(api)
        s.start()
        time.sleep(0.05)
        self.assertEqual(len(api.hot), 2)
        s.stop()
        self.assertFalse(s.is_alive())
        self.assertEqual(api.hot, {})

    def test_parse(self):
        self.assertEqual(winapi.parse_hotkey("Ctrl + D"), (2, 0x44))
        self.assertEqual(winapi.parse_hotkey("ctrl+shift+f2"), (6, 0x71))
        for bad in ("d", "shift+d", "ctrl+c", "win+d", "ctrl+", "", "ctrl+nope", None):
            with self.assertRaises(ValueError, msg=bad):
                winapi.parse_hotkey(bad)


class Windows(unittest.TestCase):
    def test_game_identity(self):
        steam = r"C:\Program Files (x86)\Steam\steamapps\common"
        self.assertTrue(winapi.is_poe2(steam + r"\Path of Exile 2\PathOfExileSteam.exe", "Path of Exile 2"))
        self.assertTrue(winapi.is_poe2(r"D:\Games\poe\PathOfExile.exe", "Path of Exile 2"))
        self.assertFalse(winapi.is_poe2(steam + r"\Path of Exile\PathOfExileSteam.exe", "Path of Exile"))
        self.assertFalse(winapi.is_poe2(r"C:\Program Files\Browser\browser.exe", "Path of Exile 2"))
        self.assertFalse(winapi.is_poe2("", "Path of Exile 2"))

    def test_clamp(self):
        one, two = (0, 0, 1920, 1040), (-1280, 0, 0, 1024)
        c = winapi.clamp_rect
        self.assertEqual(c(100, 100, 420, 640, [one]), (100, 100, 420, 640))
        self.assertEqual(c(5000, -900, 420, 640, [one]), (1500, 0, 420, 640))
        self.assertEqual(c(-1000, 50, 420, 640, [one, two]), (-1000, 50, 420, 640))
        self.assertEqual(c(0, 0, 4000, 4000, [one]), (0, 0, 1920, 1040))

    def test_input_struct_size(self):
        self.assertEqual(ctypes.sizeof(winapi.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_real_monitors_and_foreground_do_not_crash(self):
        self.assertTrue(winapi.monitor_work_areas())
        self.assertIn(winapi.Win32Api().foreground(), ("game", "overlay", None))

    def test_sleep_answers_other_threads(self):
        """If this fails, the game would freeze when it empties a clipboard we own."""
        ready, took = threading.Event(), []
        api = winapi.Win32Api()

        def owner():
            api.open()
            ready.set()
            api.sleep(1.0)
            api.close()
        thread = threading.Thread(target=owner)
        thread.start()
        ready.wait(2)
        time.sleep(0.1)
        send = winapi.user32.SendMessageTimeoutW
        send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_uint,
                         ctypes.c_uint, ctypes.c_void_p]
        start = time.monotonic()
        ok = send(api.hwnd, 0, 0, 0, 0, 3000, None)
        took = time.monotonic() - start
        thread.join()
        self.assertTrue(ok)
        self.assertLess(took, 0.3)

    def test_single_instance_signal(self):
        first = winapi.SingleInstance("Local\\poe2-overlay-test")
        second = winapi.SingleInstance("Local\\poe2-overlay-test")
        self.assertTrue(first.is_first)
        self.assertFalse(second.is_first)
        self.assertTrue(first.signalled())
        self.assertFalse(first.signalled())
        first.close()
        second.close()


class Settings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "data" / "settings.json"
        self.addCleanup(self.dir.cleanup)

    def test_round_trip_and_defaults(self):
        c = Config(self.path)
        self.assertEqual(c.get("hotkey_price"), "ctrl+d")
        self.assertEqual(c.get("league", "x"), "x")
        c.set("guide_done", ["a"])
        c.get("guide_done").append("b")
        self.assertEqual(Config(self.path).get("guide_done"), ["a"])
        self.assertFalse(self.path.with_suffix(".tmp").exists())
        c.set("hotkey_price", None)
        self.assertEqual(c.get("hotkey_price"), "ctrl+d")

    def test_corrupt_file(self):
        self.path.parent.mkdir()
        for bad in ('{"league": ', "[1]"):
            self.path.write_text(bad)
            c = Config(self.path)
            self.assertEqual(c.get("hotkey_guide"), "ctrl+g")
            self.assertEqual(self.path.with_suffix(".corrupt.json").read_text(), bad)
        c.set("league", "L")
        self.assertEqual(json.loads(self.path.read_text())["league"], "L")


class StubPanel(tk.Frame):
    def __init__(self, parent, ctx):
        super().__init__(parent)
        self.ctx, self.texts, self.items, self.closed = ctx, [], [], False

    def check_text(self, text): self.texts.append(text)
    def set_item(self, text): self.items.append(text)
    def close(self): self.closed = True


class StubHotkeys:
    def __init__(self, bindings, **callbacks):
        self.bindings, self.cb, self.running = bindings, callbacks, False

    def start(self): self.running = True
    def stop(self): self.running = False
    def rebind(self, bindings): self.bindings = bindings


class Window(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.config = Config(Path(self.dir.name) / "settings.json")

    def app(self, **kw):
        kw.setdefault("panel_loader", lambda name, parent, ctx: StubPanel(parent, ctx))
        app = App(self.config, hotkeys=StubHotkeys, start_visible=False, **kw)
        self.addCleanup(app.close)
        app.root.update()
        return app

    def spin(self, app, seconds=0.15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.root.update()
            time.sleep(0.005)

    def test_post_from_thread_and_hotkey_item(self):
        app = self.app()
        main, seen = threading.get_ident(), []
        threading.Thread(target=lambda: app.post(lambda: seen.append(threading.get_ident()))).start()
        app.show_tab("guide")
        app.hide()
        self.assertFalse(app.visible())
        threading.Thread(target=lambda: app.hotkeys.cb["on_item"]("ITEM")).start()
        self.spin(app)
        self.assertEqual(seen, [main])
        self.assertEqual(app.panels["price"].texts, ["ITEM"])
        self.assertEqual(app.current, "price")
        self.assertTrue(app.visible())

    def test_guide_toggle_and_error(self):
        app = self.app()
        app.toggle_guide()
        self.assertEqual((app.current, app.visible()), ("guide", True))
        app.toggle_guide()
        self.assertFalse(app.visible())
        app.hotkeys.cb["on_error"]("conflict!")
        self.spin(app)
        self.assertEqual(app.status.cget("text"), "conflict!")
        self.assertTrue(app.visible())

    def test_offscreen_geometry_is_clamped(self):
        self.config.set("geometry", "420x640+90000+90000")
        x, y, width, height = self.app()._rect()
        self.assertTrue(any(l <= x and t <= y and x + width <= r and y + height <= b
                            for l, t, r, b in winapi.monitor_work_areas()))

    def test_frame(self):
        from app import frame as frame_module
        self.config.set("geometry", "600x700+50+50")
        app = self.app()
        app.root.update()
        frame = app.frame
        wide, tall = 2 * frame.side, frame.head + frame.foot
        self.assertEqual(app._rect()[2:], (600 + wide, 700 + tall))        # an older size keeps its room inside
        self.assertEqual((frame.inside.winfo_width(), frame.inside.winfo_height()), (600, 700))
        self.assertEqual(str(app.root.attributes("-transparentcolor")), frame_module.CLEAR)
        for name, strip in frame.strips.items():
            box = strip.bbox("all")
            self.assertTrue(box[0] <= 0 and box[1] <= 0 and box[2] >= strip.winfo_width() and box[3] >= strip.winfo_height(), name)
            self.assertEqual(bool(strip.find_withtag("grip")), name in ("bottom", "right"))
        app.close()
        again = App(self.config, hotkeys=StubHotkeys, start_visible=False)
        self.addCleanup(again.close)
        self.assertEqual(again._rect()[2:], (600 + wide, 700 + tall))      # and grows only once

    def test_window_from_the_thin_frame_keeps_its_page(self):
        self.config.set("geometry", "628x500+200+150")
        self.config.set("framed", True)
        app = self.app()
        app.root.update()
        frame = app.frame
        self.assertEqual((frame.inside.winfo_width(), frame.inside.winfo_height()), (628 - 2 * frame.edge, 500 - 2 * frame.edge))
        self.assertEqual(app._rect()[:2], (200 + frame.edge - frame.side, 150 + frame.edge - frame.head))

    def test_frame_pieces_exist_for_every_scale(self):
        from app import frame
        for scale in frame.SCALES:
            names = {p.stem for p in (frame.FOLDER / str(scale)).glob("*.png")}
            self.assertEqual(names, {*frame.CORNERS, "top", "bottom", "left", "right"})

    def test_drag_and_resize(self):
        app = self.app()
        app._place(100, 100, 500, 600)
        app.root.update()
        x, y, width, height = app._rect()
        event = lambda px, py: type("E", (), {"x_root": px, "y_root": py})
        app._drag_start(event(10, 10))
        app._drag_move(event(40, 30))
        app.root.update()
        self.assertEqual(app._rect(), (x + 30, y + 20, width, height))
        app._drag_start(event(0, 0))
        app._resize_move(event(-5000, 15))
        app._drag_end(None)
        app.root.update()
        self.assertEqual(app._rect()[2:], (app._min[0], height + 15))
        self.assertTrue(self.config.get("geometry"))

    def test_statues_move_and_resize(self):
        app = self.app()
        app._place(100, 60, 700, 600)
        app.root.update()
        bottom, top = app.frame.strips["bottom"], app.frame.strips["top"]
        for strip, x, y, moved in ((bottom, bottom.winfo_width() - 20, bottom.winfo_height() - 3, (0, 0, 15, 12)),     # foot of the right statue
                                   (top, 20, top.winfo_height() - 5, (15, 12, 0, 0))):
            before = app._rect()
            strip.event_generate("<Motion>", x=x, y=y)
            strip.event_generate("<ButtonPress-1>", x=x, y=y, rootx=500, rooty=500)
            strip.event_generate("<B1-Motion>", x=x, y=y, rootx=515, rooty=512)
            strip.event_generate("<ButtonRelease-1>", x=x, y=y, rootx=515, rooty=512)
            app.root.update()
            self.assertEqual(app._rect(), tuple(a + b for a, b in zip(before, moved)))

    def test_settings(self):
        app = self.app()
        app.show_tab("settings")
        old_price, old_guide = app.panels["price"], app.panels["guide"]
        app._vars["hotkey_price"].set("ctrl+c")
        app.save_settings()
        self.assertIn("copy items", app.status.cget("text"))
        app._vars["hotkey_price"].set("ctrl+g")
        app.save_settings()
        self.assertIn("different", app.status.cget("text"))
        self.assertEqual(self.config.get("hotkey_price"), "ctrl+d")
        app._vars["hotkey_price"].set("Ctrl + E")
        app._vars["league"].set("Standard")
        app.save_settings()
        self.assertEqual(app.hotkeys.bindings["price"], "ctrl+e")
        self.assertEqual(self.config.get("league"), "Standard")
        self.assertTrue(old_price.closed)
        self.assertIsNot(app.panels["price"], old_price)
        self.assertIs(app.panels["guide"], old_guide)

    def test_stash_prices_key(self):
        app, pressed = self.app(), []
        app.panels["stash"].toggle_live = lambda: pressed.append(app.visible())
        before = app.visible(), app.current
        app.toggle_live()
        self.assertEqual((len(pressed), (app.visible(), app.current)), (1, before), "the overlay stays as it was")

    def test_same_key_twice_is_refused(self):
        app = self.app()
        app.show_tab("settings")
        app._vars["hotkey_scan"].set("ctrl+g")
        app.save_settings()
        self.assertIn("must be different", app.status.cget("text"))
        self.assertEqual(self.config.get("hotkey_scan"), "ctrl+shift+s")

    def test_broken_panel_does_not_stop_the_app(self):
        def loader(name, parent, ctx):
            if name == "price":
                raise ImportError("missing")
            return StubPanel(parent, ctx)
        app = self.app(panel_loader=loader)
        app.check_price("x")
        self.assertIn("guide", app.panels)

    def test_stash_tab_copying_and_check_price(self):
        app = self.app()
        app.show_tab("stash")
        self.assertEqual(app.current, "stash")
        self.assertFalse(app.copying)
        app.hotkeys.cb["on_copying"](True, 7)
        self.assertTrue(app.copying)
        app.hotkeys.cb["on_copying"](False, 9)
        self.assertEqual((app.copying, app.copy_seq), (False, 9))
        app.check_price("RING")
        self.assertEqual((app.current, app.panels["price"].texts), ("price", ["RING"]))
        self.assertEqual(app.panels["craft"].items, ["RING"])

    def test_craft_failure_does_not_stop_the_price_check(self):
        app = self.app()
        def boom(_text): raise ValueError("bad item")
        app.panels["craft"].set_item = boom
        with contextlib.redirect_stderr(io.StringIO()):
            app.check_price("RING")
        self.assertEqual(app.panels["price"].texts, ["RING"])
        self.assertIn("Something went wrong", app.status.cget("text"))

    def test_missing_stash_only_affects_its_tab(self):
        def loader(name, parent, ctx):
            if name == "stash":
                raise ModuleNotFoundError("app.stash_panel")
            return StubPanel(parent, ctx)
        app = self.app(panel_loader=loader)
        self.assertEqual(set(app.panels), {"price", "guide", "craft", "farm"})
        self.assertIn("Stash tab could not load", app.frames["stash"].winfo_children()[0].cget("text"))

    def test_close_and_demo(self):
        app = self.app()
        panels, keys = list(app.panels.values()), app.hotkeys
        app.close()
        app.post(lambda: self.fail("ran after close"))
        self.assertTrue(all(p.closed for p in panels))
        self.assertFalse(keys.running)
        self.assertIsNone(self.app(demo=True).hotkeys)


if __name__ == "__main__":
    unittest.main()
