"""Pictures and the tray icon. Nothing is downloaded and no real tray icon is shown."""
import gc
import struct
import sys
import tempfile
import time
import tkinter as tk
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import icons, tray, winapi  # noqa: E402

RED = icons.encode(64, 64, b"\xff\x00\x00\xff" * 4096)


def png(width, colour, rows, extra=b""):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return icons.SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, colour, 0, 0, 0)) + extra \
        + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


class Pictures(unittest.TestCase):
    def test_every_filter(self):
        rows = [bytes([1, 10, 20, 30, 1, 1, 1]), bytes([2, 5, 5, 5, 5, 5, 5]), bytes([3, 0, 0, 0, 0, 0, 0]),
                bytes([4, 1, 1, 1, 1, 1, 1])]
        w, h, flat = icons.decode(png(2, 2, rows))
        self.assertEqual((w, h), (2, 4))
        self.assertEqual(list(flat[:16]), [10, 20, 30, 255, 11, 21, 31, 255, 15, 25, 35, 255, 16, 26, 36, 255])
        self.assertEqual(list(flat[16:24]), [7, 12, 17, 255, 11, 19, 26, 255])
        self.assertEqual(list(flat[24:32]), [8, 13, 18, 255, 12, 20, 27, 255])

    def test_shrinking_ignores_the_colour_of_clear_pixels(self):
        half = b"".join(b"\xff\x00\x00\xff" if x < 32 else b"\x00\xff\x00\x00" for _ in range(64) for x in range(64))
        _, _, flat = icons.decode(icons.shrink(icons.encode(64, 64, half), 3))
        self.assertEqual(list(flat[4:7]), [255, 0, 0])
        self.assertAlmostEqual(flat[7], 128, delta=1)

    def test_long_pictures_keep_their_shape(self):
        w, h, flat = icons.decode(icons.shrink(icons.encode(64, 128, b"\xff" * 64 * 128 * 4), 20))
        self.assertEqual((w, h, flat[3], flat[4 * 10 + 3]), (20, 20, 0, 255))

    def test_damaged_pictures_are_refused(self):
        for bad in (b"", b"<html>", RED[:60], RED[:-40]):
            with self.assertRaises((ValueError, zlib.error)):
                icons.decode(bad)

    def test_names(self):
        self.assertEqual([icons.unit_of(x) for x in ("10 div", "1.2 to 3 ex ?", "5 chaos", "not priced", "")],
                         ["Divine Orb", "Exalted Orb", "Chaos Orb", None, None])
        self.assertEqual(icons.currency_name("Regal Orb"), "Regal Orb")
        self.assertIsNone(icons.currency_name("Doom Loop"))

    def test_every_kind_of_item(self):
        look = lambda *a: (icons.item_picture(*a) or "none").split("/")[-1]
        self.assertEqual(look("Tough Waystone (Tier 15)", "Tough Waystone (Tier 15)", "Magic"), "EndgameMap15.png")
        self.assertEqual(look("Blood Determination", "Waystone (Tier 15)", "Rare"), "EndgameMap15.png")
        self.assertEqual(look("Commoner's Seal Relic of Flowing", "Commoner's Seal Relic of Flowing", "Magic"), "RelicBase2x1.png")
        self.assertEqual(look("Breach Tablet", "Breach Tablet", "Normal"), "PrecursorTabletBreach.png")
        self.assertEqual(look("Astramentis", "Stellar Amulet", "Unique"), "Astramentis.png")
        self.assertEqual(icons.item_picture("Regal Orb", "Regal Orb", "Currency"),
                         icons.HOST + icons.catalogue()["names"]["Regal Orb"])
        self.assertEqual(look("Season of the Hunt", "Overseer Tablet", "Unique"), "PrecursorTabletOverseerUnique1.png")
        self.assertEqual(look("The Last Flame", "Incense Relic", "Unique"), "RelicUnique4x1.png")
        self.assertNotEqual(look("Never Heard Of It", "Seal Relic", "Unique"), "none")  # a newer unique shows its base
        self.assertIsNone(icons.item_picture("Doom Loop", "", "Rare"))


class WithWindow(unittest.TestCase):
    def setUp(self):
        gc.collect()  # windows must be freed on this thread, never by a collection on a worker
        gc.disable()
        self.addCleanup(gc.enable)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.jobs, self.asked = [], []

    def make(self, reply=RED):
        def fetch(url):
            self.asked.append(url)
            if isinstance(reply, Exception):
                raise reply
            return reply
        made = icons.Icons(self.root, self.jobs.append, self.dir.name, fetch)
        self.addCleanup(made.close)
        return made

    def settle(self, count):
        end = time.time() + 5
        while len(self.jobs) < count and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(len(self.jobs), count)
        while self.jobs:
            self.jobs.pop(0)()


