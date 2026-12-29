"""The Craft tab. Planner: steps for making an item. Your item: what a copied item has and what can still roll."""
from __future__ import annotations

import threading
import time
import tkinter as tk
import traceback
from pathlib import Path

from . import craft, craft_data, icons, theme as t
from .craft_page import put
from .craft_planner import PlannerView, default_prices
from .widgets import DarkScrollbar

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
VIEWS = (("item", "Item"), ("currency", "Currency"), ("mods", "Mods"), ("target", "Target"))
EMPTY = "Press the price key on an item in game, then open this tab.\n\n" \
        "For exact mod tiers, hover the item, press Ctrl+Alt+C in game, then click Paste item."
NO_ODDS = "Odds aren't shown: the game data lists which mods can roll, not how likely each one is."
TITLES = {"prefix": "Prefixes", "suffix": "Suffixes"}


class CraftPanel(tk.Frame):
    def __init__(self, parent, ctx, store=None, prices=None):
        """prices(): runs on a worker, returns price(name) -> exalted value or None."""
        super().__init__(parent, bg=t.BG)
        self.ctx = ctx
        self.icons = icons.of(ctx)
        self.store = store or craft_data.CraftData(CACHE_DIR)
        self.model = None
        self.analysis = None
        self.base = None          # (class, tags) the targets were picked for
        self.rolls = []
        self.report = []
        self.wanted = {}          # (kind, type) -> worst tier the user accepts
        self.opened = set()       # mod types showing all their tiers
        self.view = "item"
        self.generation = 0       # a newer item makes older results stale
        self.closed = False
        self._filter_timer = None
        self._lock = threading.Lock()
        self._prices = prices or (lambda: default_prices(ctx, CACHE_DIR))
        self._build()
        self.show(self.view)
        self.mode("planner")

    # --- layout
    def _button(self, parent, text, command, **kw):
        options = dict(bg=t.RAISED, fg=t.TEXT, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat",
                       bd=0, padx=10, pady=4, font=t.FONT, cursor="hand2", takefocus=0)
        options.update(kw)
        return tk.Button(parent, text=text, command=command, **options)

    def _build(self):
        modes = tk.Frame(self, bg=t.PANEL)
        modes.pack(fill="x")
        self.modes = {}
        for name, text in (("planner", "Planner"), ("item", "Your item")):
            self.modes[name] = self._button(modes, text, lambda n=name: self.mode(n), bg=t.PANEL, font=t.FONT_BOLD)
            self.modes[name].pack(side="left")
        self.planner = PlannerView(self, self.ctx, self._load_model, self._prices, self._last_item)
        self.item_view = tk.Frame(self, bg=t.BG)
        self._build_item(self.item_view)

    def mode(self, name):
        """Planner or your item."""
        views = {"planner": self.planner, "item": self.item_view}
        for key, view in views.items():
            self.modes[key].configure(fg=t.ACCENT if key == name else t.MUTED)
            if key != name:
                view.pack_forget()
        views[name].pack(fill="both", expand=True)

    def _load_model(self):
        """Worker only. The planner and the item view share one copy."""
        with self._lock:
            if self.model is None:
                self.model = craft.Model(self.store.load())
            return self.model

    def _last_item(self):
        a = self.analysis
        return (a.item_class, a.item.base, a.item.item_level, a.item.name) if a else None

    def plan_item(self):
        self.mode("planner")
        self.planner.plan_last_item()

    def _build_item(self, parent):
        head = tk.Frame(parent, bg=t.PANEL)
        head.pack(fill="x")
        self._button(head, "Paste item", self.paste).pack(side="right", padx=8, pady=8)
        self.plan_button = self._button(parent, "Plan from this item", self.plan_item, state="disabled",
                                        disabledforeground=t.BORDER)
        self.title = tk.Label(head, text="No item yet", bg=t.PANEL, fg=t.TEXT, font=t.FONT_TITLE, anchor="w",
                              justify="left")
        self.title.pack(fill="x", padx=10, pady=(6, 0))
        self.detail = tk.Label(head, text="", bg=t.PANEL, fg=t.MUTED, font=t.FONT_SMALL, anchor="w", justify="left")
        self.detail.pack(fill="x", padx=10, pady=(0, 6))
        for widget in (self.title, self.detail):
            widget.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(60, e.width - 4)))

        self.plan_button.pack(fill="x", padx=8, pady=(6, 0))
        bar = tk.Frame(parent, bg=t.BG)
        bar.pack(fill="x", padx=8, pady=(6, 0))
        self.tabs = {}
        for name, text in VIEWS:
            self.tabs[name] = self._button(bar, text, lambda n=name: self.show(n))
            self.tabs[name].pack(side="left", padx=(0, 4))

        self.search_row = tk.Frame(parent, bg=t.BG)
        tk.Label(self.search_row, text="Find", bg=t.BG, fg=t.MUTED, font=t.FONT_SMALL).pack(side="left")
        self.search = tk.Entry(self.search_row, bg=t.RAISED, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                               font=t.FONT)
        self.search.pack(side="left", fill="x", expand=True, ipady=3, padx=(6, 0))
        self.search.bind("<KeyRelease>", self._filter_soon)

        self.body = tk.Frame(parent, bg=t.BG)
        self.body.pack(fill="both", expand=True, padx=(8, 2), pady=6)
        self.text = tk.Text(self.body, bg=t.BG, fg=t.TEXT, font=t.FONT, relief="flat", bd=0, wrap="word", width=10,
                            height=5, highlightthickness=0, cursor="arrow", state="disabled", takefocus=0,
                            selectbackground=t.RAISED, spacing1=1, spacing3=2)
        bar = DarkScrollbar(self.body, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        styles = {"head": dict(foreground=t.ACCENT, font=t.FONT_BOLD, spacing1=10), "bold": dict(font=t.FONT_BOLD),
                  "small": dict(foreground=t.MUTED, font=t.FONT_SMALL), "good": dict(foreground=t.GOOD),
                  "bad": dict(foreground=t.BAD), "accent": dict(foreground=t.ACCENT), "muted": dict(foreground=t.MUTED),
                  "indent": dict(lmargin1=22, lmargin2=22), "hang": dict(lmargin2=22)}
        for name, style in styles.items():
            self.text.tag_configure(name, **style)

    # --- public interface
    def set_item(self, text):
        """Takes copied item text. Tk thread only; the work runs on a worker."""
        self.generation += 1
        generation = self.generation
        self._message("Reading the item..." if self.model else "Getting the crafting data, this takes a moment...")

        def work():
            result = error = None
            try:
                with self._lock:  # one at a time; a newer item simply waits its turn
                    if generation != self.generation:
                        return
                    if self.model is None:
                        self.model = craft.Model(self.store.load())
                    analysis = craft.analyse(text, self.model)
                    result = analysis, craft.rollable(analysis, self.model), craft.currency_report(analysis, self.model)
            except (craft.CraftError, craft_data.DataError) as exc:
                error = str(exc)
            except Exception:
                traceback.print_exc()
                error = "This item couldn't be read. Details are in data/error.log."
            self.ctx.post(lambda: self._done(generation, result, error))
        threading.Thread(target=work, name="craft", daemon=True).start()

    def close(self):
        self.closed = True
        self.planner.close()
        self.generation += 1
        if self._filter_timer:
            self.after_cancel(self._filter_timer)
            self._filter_timer = None

    def paste(self):
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ""
        if "Rarity:" not in text:
            return self.ctx.set_status("There's no item on the clipboard. Copy one in game first.", error=True)
        self.set_item(text)

    # --- results
    def _done(self, generation, result, error):
        if self.closed or generation != self.generation:
            return
        if error:
            self.analysis = None
            return self._message(error)
        self.analysis, self.rolls, self.report = result
        base = (self.analysis.item_class, self.analysis.tags)
        if base != self.base:
            self.base, self.wanted, self.opened = base, {}, set()  # targets stay while working on the same kind of base
        item = self.analysis.item
        self.title.configure(text=item.name, fg=t.RARITY.get(item.rarity, t.TEXT))
        level = f"item level {item.item_level}" if item.item_level is not None else "item level not shown"
        self.detail.configure(text=f"{item.rarity} {item.base}, {level}" if item.base != item.name
                              else f"{item.rarity}, {level}")
        self.plan_button.configure(state="normal")
        self.show(self.view)
        self.planner._draw_item()  # offers this item

    def _message(self, text):
        self.analysis = None
        self.plan_button.configure(state="disabled")
        self.title.configure(text="Craft", fg=t.TEXT)
        self.detail.configure(text="")
        self._write([(text, "muted")])

    def show(self, name):
        self.view = name
        for key, tab in self.tabs.items():
            tab.configure(fg=t.ACCENT if key == name else t.MUTED)
        if name == "mods" and self.analysis:
            self.search_row.pack(fill="x", padx=8, pady=(6, 0), before=self.body)
        else:
            self.search_row.pack_forget()
        self._render(top=True)

    def _render(self, top=False):
        if not self.analysis:
            if self.generation == 0:
                self._write([(EMPTY, "muted")])
            return
        place = 0.0 if top else self.text.yview()[0]
        self._write(getattr(self, "_view_" + self.view)())
        self.text.yview_moveto(place)

    def _write(self, parts):
        """parts: (text or picture, tags) or (text or picture, tags, click handler). A picture of None is skipped."""
        box = self.text
        box.configure(state="normal")
        box.delete("1.0", "end")
        for tag in box.tag_names():
            if tag.startswith("click"):
                box.tag_delete(tag)
        for number, part in enumerate(parts):
            if part[0] is None:
                continue
            tags = tuple(part[1].split()) if part[1] else ()
            if len(part) > 2:
                click = f"click{number}"
                box.tag_bind(click, "<Button-1>", lambda _e, fn=part[2]: self.after_idle(self._click, fn))
                box.tag_bind(click, "<Enter>", lambda _e: box.configure(cursor="hand2"))
                box.tag_bind(click, "<Leave>", lambda _e: box.configure(cursor="arrow"))
                tags += (click,)
            put(box, "end-1c", part[0], tags)
        box.configure(state="disabled")

    def _click(self, fn):
        if not self.closed and self.analysis:
            fn()
            self._render()

    # --- views
    @staticmethod
    def _slots(low, high, limit):
        if high == 0:
            return f"full ({limit} of {limit} used)"
        return f"{low} of {limit} open" if low == high else f"{low} to {high} of {limit} open"

    def _notes(self):
        parts = []
        if self.analysis.blocked:
            parts.append((self.analysis.blocked + "\n", "bad"))
        if self.view == "item" and self.store.stale:
            age = int((time.time() - self.model.data.get("saved", 0)) // 86400)
            parts.append((f"The crafting data is {age} days old because a refresh failed.\n", "small"))
        return parts

    def _view_item(self):
        a, parts = self.analysis, self._notes()
        if a.item.rarity == "Unique" or not a.item.identified:
            return parts
        for kind in craft.KINDS:
            limit = a.limits[kind]
            low, high = a.open(kind)
            state = f": {self._slots(low, high, limit)}" if limit else ""
            parts.append((f"{TITLES[kind]}{state}\n", "head"))
            mine = [x for x in a.affixes if x.kind == kind]
            for affix in mine:
                parts += self._affix(affix)
            if not mine:
                parts.append(("None found\n" if limit else "Normal items have no mods\n", "muted"))
        unknown = [x for x in a.affixes if x.kind is None]
        if unknown:
            parts.append(("Prefix or suffix not certain\n", "head"))
            for affix in unknown:
                parts += self._affix(affix)
        for note in a.notes:
            parts.append(("\n" + note + "\n", "small"))
        return parts

    def _affix(self, affix):
        source = "" if affix.source == "explicit" else f" ({affix.source})"
        parts = [("\n".join(affix.lines) + source + "\n", "hang")]
        if not affix.certain:
            return parts + [(f"Uncertain: {affix.note}\n", "small indent accent")]
        about = []
        if affix.tier:
            about.append(f"Tier {affix.tier}" + (f" of {affix.tier_count}" if affix.tier_count else ""))
        if affix.name:
            about.append(affix.name)
        if affix.options:
            about.append("range " + self.model.mods[affix.options[0]]["text"].replace("\n", " and "))
        if affix.quality is not None:
            about.append(f"rolled {affix.quality}% of the way to its best")
        return parts + [((", ".join(about) or "Not in the crafting data") + "\n", "small indent")]

    def _view_currency(self):
        parts, last = self._notes(), "none"
        heads = {True: "Works on this item", None: "Might work", False: "Won't work"}
        for name, usable, why, words in self.report:
            if usable is not last:
                parts.append((heads[usable] + "\n", "head"))
                last = usable
            parts += [(self.icons.get(name), ""), (name + "\n", "bold" if usable is not False else "muted")]
            parts.append((why + "\n", "small indent"))
            if usable is not False and words.rstrip(".") not in why:
                parts.append((f"Game text: {words}\n", "small indent"))
        parts.append(("Omens\n", "head"))
        for name in craft_data.OMENS:
            if name in self.model.data["omens"]:
                words = self.model.data["omens"][name][0].replace("While this item is active in your inventory your next", "Your next")
                parts += [(self.icons.get(name), ""), (name + "\n", "bold"), (" ".join(words.split()) + "\n", "small indent")]
        return parts

    def _filter_soon(self, _event=None):
        if self._filter_timer:
            self.after_cancel(self._filter_timer)
        self._filter_timer = self.after(150, self._filter_now)

    def _filter_now(self):
        self._filter_timer = None
        self._render(top=True)

    def _view_mods(self):
        words = self.search.get().lower().split()
        parts = self._notes() + [("Click a mod to add it to Target. Click its tiers to pick a minimum.\n", "small")]
        for kind in craft.KINDS:
            rolls = [r for r in self.rolls if r.kind == kind]
            shown = [r for r in rolls if all(w in craft.label(self.model, r).lower() for w in words)]
            parts.append((f"{TITLES[kind]} ({len(shown)})\n", "head"))
            for roll in shown:
                parts += self._roll(roll)
            if not shown:
                parts.append(("Nothing matches\n", "muted"))
        return parts

    def _roll(self, roll):
        picked, open_ = roll.key in self.wanted, roll.key in self.opened
        colour = "accent" if picked else "muted" if roll.blocked else ""
        parts = [(("☑ " if picked else "☐ ") + craft.label(self.model, roll) + "\n", "hang " + colour,
                  lambda: self.toggle(roll))]
        best = len(roll.tiers) - len(roll.available) + 1
        summary = f"best tier here {best} of {len(roll.tiers)}" if roll.available else f"{len(roll.tiers)} tiers"
        if roll.blocked:
            summary = roll.blocked + ", " + summary
        parts.append((f"{'▾' if open_ else '▸'} {summary}\n", "small indent", lambda: self.opened.symmetric_difference_update({roll.key})))
        if open_:
            for number, mod_id in enumerate(roll.tiers, 1):
                mod = self.model.mods[mod_id]
                mark = "● " if self.wanted.get(roll.key) == number else "   "
                tag = "indent " + ("accent" if mark.strip() else "" if mod_id in roll.available else "muted")
                parts.append((f"{mark}T{number}  {mod['text'].replace(chr(10), ' and ')}  (ilvl {mod['level']})\n",
                              tag, lambda n=number: self.wanted.__setitem__(roll.key, n)))
        return parts

    def toggle(self, roll):
        if self.wanted.pop(roll.key, None) is None:
            self.wanted[roll.key] = len(roll.tiers)  # any tier until the user asks for better

    def _view_target(self):
        if not self.wanted:
            return self._notes() + [("Pick the mods you want in the Mods view. This view then checks that they fit "
                                     "together and suggests what to do next.", "muted")]
        plan = craft.plan(self.analysis, self.model, self.wanted, self.rolls)
        parts = [("Mods you want\n", "head")]
        table = {r.key: r for r in self.rolls}
        met = {r.key for r in plan.met}
        for key, tier in self.wanted.items():
            roll = table[key]
            level = self.model.mods[roll.tiers[tier - 1]]["level"]
            need = "any tier" if tier == len(roll.tiers) else f"tier {tier} or better"
            parts.append((("✓ " if key in met else "   ") + craft.label(self.model, roll) + "\n",
                          "good hang" if key in met else "hang"))
            parts.append((f"{key[0].capitalize()}, {need}, item level {level}\n", "small indent"))
            parts.append(("Remove\n", "small indent accent", lambda k=key: self.wanted.pop(k, None)))
        if plan.problems:
            parts.append(("In the way\n", "head"))
            parts += [(p + "\n", "bad hang") for p in plan.problems]
        else:
            parts.append((f"\nThese mods fit together. They need item level {plan.item_level}.\n", "good"))
        if plan.steps:
            parts.append(("Next steps\n", "head"))
            parts += [(s + "\n", "hang") for s in plan.steps]
        if not craft_data.has_real_weights(self.model.data):
            parts.append(("\n" + NO_ODDS, "small"))
        return parts
