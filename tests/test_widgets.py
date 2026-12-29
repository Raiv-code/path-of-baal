"""The dark scrollbar must drive and follow a real scrolling widget."""
import tkinter as tk
import unittest

from app.widgets import DarkScrollbar


class Event:
    def __init__(self, y): self.y = y


class Scrollbar(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.attributes("-alpha", 0.0)
        self.view = tk.Canvas(self.root, width=100, height=200, scrollregion=(0, 0, 100, 1000), highlightthickness=0)
        self.bar = DarkScrollbar(self.root, command=self.view.yview)
        self.view.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.view.pack(side="left", fill="both", expand=True)
        self.root.update()

    def test_follows_and_drives(self):
        self.view.yview_moveto(0.5)
        self.root.update()
        self.assertAlmostEqual(self.bar.get()[0], 0.5, places=2)
        self.bar._press(Event(self.bar._span()[0] + 1))
        self.assertAlmostEqual(self.view.yview()[0], 0.5, places=1)  # grabbing does not jump
        self.bar._drag(Event(9999))
        self.root.update()
        self.assertAlmostEqual(self.view.yview()[1], 1.0, places=2)
        self.bar._drag(Event(-9999))
        self.root.update()
        self.assertAlmostEqual(self.view.yview()[0], 0.0, places=2)

    def test_hidden_when_everything_fits(self):
        self.view.configure(scrollregion=(0, 0, 100, 50))
        self.root.update()
        self.assertEqual(self.bar.itemcget(self.bar._thumb, "state"), "hidden")


if __name__ == "__main__":
    unittest.main()
