"""The carved frame around the window: four strips that repeat a pattern, and four corners laid over the content.

The corners are see-through and reach into the top and bottom bars, which must be plain PANEL colour and at least
`reach` high there. Pictures come from tools/build_frame.py.
"""
import tkinter as tk
from pathlib import Path

from . import theme as t

FOLDER = Path(__file__).with_name("frame")
SCALES = (100, 125, 150, 175, 200)
CORNERS = {"nw": (0, 0), "ne": (1, 0), "sw": (0, 1), "se": (1, 1)}


class Frame:
    def __init__(self, root, scale):
        folder = FOLDER / str(min(SCALES, key=lambda s: abs(s - scale * 100)))
        self.pictures = {p.stem: tk.PhotoImage(master=root, file=str(p)) for p in folder.glob("*.png")}
        self.border = self.pictures["top"].height()
        self.reach = self.pictures["nw"].width() - self.border     # how far a corner goes past the border
        root.grid_rowconfigure(1, weight=1)
        root.grid_columnconfigure(1, weight=1)
        self.inside = tk.Frame(root, bg=t.BG)
        self.inside.grid(row=1, column=1, sticky="nsew")
        self.strips, self.corners = {}, {}
        for name, row, column, span in (("top", 0, 0, 3), ("bottom", 2, 0, 3), ("left", 1, 0, 1), ("right", 1, 2, 1)):
            strip = tk.Canvas(root, width=self.border if span == 1 else 1, height=self.border if span == 3 else 1,
                              bg=t.PANEL, highlightthickness=0, bd=0)
            strip.grid(row=row, column=column, columnspan=span, sticky="nsew")
            strip.bind("<Configure>", lambda e, n=name: self._fill(n, e.width, e.height))
            self.strips[name] = strip
        for name, (x, y) in CORNERS.items():
            corner = tk.Label(root, image=self.pictures[name], bg=t.PANEL, bd=0, padx=0, pady=0, highlightthickness=0)
            corner.place(relx=x, rely=y, anchor=name)
            self.corners[name] = corner

    def _fill(self, name, width, height):
        """Repeats the pattern from the middle outwards, so both ends look alike."""
        strip, picture = self.strips[name], self.pictures[name]
        strip.delete("all")
        flat = name in ("top", "bottom")
        length, step = (width, picture.width()) if flat else (height, picture.height())
        at = (length // 2) % step - step
        while at < length:
            strip.create_image(*((at, 0) if flat else (0, at)), image=picture, anchor="nw")
            at += step
