"""The frame around the window: a carved edge with a statue on each corner, standing outside the window on see-through ground.

The pictures come from tools/build_frame.py. A corner is one picture that lies across two sides, so both draw their part of it.
"""
import tkinter as tk
from pathlib import Path

from . import theme as t

FOLDER = Path(__file__).with_name("frame")
SCALES = (100, 125, 150, 175, 200)
CORNERS = ("nw", "ne", "sw", "se")
ENDS = {"top": ("nw", "ne"), "bottom": ("sw", "se"), "left": ("nw", "sw"), "right": ("ne", "se")}
SIDE, HEAD, FOOT = 36, 30, 8        # room for the statues around the edge at 100%, same numbers as in tools/frame.c
CLEAR = "#030104"                   # Windows leaves this colour out


class Frame:
    def __init__(self, root, scale):
        percent = min(SCALES, key=lambda s: abs(s - scale * 100))
        self.pictures = {p.stem: tk.PhotoImage(master=root, file=str(p)) for p in (FOLDER / str(percent)).glob("*.png")}
        edge = self.pictures["top"].height()
        self.side, self.head, self.foot = (edge + round(room * percent / 100) for room in (SIDE, HEAD, FOOT))
        self.edge = edge
        root.configure(bg=CLEAR)
        root.attributes("-transparentcolor", CLEAR)
        root.grid_rowconfigure(1, weight=1)
        root.grid_columnconfigure(1, weight=1)
        self.inside = tk.Frame(root, bg=t.BG)
        self.inside.grid(row=1, column=1, sticky="nsew")
        self.strips = {}
        for name, row, column, span in (("top", 0, 0, 3), ("bottom", 2, 0, 3), ("left", 1, 0, 1), ("right", 1, 2, 1)):
            strip = tk.Canvas(root, width=self.side if span == 1 else 1, height={"top": self.head, "bottom": self.foot}.get(name, 1),
                              bg=CLEAR, highlightthickness=0, bd=0)
            strip.grid(row=row, column=column, columnspan=span, sticky="nsew")
            strip.bind("<Configure>", lambda e, n=name: self._fill(n, e.width, e.height))
            self.strips[name] = strip

    def _fill(self, name, width, height):
        """Repeats the pattern from the middle outwards, then lays the corners over its ends."""
        strip, picture = self.strips[name], self.pictures[name]
        strip.delete("all")
        flat = name in ("top", "bottom")
        length, step = (width, picture.width()) if flat else (height, picture.height())
        above, below = (0, 0) if flat else (self.head, self.foot)       # how much of the corners the sides don't show
        before, after = (self.pictures[corner].width() if flat else self.pictures[corner].height() for corner in ENDS[name])
        start, end = before - above, length - after + below
        across = {"top": self.head - self.edge, "left": self.side - self.edge}.get(name, 0)
        at = start - (step - (end - start) % step) // 2
        while at < end:
            strip.create_image(*((at, across) if flat else (across, at)), image=picture, anchor="nw")
            at += step
        for corner in ENDS[name]:
            x = width if corner[1] == "e" else 0
            y = -above if corner[0] == "n" else height + below
            strip.create_image(x, y, image=self.pictures[corner], anchor=corner, tags="grip" if corner == "se" else corner)