class Loading(WithWindow):
    def test_filled_in_later_and_downloaded_once(self):
        made = self.make()
        picture = made.get("Divine Orb", 20)
        self.assertEqual((picture.width(), picture.transparency_get(9, 9)), (20, True))
        self.assertIs(made.get("div", 20), picture)
        self.settle(1)
        self.assertEqual(picture.get(9, 9), (255, 0, 0))
        again = self.make(OSError("offline"))
        copy = again.get("Divine Orb", 20)
        self.settle(1)
        self.assertEqual((copy.get(9, 9), len(self.asked)), ((255, 0, 0), 1))
        self.assertTrue(self.asked[0].startswith("https://web.poecdn.com/gen/image/"))

    def test_offline_tries_again_later(self):
        for reply in (OSError("offline"), b"<html>busy</html>"):
            made = self.make(reply)
            made.get("Chaos Orb", 20)
            self.settle(1)
            before = len(self.asked)
            made.get("Chaos Orb", 20)
            self.assertEqual(len(self.asked), before)
            with mock.patch.object(icons.time, "monotonic", return_value=time.monotonic() + 9999):
                made.get("Chaos Orb", 20)
            self.settle(1)
            self.assertEqual(len(self.asked), before + 1)
            self.assertFalse(list(Path(self.dir.name).glob("**/*.png")))

    def test_no_picture_for_unknown_names(self):
        self.assertIsNone(self.make().get("Doom Loop"))
        self.assertIsNone(self.make().unit("not priced"))


FILLER = ("Chaos Orb", "Orb of Alchemy", "Vaal Orb", "Orb of Chance", "Orb of Annulment", "Exalted Orb")


class StashList(WithWindow):
    def wait_for(self, panel, least):
        end = time.time() + 3
        shown = 0
        while time.time() < end:
            self.root.update()
            shown = sum(1 for w in panel._unit_labels if w.winfo_manager())
            if shown >= least and "units" not in panel._timers:
                break
            time.sleep(0.01)
        self.assertGreaterEqual(shown, least)

    def test_every_visible_amount_has_its_orb(self):
        from app import ninja, stash_panel, stash_store
        self.root.deiconify()
        self.root.geometry("520x700+0+0")
        ctx = mock.Mock(copying=False, copy_seq=None, post=self.jobs.append, icons=self.make(), config={"league": "L"})
        store = stash_store.StashStore(Path(self.dir.name) / "stash.json", "L")
        text = "Item Class: Stackable Currency\nRarity: Currency\n%s\n--------\nStack Size: %d/20\n--------\nx"
        for name, count in (("Divine Orb", 3), ("Regal Orb", 5), *((n, 2) for n in FILLER)):
            store.add(stash_panel.read_item(text % (name, count)))
        book = ninja.PriceBook("L", {"Currency": {"time": time.time(), "rates": {"exalted": 400}, "rows": [["Divine Orb", 1, 900], ["Regal Orb", 0.001, 900], *([n, 0.0001, 900] for n in FILLER)]}})
        client = mock.Mock(cached=lambda league: book, refresh=lambda *a: (book, None), retry_at=0)
        panel = stash_panel.StashPanel(self.root, ctx, client, mock.Mock(), self.dir.name)
        panel.view.show("list")
        self.addCleanup(panel.close)
        panel.pack(fill="both", expand=True)
        self.root.update()
        self.wait_for(panel, 3)
        panel.tree.configure(height=1)
        self.root.geometry("520x300+0+0")
        self.wait_for(panel, 2)
        panel.tree.yview_scroll(2, "units")   # part way down, the top border counts as a hidden row
        self.wait_for(panel, 2)
        self.assertGreater(panel.tree.yview()[0], 0)
        panel.tree.yview_moveto(0)
        self.root.geometry("520x700+0+0")
        self.wait_for(panel, 3)
        shown = [w for w in panel._unit_labels if w.winfo_manager()]
        get = ctx.icons.get
        self.assertEqual([w["image"] for w in shown], [str(get(n)) for n in ("Divine Orb", "Divine Orb", *["Exalted Orb"] * 7)][:len(shown)])
        self.assertTrue(all(w.winfo_x() > panel.tree.bbox(w.row, "worth")[0] for w in shown))


class TrayIcon(unittest.TestCase):
    def test_life_and_clicks(self):
        calls = []

        def notify(action, data):
            icon = data._obj
            calls.append((action, icon.szTip, bool(icon.hIcon)))
            return True
        clicks = []
        with mock.patch.object(tray, "shell32", mock.Mock(Shell_NotifyIconW=notify)):
            shown = tray.Tray([("Quit", lambda: clicks.append("quit"))], lambda: clicks.append("click"))
            shown.start()
            self.assertTrue(shown.ready.wait(3))
            for message, detail in ((tray.WM_TRAY, tray.WM_LBUTTONUP), (shown._taskbar, 0)):
                winapi.user32.PostMessageW(shown.hwnd, message, 0, detail)
            with mock.patch.object(tray, "user32", mock.Mock(wraps=tray.user32, TrackPopupMenu=lambda *a: 1,
                                                             SetForegroundWindow=lambda h: True)):
                winapi.user32.PostMessageW(shown.hwnd, tray.WM_TRAY, 0, tray.WM_RBUTTONUP)
                end = time.time() + 3
                while len(clicks) < 2 and time.time() < end:
                    time.sleep(0.01)
            shown.stop()
        self.assertFalse(shown.is_alive())
        self.assertEqual(clicks, ["click", "quit"])
        self.assertEqual(calls, [(tray.ADD, "Path of Ba'al", True)] * 2 + [(tray.DELETE, "Path of Ba'al", True)])


if __name__ == "__main__":
    unittest.main()
