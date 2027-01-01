"""The overlay window. App is the `ctx` object handed to the panels."""
import importlib
import queue
import re
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog

from . import icons, update
from . import theme as t
from .frame import Frame
from . import winapi

PANELS = {"price": ("app.price_panel", "PricePanel"), "guide": ("app.guide_panel", "GuidePanel"),
          "stash": ("app.stash_panel", "StashPanel"), "craft": ("app.craft_panel", "CraftPanel"),
          "farm": ("app.farm_panel", "FarmPanel")}
TITLES = {"price": "Price", "guide": "Guide", "stash": "Stash", "craft": "Craft", "farm": "Farm", "settings": "Settings"}


def load_panel(name, parent, ctx):
    module, cls = PANELS[name]
    return getattr(importlib.import_module(module), cls)(parent, ctx)


def button(parent, text, command, **kw):
    options = dict(bg=t.RAISED, fg=t.TEXT, activebackground=t.BORDER, activeforeground=t.TEXT, relief="flat",
                   bd=0, padx=10, pady=4, font=t.FONT, cursor="hand2", takefocus=0)
    options.update(kw)
    return tk.Button(parent, text=text, command=command, **options)


class App:
    def __init__(self, config, demo=False, instance=None, panel_loader=load_panel, hotkeys=None, start_visible=True, tray=None):
        """hotkeys: factory taking HotkeyService's arguments; panel_loader and hotkeys are test seams.
        tray: class for the icon beside the clock, or None for no icon."""
        self.config = config
        self.demo = demo
        self._load_panel = panel_loader
        self._queue = queue.SimpleQueue()
        self._closed = False
        self._status_timer = self._pump_timer = None
        self.copying = False  # True while the price key is using the clipboard
        self.copy_seq = None  # clipboard sequence number when that last ended
        self.panels, self.frames, self.tabs = {}, {}, {}
        self.current = None

        self.root = root = tk.Tk()
        root.title(winapi.APP_NAME)
        root.configure(bg=t.BORDER)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.iconbitmap(default=str(Path(__file__).with_name("icon.ico")))
        except tk.TclError:
            traceback.print_exc()  # only the look of dialogs depends on it
        self.icons = icons.Icons(root, self.post, Path(config.path).parent / "cache")
        self._scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self._opacity = self._clean_opacity(config.get("opacity"))
        root.attributes("-alpha", self._opacity if start_visible else 0.0)
        root.report_callback_exception = self._callback_error
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.frame = Frame(root, self._scale)
        self._build()
        root.update_idletasks()
        self._min = (max(int(340 * self._scale), self._bar.winfo_reqwidth()) + 2 * self.frame.side,
                     int(360 * self._scale) + self.frame.head + self.frame.foot)
        self._restore_geometry()
        config.on_error = lambda message: self.post(lambda: self.set_status(message, error=True))
        for name in PANELS:
            self._make_panel(name)
        self.show_tab("price")
        root.bind("<Escape>", lambda _e: self.hide())
        # A borderless window does not get keyboard focus by itself when a text box is clicked.
        root.bind_all("<Button-1>", self._focus_input, add="+")
        root.update_idletasks()

        self.hotkeys = None
        if not demo:
            self.hotkeys = (hotkeys or winapi.HotkeyService)(
                self._bindings(),
                on_item=lambda text: self.post(lambda: self.check_price(text)),
                on_guide=lambda: self.post(self.toggle_guide),
                on_error=lambda message: self.post(lambda: self._hotkey_error(message)),
                on_copying=self._set_copying,
                on_show=lambda: self.post(self.show),
                on_scan=lambda: self.post(self.toggle_live),
                instance=instance)
            self.hotkeys.start()
        self.tray = None
        if tray:
            self.tray = tray(self._tray_menu(), lambda: self.post(self.toggle))
            self.tray.start()
        self._pump()
        self.restart = False            # main.py starts the new version when this is set
        self._release = self._updating = None
        if update.installed()[1] and not demo:
            self.find_update(quiet=True)

    # ------------------------------------------------------------ ctx interface

    def post(self, fn):
        """Run fn on the Tk thread. Safe from any thread, ignored once closed."""
        if not self._closed:
            self._queue.put(fn)

    def show_tab(self, name):
        if name not in self.frames:
            return
        for key, tab in self.tabs.items():
            tab.configure(fg=t.ACCENT if key == name else t.MUTED, bg=t.RAISED if key == name else t.PANEL)
        self.current = name
        if name == "settings":
            self._fill_settings()
        for key, frame in self.frames.items():
            if key != name:
                frame.pack_forget()
        self.frames[name].pack(fill="both", expand=True)

    def set_status(self, text, error=False):
        if self._status_timer:
            self.root.after_cancel(self._status_timer)
            self._status_timer = None
        self.status.configure(text=text, fg=t.BAD if error else t.MUTED)
        if text and not error:
            self._status_timer = self.root.after(8000, lambda: self.set_status(""))

    def check_price(self, text):
        """Show the Price tab and look up a copied item. Tk thread only."""
        self.show_tab("price")
        self.show()
        self.set_status("")
        panel = self.panels.get("price")
        if panel:
            panel.check_text(text)
        craft = self.panels.get("craft")
        if craft:  # the same item is ready if the user opens Craft; the tab is not switched
            try:
                craft.set_item(text)
            except Exception:
                self._callback_error()

    def toggle_live(self):
        """The prices on the stash in the game, on or off. The overlay itself stays as it is."""
        panel = self.panels.get("stash")
        if panel:
            panel.toggle_live()

    # ------------------------------------------------------------ updates

    def find_update(self, quiet=False):
        """Looks for a newer release. quiet: say nothing unless there is one."""
        def work():
            try:
                release, problem = update.check(), None
            except update.UpdateError as error:
                release, problem = None, str(error)
            self.post(lambda: found(release, problem))

        def found(release, problem):
            self._updating = None
            if release:
                self._release = release
                self.update_button.configure(text="Update to %s" % release["version"], state="normal")
                self.update_button.pack(side="right", padx=4, pady=2, before=self.status)
                self.set_status("A new version is out.")
            elif not quiet:
                self.set_status(problem or "You have the newest version.", error=bool(problem))
        if not self._updating:
            if not quiet:
                self.set_status("Looking for a new version…")
            self._updating = threading.Thread(target=work, daemon=True, name="update-check")
            self._updating.start()

    def install_update(self):
        """Downloads the found release, swaps the files and starts again."""
        if self._updating or not self._release:
            return
        release = self._release
        self.update_button.configure(state="disabled", text="Downloading…")
        shown = [0]

        def progress(part):
            if part >= shown[0] + .05:
                shown[0] = part
                self.post(lambda: self.update_button.configure(text="Downloading %d%%" % (part * 100)))

        def work():
            try:
                update.install(update.download(release, progress=progress))
                problem = None
            except update.UpdateError as error:
                problem = str(error)
            except Exception:
                traceback.print_exc()
                problem = "The update didn't work. Try again later."
            self.post(lambda: finished(problem))

        def finished(problem):
            self._updating = None
            if problem:
                self.update_button.configure(state="normal", text="Update to %s" % release["version"])
                self.set_status(problem, error=True)
            else:
                self.restart = True
                self.close()
        self._updating = threading.Thread(target=work, daemon=True, name="update-install")
        self._updating.start()

    # ------------------------------------------------------------ actions

    def toggle_guide(self):
        if self.visible() and self.current == "guide":
            self.hide()
        else:
            self.show_tab("guide")
            self.show()

    def toggle(self):
        self.hide() if self.visible() else self.show()

    def open_tab(self, name):
        self.show_tab(name)
        self.show()

    def _tray_menu(self):
        tabs = [(title, lambda n=name: self.post(lambda: self.open_tab(n))) for name, title in TITLES.items()]
        return [("Show or hide", lambda: self.post(self.toggle)), None, *tabs, None, ("Quit", lambda: self.post(self.close))]

    def visible(self):
        return winapi.is_visible(winapi.top_hwnd(self.root))

    def show(self):
        self._place(*self._rect())  # a monitor may have been unplugged
        winapi.show_no_activate(winapi.top_hwnd(self.root))

    def hide(self):
        self._save_geometry()
        winapi.hide(winapi.top_hwnd(self.root))

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._save_geometry()
        if self.hotkeys:
            self.hotkeys.stop()
        if self.tray:
            self.tray.stop()
        self.icons.close()
        for name in list(self.panels):
            self._close_panel(name)
        self.config.on_error = None
        for timer in (self._pump_timer, self._status_timer):
            if timer:
                self.root.after_cancel(timer)
        self.root.destroy()

    def run(self):
        self.root.mainloop()

    # ------------------------------------------------------------ internals

    def _pump(self):
        if self._closed:
            return
        for _ in range(100):  # bounded, so a chatty worker cannot starve the window
            try:
                fn = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                self._callback_error()
            if self._closed:
                return
        self._pump_timer = self.root.after(25, self._pump)

    def _callback_error(self, *exc):
        traceback.print_exc() if not exc else traceback.print_exception(*exc)
        if not self._closed:
            self.set_status("Something went wrong, details are in data/error.log.", error=True)

    def _set_copying(self, active, seq):  # hotkey thread, plain attributes only
        if not active:
            self.copy_seq = seq
        self.copying = active

    def _hotkey_error(self, message):
        self.set_status(message, error=True)
        self.show()

    def _make_panel(self, name):
        holder = self.frames[name]
        try:
            panel = self._load_panel(name, holder, self)
            panel.pack(fill="both", expand=True)
            self.panels[name] = panel
        except Exception as exc:
            traceback.print_exc()
            for child in holder.winfo_children():
                child.destroy()
            tk.Label(holder, text=f"The {TITLES[name]} tab could not load.\n{type(exc).__name__}: {exc}",
                     bg=t.BG, fg=t.BAD, font=t.FONT, wraplength=int(360 * self._scale), justify="left").pack(
                         padx=12, pady=12, anchor="w")

    def _close_panel(self, name):
        panel = self.panels.pop(name, None)
        if panel:
            try:
                panel.close()
            except Exception:
                traceback.print_exc()

    def _rebuild_panel(self, name):
        self._close_panel(name)
        for child in self.frames[name].winfo_children():
            child.destroy()
        self._make_panel(name)

    @staticmethod
    def _focus_input(event):
        if isinstance(event.widget, (tk.Entry, tk.Text)):
            event.widget.focus_force()

    def _bindings(self):
        return {name: self.config.get("hotkey_" + name) for name in ("price", "guide", "scan")}

    # -- layout
    def _fit_bar(self, room):
        """Smaller buttons when the window is too narrow for all of them."""
        buttons = [b for b in self._bar.winfo_children() if isinstance(b, tk.Button)]
        for font, pad in ((t.FONT, 6), (t.FONT, 3), (t.FONT_SMALL, 3), (t.FONT_SMALL, 1), (("Segoe UI", 8), 0)):
            for b in buttons:
                b.configure(font=font, padx=int(pad * self._scale))
            if sum(b.winfo_reqwidth() for b in buttons) <= room:
                break

    def _build(self):
        shell = self.frame.inside
        bar = tk.Frame(shell, bg=t.PANEL)
        bar.pack(fill="x")
        tk.Frame(shell, bg=t.BORDER, height=1).pack(fill="x")
        flat = dict(bg=t.PANEL, fg=t.MUTED, activebackground=t.RAISED, padx=int(6 * self._scale))
        for name in TITLES:
            tab = button(bar, TITLES[name], lambda n=name: self.show_tab(n), **flat)
            tab.pack(side="left")
            self.tabs[name] = tab
        button(bar, "Quit", self.close, **flat).pack(side="right")
        button(bar, "Hide", self.hide, **flat).pack(side="right")
        for handle in (bar, *bar.winfo_children(), *self.frame.strips.values()):
            if not isinstance(handle, tk.Button):
                handle.bind("<ButtonPress-1>", self._drag_start)
                handle.bind("<B1-Motion>", self._drag_move)
                handle.bind("<ButtonRelease-1>", self._drag_end)
        self._bar = bar
        bar.bind("<Configure>", lambda e: self._fit_bar(e.width))

        foot = tk.Frame(shell, bg=t.PANEL)
        foot.pack(side="bottom", fill="x")
        for name in ("bottom", "right"):    # the statue at the bottom right changes the size
            strip = self.frame.strips[name]
            strip.tag_bind("grip", "<Enter>", lambda _e, s=strip: s.configure(cursor="size_nw_se"))
            strip.tag_bind("grip", "<Leave>", lambda _e, s=strip: s.configure(cursor=""))
            strip.bind("<ButtonPress-1>", lambda e, s=strip: self._drag_start(e, "grip" in s.gettags("current")))
            strip.bind("<B1-Motion>", lambda e: (self._resize_move if self._sizing else self._drag_move)(e))
        self.update_button = button(foot, "", self.install_update, bg=t.ACCENT, fg=t.BG, font=t.FONT_SMALL, pady=1)
        self.status = tk.Label(foot, text="", bg=t.PANEL, fg=t.MUTED, font=t.FONT_SMALL, anchor="w", justify="left")
        self.status.pack(side="left", fill="x", expand=True, padx=2, pady=3)
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(50, e.width - 4)))

        body = tk.Frame(shell, bg=t.BG)
        body.pack(fill="both", expand=True)
        for name in TITLES:
            self.frames[name] = tk.Frame(body, bg=t.BG)
        self._build_settings(self.frames["settings"])

    def _build_settings(self, frame):
        self._vars = {k: tk.StringVar(self.root) for k in
                      ("league", "hotkey_price", "hotkey_guide", "hotkey_scan", "client_log")}
        rows = [("league", "League", "Empty uses the current league"),
                ("hotkey_price", "Price check key", "For example ctrl+d"),
                ("hotkey_guide", "Guide key", "Shows or hides the guide"),
                ("hotkey_scan", "Stash prices key", "Turns the prices on your stash in the game on or off"),
                ("client_log", "Game log (Client.txt)", "Empty finds it automatically")]
        box = tk.Frame(frame, bg=t.BG)
        box.pack(fill="both", expand=True, padx=12, pady=8)
        for key, label, hint in rows:
            tk.Label(box, text=label, bg=t.BG, fg=t.TEXT, font=t.FONT_BOLD, anchor="w").pack(fill="x", pady=(8, 0))
            line = tk.Frame(box, bg=t.BG)
            line.pack(fill="x")
            entry = tk.Entry(line, textvariable=self._vars[key], bg=t.RAISED, fg=t.TEXT, insertbackground=t.TEXT,
                             relief="flat", font=t.FONT)
            entry.pack(side="left", fill="x", expand=True, ipady=3)
            entry.bind("<Return>", lambda _e: self.save_settings())
            if key == "client_log":
                button(line, "Browse", self._browse_log).pack(side="left", padx=(6, 0))
            tk.Label(box, text=hint, bg=t.BG, fg=t.MUTED, font=t.FONT_SMALL, anchor="w").pack(fill="x")
        tk.Label(box, text="Opacity", bg=t.BG, fg=t.TEXT, font=t.FONT_BOLD, anchor="w").pack(fill="x", pady=(8, 0))
        self._opacity_scale = tk.Scale(box, from_=40, to=100, orient="horizontal", bg=t.BG, fg=t.TEXT,
                                       troughcolor=t.RAISED, highlightthickness=0, bd=0, font=t.FONT_SMALL,
                                       activebackground=t.ACCENT, command=self._set_opacity)
        self._opacity_scale.set(round(self._opacity * 100))
        self._opacity_scale.pack(fill="x")
        self._opacity_scale.bind("<ButtonRelease-1>", lambda _e: self.config.set("opacity", self._opacity))
        row = tk.Frame(box, bg=t.BG)
        row.pack(fill="x", pady=12)
        button(row, "Save", self.save_settings, bg=t.ACCENT, fg=t.BG).pack(side="right")
        version, repo = update.installed()
        if repo:
            button(row, "Check for updates", self.find_update).pack(side="left")
        tk.Label(row, text="Version %s" % version if repo else "Working copy, updates are off", bg=t.BG, fg=t.MUTED,
                 font=t.FONT_SMALL).pack(side="left", padx=(8 if repo else 0, 0))

    def _fill_settings(self):
        for key, var in self._vars.items():
            var.set(self.config.get(key, ""))

    def _browse_log(self):
        path = filedialog.askopenfilename(parent=self.root, title="Find Client.txt",
                                          filetypes=[("Game log", "*.txt"), ("All files", "*.*")])
        if path:
            self._vars["client_log"].set(path)

    def save_settings(self):
        new = {k: v.get().strip() for k, v in self._vars.items()}
        parsed = []
        keys = ("hotkey_price", "hotkey_guide", "hotkey_scan")
        for key in keys:
            new[key] = new[key].lower().replace(" ", "")
            try:
                if new[key]:
                    parsed.append(winapi.parse_hotkey(new[key]))
                else:
                    parsed.append(None)
            except ValueError as exc:
                return self.set_status(str(exc), error=True)
        old = {k: self.config.get(k, "") for k in new}
        for key, value in new.items():
            if value != old[key]:
                self.config.set(key, value or None)
        bindings = self._bindings()
        if len({winapi.parse_hotkey(text) for text in bindings.values()}) < len(bindings):
            for key in keys:
                self.config.set(key, old[key])
            return self.set_status("The three keys must be different.", error=True)
        self.set_status("Settings saved.")
        if self.hotkeys:
            self.hotkeys.rebind(bindings)
        if new["league"] != old["league"]:
            self._rebuild_panel("price")
            self._rebuild_panel("stash")
        if new["client_log"] != old["client_log"]:
            self._rebuild_panel("guide")
        self._fill_settings()

    # -- opacity
    @staticmethod
    def _clean_opacity(value):
        try:
            return min(1.0, max(0.4, float(value)))
        except (TypeError, ValueError):
            return 0.95

    def _set_opacity(self, percent):
        self._opacity = self._clean_opacity(float(percent) / 100)
        self.root.attributes("-alpha", self._opacity)

    # -- geometry
    def _rect(self):
        r = self.root
        r.update_idletasks()
        return r.winfo_x(), r.winfo_y(), r.winfo_width(), r.winfo_height()

    def _place(self, x, y, width, height):
        width, height = max(width, self._min[0]), max(height, self._min[1])
        x, y, width, height = (int(v) for v in winapi.clamp_rect(x, y, width, height, winapi.monitor_work_areas()))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _restore_geometry(self):
        match = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", str(self.config.get("geometry", "")))
        if match:
            width, height, x, y = map(int, match.groups())
            if self.config.get("framed") != 2:      # saved with a thinner frame, or none: the page keeps its size and place
                had = self.frame.edge if self.config.get("framed") else 0
                x, y = x - self.frame.side + had, y - self.frame.head + had
                width, height = width + 2 * (self.frame.side - had), height + self.frame.head + self.frame.foot - 2 * had
        else:
            width, height, x, y = int(480 * self._scale), int(680 * self._scale), 40, 80
        self._place(x, y, width, height)
        if self.config.get("framed") != 2:
            self.config.set("framed", 2)
            self._save_geometry()

    def _save_geometry(self):
        x, y, width, height = self._rect()
        value = f"{width}x{height}+{x}+{y}"
        if value != self.config.get("geometry"):
            self.config.set("geometry", value)

    def _drag_start(self, event, sizing=False):
        self._sizing = sizing
        self._drag = (event.x_root, event.y_root, *self._rect())

    def _drag_move(self, event):
        px, py, x, y, _w, _h = self._drag
        self.root.geometry(f"+{x + event.x_root - px}+{y + event.y_root - py}")

    def _resize_move(self, event):
        px, py, _x, _y, width, height = self._drag
        self.root.geometry(f"{max(self._min[0], width + event.x_root - px)}"
                           f"x{max(self._min[1], height + event.y_root - py)}")

    def _drag_end(self, _event):
        self._place(*self._rect())
        self._save_geometry()
