"""Shows the counts read from a stash tab picture, so the user can fix them before they are saved."""
import tkinter as tk
from dataclasses import dataclass

from . import theme as t
from .widgets import DarkScrollbar

MAX_COUNT = 10_000_000


@dataclass
class Reading:
    name: str
    count: int | None   # None: something is there, but the number could not be read
    sure: bool = True


class TabReview(tk.Frame):
    def __init__(self, parent, tab, readings, previous, by_hand, on_save, on_cancel):
        """previous: {name: count} of the last scan of this tab. by_hand: how many of these items were also added
        with Ctrl+C. on_save([(name, count)], remove_by_hand)."""
        super().__init__(parent, bg=t.BG)
        self.on_save = on_save
        self.rows = []  # (Reading, Entry)
        unsure = [r for r in readings if r.count is None or not r.sure]
        head = tk.Frame(self, bg=t.PANEL, padx=10, pady=8)
        head.pack(fill="x")
        self._label(head, "Check the %s tab" % tab, font=t.FONT_TITLE, fg=t.ACCENT).pack(fill="x")
        note = "Saving replaces the last scan of this tab. 0 means you have none."
        if unsure:
            note = "%d uncertain, listed first in red. " % len(unsure) + note
        self._label(head, note, fg=t.MUTED, wraplength=360).pack(fill="x")

        foot = tk.Frame(self, bg=t.PANEL, padx=10, pady=6)
        foot.pack(side="bottom", fill="x")
        self.problem = self._label(foot, "", fg=t.BAD, wraplength=360)
        self.problem.pack(fill="x")
        self.remove = tk.IntVar(self, value=1)
        if by_hand:
            text = "Remove %d of these you added with Ctrl+C, so they aren't counted twice" % by_hand
            tk.Checkbutton(foot, text=text, variable=self.remove, bg=t.PANEL, fg=t.TEXT, selectcolor=t.BG,
                           activebackground=t.PANEL, activeforeground=t.TEXT, font=t.FONT_SMALL, anchor="w",
                           justify="left", wraplength=340, takefocus=0).pack(fill="x", pady=(0, 6))
        self._button(foot, "Save", self.save, bg=t.ACCENT, fg=t.BG).pack(side="right")
        self._button(foot, "Cancel", on_cancel).pack(side="right", padx=6)

        holder = tk.Frame(self, bg=t.BG)
        holder.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(holder, bg=t.BG, highlightthickness=0, bd=0, height=80)
        bar = DarkScrollbar(holder, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(self.canvas, bg=t.BG)
        window = self.canvas.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=(0, 0, e.width, e.height)))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        body.columnconfigure(0, weight=1)
        for line, reading in enumerate(unsure + [r for r in readings if r not in unsure]):
            red = reading in unsure
            self._label(body, reading.name, fg=t.BAD if red else t.TEXT).grid(row=line, column=0, sticky="we", padx=10)
            was = previous.get(reading.name)
            if was is not None and was != reading.count:
                self._label(body, "was {:,}".format(was), fg=t.MUTED).grid(row=line, column=1, padx=6)
            entry = tk.Entry(body, width=8, bg=t.RAISED, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                             font=t.FONT, justify="right", highlightthickness=1,
                             highlightbackground=t.BAD if red else t.BORDER, highlightcolor=t.ACCENT)
            entry.insert(0, "" if reading.count is None else str(reading.count))
            entry.grid(row=line, column=2, padx=(0, 10), pady=2)
            entry.bind("<FocusIn>", self._reveal)
            self.rows.append((reading, entry))
        self._wheel(self)

    @staticmethod
    def _label(parent, text, **kw):
        options = dict(bg=parent["bg"], fg=t.TEXT, font=t.FONT_SMALL, anchor="w", justify="left")
        options.update(kw)
        return tk.Label(parent, text=text, **options)

    @staticmethod
    def _button(parent, text, command, **kw):
        options = dict(bg=t.RAISED, fg=t.TEXT, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat",
                       bd=0, padx=12, pady=4, font=t.FONT, cursor="hand2", takefocus=0)
        options.update(kw)
        return tk.Button(parent, text=text, command=command, **options)

    def _wheel(self, widget):
        widget.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"), add="+")
        for child in widget.winfo_children():
            self._wheel(child)

    def _reveal(self, event):
        """Tab key moved to a row outside the visible part."""
        total = max(1, self.canvas.bbox("all")[3])
        top, bottom = event.widget.winfo_y(), event.widget.winfo_y() + event.widget.winfo_height()
        first, last = (f * total for f in self.canvas.yview())
        if top < first or bottom > last:
            self.canvas.yview_moveto(max(0, top - 20) / total)

    def save(self):
        rows = []
        for reading, entry in self.rows:
            text = entry.get().replace(",", "").replace(" ", "")
            if not (text.isascii() and text.isdecimal() and int(text) <= MAX_COUNT):
                self.problem.configure(text="Type a whole number for %s, or 0 if you have none." % reading.name)
                entry.focus_force()
                return
            rows.append((reading.name, int(text)))
        self.on_save(rows, bool(self.remove.get()))
