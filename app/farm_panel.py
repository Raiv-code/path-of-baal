"""The Farm tab. First method: Breach, with the Genesis Tree and Breach atlas points for each thing it can give.

The trees and the points come from farm_breach.json, made by tools/build_farm.py.
"""
import functools
import itertools
import json
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path

from . import icons, ninja
from . import theme as t
from .craft_planner import money
from .widgets import DarkScrollbar

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
PRICES_FOR = 1800                           # seconds until prices are read again
USUAL = {"currency": 15, "amulets": 15, "rings": 10, "belts": 10}      # points without the Breach atlas ones
STONE = "Breachstones have no points of their own. 300 Breach Splinters combine into a Revelatory Wombgift, " \
        "which you grow in the Breachstone womb for Hiveblood. A lower level Wombgift costs less Hiveblood."
WARNING = "Atlas points can't be taken back, so take them in this order. Only the pick inside a point can be changed."
FREE = "Genesis points are free to move, so change them whenever you farm something else. " \
       "If a point is still locked, grow a few more {}s first."
NEEDS = {"Flesh Flower": "Take it once you have killed Vruun.", "Tear Open the Rift": "Opens after you beat Xesht.",
         "Sole Purpose": "Opens after you beat Xesht.", "Breeding Program": None, "Shape the Chains": "Pick Empower Rares. For more Hiveblood, pick Grow Quantity."}


@functools.lru_cache(1)
def data():
    return json.loads(Path(__file__).with_name("farm_breach.json").read_text("utf-8"))


def points_for(goal, points):
    """The points to take, in order. A goal that needs more than you have shows its smallest plan."""
    plans = {int(n): plan for n, plan in goal["plans"].items()}
    return plans[max((n for n in plans if n <= points), default=min(plans))]


def pick_text(node, goal, price):
    """What to choose inside a point, or ''."""
    options = [name for name, _text in node[5]]
    if not options:
        return ""
    if node[0] in goal["picks"]:
        return "Pick " + goal["picks"][node[0]]
    if any("Catalyst" in name for name in options):
        def worth(name):
            item = name[:-1]                # "Tul's Catalysts" -> "Tul's Catalyst"
            return max(price("Refined " + item) or 0, price(item) or 0) if goal["id"] == "refined" else price(item) or 0
        known = [name for name in options if worth(name)]
        return "Pick %s, the cheapest today" % min(known, key=worth) if len(known) == len(options) else "Pick the cheapest one"
    if node[1].startswith("Blocks"):
        return "Pick the one you want least: " + ", ".join(options)
    return "Pick one: " + ", ".join(options)


def load_prices(ctx):
    """Worker only. -> price(name) in exalted, or None."""
    client = ninja.NinjaClient(CACHE_DIR)
    league = ctx.config.get("league") or client.default_league()
    book = client.cached(league)
    if not book or time.time() - (book.oldest or 0) > ninja.MAX_AGE:
        book = client.refresh(league)[0] or book
    rate = book.exalted_rate

    def price(name):
        found = book.stackable.get(name)
        return found[1] * rate if found and rate else None
    return price


