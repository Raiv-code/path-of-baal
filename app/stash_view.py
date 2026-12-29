"""The stash drawn like the game's stash tabs: fixed slots for the special tabs, a grid for the rest.

arrange() decides where every item goes and needs no window. StashView draws it and shows prices on hover.
Slot positions are in stash_tabs.json, item sizes in item_sizes.json, both made by tools/build_stash_tabs.py.
"""
import functools
import json
import re
import tkinter as tk
from collections import defaultdict
from pathlib import Path

from . import theme as t
from .stash_store import price_of
from .widgets import DarkScrollbar

GRID = 780                      # width of a grid page, in the same units as the slot layouts
TRIALS = ("Djinn Barya", "Inscribed Ultimatum")
GRID_TABS = [("maps", "Maps", "#7a5a2a"), ("gems", "Gems", "#1f6f68"), ("flasks", "Flasks", "#8a2f3a"),
             ("relics", "Relics", "#6d6a3a"), ("uniques", "Uniques", "#8a4a1c"), ("gear", "Gear", "#4a4a55")]
LIST = ("list", "List", "#3a322b")
SLOT, SLOT_DARK, EDGE, EDGE_LOW = "#0d0b0a", "#080706", "#6f5a38", "#3a2f20"
FILLED = "#111622"             # behind an item in a grid
MARGIN = 6


def _data(name):
    return json.loads(Path(__file__).with_name(name).read_text("utf-8"))


@functools.cache
def layouts():
    return _data("stash_tabs.json")


@functools.cache
def _homes():
    """Item name -> the tab with its slot. A boss key has a slot in two tabs; its own tab wins over Fragments."""
    homes = {}
    for tab in sorted(layouts(), key=lambda x: x["id"] == "fragments"):
        for page in tab["pages"]:
            for slot in page["slots"]:
                if slot[4]:
                    homes.setdefault(slot[4], tab["id"])
    return homes


@functools.cache
def _sizes():
    return {name: tuple(size) for name, size in _data("item_sizes.json").items()}


@functools.lru_cache(4096)
def size_of(name, base=""):
    """(columns, rows) an item takes. Magic names hold their base: 'Urn Relic of Brimming'."""
    sizes = _sizes()
    for text in (base, name):
        if text in sizes:
            return sizes[text]
    padded = f" {base or name} "
    inside = max((b for b in sizes if f" {b} " in padded), key=len, default=None)
    return sizes[inside] if inside else (1, 1)


def _tier(entry):
    found = re.search(r"\(Tier (\d+)\)", entry["base"]) or re.search(r"\(Tier (\d+)\)", entry["name"])
    return int(found[1]) if found else 0


def home_of(entry):
    """(tab, page) for an item without a slot of its own. Page None: the tab has one page for all."""
    kind, name = entry.get("class", ""), "%s %s" % (entry["name"], entry["base"])
    if entry["group"] == "Relics":
        return "relics", None
    if entry["rarity"] == "Unique":
        return "uniques", None
    if "Waystone" in name:
        return "maps", "Tier %d" % _tier(entry)
    if "Tablet" in kind or entry["group"] == "Waystones/Tablets":
        return "fragments", "Tablets"
    if any(key in name for key in TRIALS):
        return "fragments", "Trials"
    if entry["group"] == "Gems":
        return "gems", None
    if "Flask" in kind or "Charm" in kind:
        return "flasks", None
    return "gear", None


