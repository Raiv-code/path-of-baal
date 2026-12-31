"""The Price tab: shows a copied item, lets the user pick mods, lists what similar items are asking."""
from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from pathlib import Path

from . import icons, items, ninja, theme, trade
from .widgets import DarkScrollbar

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
SALE_TYPES = {"Instant buyout": "securable", "Any listing": "any"}
KIND_LABELS = {"explicit": "", "implicit": "implicit", "rune": "rune", "enchant": "enchant", "skill": "skill",
               "fractured": "fractured", "desecrated": "desecrated", "crafted": "crafted"}


def number(text):
    """Entry text -> float, or None when blank. ValueError when it isn't a number."""
    text = text.strip().replace(",", ".")
    return float(text) if text else None


def show_number(value):
    return "" if value is None else "%g" % value


class PricePanel(tk.Frame):
    def __init__(self, parent, ctx, client=None, prices=None):
        super().__init__(parent, bg=theme.BG)
        self.ctx = ctx
        self.icons = icons.of(ctx)
        self.client = client or trade.TradeClient(CACHE_DIR)
        self.prices = prices or ninja.NinjaClient(CACHE_DIR)
        self.item = None
        self.rows = []            # (Mod, ticked BooleanVar, minimum StringVar)
        self.search_id = None
        self.generation = 0       # a newer check makes every older reply stale
        self.closed = False
        self.index = self.bases = None
        self.league_names = []
        self._load_lock = threading.Lock()
        self._build()
        self._run(self._load_leagues, new_check=False)

    # --- layout -----------------------------------------------------------------------------------
    def _label(self, parent, text="", colour=theme.TEXT, font=theme.FONT, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=colour, font=font, anchor="w", justify="left", **kw)

    def _button(self, parent, text, command, main=False):
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0, padx=10, pady=4, cursor="hand2",
                         font=theme.FONT_BOLD if main else theme.FONT, bg=theme.ACCENT if main else theme.RAISED,
                         fg=theme.BG if main else theme.TEXT, activebackground=theme.BORDER,
                         activeforeground=theme.TEXT, disabledforeground=theme.MUTED)

    def _menu(self, parent, variable, values):
        menu = tk.OptionMenu(parent, variable, *values)
        menu.configure(bg=theme.RAISED, fg=theme.TEXT, activebackground=theme.BORDER, activeforeground=theme.TEXT,
                       highlightthickness=0, relief="flat", bd=0, font=theme.FONT_SMALL, anchor="w")
        menu["menu"].configure(bg=theme.RAISED, fg=theme.TEXT, activebackground=theme.ACCENT,
                               activeforeground=theme.BG, font=theme.FONT_SMALL)
        return menu

    def _check(self, parent, text, variable):
        return tk.Checkbutton(parent, text=text, variable=variable, bg=parent["bg"], fg=theme.TEXT,
                              selectcolor=theme.RAISED, activebackground=parent["bg"], activeforeground=theme.TEXT,
                              font=theme.FONT_SMALL, anchor="w", highlightthickness=0, bd=0)

    def _build(self):
        top = tk.Frame(self, bg=theme.BG)
        top.pack(fill="x", padx=10, pady=(8, 4))
        self.league = tk.StringVar(value=self.ctx.config.get("league") or "Loading leagues")
        self.league_menu = self._menu(top, self.league, [self.league.get()])
        self.league_menu.pack(side="left", fill="x", expand=True)
        self.sale = tk.StringVar(value="Instant buyout")
        self._menu(top, self.sale, list(SALE_TYPES)).pack(side="left", padx=(6, 0))

        # Packed before the scrolling part so it stays visible in a short window.
        self.message = self._label(self, font=theme.FONT_SMALL, colour=theme.MUTED)
        self.message.pack(side="bottom", fill="x", padx=10, pady=(2, 8))
        buttons = tk.Frame(self, bg=theme.BG)
        buttons.pack(side="bottom", fill="x", padx=10, pady=4)
        self.search_button = self._button(buttons, "Search", self.search, main=True)
        self.search_button.pack(side="left")
        self.site_button = self._button(buttons, "Open on trade site", self.open_site)
        self.site_button.pack(side="left", padx=8)

        holder = tk.Frame(self, bg=theme.PANEL)
        holder.pack(fill="both", expand=True, padx=10, pady=4)
        self.canvas = tk.Canvas(holder, bg=theme.PANEL, highlightthickness=0, width=100, height=100)
        bar = DarkScrollbar(holder, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=theme.PANEL)
        window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self._resized(window, e.width))
        for widget in (self.canvas, self.body):
            widget.bind("<MouseWheel>", self._wheel)

        self.item_box = tk.Frame(self.body, bg=theme.PANEL)
        self.item_box.pack(fill="x", padx=8, pady=8)
        self.result_box = tk.Frame(self.body, bg=theme.PANEL)
        self.result_box.pack(fill="x", padx=8, pady=(0, 8))
        self._show_empty()

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _resized(self, window, width):
        self.canvas.itemconfigure(window, width=width)
        self.message.configure(wraplength=max(100, self.winfo_width() - 24))
        self._wrap()

    def _wrap(self):
        width = max(120, self.canvas.winfo_width() - 24)
        stack = [self.item_box, self.result_box]
        while stack:
            for child in stack.pop().winfo_children():
                stack.append(child)
                child.bind("<MouseWheel>", self._wheel)
                reserve = getattr(child, "wrap_reserve", None)
                if reserve is not None:
                    child.configure(wraplength=max(80, width - reserve))

    def _text(self, parent, text, colour=theme.TEXT, font=theme.FONT, reserve=0, picture=None):
        label = self._label(parent, text, colour, font)
        if picture:
            self._picture(label, picture)
            reserve += picture.width() + 8
        label.wrap_reserve = reserve
        return label

    @staticmethod
    def _picture(label, picture):
        if picture:
            label.configure(image=picture, text=" " + label["text"], compound="left")
        return label

    @staticmethod
    def _clear(frame):
        for child in frame.winfo_children():
            child.destroy()

    def say(self, text, error=False):
        self.message.configure(text=text, fg=theme.BAD if error else theme.MUTED)

    def _buttons(self, enabled):
        self.search_button.configure(state="normal" if enabled else "disabled")
        self.site_button.configure(state="normal" if self.item else "disabled")

    def _show_empty(self):
        self._clear(self.item_box)
        self._clear(self.result_box)
        self._text(self.item_box, "No item yet", theme.ACCENT, theme.FONT_TITLE).pack(fill="x")
        hotkey = str(self.ctx.config.get("hotkey_price", "ctrl+d")).upper().replace("+", " + ")
        self._text(self.item_box, "Hover an item in PoE2 and press %s." % hotkey, theme.MUTED).pack(fill="x", pady=4)
        self._buttons(False)
        self._wrap()

    # --- background work --------------------------------------------------------------------------
    def _run(self, work, new_check=True):
        """Runs work(cancelled, post) on a worker. A new check cancels the one before it."""
        if new_check:
            self.generation += 1
        mine = self.generation

        def cancelled():
            return self.closed or (new_check and mine != self.generation)

        def post(function, *args):
            self.ctx.post(lambda: None if cancelled() else function(*args))

        def body():
            try:
                work(cancelled, post)
            except trade.Cancelled:
                pass
            except (trade.TradeError, items.ItemError) as error:
                post(self._failed, str(error), new_check)
            except Exception as error:  # keep the overlay alive, and say what broke
                post(self._failed, "Price check failed: %s: %s" % (type(error).__name__, error), new_check)

        threading.Thread(target=body, daemon=True, name="price-check").start()

    def _failed(self, message, was_check):
        self.say(message, error=True)
        if was_check:
            self._buttons(self.item is not None)

    def _load_data(self, cancelled):
        with self._load_lock:
            if self.index is None:
                stats = self.client.data("stats", cancelled)
                known = self.client.data("items", cancelled)
                self.bases = {e["type"] for g in known for e in g["entries"]}
                self.index = items.StatIndex(stats)

    def _load_leagues(self, cancelled, post):
        post(self._leagues_ready, self.client.leagues(cancelled))
        self._load_data(cancelled)

    def _leagues_ready(self, names):
        self.league_names = names
        saved = self.ctx.config.get("league")
        if saved not in names:
            self.league.set(names[0])
            self.ctx.config.set("league", names[0])
        menu = self.league_menu["menu"]
        menu.delete(0, "end")
        for name in names:
            menu.add_command(label=name, command=lambda n=name: self._pick_league(n))

    def _pick_league(self, name):
        self.league.set(name)
        self.ctx.config.set("league", name)
        self.search_id = None

    # --- checking an item -------------------------------------------------------------------------
    def check_text(self, text):
        self.item, self.rows, self.search_id = None, [], None
        self._show_empty()
        self.say("Reading item…")

        def work(cancelled, post):
            self._load_data(cancelled)
            item = items.parse(text or "", self.index, self.bases)
            names = None if self.league_names else self.client.leagues(cancelled)
            post(self._item_ready, item, names)

        self._run(work)

    def _item_ready(self, item, names):
        if names:
            self._leagues_ready(names)
        self.item = item
        self._show_item()
        if item.kind == "currency":
            self._show_currency()
        else:
            self.search()

    def _show_currency(self):
        """Stackables trade on the currency exchange, so their price comes from its public history."""
        item, league = self.item, self.league.get()
        self.say("Loading exchange prices…")

        def work(cancelled, post):
            if self.prices.exchange:
                self.prices.exchange.refresh(cancelled)
            post(self._currency_ready, item, self.prices.cached(league))

        self._run(work)

    def _currency_ready(self, item, book):
        box, rate = self.result_box, book.exalted_rate
        self._clear(box)
        traded = book.official.get(item.base) or book.official.get(item.name)
        if not traded or not rate:
            self._text(box, "No recent exchange trades", theme.ACCENT, theme.FONT_BOLD).pack(fill="x")
            self._text(box, "This item wasn't traded on the currency exchange in the last hours. Press 'Open on trade "
                       "site' to look it up there.", theme.MUTED).pack(fill="x")
            self.say("No price found")
            return self._wrap()

        def money(value):
            return "%.3g divine" % value if value >= 1 else "%.3g exalted" % (value * rate)
        self._text(box, "Exchange price", theme.ACCENT, theme.FONT_BOLD).pack(fill="x")
        self._text(box, money(traded.value) + " each", theme.GOOD, theme.FONT_TITLE,
                   picture=self.icons.unit(money(traded.value))).pack(fill="x")
        if item.stack and item.stack > 1:
            whole = money(traded.value * item.stack)
            self._text(box, "%s for your %d" % (whole, item.stack), picture=self.icons.unit(whole)).pack(fill="x")
        found = book.spread(item.base) or book.spread(item.name)
        if found:
            self._text(box, "By the currency paid, in exalted:", theme.MUTED, theme.FONT_SMALL).pack(fill="x", pady=(6, 0))
            for name, value in found:
                self._text(box, "%s: %.3g" % (name, value * rate), font=theme.FONT_SMALL,
                           picture=self.icons.get(name)).pack(fill="x")
        self._text(box, "Average of {:,} traded in the last {} finished hours, from GGG's exchange history.".format(
            traded.units, len(self.prices.exchange.stored()) if self.prices.exchange else 0),
            theme.MUTED, theme.FONT_SMALL).pack(fill="x", pady=(6, 0))
        self.say("Exchange price found")
        self._wrap()

    def _show_item(self):
        item = self.item
        self._clear(self.item_box)
        self._clear(self.result_box)
        colour = theme.RARITY.get(item.rarity, theme.TEXT)
        self._text(self.item_box, item.name, colour, theme.FONT_TITLE,
                   picture=self.icons.item(item.name, item.base, item.rarity, 2 * self.icons.size)).pack(fill="x")
        facts = [item.base] if item.base != item.name else []
        facts += ["Item level %d" % item.item_level] if item.item_level else []
        facts += ["Gem level %d" % item.gem_level] if item.kind == "gem" and item.gem_level else []
        facts += ["Quality %d%%" % item.quality] if item.quality else []
        facts += ["Stack of %d" % item.stack] if item.stack else []
        facts += [flag.capitalize() for flag in item.flags]
        if facts:
            self._text(self.item_box, "  ·  ".join(facts), theme.MUTED, theme.FONT_SMALL).pack(fill="x")

        ticks = item.rarity != "Unique"
        self.rows = []
        if item.mods:
            head = tk.Frame(self.item_box, bg=theme.PANEL)
            head.pack(fill="x", pady=(8, 0))
            self._label(head, "Search for these mods", theme.ACCENT, theme.FONT_BOLD).pack(side="left")
            self._label(head, "at least", theme.MUTED, theme.FONT_SMALL).pack(side="right")
        for mod in item.mods:
            row = tk.Frame(self.item_box, bg=theme.PANEL)
            row.pack(fill="x", pady=1)
            label = KIND_LABELS.get(mod.kind, mod.kind)
            shown = mod.text + ("  (%s)" % label if label else "")
            if not mod.searchable:
                self._text(row, "Not searchable: " + shown, theme.MUTED, theme.FONT_SMALL).pack(fill="x", padx=(4, 0))
                continue
            ticked = tk.BooleanVar(self, mod.uses_left or ticks and mod.kind in ("explicit", "fractured", "desecrated", "crafted"))
            minimum = tk.StringVar(self, show_number(mod.default_min()))
            if mod.value is not None:
                tk.Entry(row, textvariable=minimum, width=6, justify="right", bg=theme.RAISED, fg=theme.TEXT,
                         insertbackground=theme.TEXT, relief="flat", font=theme.FONT_SMALL).pack(side="right", padx=2)
            tick = self._check(row, "", ticked)
            tick.configure(command=self._ticks_changed)
            tick.pack(side="left", anchor="n")
            self._text(row, shown, font=theme.FONT_SMALL, reserve=80).pack(side="left", fill="x", expand=True)
            self.rows.append((mod, ticked, minimum))

        options = tk.Frame(self.item_box, bg=theme.PANEL)
        options.pack(fill="x", pady=(6, 0))
        self.at_least = tk.StringVar(self)
        self._ticks_changed()
        if len(self.rows) > 1:
            line = tk.Frame(options, bg=theme.PANEL)
            line.pack(fill="x")
            self._label(line, "Listings must have at least", font=theme.FONT_SMALL).pack(side="left")
            tk.Spinbox(line, from_=1, to=len(self.rows), textvariable=self.at_least, width=3, bg=theme.RAISED,
                       fg=theme.TEXT, buttonbackground=theme.RAISED, relief="flat",
                       font=theme.FONT_SMALL).pack(side="left", padx=4)
            self._label(line, "of the ticked mods", font=theme.FONT_SMALL).pack(side="left")
        self.exact_base = tk.BooleanVar(self, item.rarity not in ("Rare", "Magic") or not item.category
                                        or not item.identified or item.kind == "waystone" or item.category == "map.tablet")
        if item.category and item.rarity != "Unique" and item.kind in ("gear", "waystone"):
            self._check(options, "Only this base: " + item.base, self.exact_base).pack(fill="x")
        self.match_corrupted = tk.BooleanVar(self, item.rarity == "Unique" or item.kind in ("gem", "waystone"))
        if item.kind != "currency":
            self._check(options, "Only corrupted items" if item.corrupted else "Hide corrupted items",
                        self.match_corrupted).pack(fill="x")
        if not item.base_known:
            self._text(options, "The trade site doesn't list this item type, so results may be empty.",
                       theme.BAD, theme.FONT_SMALL).pack(fill="x")
        if item.notes:
            self._text(options, "Other text, not used in the search: " + " / ".join(item.notes), theme.MUTED,
                       theme.FONT_SMALL).pack(fill="x", pady=(4, 0))
        self._buttons(True)
        self._wrap()
        self.canvas.yview_moveto(0)

    def _ticks_changed(self):
        """Uniques and tablets need every ticked mod; on others one may miss. Allowing more finds junk at the lowest price."""
        count = sum(ticked.get() for mod, ticked, _ in self.rows if not mod.uses_left)
        every = count <= 3 or self.item.rarity == "Unique" or self.item.category == "map.tablet"
        self.at_least.set(str(max(1, count if every else count - 1)))

    def _query(self):
        chosen = []
        for mod, ticked, minimum in self.rows:
            if ticked.get():
                try:
                    chosen.append((mod, number(minimum.get())))
                except ValueError:
                    raise ValueError("'%s' isn't a number (for %s)." % (minimum.get(), mod.text)) from None
        try:
            at_least = max(1, int(self.at_least.get()))
        except ValueError:
            raise ValueError("'%s' isn't a number of mods." % self.at_least.get()) from None
        return trade.build_query(self.item, chosen, at_least, self.exact_base.get(), self.match_corrupted.get(),
                                 SALE_TYPES[self.sale.get()])

    def search(self):
        if not self.item:
            return
        try:
            body = self._query()
        except ValueError as error:
            self.say(str(error), error=True)
            return
        league = self.league.get()
        self.search_id = None
        self._clear(self.result_box)
        self._buttons(False)
        self.say("Searching %s…" % league)

        def work(cancelled, post):
            wait = lambda seconds: post(self.say, "Waiting %d s for the trade site's request limit…" % seconds)
            result = self.client.search(league, body, wait, cancelled)
            post(self._results_ready, result)

        self._run(work)

    def _results_ready(self, result):
        self.search_id = result["id"]
        self._buttons(True)
        listings, total, box = result["listings"], result["total"], self.result_box
        self._clear(box)
        if not listings:
            self._text(box, "Nothing similar is listed", theme.ACCENT, theme.FONT_BOLD).pack(fill="x")
            hint = "Lower some minimums, untick a mod, or require fewer mods, then press Search." \
                if self.rows else "Try 'Any listing' instead of instant buyout, or check the league."
            self._text(box, hint, theme.MUTED).pack(fill="x")
            self.say("0 listings found")
            self._wrap()
            return
        self._text(box, "Asking prices", theme.ACCENT, theme.FONT_BOLD).pack(fill="x")
        for currency, count, low, median in trade.summarise(listings):
            self._text(box, "%s: low %g, median %g  (%d listing%s)"
                       % (currency, low, median, count, "" if count == 1 else "s"), theme.GOOD,
                       picture=self.icons.get(currency)).pack(fill="x")
        found = "{:,}{}".format(total, "+" if total >= 10000 else "")
        self._text(box, "From the %d cheapest of %s listed. Sellers ask these prices; items may sell for less."
                   % (len(listings), found), theme.MUTED, theme.FONT_SMALL).pack(fill="x", pady=(0, 4))
        if self.item.kind == "currency":
            self._text(box, "These are single listings, priced as the seller wrote them, not exchange rates.",
                       theme.MUTED, theme.FONT_SMALL).pack(fill="x", pady=(0, 4))
        table = tk.Frame(box, bg=theme.PANEL)
        table.pack(fill="x")
        stacked = any(l["stack"] for l in listings)
        for column, title in enumerate(("Price", "Listed", "Stack" if stacked else "Item level", "")):
            self._label(table, title, theme.MUTED, theme.FONT_SMALL).grid(row=0, column=column, sticky="w", padx=(0, 16))
        for row, listing in enumerate(listings, 1):
            cells = ("%g %s" % (listing["amount"], listing["currency"]), trade.age(listing["indexed"]),
                     (listing["stack"] or 1) if stacked else (listing["ilvl"] or "-"),
                     "corrupted" if listing["corrupted"] else "")
            for column, cell in enumerate(cells):
                label = self._label(table, str(cell), theme.TEXT if column == 0 else theme.MUTED, theme.FONT_SMALL)
                if column == 0:
                    self._picture(label, self.icons.get(listing["currency"]))
                label.grid(row=row, column=column, sticky="w", padx=(0, 16))
        self.say("%s listings found" % found)
        self._wrap()

    def open_site(self):
        if not self.item:
            return
        league = self.league.get()
        if self.item.kind == "currency":  # bulk rates are on the exchange page
            url = trade.exchange_url(league)
        else:
            url = trade.search_url(league, self.search_id)
        webbrowser.open(url)

    def close(self):
        self.closed = True
        self.generation += 1
