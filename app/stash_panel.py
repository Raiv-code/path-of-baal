"""Stash tab: adds up items the user copies with their own Ctrl+C. Reads the clipboard only, never sets it."""
import ctypes
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from . import icons, ninja, winapi
from . import theme as t
from .live_prices import LivePrices
from .stash_store import StashStore, price_of, read_item, summarise
from .stash_view import StashView
from .widgets import DarkScrollbar

POLL_MS = 60
MAX_CLIP_BYTES = 40_000  # item texts are a few KB; anything bigger is left unread
DATA = Path(__file__).resolve().parent.parent / "data"


class Busy(Exception):
    pass


class Clipboard:
    """Read-only view of the Windows clipboard."""

    def seq(self):
        return winapi.user32.GetClipboardSequenceNumber()

    def text(self):
        """Clipboard text, or None when it is not text or too long to be an item. Raises Busy."""
        user32, kernel32 = winapi.user32, winapi.kernel32
        if not user32.IsClipboardFormatAvailable(winapi.CF_UNICODETEXT):
            return None
        if not user32.OpenClipboard(None):
            raise Busy
        try:
            handle = user32.GetClipboardData(winapi.CF_UNICODETEXT)
            size = kernel32.GlobalSize(handle) if handle else 0
            if not 0 < size <= MAX_CLIP_BYTES:
                return None
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.string_at(pointer, size // 2 * 2).decode("utf-16-le", "replace").split("\0", 1)[0]
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()


class Scanner:
    """Decides which clipboard changes are items the user copied."""

    def __init__(self, ctx, clipboard):
        self.ctx, self.clipboard = ctx, clipboard
        self.seen = clipboard.seq()

    def _ours(self, seq):
        """True when the price key made this change. copy_seq is set before copying goes False."""
        last = getattr(self.ctx, "copy_seq", None)
        return last is not None and 0 <= (last - seq) & 0xFFFFFFFF < 0x80000000  # the counter wraps

    def poll(self):
        """Newly copied text, or None."""
        seq = self.clipboard.seq()
        if seq == self.seen or getattr(self.ctx, "copying", False):
            return None
        if self._ours(seq):
            self.seen = seq
            return None
        try:
            text = self.clipboard.text()
        except Busy:
            return None  # still being written, next poll gets it
        if self.clipboard.seq() != seq or getattr(self.ctx, "copying", False):
            return None  # changed while reading, so it is unclear whose text this is
        self.seen = seq
        return text


def money(value, rate):
    """Divine amount as text. Tiny amounts never read as zero."""
    if value == 0:
        return "0 div"
    if value < 1 and rate:
        amount, unit = value * rate, "ex"
    else:
        amount, unit = value, "div"
    if amount < 0.01:
        return "<0.01 " + unit
    if amount < 10:
        return ("%.2f" % amount).rstrip("0").rstrip(".") + " " + unit
    return ("%.1f" % amount if amount < 100 else "{:,.0f}".format(amount)) + " " + unit


def span(low, high, rate):
    a, b = money(low, rate), money(high, rate)
    return a if a == b else "%s to %s" % (a, b)


def short(text):
    """'140 ex to 156 ex' -> '140 to 156 ex', for the narrow list column."""
    low, _, high = text.partition(" to ")
    unit = low.rpartition(" ")[2]
    return "%s to %s" % (low.rpartition(" ")[0], high) if high and high.endswith(" " + unit) else text


class StashPanel(tk.Frame):
    def __init__(self, parent, ctx, client=None, clipboard=None, data_dir=None):
        super().__init__(parent, bg=t.BG)
        self.ctx = ctx
        self.icons = icons.of(ctx)
        if data_dir is None:
            path = getattr(ctx.config, "path", None)
            data_dir = Path(path).parent if path else DATA
        self.data_dir = Path(data_dir)
        self.client = client or ninja.NinjaClient(self.data_dir / "cache")
        self.clipboard = clipboard or Clipboard()
        self.book = ninja.PriceBook()
        self.store = None
        self.scanner = None
        self.live = None
        self.closed = threading.Event()
        self.loading = False
        self.problem = ""
        self._timers = {}
        self._last = None  # (entry id, amount of the last copy, what happened)
        self._build()
        self._render()
        self._start_league()
        self._set_live(ctx.config.get("live_prices") is True)
        self._tick()

    # ------------------------------------------------------------ layout

    def _button(self, parent, text, command, **kw):
        options = dict(bg=t.RAISED, fg=t.TEXT, activebackground=t.BORDER, activeforeground=t.TEXT,
                       disabledforeground=t.BORDER, relief="flat", bd=0, padx=8, pady=3, font=t.FONT_SMALL,
                       cursor="hand2", takefocus=0)
        options.update(kw)
        return tk.Button(parent, text=text, command=command, **options)

    def _label(self, parent, text="", **kw):
        options = dict(bg=parent["bg"], fg=t.TEXT, font=t.FONT_SMALL, anchor="w", justify="left")
        options.update(kw)
        return tk.Label(parent, text=text, **options)

    @staticmethod
    def _wrap(label):
        label.bind("<Configure>", lambda e: label.configure(wraplength=max(60, e.width - 4)))

    def _entry(self, parent, width):
        return tk.Entry(parent, width=width, bg=t.BG, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                        highlightthickness=1, highlightbackground=t.BORDER, highlightcolor=t.ACCENT, font=t.FONT_SMALL)

    def _build(self):
        top = tk.Frame(self, bg=t.PANEL, padx=10, pady=5)
        top.pack(fill="x")
        row = tk.Frame(top, bg=t.PANEL)
        row.pack(fill="x")
        self.scan_button = self._button(row, "Start scanning", self.toggle_scan, font=t.FONT_BOLD, padx=12)
        self.scan_button.pack(side="right", anchor="n")
        self.total = self._label(row, "", font=t.FONT_TITLE, fg=t.ACCENT)
        self.total.pack(side="left", fill="x", expand=True)
        self._wrap(self.total)
        self.total_ex = self._label(top, "", font=t.FONT_BOLD, fg=t.ACCENT)
        self.sub = self._label(top, fg=t.MUTED)
        self.sub.pack(fill="x")
        self.hint = self._label(top, fg=t.MUTED)
        for label in (self.sub, self.hint):
            self._wrap(label)

        row = tk.Frame(top, bg=t.PANEL)
        row.pack(side="bottom", fill="x", pady=(4, 0))
        self.live_button = self._button(row, "", self.toggle_live)
        self.live_button.pack(side="right")
        self.live_note = self._label(row, fg=t.MUTED)
        self.live_note.pack(side="left", fill="x", expand=True)
        self._wrap(self.live_note)

        self.card = tk.Frame(self, bg=t.RAISED, padx=10, pady=2)
        self.card.pack(fill="x", pady=(1, 0))
        actions = tk.Frame(self.card, bg=t.RAISED)
        actions.pack(side="right", padx=(6, 0))
        self.feedback = self._label(self.card)
        self.feedback.pack(side="left", fill="x", expand=True)
        self._wrap(self.feedback)
        self.again_button = self._button(actions, "+1", self._count_again, bg=t.PANEL)
        self.replace_button = self._button(actions, "", self._replace, bg=t.PANEL)
        self.undo_button = self._button(actions, "Undo", self.undo, bg=t.PANEL)
        self.undo_button.pack(side="left")

        bottom = tk.Frame(self, bg=t.PANEL, padx=10, pady=3)
        bottom.pack(side="bottom", fill="x")
        self.normal_row = tk.Frame(bottom, bg=t.PANEL)
        self.normal_row.pack(fill="x")
        self.clear_button = self._button(self.normal_row, "Clear all", self._ask_clear)
        self.clear_button.pack(side="right")
        self.refresh_button = self._button(self.normal_row, "Refresh prices", lambda: self.load_prices(force=True))
        self.refresh_button.pack(side="right", padx=4)
        self.source = self._label(self.normal_row, fg=t.MUTED)
        self.source.pack(side="left", fill="x", expand=True)
        self._wrap(self.source)
        self.confirm_row = tk.Frame(bottom, bg=t.PANEL)
        self.confirm_text = self._label(self.confirm_row, fg=t.BAD)
        self.confirm_text.pack(side="left")
        self._button(self.confirm_row, "Keep", self._end_clear).pack(side="right")
        self._button(self.confirm_row, "Remove all", self._clear, fg=t.BAD).pack(side="right", padx=4)

        self.detail = tk.Frame(self, bg=t.PANEL, padx=10, pady=6)
        self.detail_name = self._label(self.detail, font=t.FONT_BOLD)
        self.detail_name.pack(fill="x")
        self.detail_note = self._label(self.detail, fg=t.MUTED)
        self.detail_note.pack(fill="x")
        for label in (self.detail_name, self.detail_note):
            self._wrap(label)
        row = tk.Frame(self.detail, bg=t.PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "Quantity").pack(side="left")
        self.count_entry = self._entry(row, 8)
        self.count_entry.pack(side="left", padx=4)
        self._button(row, "Set", self._set_count).pack(side="left")
        self._button(row, "Delete", self._delete, fg=t.BAD).pack(side="right")
        self.check_button = self._button(row, "Check price", self._check_price)
        row = tk.Frame(self.detail, bg=t.PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "My value, each").pack(side="left")
        self.value_entry = self._entry(row, 8)
        self.value_entry.pack(side="left", padx=4)
        for unit, currency, gap in (("div", "divine", 0), ("ex", "exalted", 4)):
            button = self._button(row, unit, lambda c=currency: self._set_value(c))
            self._picture(button, self.icons.unit(unit))
            button.pack(side="left", padx=gap)
        self.reset_value = self._button(row, "Use looked-up price", lambda: self._set_value(None))
        self.count_entry.bind("<Return>", lambda e: self._set_count())

        style = ttk.Style(self)
        try:  # the native Windows field ignores colours, this one does not
            style.element_create("Stash.field", "from", "clam")
        except tk.TclError:
            pass  # already created by an earlier panel
        style.layout("Stash.Treeview", [("Stash.field", {"sticky": "nswe", "children": [
            ("Treeview.treearea", {"sticky": "nswe"})]})])
        line = max(20, int(self.tk.call("font", "metrics", t.FONT, "-linespace")) + 4, self.icons.size + 4)
        style.configure("Stash.Treeview", background=t.BG, fieldbackground=t.BG, foreground=t.TEXT, font=t.FONT_SMALL,
                        rowheight=line, borderwidth=0, bordercolor=t.BG, lightcolor=t.BG, darkcolor=t.BG)
        style.map("Stash.Treeview", background=[("selected", t.BORDER)], foreground=[("selected", t.TEXT)])
        self.view = StashView(self, self.icons, self._picked,
                              lambda: self.detail.winfo_height() if self.detail.winfo_ismapped() else 0)
        self.view.pack(fill="both", expand=True)
        self.holder = self.view.list = tk.Frame(self.view.area, bg=t.BG)      # everything in one list, by value
        self.tree = ttk.Treeview(self.holder, style="Stash.Treeview", show="tree", columns=("count", "worth", "unit"),
                                 selectmode="browse", takefocus=0, height=4)
        self.tree.column("#0", width=200, minwidth=110, stretch=True)
        self.tree.column("count", width=48, minwidth=40, stretch=False, anchor="e")
        room = 12 + max(int(self.tk.call("font", "measure", font, sample)) for font, sample in (
            (t.FONT_BOLD, "88.88 to 88.88 div"), (t.FONT_SMALL, "888.8 to 888.8 ex ?")))
        self.tree.column("worth", width=room, minwidth=80, stretch=False, anchor="e")
        self.tree.column("unit", width=self.icons.size + 8, minwidth=self.icons.size + 8, stretch=False)
        bar = DarkScrollbar(self.holder, command=self.tree.yview)
        self._unit_labels, self._units = [], {}      # the table can't hold pictures here, so labels sit on top

        def moved(first, last):
            bar.set(first, last)
            self._units_soon()
        self.tree.configure(yscrollcommand=moved)
        for event in ("<Configure>", "<<TreeviewOpen>>", "<<TreeviewClose>>", "<<TreeviewSelect>>"):
            self.tree.bind(event, lambda _e: self._units_soon(), add="+")
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("group", font=t.FONT_BOLD, foreground=t.ACCENT, background=t.PANEL)
        self.tree.tag_configure("unpriced", foreground=t.MUTED)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_detail(), add="+")

    def _picked(self, ident):
        """The list's selection is the selection; the tabs only show it."""
        if ident is None:
            self.tree.selection_set(())
        else:
            self.tree.selection_set("i%d" % ident)
        self._show_detail()

    @staticmethod
    def _picture(widget, picture):
        """Sets or removes the picture left of a label's or button's text. Call it after setting the text."""
        text = widget["text"].lstrip(" ")
        widget.configure(image=picture or "", compound="left", text=" " + text if picture else text)

    def _units_soon(self):
        """After the list has redrawn: while it is still scrolling it can't say where its rows are."""
        if "units" not in self._timers and not self.closed.is_set():
            self._timers["units"] = self.after(1, self._place_units)

    def _place_units(self):
        """Puts a currency picture beside every visible amount."""
        self._timers.pop("units", None)
        if self.closed.is_set() or not self.icons.get("Divine Orb"):
            return
        tree, used, y = self.tree, 0, 1
        chosen = tree.selection()
        while y < tree.winfo_height():
            row = tree.identify_row(y)
            spot = tree.bbox(row, "unit") if row else ""
            if not spot:                # the thin top border (it counts as the row scrolled away), or the space below
                y += 4
                continue
            y = spot[1] + spot[3] + 1
            picture = self._units.get(row)
            if not picture:
                continue
            if used == len(self._unit_labels):
                label = tk.Label(tree, bd=0, padx=0, pady=0)
                label.bind("<MouseWheel>", lambda e: tree.yview_scroll(-e.delta // 120 * 3, "units"))
                label.bind("<Button-1>", lambda e: tree.selection_set(e.widget.row))
                self._unit_labels.append(label)
            label = self._unit_labels[used]
            used += 1
            label.row = row
            label.configure(image=picture, bg=t.BORDER if row in chosen else t.PANEL if row[0] == "g" else t.BG)
            label.place(x=spot[0] + 2, y=spot[1] + 1, height=spot[3] - 2, width=spot[2] - 4)
        for label in self._unit_labels[used:]:
            label.place_forget()

    # ------------------------------------------------------------ league and prices

    def _start_league(self):
        league = self.ctx.config.get("league")
        if league:
            self._use_league(league)
            return
        self.feedback.configure(text="Finding the current league…", fg=t.MUTED)
        self.scan_button.configure(state="disabled")

        def work():
            try:
                name, error = self.client.default_league(), None
            except Exception as problem:
                name, error = None, str(problem) if isinstance(problem, ninja.NinjaError) else "Unexpected reply."
            self._post(lambda: self._league_found(name, error))
        threading.Thread(target=work, daemon=True, name="stash-league").start()

    def _league_found(self, name, error):
        if name:
            self._use_league(name)
        else:
            self.feedback.configure(text="Couldn't find the current league. %s Pick it in Settings." % error, fg=t.BAD)

    def _use_league(self, league):
        self.store = StashStore(self.data_dir / "stash.json", league)
        self.scan_button.configure(state="normal")
        self.book = self.client.cached(league)
        if self.store.moved_aside:
            self._say("Your saved stash couldn't be read. It was kept as stash.corrupt.json.", t.BAD)
        else:
            self._say("Nothing scanned yet." if not self.store.entries else "Your last scan is still here.")
        self._render()
        if self.live:
            self.live.use(self.book)
        if self.store.entries or self.live:
            self.load_prices()

    def load_prices(self, force=False):
        if self.loading or not self.store:
            return
        self.loading = True
        self._render_source()

        def work():
            try:
                book, problem = self.client.refresh(self.store.league, force, self.closed.is_set)
            except ninja.Cancelled:
                return
            except Exception:
                book, problem = None, "Something went wrong while loading prices."
            self._post(lambda: self._prices_loaded(book, problem))
        threading.Thread(target=work, daemon=True, name="stash-prices").start()

    def _prices_loaded(self, book, problem):
        self.loading = False
        self.problem = problem
        if book is not None:
            self.book = book
            if self.live:
                self.live.use(book)
        self._render()

    def _post(self, fn):
        if not self.closed.is_set():
            self.ctx.post(lambda: None if self.closed.is_set() else fn())

    # ------------------------------------------------------------ prices on the stash in the game

    def toggle_live(self):
        self._set_live(not self.live)
        self.ctx.config.set("live_prices", bool(self.live))

    def _set_live(self, on):
        if self.live:
            self.live.close()
            self.live = None
        if on:
            self.live = LivePrices(self, self.ctx, self._live_state)
            self.live.use(self.book)
            self.load_prices()
        self._live_state("wait")

    def _live_state(self, state):
        """state: what LivePrices sees: "wait", a tab's title, or "problem: ..."."""
        on = bool(self.live)
        self.live_button.configure(text="Prices in game: on" if on else "Prices in game: off",
                                   bg=t.GOOD if on else t.RAISED, fg=t.BG if on else t.TEXT,
                                   activebackground=t.GOOD if on else t.BORDER, activeforeground=t.BG if on else t.TEXT)
        problem = state.startswith("problem: ")
        text = "Shows what one of each item is worth, right on your stash in the game." if not on else \
            state[9:] if problem else "Open a currency, essence or other special stash tab in the game." if state == "wait" else \
            "Showing prices on your %s tab." % state
        self.live_note.configure(text=text, fg=t.BAD if problem and on else t.MUTED)

    # ------------------------------------------------------------ scanning

    def toggle_scan(self):
        if self.scanner:
            self.scanner = None
        elif self.store:
            self.scanner = Scanner(self.ctx, self.clipboard)  # what is on the clipboard now is not added
            self.load_prices()
            self._poll()
        self._render_scan()

    def _poll(self):
        if self._timers.get("poll"):
            self.after_cancel(self._timers.pop("poll"))
        if self.closed.is_set() or not self.scanner:
            return
        text = self.scanner.poll()
        self._timers["poll"] = self.after(POLL_MS, self._poll)
        entry = read_item(text) if text else None
        if entry:
            self.add(entry)

    def add(self, new):
        def change():
            what, entry = self.store.add(new)
            self._last = (entry["id"], new["count"], what)
        if not self._change(change):
            return
        ident, amount, what = self._last
        entry = self.store.entries[ident]
        title = ("{:,} x ".format(amount) if new["stackable"] else "") + new["name"]
        quote, reason = price_of(entry, self.book)
        worth = "Not priced (%s)." % reason if quote is None else \
            span(quote.low * amount, quote.high * amount, self.book.exalted_rate)
        if what == "again":
            self._say("Already counted: %s. Is it another one?" % title, t.ACCENT, again=amount)
        elif what == "merged":
            self._say("Added {}, now {:,}. {}".format(title, entry["count"], worth), t.GOOD, replace=amount)
        else:
            self._say("Added %s. %s" % (title, worth), t.GOOD)
        self.ctx.set_status(self.feedback["text"])
        self._select(ident)

    def _count_again(self):
        if self._last and self._last[0] in self.store.entries:
            ident, amount, _ = self._last
            if self._change(lambda: self.store.add_more(ident, amount)):
                entry = self.store.entries[ident]
                self._say("{}: now {:,}.".format(entry["name"], entry["count"]), t.GOOD, again=amount)

    def _replace(self):
        if self._last and self._last[0] in self.store.entries:
            ident, amount, _ = self._last
            if self._change(lambda: self.store.set_count(ident, amount)):
                self._say("{}: now {:,}.".format(self.store.entries[ident]["name"], amount), t.GOOD)

    def undo(self):
        if self.store and self._change(self.store.undo):
            self._say("Undone.")

    def _change(self, action):
        """Runs a store change and redraws. False when it could not be saved."""
        saved = True
        try:
            action()
        except OSError:
            saved = False
        self._render()
        if not saved:
            self._say("Couldn't save stash.json. This change may be lost when the app closes.", t.BAD)
        return saved

    def _say(self, text, colour=t.MUTED, again=None, replace=None):
        self.feedback.configure(text=text, fg=colour)
        self.again_button.pack_forget()
        self.replace_button.pack_forget()
        if again is not None:
            self.again_button.configure(text="+{:,}".format(again))
            self.again_button.pack(side="left", padx=(0, 4), before=self.undo_button)
        if replace is not None:
            self.replace_button.configure(text="Set to {:,} instead".format(replace))
            self.replace_button.pack(side="left", padx=(0, 4), before=self.undo_button)
        self.undo_button.configure(state="normal" if self.store and self.store.can_undo else "disabled")

    # ------------------------------------------------------------ item actions

    def _selected(self):
        chosen = self.tree.selection()
        if self.store and chosen and chosen[0].startswith("i"):
            return self.store.entries.get(int(chosen[0][1:]))
        return None

    def _select(self, ident):
        row = "i%d" % ident
        if self.tree.exists(row):
            self.tree.selection_set(row)
            self._show_detail()
            self.update_idletasks()  # the detail box just made the list shorter
            self.tree.see(row)
            self.view.reveal(ident)

    def _set_count(self):
        entry = self._selected()
        if not entry:
            return
        text = self.count_entry.get().replace(",", "").replace(" ", "")
        if not (text.isascii() and text.isdecimal() and 1 <= len(text) <= 9 and int(text)):
            self._say("Quantity must be a whole number of 1 or more. Use Delete to remove an item.", t.BAD)
            return
        if self._change(lambda: self.store.set_count(entry["id"], int(text))):
            self._say("{}: now {:,}.".format(entry["name"], entry["count"]), t.GOOD)

    def _set_value(self, currency):
        entry = self._selected()
        if not entry:
            return
        amount = None
        if currency:
            try:
                amount = float(self.value_entry.get().strip().replace(",", "."))
                if not 0 <= amount < 1e9:
                    raise ValueError
            except ValueError:
                self._say("Type a number first, for example 2.5, then press div or ex.", t.BAD)
                return
        if self._change(lambda: self.store.set_value(entry["id"], amount, currency)):
            self._say("Value of %s updated." % entry["name"], t.GOOD)

    def _delete(self):
        entry = self._selected()
        if entry and self._change(lambda: self.store.delete(entry["id"])):
            self._say("Removed %s." % entry["name"])

    def _check_price(self):
        entry = self._selected()
        if entry:
            self.ctx.check_price(entry["text"])

    def _ask_clear(self):
        if self.store and self.store.entries:
            self.confirm_text.configure(text="Remove all %d items?" % len(self.store.entries))
            self.normal_row.pack_forget()
            self.confirm_row.pack(fill="x")

    def _end_clear(self):
        self.confirm_row.pack_forget()
        self.normal_row.pack(fill="x")

    def _clear(self):
        self._end_clear()
        if self._change(self.store.clear):
            self._say("Everything removed. Undo brings it back until the app closes.")

    # ------------------------------------------------------------ drawing

    def _render_scan(self):
        on = bool(self.scanner)
        self.scan_button.configure(text="Stop scanning" if on else "Start scanning",
                                   bg=t.GOOD if on else t.RAISED, fg=t.BG if on else t.TEXT,
                                   activebackground=t.GOOD if on else t.BORDER, activeforeground=t.BG if on else t.TEXT)
        self.hint.configure(
            text="Scanning. In your stash, hover an item and press Ctrl+C. Repeat for each item or stack." if on else
            "Press Start scanning, then hover items in your stash and press Ctrl+C on each.",
            fg=t.GOOD if on else t.MUTED)
        if on or not (self.store and self.store.entries):      # once you know how it works, the room goes to the tabs
            self.hint.pack(fill="x", pady=(3, 0), after=self.sub)
        else:
            self.hint.pack_forget()

    def _render_source(self):
        old = self.book.oldest
        parts, colour = [], t.MUTED
        if old:
            when = datetime.fromtimestamp(old)
            stale = time.time() - old > ninja.OLD_AFTER
            parts.append("Prices: %spoe.ninja, %s%s." % (
                "official trades and " if self.book.official else "",
                when.strftime("%H:%M" if when.date() == datetime.now().date() else "%d %b %H:%M"),
                " (old)" if stale else ""))
            colour = t.BAD if stale else colour
        elif self.book.official:
            parts.append("Prices: official trades. Uniques and tablets not loaded yet.")
        else:
            parts.append("No prices loaded yet.")
        if self.loading:
            parts.append("Updating…")
        elif self.problem:
            parts.append(self.problem)
            colour = t.BAD
        self.source.configure(text=" ".join(parts), fg=colour)
        self.refresh_button.configure(state="disabled" if self.loading or not self.store else "normal")

    @staticmethod
    def _exalted(low, high, rate):
        def text(value):
            amount = value * rate
            return ("{:,.0f}" if amount >= 10 else "{:,.2f}").format(amount)
        return "%s ex" % text(low) if text(low) == text(high) else "%s to %s ex" % (text(low), text(high))

    def _render(self):
        if self.closed.is_set():
            return
        self._render_scan()
        self._render_source()
        entries = list(self.store.entries.values()) if self.store else []
        result = summarise(entries, self.book)
        rate = self.book.exalted_rate
        priced = len(entries) - result["unpriced"]
        if not entries:
            self.total.configure(text="Stash value")
            self._picture(self.total, None)
            self.total_ex.pack_forget()
            self.sub.configure(text=self.store.league if self.store else "")
        else:
            text = span(result["low"], result["high"], None) if priced else "Nothing priced yet"
            self.total.configure(text=text)
            self._picture(self.total, self.icons.unit(text) if priced else None)
            if priced and rate:
                self.total_ex.configure(text=self._exalted(result["low"], result["high"], rate))
                self._picture(self.total_ex, self.icons.get("Exalted Orb"))
                self.total_ex.pack(fill="x", before=self.sub)
            else:
                self.total_ex.pack_forget()
            notes = ["%d priced" % priced]
            if result["unpriced"]:
                notes.append("%d not priced, not in the total" % result["unpriced"])
            if result["uncertain"]:
                notes.append("%d uncertain (?)" % result["uncertain"])
            self.sub.configure(text=" · ".join(notes))

        tree = self.tree
        selected, top = tree.selection(), tree.yview()[0]
        closed = {g for g in tree.get_children() if not tree.item(g, "open")}
        tree.delete(*tree.get_children())
        self._units = {}
        for group, data in result["groups"].items():
            row = "g" + group
            worth = short(span(data["low"], data["high"], rate)) if len(data["rows"]) > data["unpriced"] else ""
            title = group + (" (%d not priced)" % data["unpriced"] if data["unpriced"] else "")
            tree.insert("", "end", row, text=title, values=("", worth), open=row not in closed, tags=("group",))
            self._units[row] = self.icons.unit(worth)
            for entry, quote, _reason in data["rows"]:
                if quote is None:
                    worth, tag = "not priced", "unpriced"
                else:
                    worth = short(span(quote.low * entry["count"], quote.high * entry["count"], rate))
                    worth += "" if quote.confident else " ?"
                    tag = "rarity" + entry["rarity"].replace(" ", "")
                    tree.tag_configure(tag, foreground=t.RARITY.get(entry["rarity"], t.TEXT))
                line = "i%d" % entry["id"]
                picture = self.icons.item(entry["name"], entry["base"], entry["rarity"])
                tree.insert(row, "end", line, text=" " + entry["name"] if picture else entry["name"], image=picture or "",
                            values=("{:,}".format(entry["count"]), worth), tags=(tag,))
                self._units[line] = self.icons.unit(worth) if quote else None
        tree.yview_moveto(top)
        if selected and tree.exists(selected[0]):
            tree.selection_set(selected[0])
        self._units_soon()
        self.view.fill(entries, self.book)
        self.undo_button.configure(state="normal" if self.store and self.store.can_undo else "disabled")
        self._show_detail()

    def _show_detail(self):
        entry = self._selected()
        self.view.pick(entry["id"] if entry else None)
        if not entry:
            self.detail.pack_forget()
            return
        quote, reason = price_of(entry, self.book)
        name = entry["name"] if entry["base"] in entry["name"] else "%s, %s" % (entry["name"], entry["base"])
        self.detail_name.configure(text=name, fg=t.RARITY.get(entry["rarity"], t.TEXT))
        self._picture(self.detail_name, self.icons.item(entry["name"], entry["base"], entry["rarity"]))
        # The trade search can't price currency-type items, so only a typed value helps for those.
        searchable = not entry["stackable"] and entry["rarity"] != "Currency"
        if quote is None:
            note = "Not priced: %s. %s" % (reason, "Check its price or enter your own value." if searchable else
                                           "Enter your own value to count it.")
        else:
            note = "%s each. %s" % (span(quote.low, quote.high, self.book.exalted_rate), quote.note)
        self.detail_note.configure(text=note)
        if searchable:
            self.check_button.pack(side="right", padx=4)
        else:
            self.check_button.pack_forget()
        self.count_entry.delete(0, "end")
        self.count_entry.insert(0, str(entry["count"]))
        self.value_entry.delete(0, "end")
        if entry.get("manual"):
            self.value_entry.insert(0, "%g" % entry["manual"][0])
            self.reset_value.pack(side="left")
        else:
            self.reset_value.pack_forget()
        self.detail.pack(fill="x", before=self.view, side="bottom")

    # ------------------------------------------------------------ lifetime

    def _tick(self):
        if self.closed.is_set():
            return
        old = self.book.oldest
        wanted = self.store and (self.scanner or self.live or self.store.entries and self.winfo_viewable())
        if wanted and (self.book.missing or old and time.time() - old > ninja.MAX_AGE) \
                and time.time() >= self.client.retry_at:
            self.load_prices()
        self._render_source()
        self._timers["tick"] = self.after(60_000, self._tick)

    def close(self):
        if self.closed.is_set():
            return
        self.closed.set()
        self.scanner = None
        if self.live:
            self.live.close()
            self.live = None
        for timer in self._timers.values():
            self.after_cancel(timer)
        self.destroy()
