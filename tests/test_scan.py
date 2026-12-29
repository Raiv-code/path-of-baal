"""Stash tab pictures: capture, replacing a tab's counts, and checking them before saving."""
import gc
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from app import capture, stash_panel, winapi
from app.stash_store import StashStore, read_item
from app.tab_review import Reading, TabReview

CHAOS = "Item Class: Stackable Currency\nRarity: Currency\nChaos Orb\n--------\nStack Size: 7/20\n"


class Pictures(unittest.TestCase):
    def test_crop_and_png(self):
        picture = capture.Picture(4, 2, bytes(range(24)))
        part = picture.crop(1, 1, 2, 5)
        self.assertEqual((part.width, part.height, part.rgb), (2, 1, bytes(range(15, 21))))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        image = tk.PhotoImage(master=root, data=picture.png(), format="png")
        self.assertEqual((image.width(), image.height(), image.get(1, 1)), (4, 2, (15, 16, 17)))

    def test_blank(self):
        self.assertTrue(capture.Picture(100, 10, bytes(3000)).is_blank())
        self.assertFalse(capture.Picture(100, 10, bytes([60]) * 3000).is_blank())

    def test_problems_are_explained(self):
        with mock.patch.object(capture, "find_game", return_value=None):
            with self.assertRaisesRegex(capture.CaptureError, "isn't running"):
                capture.game_picture()

    def test_real_screen_without_the_overlay(self):
        winapi.set_dpi_aware()
        game = tk.Tk()
        self.addCleanup(game.destroy)
        game.geometry("700x400+60+60")
        game.configure(bg="#204060")
        game.attributes("-topmost", True)
        cover = tk.Toplevel(game, bg="#ff0000")
        cover.overrideredirect(True)
        cover.attributes("-topmost", True)
        cover.geometry("200x200+200+200")
        game.update()
        hwnd = winapi.top_hwnd(cover)
        winapi.show_no_activate(hwnd)  # in front, the way the real overlay is shown
        end = time.time() + 1
        while time.time() < end:
            game.update()
            time.sleep(0.01)
        with mock.patch.object(capture, "find_game", return_value=winapi.top_hwnd(game)):
            seen = capture.game_picture()
            clean = capture.game_picture(hwnd)
        self.assertTrue(b"\xff\x00\x00" * 50 in seen.rgb, "the cover should be visible without hiding it")
        self.assertFalse(b"\xff\x00\x00" * 5 in clean.rgb, "the overlay is in the picture")
        self.assertEqual((clean.width, clean.height), (game.winfo_width(), game.winfo_height()))
        self.assertGreater(clean.rgb.count(b"\x20\x40\x60"), clean.width * clean.height * 0.95)
        self.assertTrue(winapi.is_visible(hwnd))


class Store(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "stash.json"
        self.store = StashStore(self.path, "L")

    def counts(self, store=None):
        return sorted((e["name"], e["count"], e.get("tab")) for e in (store or self.store).entries.values())

    def test_rescan_replaces_only_its_tab(self):
        self.store.add(read_item(CHAOS))
        self.store.replace_tab("Currency", [("Chaos Orb", 50), ("Divine Orb", 2), ("Exalted Orb", 0)])
        self.store.replace_tab("Essence", [("Essence of X", 4)])
        ident = next(i for i, e in self.store.entries.items() if e["name"] == "Chaos Orb" and e.get("tab"))
        self.store.set_value(ident, 3, "exalted")
        self.store.replace_tab("Currency", [("Chaos Orb", 60)])
        expected = sorted([("Chaos Orb", 7, None), ("Chaos Orb", 60, "Currency"), ("Essence of X", 4, "Essence")],
                          key=lambda r: r[:2])
        self.assertEqual(self.counts(), expected)
        self.assertEqual(self.store.entries[max(self.store.entries)]["manual"], [3, "exalted"])
        self.assertEqual(self.counts(StashStore(self.path, "L")), expected)

    def test_one_undo_brings_everything_back(self):
        self.store.add(read_item(CHAOS))
        before = self.counts()
        hand = self.store.by_hand(["Chaos Orb", "Divine Orb"])
        self.assertEqual(len(hand), 1)
        self.store.replace_tab("Currency", [("Chaos Orb", 50)], hand)
        self.assertEqual(self.counts(), [("Chaos Orb", 50, "Currency")])
        self.store.undo()
        self.assertEqual(self.counts(), before)

    def test_ctrl_c_does_not_change_a_picture_count(self):
        self.store.replace_tab("Currency", [("Chaos Orb", 50)])
        self.assertEqual(self.store.add(read_item(CHAOS))[0], "added")
        self.assertEqual(self.store.tab_counts("Currency"), {"Chaos Orb": 50})


class Screens(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.addCleanup(gc.collect)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = tk.Tk()
        self.root.geometry("420x640")
        self.root.attributes("-alpha", 0.0)
        self.addCleanup(self.root.destroy)

    def test_review_needs_every_number(self):
        saved = []
        view = TabReview(self.root, "Currency", [Reading("A", 5), Reading("B", None), Reading("C", 8, False)],
                         {"A": 4}, 2, lambda *a: saved.append(a), lambda: None)
        view.pack(fill="both", expand=True)
        self.root.update()
        self.assertEqual([r.name for r, _ in view.rows], ["B", "C", "A"])
        view.save()
        self.assertEqual(saved, [])
        self.assertIn("for B", view.problem.cget("text"))
        view.rows[0][1].insert(0, "1,200")
        view.save()
        self.assertEqual(saved, [([("B", 1200), ("C", 8), ("A", 5)], True)])

    def test_panel_saves_picture_and_reviewed_tab(self):
        jobs = []

        class Client:
            retry_at = 0
            def cached(self, league): return stash_panel.ninja.PriceBook()
            def refresh(self, *a, **k): return stash_panel.ninja.PriceBook(), ""
        ctx = mock.Mock(copying=False, copy_seq=None, post=jobs.append)
        ctx.config.get = lambda key, default=None: "L" if key == "league" else default
        clip = mock.Mock(seq=lambda: 1, text=lambda: None)
        panel = stash_panel.StashPanel(self.root, ctx, Client(), clip, self.folder.name)
        self.addCleanup(panel.close)
        panel.pack(fill="both", expand=True)

        def run_jobs(until):
            end = time.time() + 5
            while not until() and time.time() < end:
                while jobs:
                    jobs.pop(0)()
                self.root.update()
                time.sleep(0.01)
            self.assertTrue(until())
        panel.tab_captured(capture.Picture(40, 10, bytes([90]) * 1200))
        run_jobs(lambda: "Picture saved" in panel.feedback.cget("text"))
        files = list((Path(self.folder.name) / "captures").glob("*.png"))
        self.assertEqual(len(files), 1)
        image = tk.PhotoImage(master=self.root, file=str(files[0]))
        self.assertEqual((image.width(), image.height()), (20, 10))

        panel.review_tab("Currency", [Reading("Chaos Orb", 12)])
        self.root.update()
        panel.review.save()
        self.assertIsNone(panel.review)
        self.assertEqual(panel.store.tab_counts("Currency"), {"Chaos Orb": 12})


if __name__ == "__main__":
    unittest.main()
