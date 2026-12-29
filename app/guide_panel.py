"""Leveling guide tab: route, permanent rewards and run timer."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox

from . import campaign, theme
from .logwatch import AreaEvent, LogWatcher, find_client_log
from .widgets import DarkScrollbar

SAVE_EVERY = 10.0      # seconds between timer saves while it runs


def format_time(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


class RunTimer:
    """Run timer with a split for the first entry to each act.

    A restart restores the time and splits, paused: time while the app was
    closed is not counted.
    """

    def __init__(self, saved=None, clock=time.monotonic):
        self._clock = clock
        self._since = None
        self._base = 0.0
        self.splits: dict[int, float] = {}
        if isinstance(saved, dict):
            try:
                self._base = max(0.0, float(saved.get("elapsed", 0)))
                self.splits = {int(a): float(t)
                               for a, t in dict(saved.get("splits", {})).items()
                               if 1 <= int(a) <= len(campaign.ACTS)}
            except (TypeError, ValueError):
                self._base, self.splits = 0.0, {}

    @property
    def running(self) -> bool:
        return self._since is not None

    @property
    def elapsed(self) -> float:
        return self._base + (self._clock() - self._since if self.running else 0.0)

    def start(self):
        if not self.running:
            self._since = self._clock()

    def pause(self):
        self._base, self._since = self.elapsed, None

    def reset(self):
        self._base, self._since, self.splits = 0.0, None, {}

    def enter_act(self, act: int) -> bool:
        if not self.running or act in self.splits:
            return False
        self.splits[act] = self.elapsed
        return True

    def to_dict(self) -> dict:
        return {"elapsed": round(self.elapsed, 1),
                "splits": {str(a): round(t, 1) for a, t in self.splits.items()}}


class GuidePanel(tk.Frame):
    def __init__(self, parent, ctx, *, find_log=None, clock=time.monotonic):
        super().__init__(parent, bg=theme.BG)
        self.ctx = ctx
        self._closed = False
        self._after = None
        done = ctx.config.get("guide_done", [])
        self.done = {d for d in done if isinstance(d, str)} \
            if isinstance(done, (list, tuple)) else set()
        self.timer = RunTimer(ctx.config.get("timer"), clock)
        self._clock = clock
        self._last_save = clock()
        self.zone: campaign.Zone | None = None     # campaign zone we are in now
        self._last_act: int | None = None
        self.reached: int | None = None            # furthest route position
        self.view = 1                              # act number, or "missed"
        self._rows: dict[str, tk.Widget] = {}
        self._wrapped: list[tuple[tk.Label, int]] = []
        self._build()
        self._render()
        self._tick()
        self._watcher = LogWatcher(
            find_log or (lambda: find_client_log(ctx.config)),
            lambda events: ctx.post(lambda: self.handle_events(events)),
            lambda path: ctx.post(lambda: self._log_status(path)))
        self._watcher.start()

    # ------------------------------------------------------------ layout

    def _button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, font=theme.FONT_SMALL,
                         bg=theme.RAISED, fg=theme.TEXT, relief="flat", bd=0,
                         activebackground=theme.BORDER, activeforeground=theme.TEXT,
                         padx=8, pady=3, cursor="hand2")

    def _build(self):
        top = tk.Frame(self, bg=theme.PANEL, padx=10, pady=8)
        top.pack(fill="x")
        self._where = tk.Label(top, bg=theme.PANEL, fg=theme.TEXT, anchor="w",
                               font=theme.FONT_BOLD, text="Looking for the game log")
        self._where.pack(fill="x")
        row = tk.Frame(top, bg=theme.PANEL)
        row.pack(fill="x", pady=(6, 0))
        self._time = tk.Label(row, bg=theme.PANEL, fg=theme.ACCENT,
                              font=theme.FONT_TITLE)
        self._time.pack(side="left")
        self._button(row, "Reset", self.reset_timer).pack(side="right")
        self._toggle = self._button(row, "Start", self.toggle_timer)
        self._toggle.pack(side="right", padx=(0, 4))
        self._splits = tk.Label(top, bg=theme.PANEL, fg=theme.MUTED, anchor="w",
                                justify="left", font=theme.FONT_SMALL)
        self._splits.pack(fill="x")
        self._wrap(self._splits, 20, top)

        nav = tk.Frame(self, bg=theme.BG, padx=8, pady=6)
        nav.pack(fill="x")
        self._tabs = {}
        for act in campaign.ACTS:
            b = self._button(nav, str(act.number),
                             lambda n=act.number: self.show(n))
            b.pack(side="left", padx=(0, 3))
            self._tabs[act.number] = b
        self._tabs["missed"] = self._button(nav, "Missed",
                                            lambda: self.show("missed"))
        self._tabs["missed"].pack(side="left", padx=(5, 0))

        foot = tk.Frame(self, bg=theme.PANEL, padx=10, pady=6)
        foot.pack(side="bottom", fill="x")
        self._progress = tk.Label(foot, bg=theme.PANEL, fg=theme.TEXT,
                                  font=theme.FONT_SMALL)
        self._progress.pack(side="left")
        self._button(foot, "Untick all", self.reset_rewards).pack(side="right")

        body = tk.Frame(self, bg=theme.BG)
        body.pack(fill="both", expand=True)
        self._canvas = tk.Canvas(body, bg=theme.BG, highlightthickness=0)
        bar = DarkScrollbar(body, command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self._list = tk.Frame(self._canvas, bg=theme.BG)
        window = self._canvas.create_window(0, 0, anchor="nw", window=self._list)
        self._list.bind("<Configure>", lambda e: self._canvas.configure(
            scrollregion=(0, 0, e.width, e.height)))

        def resized(event):
            self._canvas.itemconfigure(window, width=event.width)
            for label, margin in self._wrapped:
                label.configure(wraplength=max(80, event.width - margin))
        self._canvas.bind("<Configure>", resized)
        for w in (self._canvas, self._list):
            w.bind("<MouseWheel>", self._wheel)

    @staticmethod
    def _wrap(label, margin, source):
        source.bind("<Configure>", lambda e: label.configure(
            wraplength=max(80, e.width - margin)), add="+")

    def _wheel(self, event):
        if self._list.winfo_height() > self._canvas.winfo_height():
            self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _text(self, parent, text, margin, fg=theme.TEXT, font=theme.FONT_SMALL, **pack):
        label = tk.Label(parent, text=text, bg=parent["bg"], fg=fg, font=font,
                         anchor="w", justify="left",
                         wraplength=max(80, self._canvas.winfo_width() - margin))
        label.pack(fill="x", **pack)
        self._wrapped.append((label, margin))
        return label

    # ------------------------------------------------------------ rendering

    def show(self, view):
        self.view = view
        self._render()
        self.update_idletasks()     # lay out first, or the old scroll offset sticks
        self._canvas.yview_moveto(0)

    def _render(self):
        for child in self._list.winfo_children():
            child.destroy()
        self._rows, self._wrapped = {}, []
        if self.view == "missed":
            self._render_missed()
        else:
            for zone in campaign.ACTS[self.view - 1].zones:
                self._zone_row(zone, zone.rewards)
            self._text(self._list, campaign.POINTS_NOTE, 24, theme.MUTED,
                       padx=10, pady=8)
        for name, button in self._tabs.items():
            on = name == self.view
            button.configure(bg=theme.ACCENT if on else theme.RAISED,
                             fg=theme.BG if on else theme.TEXT)
        self._update_progress()
        self._bind_wheel(self._list)

    def _bind_wheel(self, widget):
        for child in widget.winfo_children():
            child.bind("<MouseWheel>", self._wheel)
            self._bind_wheel(child)

    def _render_missed(self):
        if self.reached is None:
            self._text(self._list, "Enter a campaign zone and this will list the "
                       "rewards you left behind.", 24, theme.MUTED, padx=10, pady=10)
            return
        missed = campaign.missed_rewards(self.reached, self.done)
        if not missed:
            self._text(self._list, "Nothing missed up to this point.", 24,
                       theme.GOOD, padx=10, pady=10)
            return
        self._text(self._list, "Unticked rewards from zones before the furthest one "
                   "seen since the app started.", 24, theme.MUTED, padx=10, pady=(8, 2))
        by_zone: dict[str, list] = {}
        for zone, reward in missed:
            by_zone.setdefault(zone.id, [zone]).append(reward)
        for zone, *rewards in by_zone.values():
            self._zone_row(zone, rewards, act_label=True)

    def _zone_row(self, zone, rewards, act_label=False):
        here = zone is self.zone
        bg = theme.RAISED if here else theme.PANEL
        outer = tk.Frame(self._list, bg=theme.ACCENT if here else bg)
        outer.pack(fill="x", padx=8, pady=2)
        row = tk.Frame(outer, bg=bg, padx=8, pady=5)
        row.pack(fill="x", padx=(4, 0))
        self._rows[zone.id] = outer
        title = zone.name
        if act_label:
            title = f"Act {zone.act}: {title}"
        if zone.optional:
            title += "  (optional)"
        if here:
            title += "  - you are here"
        self._text(row, title, 50, theme.ACCENT if here else theme.TEXT,
                   theme.FONT_BOLD)
        level = "" if zone.town else f"Level {zone.level}. "
        self._text(row, f"{level}{zone.objective}", 50, theme.MUTED)
        for reward in rewards:
            self._reward_row(row, reward)

    def _reward_row(self, parent, reward):
        box = tk.Frame(parent, bg=theme.BG, padx=4, pady=3)
        box.pack(fill="x", pady=(4, 0))
        var = tk.BooleanVar(box, reward.id in self.done)
        check = tk.Checkbutton(
            box, variable=var, bg=theme.BG, activebackground=theme.BG,
            fg=theme.GOOD, selectcolor=theme.RAISED, activeforeground=theme.GOOD,
            command=lambda: self.set_done(reward.id, var.get()))
        check.var = var
        check.pack(side="left", anchor="n")
        words = tk.Frame(box, bg=theme.BG)
        words.pack(side="left", fill="x", expand=True)
        text = reward.text + ("  (pick one)" if reward.choice else "")
        color = theme.MUTED if reward.id in self.done else theme.GOOD
        title = self._text(words, text, 105, color, theme.FONT_BOLD)
        check.title = title
        self._text(words, reward.how, 105)
        if reward.unconfirmed:
            self._text(words, f"Unconfirmed: {reward.unconfirmed}", 105, theme.BAD)
        for w in (title,):
            w.bind("<Button-1>", lambda e: check.invoke())
        self._rows[reward.id] = check

    def _update_progress(self):
        ids = {r.id for _, r in campaign.REWARDS}
        self._progress.configure(
            text=f"{len(ids & self.done)} of {len(ids)} permanent rewards ticked")
        missed = len(campaign.missed_rewards(self.reached, self.done))
        self._tabs["missed"].configure(text=f"Missed ({missed})" if missed else "Missed")

    # ------------------------------------------------------------ rewards

    def set_done(self, reward_id: str, done: bool):
        (self.done.add if done else self.done.discard)(reward_id)
        self.ctx.config.set("guide_done", sorted(self.done))
        check = self._rows.get(reward_id)
        if check is not None:
            check.title.configure(fg=theme.MUTED if done else theme.GOOD)
        self._update_progress()     # the row stays put, so a misclick can be undone

    def reset_rewards(self):
        if self.done and messagebox.askyesno(
                "Untick all", "Untick every permanent reward? Do this when you start "
                "a new character.", parent=self):
            self.done.clear()
            self.ctx.config.set("guide_done", [])
            self._render()

    # ------------------------------------------------------------ log events

    def _log_status(self, path):
        if self._closed:
            return
        if path:
            self._where.configure(text="Waiting for a zone change")
        else:
            self._where.configure(text="Game log not found")
            self.ctx.set_status("Client.txt not found. Set client_log in "
                                "data/settings.json.", error=True)

    def handle_events(self, events):
        if self._closed:
            return
        before = self.zone
        area = None
        for e in events:
            if isinstance(e, AreaEvent):
                area = e
                self._enter(e)
        if area is None:
            return
        if self.zone:
            self._where.configure(
                text=f"Act {self.zone.act}: {self.zone.name}")
        else:
            self._where.configure(text="In the endgame" if campaign.is_endgame(
                area.area_id) else "Outside the campaign route")
        if self.zone is before:
            return
        if self.zone and self.view != "missed":
            self.view = self.zone.act
        self._render()
        if self.zone:
            self._scroll_to(self.zone.id)

    def _enter(self, e: AreaEvent):
        zone = campaign.zone_for(e.area_id, e.level, self._last_act)
        self.zone = zone
        if zone is None:
            if campaign.is_endgame(e.area_id):
                self.reached = campaign.END
                self._last_act = 0      # so trial areas are not read as campaign
            return
        self._last_act = 0 if campaign.is_endgame(zone.id) else zone.act
        position = campaign.ORDER[zone.id]
        if position == 0:
            self.reached = 0            # The Riverbank: a new character
        else:
            self.reached = max(self.reached or 0, position)
        if e.live and self.timer.enter_act(zone.act):
            self._save_timer()

    def _scroll_to(self, key):
        row = self._rows.get(key)
        if row is None:
            return
        self.update_idletasks()
        total = max(1, self._list.winfo_height())
        self._canvas.yview_moveto(max(0, row.winfo_y() - 60) / total)

    # ------------------------------------------------------------ timer

    def toggle_timer(self):
        if self.timer.running:
            self.timer.pause()
        else:
            self.timer.start()
            if self.zone:
                self.timer.enter_act(self.zone.act)
        self._save_timer()
        self._draw_timer()

    def reset_timer(self):
        if self.timer.elapsed == 0 or messagebox.askyesno(
                "Reset timer", "Clear the run time and act splits?", parent=self):
            self.timer.reset()
            self._save_timer()
            self._draw_timer()

    def _save_timer(self):
        self._last_save = self._clock()
        self.ctx.config.set("timer", self.timer.to_dict())

    def _draw_timer(self):
        self._time.configure(text=format_time(self.timer.elapsed))
        started = self.timer.elapsed > 0
        self._toggle.configure(text="Pause" if self.timer.running
                               else "Resume" if started else "Start")
        splits = "   ".join(f"Act {a} {format_time(t)}"
                            for a, t in sorted(self.timer.splits.items()))
        self._splits.configure(text=splits or "Act splits appear here during a run")

    def _tick(self):
        if self._closed:
            return
        self._draw_timer()
        if self.timer.running and self._clock() - self._last_save >= SAVE_EVERY:
            self._save_timer()
        self._after = self.after(250, self._tick)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._after:
            self.after_cancel(self._after)
        self._watcher.stop()
        if self.timer.running:
            self.timer.pause()
            self._save_timer()

    def destroy(self):
        self.close()
        super().destroy()
