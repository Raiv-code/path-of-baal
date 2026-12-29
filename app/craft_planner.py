"""The Planner view of the Craft tab: pick a base and stats, then follow the steps."""
import threading
import time
import tkinter as tk
import traceback

from . import craft, craft_data, craft_plan as cp, icons, theme as t
from .craft_page import Page

PRICE_AGE = 600
SHOWN = 40


def default_prices(ctx, cache_dir):
    """Reads the price book once -> price(name) in exalted, or None. Slow: call it on a worker."""
    from . import ninja
    client = ninja.NinjaClient(cache_dir)
    league = ctx.config.get("league") or client.default_league()
    book = client.cached(league)
    if not book:
        book = client.refresh(league)[0] or book
    rate = book.exalted_rate

    def price(name):
        found = book.stackable.get(name)
        return found[1] * rate if found and rate else None
    return price


def money(value, divine):
    if divine and value >= divine:
        return f"{value / divine:.1f} div"
    return f"{value:,.0f} ex" if value >= 10 else f"{value:.1f} ex"


class PlannerView(tk.Frame):
    def __init__(self, parent, ctx, get_model, prices, last_item):
        """get_model(): loads the model, worker only. prices(): worker only, returns price(name).
        last_item(): (class, base, item level, name) of the last copied item, or None."""
        super().__init__(parent, bg=t.BG)
        self.icons = icons.of(ctx)
        self.ctx, self.get_model, self.prices, self.last_item = ctx, get_model, prices, last_item
        self.model = self.planner = self.plan = None
        self.price, self.priced_at, self.pricing = (lambda name: None), 0, False
        self.closed = self.loading = False
        self.problem = ""
        self.item_class, self.base, self.item_level, self.stage = "", "", None, "mid"
        self.stats, self.done, self.opened = [], set(), set()
        self.choosing = True             # the base picker is open
        self.kind_filter = ""            # "" shows nothing until the user searches, "All" shows everything
        self.refusal = ""
        self.page = Page(self, ["item", ("base", self._draw_item_list), "bases", "stage", ("stat", self._draw_stats),
                                "stats", "plan"])
        self.page.pack(fill="both", expand=True, padx=(8, 2), pady=6)
        self._restore()
        self.draw()
        self.bind("<Map>", lambda _e: self.wake())

    def close(self):
        self.closed = True

    # ------------------------------------------------------------ loading

    def wake(self):
        """Called whenever the view appears."""
        if self.model is None and not self.loading:
            self.loading, self.problem = True, ""
            self.draw()
            self._work(self.get_model, self._loaded)
        if not self.pricing and time.time() - self.priced_at > PRICE_AGE:
            self.pricing = True
            self._work(self.prices, self._priced)

    def _work(self, job, done):
        def run():
            result = error = None
            try:
                result = job()
            except craft_data.DataError as exc:
                error = str(exc)
            except Exception:
                traceback.print_exc()
                error = "Something went wrong. Details are in data/error.log."
            self.ctx.post(lambda: None if self.closed else done(result, error))
        threading.Thread(target=run, daemon=True, name="craft-planner").start()

    def _loaded(self, model, error):
        self.loading, self.problem = False, error or ""
        if model:
            self.model = model
            self._open_base()
        self.draw()

    def _priced(self, price, error):
        self.pricing, self.priced_at = False, time.time()
        if price:
            self.price = price
            self._replan()
            self._draw_plan()

    # ------------------------------------------------------------ state

    def _restore(self):
        saved = self.ctx.config.get("craft_plan")
        if not isinstance(saved, dict):
            return
        text = lambda key: saved.get(key) if isinstance(saved.get(key), str) else ""
        names = lambda key: [x for x in saved.get(key) or [] if isinstance(x, str)] if isinstance(saved.get(key), list) else []
        self.item_class, self.base = text("class"), text("base")
        self.stage = text("stage") if text("stage") in cp.STAGES else "mid"
        self.item_level = saved.get("level") if type(saved.get("level")) is int else None
        self.stats, self.done = names("stats"), set(names("done"))
        self.choosing = not self.base

    def _save(self):
        self.ctx.config.set("craft_plan", {
            "class": self.item_class, "base": self.base, "stage": self.stage, "level": self.item_level,
            "stats": self.stats, "done": sorted(self.done)})

    def _open_base(self):
        """Builds the planner for the current base and drops stats it can't have."""
        self.planner = None
        if self.model and self.base:
            try:
                self.planner = cp.Planner(self.model, self.item_class, self.base)
            except (craft.CraftError, KeyError):
                self.item_class, self.base, self.stats, self.choosing = "", "", [], True
            else:
                kept = []
                for key in self.stats:
                    if key in self.planner.stats and not self.planner.refuse(kept, key, self.item_level):
                        kept.append(key)
                self.stats = kept
        self._replan()

    def _replan(self):
        self.plan = None
        if self.planner and self.stats:
            self.plan = self.planner.plan(self.stats, self.stage, self.item_level, self.price)

    def _changed(self, *redraw):
        self._replan()
        if self.plan:
            self.done &= {s.id for s in self.plan.steps}
        self._save()
        for draw in redraw or (self.draw,):
            draw()

    def choose_class(self, name):
        if name != self.item_class:
            self.item_class, self.base, self.planner, self.item_level = name, "", None, None
        self.page.entries["base"].delete(0, "end")
        self._draw_item()

    def choose_base(self, item_class, base, item_level=None):
        same = item_class == self.item_class and base == self.base
        self.item_class, self.base, self.item_level = item_class, base, item_level
        self.choosing, self.refusal = False, ""
        if not same:
            self.done = set()
        self.page.entries["base"].delete(0, "end")
        self._open_base()
        self._changed()

    def plan_last_item(self):
        found = self.last_item()
        if found:
            self.choose_base(*found[:3])
            self.page.text.yview_moveto(0)

    def _change_base(self):
        self.choosing = True
        self._draw_item()

    def _forget_level(self):
        self.item_level = None
        self._changed()

    def set_stage(self, stage):
        self.stage = stage
        self._changed(self._draw_stage, self._draw_plan)

    def pick(self, key):
        self.refusal = self.planner.refuse(self.stats, key, self.item_level)
        if self.refusal:
            return self._draw_stage()
        self.stats.append(key)
        self._changed(self._draw_stage, self._draw_stats, self._draw_plan)

    def drop(self, key):
        self.stats.remove(key)
        self.refusal = ""
        self._changed(self._draw_stage, self._draw_stats, self._draw_plan)

    def tick(self, step):
        self.done ^= {step}
        self._save()
        self._draw_plan()

    def reset(self):
        self.stats, self.done, self.opened, self.refusal = [], set(), set(), ""
        self._changed()

    def copy_steps(self):
        names = [self.planner.stats[k].text for k in self.stats]
        self.clipboard_clear()
        self.clipboard_append(cp.as_text(self.plan, self.base, self.stage, names, self.done))
        self.ctx.set_status("Steps copied.")

    # ------------------------------------------------------------ drawing

    def draw(self):
        self._draw_item()
        self._draw_stage()
        self._draw_stats()
        self._draw_plan()

    def _chips(self, options, current, pick):
        parts = []
        for value, text in options:
            parts += [(f" {text} ".replace(" ", "\u00a0"), "chip on" if value == current else "chip", lambda v=value: pick(v)), (" ", "")]
        return parts + [("\n", "")]

    def _draw_item(self):
        parts = []
        if not self.model:
            text = self.problem or "Getting the crafting data, this takes a moment…"
            parts = [("What are you crafting?\n", "title"), (text + "\n", "bad" if self.problem else "muted")]
            if self.problem:
                parts.append(("Try again\n", "accent", self.wake))
        elif self.choosing or not self.base:
            parts.append(("What are you crafting?\n", "title"))
            last = self.last_item()
            if last:
                parts.append((f"Use my last item: {last[3]}\n", "accent hang", self.plan_last_item))
            parts += self._chips([(c, c) for c in cp.classes(self.model)], self.item_class, self.choose_class)
            parts.append((f"Search {self.item_class or 'all bases'}\n", "small muted gap"))
        else:
            parts += [(self.base + "\n", "title")]
            level = self.model.data["levels"].get(self.base, 1)
            parts.append((f"{self.item_class}, drops from level {level}\n", "small muted"))
            if self.item_level is not None:
                parts += [(f"Item level {self.item_level}, from your item. ", "small"),
                          ("Plan for any item level\n", "small accent", self._forget_level)]
            parts.append(("Change base\n", "accent", self._change_base))
        self.page.write("item", parts)
        self.page.show_entry("base", bool(self.model) and (self.choosing or not self.base))
        self._draw_item_list()

    def _draw_item_list(self):
        if not self.model or not (self.choosing or not self.base):
            return self.page.write("bases", [])
        words = self.page.entries["base"].get().lower().split()
        classes = [self.item_class] if self.item_class else cp.classes(self.model) if words else []
        rows = [(c, b, level) for c in classes for b, level in cp.bases(self.model, c) if all(w in b.lower() for w in words)]
        if not self.item_class:
            rows.sort(key=lambda r: (r[1].lower().find(words[0]) if words else 0, r[1]))
        parts = []
        for c, b, level in rows[:SHOWN]:
            parts += [(b, "hang", lambda c=c, b=b: self.choose_base(c, b)),
                      (f"  level {level}" + ("" if self.item_class else f", {c}") + "\n", "small muted")]
        if len(rows) > SHOWN:
            parts.append((f"{len(rows) - SHOWN} more. Type to narrow the list.\n", "small muted"))
        elif not rows and (words or self.item_class):
            parts.append(("No base matches.\n", "muted"))
        self.page.write("bases", parts)

    def _draw_stage(self):
        ready = bool(self.planner) and not self.choosing
        self.page.show_entry("stat", ready)
        if not ready:
            return self.page.write("stage", [])
        parts = [("Where are you in the game?\n", "head")]
        parts += self._chips([(k, v[0]) for k, v in cp.STAGES.items()], self.stage, self.set_stage)
        parts += [(cp.STAGES[self.stage][1] + "\n", "small muted"), ("Which stats do you want?\n", "head")]
        chosen = [self.planner.stats[k] for k in self.stats]
        for stat in chosen:
            parts += [("✕ ", "bad", lambda k=stat.key: self.drop(k)), (stat.text, "hang"),
                      (f"  {stat.kind}\n", "small muted")]
        counts = [f"{sum(s.kind == k for s in chosen)} of {self.planner.limits[k]} {k}{'es' if self.planner.limits[k] > 1 else ''}"
                  for k in craft.KINDS]
        parts.append((" and ".join(counts) + " chosen\n", "small muted"))
        if self.refusal:
            parts.append((self.refusal + "\n", "bad hang"))
        parts.append(("Search stats\n", "small muted gap"))
        self.page.write("stage", parts)

    def _draw_stats(self):
        if not self.planner or self.choosing:
            return self.page.write("stats", [])
        words = self.page.entries["stat"].get().lower().split()
        stats = [s for s in self.planner.stats.values() if s.key not in self.stats and all(w in s.text.lower() for w in words)]
        used = {s.category for s in self.planner.stats.values()}
        options = [("All", "All")] + [(c, c) for c in cp.CATEGORIES if c in used]
        parts = self._chips(options, self.kind_filter, self._filter)
        if self.kind_filter not in ("", "All"):
            stats = [s for s in stats if s.category == self.kind_filter]
        elif not words and not self.kind_filter:
            stats = []
            parts.append(("Pick a kind above, or type part of a stat.\n", "small muted"))
        shown = 0
        for name in cp.CATEGORIES:
            group = [s for s in stats if s.category == name]
            if not group or shown >= SHOWN * 2:
                continue
            parts.append((name + "\n", "bold gap"))
            for stat in sorted(group, key=lambda s: s.text.lstrip("+#% ").lower()):
                shown += 1
                blocked = self.planner.refuse(self.stats, stat.key, self.item_level)
                source = {"desecrated": ", desecration only", "essence": ", essence only"}.get(stat.source, "")
                parts += [("+ " + stat.text, "hang muted" if blocked else "hang", lambda k=stat.key: self.pick(k)),
                          (f"  {stat.kind}{source}\n", "small muted")]
        if (words or self.kind_filter) and not stats:
            parts.append(("No stat matches.\n", "muted"))
        if shown < len(stats):
            parts.append((f"{len(stats) - shown} more. Type to narrow the list.\n", "small muted"))
        self.page.write("stats", parts)

    def _filter(self, name):
        self.kind_filter = "" if name == self.kind_filter else name
        self._draw_stats()

    def _draw_plan(self):
        plan = self.plan
        if not plan or self.choosing:
            return self.page.write("plan", [])
        divine = self.price("Divine Orb")
        parts = [("Your plan\n", "title gap"), (plan.summary + "\n", ""),
                 ("Difficulty: ", "muted"), (plan.difficulty, {"Easy": "good bold", "Medium": "accent bold"}.get(plan.difficulty, "bad bold")),
                 (f". {plan.difficulty_why}\n", "muted")]
        if plan.cost is None:
            parts.append(("Cost: prices aren't loaded yet.\n" if self.pricing or not self.priced_at else
                          "Cost: no prices found for these items.\n", "muted"))
        else:
            parts += [("Cost if every step works first time: ", "muted"),
                      (self.icons.unit(money(plan.cost, divine)), ""), (money(plan.cost, divine) + "\n", "bold"),
                      ("Not included: the base, retries and optional steps.\n", "small muted")]
            if plan.unpriced:
                parts.append((f"No price for {', '.join(plan.unpriced)}, so the real cost is higher.\n", "small bad"))
        parts += [(" Copy steps ", "chip", self.copy_steps), (" ", ""), (" Reset ", "chip", self.reset), (" ", "")]
        every = {s.id for s in plan.steps} <= self.opened
        parts += [(" Hide all details " if every else " Show all details ", "chip", lambda: self._open_all(not every)), ("\n", "")]
        for number, step in enumerate(plan.steps, 1):
            done, open_ = step.id in self.done, step.id in self.opened
            toggle = lambda i=step.id: self.tick(i)
            parts += [("☑ " if done else "☐ ", "gap good" if done else "gap accent", toggle),
                      *((self.icons.get(name), "gap", toggle) for name in step.uses),
                      (f"{number}. {step.title}", "gap strike" if done else "gap bold", toggle),
                      ("  optional\n" if step.optional else "\n", "small muted")]
            if not done or open_:
                parts.append((step.text + "\n", "indent"))
            parts.append((("▾ Hide details" if open_ else "▸ Details") + "\n", "indent small accent", lambda i=step.id: self._open(i)))
            if open_:
                parts += [(line + "\n", "indent small muted") for line in step.why]
                costs = [(n, self.price(n)) for n in step.uses]
                if costs:
                    parts.append(("Uses:\n", "indent small"))
                for name, value in costs:
                    worth = money(value, divine) if value is not None else "no price"
                    parts += [(self.icons.get(name), "indent"), (f"{name}  ", "indent small"),
                              (self.icons.unit(worth), "indent"), (worth + "\n", "indent small muted")]
        self.page.write("plan", parts)

    def _open(self, step):
        self.opened ^= {step}
        self._draw_plan()

    def _open_all(self, show):
        self.opened = {s.id for s in self.plan.steps} if show else set()
        self._draw_plan()