def pack(entries, columns, rows=12):
    """Fills a grid column by column like the game does. -> ([(x, y, w, h, entry)], rows used, at least `rows`)"""
    taken, placed = set(), []
    order = sorted(entries, key=lambda e: (-size_of(e["name"], e["base"])[1], -size_of(e["name"], e["base"])[0],
                                           e["base"], e["name"], e["id"]))
    for entry in order:
        w, h = size_of(entry["name"], entry["base"])
        w = min(w, columns)
        top = 0
        while True:       # the visible square first, then one more square below it, and so on
            spot = next(((x, y) for x in range(columns - w + 1) for y in range(top, top + rows - h + 1)
                         if not any((x + i, y + j) in taken for i in range(w) for j in range(h))), None)
            if spot:
                break
            top += rows
        taken.update((spot[0] + i, spot[1] + j) for i in range(w) for j in range(h))
        placed.append((*spot, w, h, entry))
    return placed, max([rows] + [y + h for _x, y, _w, h, _e in placed])


def _grid(title, entries, columns=12):
    placed, rows = pack(entries, columns, columns)
    unit = GRID / columns
    return {"title": title, "width": GRID, "height": rows * unit, "grid": (columns, rows), "craft": None,
            "cells": [(x * unit, y * unit, w * unit, h * unit, e["name"], [e]) for x, y, w, h, e in placed]}


def arrange(entries):
    """[{"id", "title", "colour", "entries", "pages"}]. Every entry is in exactly one tab."""
    slotted, loose, free = defaultdict(list), defaultdict(lambda: defaultdict(list)), []
    for entry in entries:
        if entry["name"] in _homes():
            slotted[entry["name"]].append(entry)
        elif entry["stackable"]:
            free.append(entry)              # new or league currency goes in the open slots under the Currency tab
        else:
            tab, page = home_of(entry)
            loose[tab][page].append(entry)
    tabs = []
    for tab in layouts():
        mine, pages = [], []
        for page in tab["pages"]:
            cells = []
            for x, y, w, h, name, hidden in page["slots"]:
                if name:
                    here = slotted[name] if _homes()[name] == tab["id"] else []
                else:
                    here = [free.pop(0)] if free else []
                mine += here
                if here or not hidden:
                    cells.append((x, y, w, h, name or (here[0]["name"] if here else ""), here))
            pages.append({"title": page["title"], "width": page["width"], "height": page["height"], "grid": None,
                          "craft": page["craft"], "cells": cells})
        if tab["id"] == "fragments":
            for title in ("Tablets", "Trials"):
                pages.append(_grid(title, loose["fragments"][title]))
                mine += loose["fragments"][title]
        tabs.append({"id": tab["id"], "title": tab["title"], "colour": tab["colour"], "entries": mine, "pages": pages})
    loose["gear"][None] += free
    for ident, title, colour in GRID_TABS:
        parts = loose[ident]
        mine = [e for part in parts.values() for e in part]
        if ident == "maps":
            pages = [_grid(p.replace("Tier 0", "Waystones"), parts[p])
                     for p in sorted(parts, key=lambda p: -int(p.split()[1]))] or [_grid("Waystones", [])]
        elif ident == "gear":
            pages = [_grid("Normal", mine), _grid("Quad", mine, 24)]
        else:
            pages = [_grid("", mine)]
        tabs.append({"id": ident, "title": title, "colour": colour, "entries": mine, "pages": pages})
    return tabs


def number(value):
    """Two or more figures that matter, never rounded to zero: 0.0031, 0.45, 12.5, 1,234."""
    if value >= 100:
        return "{:,.0f}".format(value)
    if value >= 10:
        return ("%.1f" % value).removesuffix(".0")
    if value >= 0.1 or value == 0:
        return ("%.2f" % value).rstrip("0").rstrip(".") if value else "0"
    return ("%.*f" % (min(8, 1 - int(("%e" % value).split("e")[1])), value)).rstrip("0").rstrip(".")


def amounts(low, high):
    a, b = number(low), number(high)
    return a if a == b else "%s to %s" % (a, b)


def value_of(entries, book):
    """(low, high, how many have a price) in divine."""
    low = high = priced = 0
    for entry in entries:
        quote, _reason = price_of(entry, book)
        if quote:
            low, high, priced = low + quote.low * entry["count"], high + quote.high * entry["count"], priced + 1
    return low, high, priced


