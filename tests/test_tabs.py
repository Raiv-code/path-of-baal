"""The stash drawn as in-game tabs."""
import gc
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import icons, ninja, stash_panel, stash_view  # noqa: E402
from tests.test_stash import RARE, TABLET, UNCUT, FakeClient, book, stack, unique  # noqa: E402

RELIC = "Item Class: Relics\nRarity: Magic\nUrn Relic of Brimming\n--------\nItem Level: 80"
MAP = "Item Class: Waystones\nRarity: Normal\nWaystone (Tier %d)\n--------\nItem Level: 80"


def entries(*texts):
    return [dict(stash_panel.read_item(text), id=i, manual=None) for i, text in enumerate(texts)]


def where(tabs, ident):
    return [(tab["title"], page["title"]) for tab in tabs for page in tab["pages"]
            for cell in page["cells"] for e in cell[5] if e["id"] == ident]


class Arranging(unittest.TestCase):
    def test_every_item_has_a_place(self):
        cases = [(stack("Exalted Orb"), ("Currency", "")), (stack("Brand New Orb"), ("Currency", "")),
                 (stack("Breach Splinter"), ("Breach", "")),            # also has a slot under Fragments
                 (TABLET % "Magic", ("Fragments", "Tablets")), (RELIC, ("Relics", "")), (UNCUT, ("Gems", "")),
                 (unique("Mageblood", "Utility Belt"), ("Uniques", "")), (MAP % 15, ("Maps", "Tier 15")),
                 (MAP % 3, ("Maps", "Tier 3")), (RARE, ("Gear", "Normal"))]
        items = entries(*(text for text, _ in cases))
        tabs = stash_view.arrange(items)
        for item, (_text, place) in zip(items, cases):
            with self.subTest(item["name"]):
                self.assertEqual(where(tabs, item["id"])[0], place)
        self.assertEqual(sorted(e["id"] for tab in tabs for e in tab["entries"]), list(range(len(items))))

    def test_more_new_currency_than_open_slots(self):
        items = entries(*(stack("New Orb %d" % i) for i in range(20)))
        tabs = {tab["id"]: tab for tab in stash_view.arrange(items)}
        self.assertEqual((len(tabs["currency"]["entries"]), len(tabs["gear"]["entries"])), (14, 6))

    def test_grid_never_overlaps(self):
        items = entries(*[RELIC] * 90, *[UNCUT] * 30, *[RARE] * 40)
        for columns in (12, 24):
            placed, rows = stash_view.pack(items, columns, columns)
            squares = [(x + i, y + j) for x, y, w, h, _ in placed for i in range(w) for j in range(h)]
            self.assertEqual((len(placed), len(squares)), (160, len(set(squares))))
            self.assertTrue(all(x < columns and y < rows for x, y in squares))

    def test_layouts_are_sound(self):
        names = {}
        for tab in stash_view.layouts():
            for page in tab["pages"]:
                boxes = [s[:4] for s in page["slots"]] + ([page["craft"]] if page["craft"] else [])
                for x, y, w, h in boxes:
                    self.assertTrue(x >= 0 and y >= 0 and x + w <= page["width"] and y + h <= page["height"])
                for slot in page["slots"]:
                    names.setdefault(slot[4], []).append(tab["id"])
        self.assertTrue({"Mirror of Kalandra", "Perfect Chaos Orb", "Breachstone"} <= set(names))

    def test_numbers_never_read_as_zero(self):
        self.assertEqual([stash_view.number(v) for v in (0, 0.00031, 0.0027, 0.45, 1, 12.5, 1234)],
                         ["0", "0.00031", "0.0027", "0.45", "1", "12.5", "1,234"])
        self.assertEqual([stash_view.mark_of(n) for n in ("Chaos Orb", "Greater Chaos Orb", "Perfect Orb of Augmentation",
                                                          "Greater Jeweller's Orb")], ["", "II", "III", ""])

    def test_one_exalted_is_one_exalted(self):
        from app.exchange import Traded
        made = mock.Mock(spec=Traded, value=0.0027, units=1000)
        prices = ninja.PriceBook("L", {}, ({"Exalted Orb": made}, {"exalted": 400.0}, 1))
        self.assertEqual(prices.stackable["Exalted Orb"][1] * prices.exalted_rate, 1)


