"""A scrolling page of clickable text, split into regions that redraw on their own.

Entries sit between the regions, so typing in one never loses focus when the text around it changes.
"""
import tkinter as tk

from . import theme as t
from .widgets import DarkScrollbar

STYLES = {"title": dict(foreground=t.ACCENT, font=t.FONT_TITLE, spacing1=4), "head": dict(foreground=t.ACCENT, font=t.FONT_BOLD, spacing1=12),
          "bold": dict(font=t.FONT_BOLD), "small": dict(font=t.FONT_SMALL), "muted": dict(foreground=t.MUTED),
          "good": dict(foreground=t.GOOD), "bad": dict(foreground=t.BAD), "accent": dict(foreground=t.ACCENT),
          "indent": dict(lmargin1=24, lmargin2=24), "hang": dict(lmargin2=24), "gap": dict(spacing1=8),
          "chip": dict(background=t.RAISED, spacing1=4, spacing3=4), "on": dict(background=t.ACCENT, foreground=t.BG),
          "thin": dict(font=("Segoe UI", 1), spacing1=0, spacing3=0),
          "strike": dict(foreground=t.MUTED, overstrike=True)}


def put(box, index, piece, tags):
    if isinstance(piece, str):
        return box.insert(index, piece, tags)
    box.image_create(index, image=piece, padx=3)
    for tag in tags:
        box.tag_add(tag, f"{index}-1c")


class Page(tk.Frame):
    def __init__(self, parent, layout):
        """layout: region names (str) and entries as (name, callback for a changed text)."""
        super().__init__(parent, bg=t.BG)
        self.text = tk.Text(self, bg=t.BG, fg=t.TEXT, font=t.FONT, relief="flat", bd=0, wrap="word", width=10, height=5,
                            highlightthickness=0, cursor="arrow", state="disabled", takefocus=0, padx=2,
                            selectbackground=t.RAISED, inactiveselectbackground=t.RAISED, spacing1=1, spacing3=2)
        bar = DarkScrollbar(self, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for name, style in STYLES.items():
            self.text.tag_configure(name, **style)
        self.entries, self.holders, self._clicks, self._number = {}, {}, {}, 0
        self.text.configure(state="normal")
        for part in layout:
            if isinstance(part, str):
                self.text.insert("end-1c", "\n", "thin")
                self.text.mark_set(part + "<", "end-2c")
                self.text.mark_gravity(part + "<", "left")
                self.text.mark_set(part + ">", "end-2c")
            else:
                self._entry(*part)
        self.text.configure(state="disabled")
        self.text.bind("<Configure>", self._fit)

    def _entry(self, name, changed):
        holder = tk.Frame(self.text, bg=t.BG, height=1, width=1)
        entry = tk.Entry(holder, bg=t.RAISED, fg=t.TEXT, insertbackground=t.TEXT, relief="flat", font=t.FONT,
                         highlightthickness=1, highlightbackground=t.BORDER, highlightcolor=t.ACCENT)
        entry.bind("<KeyRelease>", lambda _e: changed())
        entry.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-e.delta // 120 * 2, "units"))
        entry.pack(side="left", ipady=3)
        self.text.window_create("end-1c", window=holder)
        self.text.insert("end-1c", "\n", "thin")
        self.entries[name], self.holders[name] = entry, holder

    def _fit(self, event):
        zero = max(1, self.tk.call("font", "measure", t.FONT, "0"))
        for entry in self.entries.values():
            entry.configure(width=max(10, (event.width - 24) // int(zero)))

    def show_entry(self, name, visible):
        if visible:
            self.entries[name].pack(side="left", ipady=3)
        else:
            self.entries[name].pack_forget()
            self.holders[name].configure(height=1, width=1)

    def write(self, region, parts):
        """parts: (text or picture, tags) or (text or picture, tags, click handler). A picture of None is skipped."""
        box = self.text
        top = box.yview()[0]
        box.configure(state="normal")
        for tag in self._clicks.pop(region, ()):
            box.tag_delete(tag)
        box.delete(region + "<", region + ">")
        clicks = self._clicks[region] = []
        box.mark_gravity(region + ">", "right")
        for part in parts:
            if part[0] is None:
                continue
            tags = tuple(part[1].split()) if part[1] else ()
            if len(part) > 2:
                self._number += 1
                click = f"click{self._number}"
                clicks.append(click)
                box.tag_bind(click, "<Button-1>", lambda _e, fn=part[2]: self.after_idle(fn))
                box.tag_bind(click, "<Enter>", lambda _e: box.configure(cursor="hand2"))
                box.tag_bind(click, "<Leave>", lambda _e: box.configure(cursor="arrow"))
                tags += (click,)
            put(box, region + ">", part[0], tags)
        box.mark_gravity(region + ">", "left")
        box.configure(state="disabled")
        box.yview_moveto(top)

    def see(self, region):
        self.text.see(region + ">")
        self.text.see(region + "<")

    def region_text(self, region):
        return self.text.get(region + "<", region + ">")

    def click(self, region, label):
        """Presses the first clickable piece whose text contains label. For tests and nothing else."""
        for tag in self._clicks.get(region, ()):
            spot = self.text.tag_ranges(tag)
            if spot and label in self.text.get(spot[0], spot[1]).replace("\u00a0", " "):
                return self._press(spot[0])
        raise AssertionError(f"nothing to click named {label!r} in {region}")

    def _press(self, index):
        self.text.see(index)
        self.update()
        x, y, w, h = self.text.bbox(index)
        self.text.event_generate("<Motion>", x=x + 1, y=y + h // 2)
        self.text.event_generate("<Button-1>", x=x + 1, y=y + h // 2)
        self.text.event_generate("<ButtonRelease-1>", x=x + 1, y=y + h // 2)
        self.update()
