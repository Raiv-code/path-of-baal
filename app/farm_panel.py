"""The Farm tab: what to take on the trees for each thing to farm.

Breach has the Genesis Tree and the Breach atlas. The other methods have an atlas tree and a page about tablets and maps.
Everything comes from farm_<method>.json, made by tools/build_farm.py.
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
       "If a point is still locked, grow a few more {}s first. " \
       "The quest gives 8 points, the Breach atlas 2 more for each womb, and 5 more for currency and amulets."
CATALYSTS = ["%s Catalyst" % k for k in ("Flesh", "Neural", "Carapace", "Adaptive", "Reaver", "Sibilant", "Skittering", "Necrotic",
                                         "Xoph's", "Tul's", "Esh's", "Uul-Netol's", "Chayula's")]
NEEDS = {"Flesh Flower": "Take it once you have killed Vruun.", "Tear Open the Rift": "Opens after you beat Xesht.",
         "Sole Purpose": "Opens after you beat Xesht.", "Breeding Program": None, "Shape the Chains": "Pick Empower Rares. For more Hiveblood, pick Grow Quantity."}


METHODS = {"breach": "Breach", "delirium": "Delirium", "ritual": "Ritual"}
PAGES = {"breach": (("atlas", "Breach atlas"), ("genesis", "Genesis Tree")), "delirium": (("maps", "Tablets and maps"), ("atlas", "Atlas points")),
         "ritual": (("maps", "Maps"), ("favours", "Rewards"), ("atlas", "Atlas points"))}
UNIQUES = ["Mageblood", "Headhunter", "Kalandra's Touch", "Astramentis", "Original Sin", "Alpha's Howl", "Defiance of Destiny", "Dream Fragments", "Yoke of Suffering"]
FEARS = "I know your childhood fears..."
EMOTIONS = ["Diluted Liquid Ire", "Diluted Liquid Guilt", "Diluted Liquid Greed", "Liquid Paranoia", "Liquid Envy", "Liquid Disgust", "Liquid Despair",
            "Concentrated Liquid Fear", "Concentrated Liquid Suffering", "Concentrated Liquid Isolation"]      # 3 of one make the next


@functools.lru_cache(None)
def data(method="breach"):
    return json.loads(Path(__file__).with_name("farm_%s.json" % method).read_text("utf-8"))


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
        if found or name not in book.uniques:
            return found[1] * rate if found and rate else None
        return min(row[4] for row in book.uniques[name]) * rate if rate else None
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
        self.method = self.saved.get("method") if self.saved.get("method") in METHODS else "breach"
        self.page = self._first_page()
        self.womb = self.saved.get("womb") if self.saved.get("womb") in [*self.data["wombs"], "breachstone"] else "currency"
        self._build()
        self.show()

    # ------------------------------------------------------------ what is chosen

    @property
    def breach(self):
        return self.method == "breach"

    def _first_page(self):
        known = [name for name, _title in PAGES[self.method]]
        saved = self.saved.get("page")
        return saved if saved in known else known[-1]

    def _goals(self):
        return self.data["wombs"][self.womb]["goals"] if self.breach else data(self.method)["goals"]

    @property
    def goal(self):
        goals, chosen = self._goals(), self.saved.get("goals")
        wanted = chosen.get(self.womb if self.breach else self.method) if isinstance(chosen, dict) else None
        return next((g for g in goals if g["id"] == wanted), goals[0])

    def _most(self):
        if not self.breach:
            return len(data(self.method)["nodes"]) - 1
        return len(self.data["atlas"]["nodes"]) - 1 if self.page == "atlas" else self.data["wombs"][self.womb]["most"]

    @property
    def points(self):
        kept = self.saved.get("points")
        value = kept.get(self._points_key()) if isinstance(kept, dict) else None
        usual = self._most() if self.page == "atlas" else USUAL.get(self.womb, 0)
        return min(self._most(), max(1, value)) if isinstance(value, int) and not isinstance(value, bool) else usual

    def _points_key(self):
        return self.method if not self.breach else "atlas" if self.page == "atlas" else self.womb

    def _keep(self, name, value, key=None):
        if key is None:
            self.saved[name] = value
        else:
            old = self.saved.get(name)
            self.saved[name] = dict(old if isinstance(old, dict) else {}, **{key: value})
        self.ctx.config.set("farm", self.saved)

    def set_method(self, method):
        self.method = method
        self._keep("method", method)
        self.page = self._first_page()
        self._page_buttons()
        self.show()

    def set_page(self, page):
        self.page = page
        self._keep("page", page)
        self.show()

    def set_womb(self, womb):
        self.womb = womb
        self._keep("womb", womb)
        self.show()

    def set_goal(self, ident):
        self._keep("goals", ident, self.womb if self.breach else self.method)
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

    def _menu(self, parent, **look):
        button = tk.Menubutton(parent, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat", bd=0, cursor="hand2", anchor="w", takefocus=0, **look)
        menu = tk.Menu(button, tearoff=0, bg=t.RAISED, fg=t.TEXT, activebackground=t.ACCENT, activeforeground=t.BG, disabledforeground=t.MUTED,
                       font=t.FONT_SMALL, bd=0, activeborderwidth=0)
        button.configure(menu=menu)
        return button, menu

    def _page_buttons(self):
        for button in self.pages.values():
            button.destroy()
        self.pages = {}
        for name, text in PAGES[self.method]:
            self.pages[name] = self._button(self.head, text, lambda n=name: self.set_page(n), bg=t.PANEL, font=t.FONT_BOLD)
            self.pages[name].pack(side="right", padx=(0, 4))

    def _build(self):
        head = tk.Frame(self, bg=t.PANEL)
        head.pack(fill="x")
        self.methods, menu = self._menu(head, bg=t.PANEL, fg=t.TEXT, font=t.FONT_TITLE, padx=6, pady=2)
        self.methods.pack(side="left", padx=(4, 6), pady=2)
        for name, title in METHODS.items():
            menu.add_command(label=title, command=lambda n=name: self.set_method(n))
        self.head, self.pages = head, {}
        self._page_buttons()
        row = self.womb_row = tk.Frame(self, bg=t.BG)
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
        self.chooser, self.menu = self._menu(self.row, bg=t.RAISED, fg=t.ACCENT, font=t.FONT_BOLD, padx=8, pady=4)
        body = self.body = tk.Frame(self, bg=t.BG)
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
                            "number": dict(foreground=t.ACCENT, font=t.FONT_BOLD), "line": dict(lmargin2=48), "good": dict(foreground=t.GOOD)}.items():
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
        self.methods.configure(text="\N{BLACK DOWN-POINTING SMALL TRIANGLE} " + METHODS[self.method])
        if self.breach:
            self.womb_row.pack(fill="x", padx=8, pady=(6, 0), after=self.head)
        else:
            self.womb_row.pack_forget()
        favours = self.page == "favours"
        genesis, stone = self.page == "genesis", self.breach and self.womb == "breachstone"
        if genesis and not stone or not self.breach and not favours:
            self.chooser.pack(side="left", fill="x", expand=True)
            self._fill_menu()
        else:
            self.chooser.pack_forget()
        if genesis and stone or favours or self.page == "maps":
            self.count.pack_forget()
        else:
            self.count.pack(side="right")
            self.shown.configure(text=self.points)
        if genesis and stone or favours:
            self.row.pack_forget()          # nothing to choose here
        else:
            self.row.pack(fill="x", padx=8, pady=(6, 0), before=self.body)
        place = self.text.yview()[0] if keep_place else 0.0
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if not self.breach:
            {"atlas": self._points, "maps": self._maps, "favours": self._favours}[self.page]()
        elif not genesis:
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
        for group, goals in itertools.groupby(self._goals(), key=lambda g: g["group"]):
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
        if goal["id"] in ("catalysts", "refined"):
            self._put(self._catalysts(), "small")
        self._draw(womb, order)
        self._put("Take these, in this order\n", "head")
        self._steps(womb["nodes"], order, lambda node: pick_text(node, goal, self.price))
        self._prices(goal["prices"])
        self._put("Good to know\n", "head")
        self._put(FREE.format(womb["gift"]) + "\n", "small")
        if not goal["prices"] and self.womb != "currency":
            self._put("There's no price list for these. Check a finished one with the price key.\n", "small")
        self._put("The effects come from the game's data. The game doesn't say how likely each drop is, so the order is our best estimate.\n", "small")

    def _catalysts(self):
        """Which of the two Catalyst setups pays more at today's prices."""
        pairs = [(self.price(k), self.price("Refined " + k), k) for k in CATALYSTS]
        pairs = [p for p in pairs if p[0] and p[1]]
        if len(pairs) < 10:
            return ""
        normal, refined = (sum(p[i] for p in pairs) / len(pairs) for i in (0, 1))
        # the Refined points cost points that would grow more Catalysts, so they have to sell for this many times as much
        better = "Refined Catalysts" if refined / normal > (3.5 if self.points >= 10 else 5) else "Catalysts"
        text = "Today a Refined one sells for %.1f times a normal one on average, so the %s setup should earn more.\n" % (refined / normal, better)
        top = max(pairs, key=lambda p: p[1])
        if top[1] > refined * len(pairs) / 2:
            text += "Most of that is Refined %s, so expect long dry spells.\n" % top[2]
        return text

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

    # -- methods with an atlas tree only

    def _ancient(self, goal):
        """(take the point that turns emotions Ancient, why) for a goal about emotions."""
        if goal["fears"] == "all":
            return True, "Left for last on purpose. It turns 1 in 5 emotions Ancient, and most Ancient ones are worth far less. It also gives 25% more emotions from " \
                         "monsters, so you should end up with as many normal ones and some Ancient ones on top. Many guides skip it."
        normal, ancient = self.price(goal["fears"]), self.price("Ancient " + goal["fears"])
        if not normal or not ancient:
            return False, "It turns 1 in 5 emotions Ancient. There are no prices right now to tell if that helps you, so wait with it."
        prices = "the Ancient one sells for %s, the normal one for %s" % (self._money("Ancient " + goal["fears"]), self._money(goal["fears"]))
        return ancient > normal, "It turns 1 in 5 Ancient, and today %s." % prices

    def _points(self):
        tree, goal = data(self.method), self.goal
        picks = goal.get("picks", {})
        take, why = self._ancient(goal) if goal.get("fears") else (False, "It turns 1 in 5 emotions Ancient, and most of those are worth far less. It does nothing for this farm.")
        order = goal["ancient" if take else "order"]
        self._put(goal["tip"] + "\n", "small")
        self._put(WARNING + "\n", "warn")
        self._draw(tree, order[:self.points])
        self._put("Take these, in this order\n", "head")

        def pick(node):
            return why if node[0] == FEARS else " ".join(t for t in (tree["opens"].get(node[0]), picks.get(node[0])) if t)
        self._steps(tree["nodes"], order[:self.points], pick)
        if not take and self.method == "delirium":
            self._put("Leave this one out\n", "head")
            self._put(FEARS + "\n", "bold")
            self._put(why + "\n", "small")
        self._prices(goal["prices"])
        self._put("Good to know\n", "head")
        self._put("If a point is still locked, take the next one you can and come back to it.\n" + tree["note"] + "\n", "small")
        self._put("The effects come from the game's data. The order is our choice from what each point does and what guides agree on.\n", "small")

    def _maps(self):
        goal = self.goal
        self._put(goal["tip"] + "\n", "small")
        self._put("Look for these on your tablets\n", "head")
        for name, why in goal["tablets"]:
            self._put("\N{BULLET}\t", "number")
            self._put(name + "\n", "bold")
            self._put(why[0].upper() + why[1:] + "\n", "step")
        self._put("How to farm it\n", "head")
        for number, line in enumerate(goal["maps"], 1):
            self._put("%d\t" % number, "number")
            self._put(line + "\n", "line")
        if goal.get("kill"):
            self._kill(goal["kill"])
        self._prices(goal["prices"])
        if goal.get("combine"):
            self._combine()
        if goal.get("reforge"):
            self._reforge()

    def _kill(self, kill):
        """What a boss fight costs and what it brings on average."""
        cost = [(self.price(name) or 0) * count for name, count in kill["cost"]]
        drops = sorted((((self.price(name) or 0) * chance, name, chance) for name, chance in kill["drops"]), reverse=True)
        brings, divine = sum(d[0] for d in drops), self.price("Divine Orb")
        if not all(cost) or not brings:
            return
        self._put("Is the fight worth it?\n", "head")
        self._put("Getting in costs %s. %s brings about %s on average. " % (money(sum(cost), divine), kill["name"], money(brings, divine)))
        self._put("Worth it.\n" if brings > sum(cost) else "Sell the way in instead.\n", "good" if brings > sum(cost) else "pick")
        value, name, chance = drops[0]
        if chance < .2 and value > brings / 2:
            self._put("Most of that is %s, from about 1 kill in %d. Without one you get %s per kill.\n" % (name, round(1 / chance), money(brings - value, divine)), "small")
        self._put("The chances are guesses from players, and these are the cheapest offers.\n", "small")

    def _favours(self):
        """Which Ritual rewards to take, at today's prices."""
        divine = self.price("Divine Orb")
        priced = [(self.price(name), name, cost) for name, cost in data("ritual")["favours"] if self.price(name)]
        self._put("Finish every altar first, then open the Favours.\n", "small")
        if not priced or not divine:
            self._put("There are no prices right now. Defer Omens of Annulment, Erasure, Chance and Whittling whenever you see them.\n")
            return
        self.text.tag_configure("reward", tabs=(max(200, self.text.winfo_width() - 40), "right"))
        # worth half a Divine Orb, and not a bad deal for its Tribute like Omen of Sanctification
        good = sorted((p for p in priced if p[0] >= divine / 2 and (not p[2] or p[0] / p[2] >= divine / 10000)), key=lambda p: -p[0])
        rest = sorted((p for p in priced if p not in good and p[2]), key=lambda p: -p[0] / p[2])
        self._put("Always defer these, then buy them\n", "head")
        for value, name, cost in good:
            self._reward(name, money(value, divine), "About %s Tribute" % format(cost, ",") if cost else "")
        if any(not cost for _value, _name, cost in good):
            self._put("Those without a Tribute price are rarely sold, so their price jumps around.\n", "small")
        chase = sorted(((self.price(name), name) for name in UNIQUES if (self.price(name) or 0) >= divine / 2), reverse=True)
        if chase:
            self._put("Uniques worth deferring\n", "head")
            for value, name in chase:
                self._reward(name, money(value, divine), "")
            self._put("These are the cheapest offers. Use the price key on any other unique before you spend Tribute.\n", "small")
        useful, skip = [p for p in rest if p[0] >= divine / 100], [p for p in rest if p[0] < divine / 100]
        if useful:
            self._put("With Tribute to spare, best value first\n", "head")
            for value, name, cost in useful:
                self._reward(name, money(value, divine), "%s per 1,000 Tribute" % money(value / cost * 1000, divine))
        if skip:
            self._put("Skip these\n", "head")
            self._put(", ".join(name for _value, name, _cost in skip) + "\n", "small")
        self._put("How to spend your Tribute\n", "head")
        for line in ("Defer first and buy later. It costs about 10% and the price drops each time it comes back.",
                     "A red border is the last warning: defer it now or it's gone.",
                     "A reroll costs about 1,000 Tribute and replaces the whole page, so take what you want first.",
                     "Stop rerolling at 1,000 to 1,500 Tribute, or 2,000 if you hunt belts.",
                     "Offer the rest to the King. You lose it when you leave the map."):
            self._put("\N{BULLET}\t", "number")
            self._put(line + "\n", "line")
        self._put("The Tribute prices are rough numbers from guides. Yours change with your tablets.\n", "small")

    def _reward(self, name, price, note):
        picture, start = self.icons.get(name), self.text.index("end-1c")
        if picture:
            self.text.image_create("end", image=picture, padx=4)
        self._put(" %s\t%s\n" % (name, price))
        self.text.tag_add("reward", start, "end-1c")
        if note:
            self._put(note + "\n", "step")

    def _combine(self):
        whole, splinter, divine = self.price("Simulacrum"), self.price("Simulacrum Splinter"), self.price("Divine Orb")
        if whole and splinter:
            self._put("Sell the splinters or combine them?\n", "head")
            self._put("300 splinters sell for %s, a Simulacrum for %s. " % (money(300 * splinter, divine), money(whole, divine)))
            self._put("Combine them before you sell.\n" if whole > 300 * splinter else "Sell the splinters as they are.\n", "good")

    def _reforge(self):
        worth = [(self.price(b) - 3 * self.price(a), a, b) for a, b in zip(EMOTIONS, EMOTIONS[1:]) if self.price(a) and self.price(b) and self.price(b) > 3 * self.price(a)]
        if worth:
            self._put("Worth more when you reforge them\n", "head")
            for more, a, b in sorted(worth, reverse=True):
                self._put("3 %s make 1 %s: %s more\n" % (a, b, money(more, self.price("Divine Orb"))), "small")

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