class View(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        gc.collect()
        self.addCleanup(gc.collect)
        self.root = tk.Tk()
        self.root.geometry("540x700+0+0")
        self.addCleanup(self.root.destroy)
        ctx = mock.Mock(copying=False, copy_seq=None, post=[].append, icons=None, config={"league": "L"})
        self.panel = stash_panel.StashPanel(self.root, ctx, FakeClient(), mock.Mock(), self.folder.name)
        self.addCleanup(self.panel.close)
        self.panel.pack(fill="both", expand=True)
        self.panel.book = book()
        self.view = self.panel.view
        for event in ("<Motion>", "<Leave>"):       # the real mouse may be over the window; tests move their own
            self.view.canvas.unbind(event)
        self.settle()

    def settle(self):
        done = []
        self.root.after(90, lambda: done.append(1))
        while not done or self.view._timer:
            self.root.update()

    def middle(self, name):
        spot = next(cell[0] for cell in self.view._cells if cell[1] == name)
        return mock.Mock(x=(spot[0] + spot[2]) / 2 - self.view.canvas.canvasx(0),
                         y=(spot[1] + spot[3]) / 2 - self.view.canvas.canvasy(0))

    def test_hover_shows_one_and_the_stack(self):
        self.panel.add(stash_panel.read_item(stack("Rare Orb", "7/20")))
        self.view._move(self.middle("Rare Orb"))
        self.assertTrue(self.view.tip.winfo_manager())
        self.assertEqual([[x["text"] for x in row] for row in self.view.tip_rows],
                         [["Each", "800 ex", "2 div"], ["Stack of 7", "5,600 ex", "14 div"]])
        self.view._move(self.middle("Divine Orb"))
        self.assertEqual(self.view.tip_rows[0][1]["text"], "400 ex")       # an empty slot still tells the price
        self.assertEqual(self.view.tip_note["text"], "None in your stash.")
        self.view._move(self.middle("Orb of Annulment"))
        self.assertIn("Not priced", self.view.tip_note["text"])
        self.view._move(mock.Mock(x=1, y=1))
        self.assertFalse(self.view.tip.winfo_manager())

    def test_hover_box_never_covers_its_slot(self):
        self.panel.load_prices = lambda: None
        for tab in self.view.tabs:
            self.view.show(tab["id"])
            self.settle()
            for index, (spot, name, _entries) in enumerate(self.view._cells):
                if name:
                    self.view._point(index)
                    self.root.update_idletasks()
                    tip, top = self.view.tip, self.view.canvas.winfo_y() + self.view.area.winfo_y()
                    top -= self.view.canvas.canvasy(0)
                    self.assertTrue(tip.winfo_y() >= top + spot[3] or tip.winfo_y() + tip.winfo_reqheight() <= top + spot[1],
                                    (tab["id"], name))

    def test_click_opens_the_item_and_keeps_the_size(self):
        self.panel.add(stash_panel.read_item(stack("Divine Orb")))
        self.panel._picked(None)
        self.settle()
        size = self.view._drawn
        self.view._click(self.middle("Divine Orb"))
        self.settle()
        self.assertEqual(self.panel._selected()["name"], "Divine Orb")
        self.assertTrue(self.panel.detail.winfo_ismapped())
        self.assertEqual(self.view._drawn, size)
        self.assertEqual(len(self.view.canvas.find_withtag("outline")), 1)
        self.view._click(mock.Mock(x=1, y=1))
        self.assertIsNone(self.panel._selected())

    def test_scanning_opens_the_right_tab(self):
        self.panel.add(stash_panel.read_item(TABLET % "Magic"))
        self.assertEqual((self.view.current, self.view.page["fragments"]), ("fragments", 1))
        self.panel.add(stash_panel.read_item(stack("Breach Splinter", "30/100")))
        self.assertEqual(self.view.current, "breach")
        self.view.show("fragments", 0)
        self.assertEqual(self.view.describe("Breach Splinter", [])["note"].split(". ")[0],
                         "You have 30, shown in the Breach tab")
        self.view.show("list")
        self.panel.add(stash_panel.read_item(stack("Divine Orb")))
        self.assertEqual(self.view.current, "list")
        self.assertTrue(self.panel.tree.winfo_manager())

    def test_empty_slots_are_faint(self):
        solid = icons.encode(2, 2, bytes([200, 100, 50, 255]) * 4)
        faint = icons.decode(icons.shrink(solid, 2, icons.FAINT))[2]
        self.assertEqual(tuple(faint[:4]), (200, 100, 50, round(255 * icons.FAINT)))


if __name__ == "__main__":
    unittest.main()