class TreeMap(tk.Canvas):
    """One womb or the Breach atlas. Taken points are gold and carry their number."""

    def __init__(self, parent):
        super().__init__(parent, bg=t.PANEL, highlightthickness=0, bd=0, height=10, cursor="arrow")
        self.tree, self.order, self.first, self.spots = None, [], 0, []
        self.told = tk.Label(self, bg=t.RAISED, fg=t.TEXT, font=t.FONT_SMALL, justify="left", padx=8, pady=5, highlightthickness=1, highlightbackground=t.ACCENT)
        self.bind("<Motion>", self._point_at)
        self.bind("<Leave>", lambda _e: self.told.place_forget())

    def show(self, tree, order, width):
        """order: node numbers in the order to take them. width: pixels to fill."""
        self.tree, self.order = tree, order
        self.delete("all")
        self.told.place_forget()
        nodes, pad = tree["nodes"], 18
        tall = max(n[3] for n in nodes) or 1
        scale = min((width - 2 * pad) / 1000, (width * 1.05 - 2 * pad) / tall)
        left = (width - 1000 * scale) / 2
        self.configure(width=width, height=round(tall * scale + 2 * pad))
        at = [(left + n[2] * scale, pad + n[3] * scale) for n in nodes]
        number = {h: i for i, h in enumerate(order, 1)}
        taken = set(order) | {0}
        for a, b in sorted(tree["links"], key=lambda ends: ends[0] in taken and ends[1] in taken):
            on = a in taken and b in taken
            self.create_line(*at[a], *at[b], fill=t.ACCENT if on else t.BORDER, width=2 if on else 1)
        self.spots = []
        for h, node in enumerate(nodes):
            x, y = at[h]
            size = (9 if node[4] else 7) if h in taken else (5 if node[4] else 3)
            self.create_oval(x - size, y - size, x + size, y + size, fill=t.ACCENT if h in taken else t.RAISED if node[4] else t.BORDER,
                             outline=t.TEXT if h in taken and node[4] else t.MUTED if node[4] else "")
            if h in number:
                self.create_text(x, y, text=number[h], fill=t.BG, font=("Segoe UI", -11, "bold"))
            self.spots.append((x, y, h))

    def _point_at(self, event):
        near = min(self.spots, key=lambda s: (s[0] - event.x) ** 2 + (s[1] - event.y) ** 2, default=None)
        if not near or (near[0] - event.x) ** 2 + (near[1] - event.y) ** 2 > 200:
            return self.told.place_forget()
        name, text, _x, _y, _big, options = self.tree["nodes"][near[2]]
        width = self.winfo_width()
        self.told.configure(text="\n".join([name] + ([text] if text else []) + ["- " + option for option, _told in options]), wraplength=int(width * .55))
        self.told.update_idletasks()
        w, h = self.told.winfo_reqwidth(), self.told.winfo_reqheight()
        self.told.place(x=max(0, min(near[0] - w / 2, width - w)), y=near[1] + 14 if near[1] + 14 + h < self.winfo_height() else max(0, near[1] - 14 - h))