def mark_of(name):
    """The game writes II and III on the better versions of the basic orbs."""
    if "Jeweller" in name or not re.search(r"\bOrb\b", name):
        return ""
    return {"Greater": "II", "Perfect": "III"}.get(name.split()[0], "")


class StashView(tk.Frame):
    """Tab strip, slots and hover prices. `chosen(id or None)` is called when the user clicks an item."""

    def __init__(self, parent, pictures, chosen, spare=lambda: 0):
        super().__init__(parent, bg=t.BG)
        self.icons, self.chosen, self.spare = pictures, chosen, spare
        self.book, self.tabs, self.current, self.page = None, arrange([]), "currency", defaultdict(int)
        self.picked, self._hover, self._cells, self._timer, self._drawn = None, None, [], None, None

        self.strip = tk.Frame(self, bg=t.BG, height=10)
        self.strip.pack(fill="x", pady=(4, 0))
        self.strip.bind("<Configure>", lambda e: self._flow(e.width))
        self.buttons = {}
        for ident, title, colour in [(x["id"], x["title"], x["colour"]) for x in self.tabs] + [LIST]:
            button = tk.Label(self.strip, text=title, bg=colour, font=t.FONT_SMALL, padx=5, pady=1, cursor="hand2")
            button.colour = colour
            button.bind("<Button-1>", lambda _e, i=ident: self.show(i))
            self.buttons[ident] = button
        self.bar = tk.Frame(self, bg=t.PANEL, padx=6, pady=2)
        self.bar.pack(fill="x")
        self.worth = tk.Label(self.bar, bg=t.PANEL, fg=t.ACCENT, font=t.FONT_BOLD, anchor="e")
        self.worth.pack(side="right")
        self.pages = tk.Frame(self.bar, bg=t.PANEL)
        self.pages.pack(side="left")
        self.area = tk.Frame(self, bg=t.BG)
        self.area.pack(fill="both", expand=True)
        self.board = tk.Frame(self.area, bg=t.BG)
        self.canvas = tk.Canvas(self.board, bg=t.BG, highlightthickness=0, bd=0, height=80, width=80, takefocus=0)
        scroll = DarkScrollbar(self.board, command=self._scroll)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._soon())
        self.canvas.bind("<Motion>", self._move)
        self.canvas.bind("<Leave>", lambda _e: self._point(None))
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<MouseWheel>", lambda e: self._scroll("scroll", -e.delta // 120 * 2, "units"))
        self.list = None            # the plain list, set by the panel
        self._make_tip()
        self.bind("<Destroy>", self._gone)

    # ------------------------------------------------------------ content

    def fill(self, entries, book):
        self.book, self.tabs = book, arrange(entries)
        self._refresh()

    def tab(self, ident=None):
        return next((x for x in self.tabs if x["id"] == (ident or self.current)), None)

    def show(self, ident, page=None):
        self.current = ident
        if page is not None:
            self.page[ident] = page
        self.canvas.yview_moveto(0)
        self._refresh()

    def reveal(self, ident):
        """Opens the tab and page with this item, unless the list is open."""
        if self.current == "list":
            return
        for tab in [self.tab(), *self.tabs]:
            pages = list(enumerate(tab["pages"]))
            pages.sort(key=lambda p: p[0] != self.page[tab["id"]])
            for number_, page in pages:
                if any(e["id"] == ident for cell in page["cells"] for e in cell[5]):
                    if (tab["id"], number_) != (self.current, self.page[self.current]):
                        self.show(tab["id"], number_)
                    self._see(ident)
                    return

    def pick(self, ident):
        if ident != self.picked:
            self.picked = ident
            self._outline()

    # ------------------------------------------------------------ strip and page buttons

    def _flow(self, width):
        x = y = 0
        for button in self.buttons.values():
            w, h = button.winfo_reqwidth(), button.winfo_reqheight()
            if x and x + w > width:
                x, y = 0, y + h + 2
            button.place(x=x, y=y)
            x += w + 1
        self.strip.configure(height=y + h)

    def _refresh(self):
        tab = self.tab()
        filled = {x["id"] for x in self.tabs if x["entries"]} | {"list"}
        for ident, button in self.buttons.items():
            on = ident == self.current
            button.configure(bg=t.ACCENT if on else button.colour,
                             fg=t.BG if on else t.TEXT if ident in filled else t.MUTED)
        for child in self.pages.winfo_children():
            child.destroy()
        if self.current == "list" and self.list:
            self.bar.pack_forget()
            self.board.pack_forget()
            self._point(None)
            self.list.pack(fill="both", expand=True)
            return
        if self.list:
            self.list.pack_forget()
        self.bar.pack(fill="x", before=self.area)
        self.board.pack(fill="both", expand=True)
        self.page[self.current] = min(self.page[self.current], len(tab["pages"]) - 1)
        if len(tab["pages"]) > 1:
            for number_, page in enumerate(tab["pages"]):
                on = number_ == self.page[self.current]
                label = tk.Label(self.pages, text=page["title"], bg=t.BORDER if on else t.RAISED, padx=6, cursor="hand2",
                                 fg=t.ACCENT if on else t.TEXT, font=t.FONT_SMALL)
                label.bind("<Button-1>", lambda _e, n=number_: self.show(self.current, n))
                label.pack(side="left", padx=(0, 2))
        low, high, priced = value_of(tab["entries"], self.book) if self.book else (0, 0, 0)
        text = "Empty" if not tab["entries"] else "Not priced" if not priced else amounts(low, high) + " div"
        picture = self.icons.unit(text) if priced else None
        self.worth.configure(text=" " + text if picture else text, image=picture or "", compound="left")
        self._draw()

    # ------------------------------------------------------------ drawing

    def _soon(self):
        if self._timer:
            self.after_cancel(self._timer)
        self._timer = self.after(60, self._resized)

    def _resized(self):
        self._timer = None
        if self.current != "list" and self._scale() != self._drawn:
            self._draw()

    def _scale(self):
        """Fits the page in the window. The item box under it doesn't count, so clicking an item never resizes."""
        page = self.tab()["pages"][self.page[self.current]]
        wide = self.canvas.winfo_width() - 2 * MARGIN
        tall = self.canvas.winfo_height() + self.spare() - 2 * MARGIN
        shown = page["width"] if page["grid"] else page["height"]     # a long grid scrolls instead of shrinking
        return round(max(min(.5, wide / page["width"]), min(wide / page["width"], tall / shown, 1.6)), 3)

    def _draw(self):
        canvas = self.canvas
        self._point(None)
        canvas.delete("all")
        self._cells = []
        if canvas.winfo_width() < 60:
            self._drawn = None
            return
        page = self.tab()["pages"][self.page[self.current]]
        k = self._drawn = self._scale()
        left = max(MARGIN, (canvas.winfo_width() - page["width"] * k) / 2)

        def box(x, y, w, h):
            return left + x * k, MARGIN + y * k, left + (x + w) * k, MARGIN + (y + h) * k
        if page["craft"]:
            self._slot(box(*page["craft"]), max(1, round(3 * k)))
        if page["grid"]:
            columns, rows = page["grid"]
            unit = GRID / columns
            canvas.create_rectangle(box(0, 0, GRID, rows * unit), fill=SLOT, outline=EDGE)
            for i in range(1, columns):
                canvas.create_line(*box(i * unit, 0, 0, rows * unit), fill=EDGE_LOW)
            for i in range(1, rows):
                canvas.create_line(*box(0, i * unit, GRID, 0), fill=EDGE_LOW)
        for x, y, w, h, name, entries in page["cells"]:
            spot = box(x, y, w, h)
            if page["grid"]:
                canvas.create_rectangle(spot, fill=FILLED, outline=EDGE_LOW)
            else:
                self._slot(spot, max(1, round(2 * k)))
            self._cells.append((spot, name, entries))
            if name:
                self._item(spot, name, entries, bool(page["grid"]))
        canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), page["height"] * k + 2 * MARGIN))
        self._outline()

    def _slot(self, spot, edge):
        a, b, c, d = spot
        self.canvas.create_rectangle(a, b, c, d, fill=EDGE_LOW, outline=EDGE)
        self.canvas.create_rectangle(a + edge, b + edge, c - edge, d - edge, fill=SLOT, outline=SLOT_DARK)

    def _item(self, spot, name, entries, grid):
        a, b, c, d = spot
        first = entries[0] if entries else {"name": name, "base": name, "rarity": "Currency"}
        size = max(12, int((max(c - a, d - b) - 6) // 4 * 4))       # steps of 4, so resizing doesn't need new pictures
        picture = self.icons.item(first["name"], first["base"], first["rarity"], size, faint=not entries)
        if picture:
            self.canvas.create_image((a + c) / 2, (b + d) / 2, image=picture)
        else:
            self.canvas.create_text((a + c) / 2, (b + d) / 2, text=name, width=c - a - 4, justify="center",
                                    fill=t.RARITY.get(first["rarity"], t.TEXT) if entries else t.BORDER,
                                    font=("Segoe UI", -9))
        height = max(10, round(min(c - a, d - b) * .3))
        count = sum(e["count"] for e in entries)
        if entries and (count > 1 or first["stackable"] and not grid):
            self._text(a + 4, b + 2, "nw", str(count), height)
        if entries and mark_of(name) and not grid:
            self._text(c - 4, d - 2, "se", mark_of(name), height)

    def _text(self, x, y, anchor, text, height):
        font = ("Segoe UI", -height, "bold")
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            self.canvas.create_text(x + dx, y + dy, anchor=anchor, text=text, fill="#000000", font=font)
        self.canvas.create_text(x, y, anchor=anchor, text=text, fill="#ffffff", font=font)

    def _outline(self):
        self.canvas.delete("outline")
        for spot, _name, entries in self._cells:
            if self.picked is not None and any(e["id"] == self.picked for e in entries):
                self.canvas.create_rectangle(spot, outline=t.ACCENT, width=2, tags="outline")
        if self._hover is not None:
            self.canvas.create_rectangle(self._cells[self._hover][0], outline=t.TEXT, tags="outline")

    def _see(self, ident):
        """Scrolls until the item is visible."""
        self.update_idletasks()
        for spot, _name, entries in self._cells:
            if any(e["id"] == ident for e in entries):
                top, height = self.canvas.canvasy(0), self.canvas.winfo_height()
                if spot[1] < top or spot[3] > top + height:
                    whole = float(self.canvas["scrollregion"].split()[3])
                    self.canvas.yview_moveto(max(0, (spot[1] + spot[3] - height) / 2) / whole)
                return

    def _scroll(self, *how):
        self._point(None)
        if how[0] == "moveto" or self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview(*how)

    # ------------------------------------------------------------ mouse

    def _at(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        return next((i for i, (s, name, _e) in enumerate(self._cells)
                     if name and s[0] <= x < s[2] and s[1] <= y < s[3]), None)

    def _move(self, event):
        self._point(self._at(event))

    def _click(self, event):
        found = self._at(event)
        entries = self._cells[found][2] if found is not None else []
        self.chosen(entries[0]["id"] if entries else None)

    def _point(self, index):
        if index == self._hover:
            return
        self._hover = index
        self._outline()
        if index is None:
            self.tip.place_forget()
        else:
            self._show_tip(*self._cells[index])

    # ------------------------------------------------------------ hover box

    def _make_tip(self):
        self.tip = tk.Frame(self, bg=t.PANEL, highlightthickness=1, highlightbackground=t.ACCENT, padx=8, pady=5)
        def label(row, column, span=1, **kw):
            made = tk.Label(self.tip, bg=t.PANEL, fg=kw.pop("fg", t.TEXT), font=kw.pop("font", t.FONT_SMALL), anchor="w",
                            justify="left", compound="left", padx=0, pady=0, **kw)
            made.grid(row=row, column=column, columnspan=span, sticky="w", padx=(0, 10))
            return made
        self.tip_name = label(0, 0, 3, font=t.FONT_BOLD, wraplength=300)
        self.tip_rows = [[label(r, 0, fg=t.MUTED), label(r, 1), label(r, 2)] for r in (1, 2)]
        self.tip_note = label(3, 0, 3, fg=t.MUTED, wraplength=300)

    def describe(self, name, entries):
        """{"each", "stack": (label, exalted text, divine text) or None, "note"} for the hover box."""
        entry = entries[0] if entries else {"name": name, "base": name, "rarity": "Currency", "stackable": True,
                                            "count": 1, "identified": True, "corrupted": False, "special": "",
                                            "group": "Currency", "text": "", "class": ""}
        count, rate = sum(e["count"] for e in entries), self.book.exalted_rate if self.book else None
        quote, reason = price_of(entry, self.book) if self.book else (None, "prices are still loading")

        def row(title, low, high):
            return title, amounts(low * rate, high * rate) + " ex" if rate else "", amounts(low, high) + " div"
        each = stack = None
        note = []
        if not entries:
            other = next((x for x in self.tabs if any(e["name"] == name for e in x["entries"])), None)
            note = ["You have {:,}, shown in the {} tab.".format(
                sum(e["count"] for e in other["entries"] if e["name"] == name), other["title"])] if other \
                else ["None in your stash."]
        if quote:
            each = row("Each", quote.low, quote.high)
            if entries:
                low, high, _priced = value_of(entries, self.book)
                stack = row("Stack of {:,}".format(count) if entry["stackable"] else "All {:,}".format(count), low, high) \
                    if count > 1 or entry["stackable"] else None
            if not quote.confident:
                note.append("Uncertain. " + quote.note)
            elif entry.get("manual"):
                note.append(quote.note)
        else:
            note.append("Not priced: %s." % reason)
        return {"each": each, "stack": stack, "note": " ".join(note).strip()}

    def _show_tip(self, spot, name, entries):
        told = self.describe(name, entries)
        self.tip_name.configure(text=name, fg=t.RARITY.get(entries[0]["rarity"] if entries else "Currency", t.TEXT))
        for labels, row in zip(self.tip_rows, (told["each"], told["stack"])):
            for label, text in zip(labels, row or ("", "", "")):
                picture = self.icons.unit(text) if text.endswith((" ex", " div")) else None
                label.configure(text=" " + text if picture else text, image=picture or "")
                label.grid() if row else label.grid_remove()
        self.tip_note.configure(text=told["note"])
        self.tip_note.grid() if told["note"] else self.tip_note.grid_remove()
        self.tip.update_idletasks()
        w, h = self.tip.winfo_reqwidth(), self.tip.winfo_reqheight()
        x0, y0 = self.canvas.winfo_rootx() - self.winfo_rootx(), self.canvas.winfo_rooty() - self.winfo_rooty()
        top, bottom = (y0 + v - self.canvas.canvasy(0) for v in (spot[1], spot[3]))
        x = min(max(0, x0 + (spot[0] + spot[2]) / 2 - w / 2), max(0, self.winfo_width() - w))
        # Above or below the slot, never on it: under the pointer it would flicker.
        y = bottom + 4 if bottom + 4 + h <= self.winfo_height() or top - 4 - h < 0 else top - 4 - h
        self.tip.place(x=int(x), y=int(y))
        self.tip.lift()

    def _gone(self, event):
        if event.widget is self and self._timer:
            self.after_cancel(self._timer)
            self._timer = None