class FarmPanel(tk.Frame):
    def __init__(self, parent, ctx, prices=None):
        """prices(): runs on a worker, returns price(name) -> exalted value or None."""
        super().__init__(parent, bg=t.BG)
        self.ctx, self.icons, self.data = ctx, icons.of(ctx), data()
        self._load = prices or (lambda: load_prices(ctx))
        self.price, self._priced_at, self._loading = lambda _name: None, 0.0, False
        self.closed, self._width, self._timer = False, 0, None
        saved = ctx.config.get("farm")
        self.saved = dict(saved) if isinstance(saved, dict) else {}
        self.page = "atlas" if self.saved.get("page") == "atlas" else "genesis"
        self.womb = self.saved.get("womb") if self.saved.get("womb") in [*self.data["wombs"], "breachstone"] else "currency"
        self._build()
        self.show()

    # ------------------------------------------------------------ what is chosen

    @property
    def goal(self):
        goals = self.data["wombs"][self.womb]["goals"]
        chosen = self.saved.get("goals")
        wanted = chosen.get(self.womb) if isinstance(chosen, dict) else None
        return next((g for g in goals if g["id"] == wanted), goals[0])

    def _most(self):
        return len(self.data["atlas"]["nodes"]) - 1 if self.page == "atlas" else self.data["wombs"][self.womb]["most"]

    @property
    def points(self):
        kept = self.saved.get("points")
        value = kept.get(self._points_key()) if isinstance(kept, dict) else None
        usual = self._most() if self.page == "atlas" else USUAL.get(self.womb, 0)
        return min(self._most(), max(1, value)) if isinstance(value, int) and not isinstance(value, bool) else usual

    def _points_key(self):
        return "atlas" if self.page == "atlas" else self.womb

    def _keep(self, name, value, key=None):
        if key is None:
            self.saved[name] = value
        else:
            old = self.saved.get(name)
            self.saved[name] = dict(old if isinstance(old, dict) else {}, **{key: value})
        self.ctx.config.set("farm", self.saved)

    def set_page(self, page):
        self.page = page
        self._keep("page", page)
        self.show()

    def set_womb(self, womb):
        self.womb = womb
        self._keep("womb", womb)
        self.show()

    def set_goal(self, ident):
        self._keep("goals", ident, self.womb)
        self.show()

    def add_points(self, more):
        self._keep("points", min(self._most(), max(1, self.points + more)), self._points_key())
        self.show(keep_place=True)

    # ------------------------------------------------------------ layout

    def _button(self, parent, text, command, **kw):
        options = dict(bg=t.RAISED, fg=t.TEXT, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat", bd=0, padx=8, pady=3,
                       font=t.FONT_SMALL, cursor="hand2", takefocus=0)
        options.update(kw)
        return tk.Button(parent, text=text, command=command, **options)

    def _build(self):
        head = tk.Frame(self, bg=t.PANEL)
        head.pack(fill="x")
        tk.Label(head, text="Breach", bg=t.PANEL, fg=t.TEXT, font=t.FONT_TITLE).pack(side="left", padx=(10, 6), pady=4)
        self.pages = {}
        for name, text in (("atlas", "Breach atlas"), ("genesis", "Genesis Tree")):
            self.pages[name] = self._button(head, text, lambda n=name: self.set_page(n), bg=t.PANEL, font=t.FONT_BOLD)
            self.pages[name].pack(side="right", padx=(0, 4))
        row = tk.Frame(self, bg=t.BG)
        row.pack(fill="x", padx=8, pady=(6, 0))
        self.wombs = {}
        for name in [*self.data["wombs"], "breachstone"]:
            title = self.data["wombs"][name]["title"] if name in self.data["wombs"] else "Breachstone"
            self.wombs[name] = self._button(row, title, lambda n=name: self.set_womb(n))
            self.wombs[name].pack(side="left", padx=(0, 4))
        self.row = tk.Frame(self, bg=t.BG)
        self.row.pack(fill="x", padx=8, pady=(6, 0))
        self.count = tk.Frame(self.row, bg=t.BG)
        self.count.pack(side="right")
        tk.Label(self.count, text="Points", bg=t.BG, fg=t.MUTED, font=t.FONT_SMALL).pack(side="left", padx=(6, 4))
        self._button(self.count, "\N{MINUS SIGN}", lambda: self.add_points(-1)).pack(side="left")
        self.shown = tk.Label(self.count, bg=t.BG, fg=t.TEXT, font=t.FONT_BOLD, width=3)
        self.shown.pack(side="left")
        self._button(self.count, "+", lambda: self.add_points(1)).pack(side="left")
        self.chooser = tk.Menubutton(self.row, bg=t.RAISED, fg=t.ACCENT, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat", bd=0, padx=8,
                                     pady=4, font=t.FONT_BOLD, cursor="hand2", anchor="w", takefocus=0)
        self.menu = tk.Menu(self.chooser, tearoff=0, bg=t.RAISED, fg=t.TEXT, activebackground=t.ACCENT, activeforeground=t.BG, disabledforeground=t.MUTED,
                            font=t.FONT_SMALL, bd=0, activeborderwidth=0)
        self.chooser.configure(menu=self.menu)
        body = tk.Frame(self, bg=t.BG)
        body.pack(fill="both", expand=True, padx=(8, 2), pady=6)
        self.text = tk.Text(body, bg=t.BG, fg=t.TEXT, font=t.FONT, relief="flat", bd=0, wrap="word", width=10, height=5, highlightthickness=0,
                            cursor="arrow", state="disabled", takefocus=0, selectbackground=t.RAISED, spacing1=1, spacing3=2)
        bar = DarkScrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for name, style in {"head": dict(foreground=t.ACCENT, font=t.FONT_BOLD, spacing1=10), "bold": dict(font=t.FONT_BOLD, lmargin2=48),
                            "small": dict(foreground=t.MUTED, font=t.FONT_SMALL), "step": dict(foreground=t.MUTED, font=t.FONT_SMALL, lmargin1=48, lmargin2=48),
                            "pick": dict(foreground=t.GOOD, font=t.FONT_SMALL, lmargin1=48, lmargin2=48), "warn": dict(foreground=t.BAD, font=t.FONT_SMALL),
                            "number": dict(foreground=t.ACCENT, font=t.FONT_BOLD)}.items():
            self.text.tag_configure(name, **style)
        self.text.tag_configure("number", tabs=(48,))
        self.map = None
        self.text.bind("<Configure>", self._resized)
        self.bind("<Map>", lambda e: self._refresh_prices() if e.widget is self else None)

    def _resized(self, event):
        if abs(event.width - self._width) > 3:
            self._width = event.width
            if self._timer:
                self.after_cancel(self._timer)
            self._timer = self.after(60, self._redraw)

    def _redraw(self):
        self._timer = None
        self.show(keep_place=True)

    # ------------------------------------------------------------ prices

    def _refresh_prices(self):
        if self._loading or time.monotonic() - self._priced_at < PRICES_FOR and self._priced_at:
            return
        self._loading = True

        def work():
            price = None
            try:
                price = self._load()
            except ninja.NinjaError:
                pass                        # the page works without prices
            except Exception:
                traceback.print_exc()
            self.ctx.post(lambda: self._priced(price))
        threading.Thread(target=work, daemon=True, name="farm-prices").start()

    def _priced(self, price):
        self._loading = False
        if self.closed or price is None:
            return
        self.price, self._priced_at = price, time.monotonic()
        self.show(keep_place=True)

    def _money(self, name):
        value = self.price(name)
        return money(value, self.price("Divine Orb")) if value else ""

    # ------------------------------------------------------------ the page

    def show(self, keep_place=False):
        for name, button in self.pages.items():
            button.configure(fg=t.ACCENT if name == self.page else t.MUTED)
        for name, button in self.wombs.items():
            button.configure(bg=t.ACCENT if name == self.womb else t.RAISED, fg=t.BG if name == self.womb else t.TEXT)
        genesis, stone = self.page == "genesis", self.womb == "breachstone"
        if genesis and not stone:
            self.chooser.pack(side="left", fill="x", expand=True)
            self._fill_menu()
        else:
            self.chooser.pack_forget()
        if genesis and stone:
            self.count.pack_forget()
        else:
            self.count.pack(side="right")
            self.shown.configure(text=self.points)
        place = self.text.yview()[0] if keep_place else 0.0
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if not genesis:
            self._atlas()
        elif stone:
            self._stone()
        else:
            self._genesis()
        self.text.configure(state="disabled")
        self.text.yview_moveto(place)

    def _fill_menu(self):
        self.menu.delete(0, "end")
        goal = self.goal
        self.chooser.configure(text="\N{BLACK DOWN-POINTING SMALL TRIANGLE}  " + goal["title"])
        for group, goals in itertools.groupby(self.data["wombs"][self.womb]["goals"], key=lambda g: g["group"]):
            if self.menu.index("end") is not None:
                self.menu.add_separator()
            self.menu.add_command(label=group, state="disabled")
            for g in goals:
                best = max(((self.price(name) or 0, name) for name in g["prices"]), default=(0, ""))
                self.menu.add_command(label="   " + g["title"], accelerator=self._money(best[1]) if best[0] else "", command=lambda i=g["id"]: self.set_goal(i))

    def _put(self, text, tag=""):
        self.text.insert("end", text, tag)

    def _draw(self, tree, order):
        self.map = TreeMap(self.text)       # emptying the text destroyed the last one
        self.map.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-3 if e.delta > 0 else 3, "units"))
        self.map.show(tree, order, max(240, self.text.winfo_width() - 6))
        self.text.window_create("end", window=self.map)
        self._put("\nPoint at a circle to see what it does.\n", "small")

    def _prices(self, names):
        rows = [(name, self._money(name)) for name in names]
        if any(price for _name, price in rows):
            self._put("Worth right now\n", "head")
            self.text.tag_configure("price", tabs=(max(200, self.text.winfo_width() - 40), "right"))
            for name, price in rows:
                if price:
                    picture, start = self.icons.get(name), self.text.index("end-1c")
                    if picture:
                        self.text.image_create("end", image=picture, padx=4)
                    self._put(" %s\t%s\n" % (name, price))
                    self.text.tag_add("price", start, "end-1c")

    def _genesis(self):
        womb, goal = self.data["wombs"][self.womb], self.goal
        order = points_for(goal, self.points)
        if len(order) > self.points:
            self._put("This needs at least %d points. You have %d.\n" % (len(order), self.points), "warn")
        if goal["tip"]:
            self._put(goal["tip"] + "\n", "small")
        self._draw(womb, order)
        self._put("Take these, in this order\n", "head")
        self._steps(womb["nodes"], order, lambda node: pick_text(node, goal, self.price))
        self._prices(goal["prices"])
        self._put("Good to know\n", "head")
        self._put(FREE.format(womb["gift"]) + "\n", "small")
        if not goal["prices"] and self.womb != "currency":
            self._put("There's no price list for these. Check a finished one with the price key.\n", "small")
        self._put("The effects come from the game's data. The game doesn't say how likely each drop is, so the order is our best estimate.\n", "small")

    def _steps(self, nodes, order, pick):
        number = 1
        for name, same in itertools.groupby(order, key=lambda h: (nodes[h][0], nodes[h][1])):
            count = len(list(same))
            last = number + count - 1
            self._put("%s\t" % (number if count == 1 else "%d-%d" % (number, last)), "number")
            self._put(name[0] + "\n", "bold")
            if name[1]:
                self._put(name[1] + ("  (each)" if count > 1 else "") + "\n", "step")
            told = pick(nodes[order[last - 1]])
            if told:
                self._put(told + "\n", "pick")
            number = last + 1

    def _atlas(self):
        tree, plan = self.data["atlas"], self.data["atlas"]["orders"][self.womb]
        order = plan["order"][:self.points]
        title = "Breachstones" if self.womb == "breachstone" else self.data["wombs"][self.womb]["title"].lower()
        self._put(WARNING + "\n", "warn")
        self._draw(tree, order)
        self._put("Best order for %s\n" % title, "head")

        def pick(node):
            return "Pick " + plan["fruit"] if node[0] == "Breeding Program" else NEEDS.get(node[0]) or ("Pick one: " + ", ".join(o[0] for o in node[5]) if node[5] else "")
        self._steps(tree["nodes"], order, pick)
        self._put("The order is our choice from what each point does and what Breach guides agree on.\n", "small")

    def _stone(self):
        self._put(STONE + "\n")
        self._prices(["Breachstone", "Breach Splinter", "Breachlord Sac"])
        stone, splinter = self.price("Breachstone"), self.price("Breach Splinter")
        if stone and splinter:
            divine, cost = self.price("Divine Orb"), 300 * splinter
            self._put("Sell the splinters or grow them?\n", "head")
            self._put("300 splinters sell for %s, a Breachstone for %s. " % (money(cost, divine), money(stone, divine)))
            self._put("Growing them makes %s more, minus the Hiveblood.\n" % money(stone - cost, divine) if stone > cost else "Sell the splinters, they're worth more.\n",
                      "" if stone > cost else "pick")
        self._put("Getting more splinters\n", "head")
        self._put("In the Currency womb, choose Breach Splinters and Sacs.\n", "small")

    def close(self):
        self.closed = True
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
