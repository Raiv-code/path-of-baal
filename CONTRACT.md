# How the parts fit together
Python 3.12 standard library only (tkinter, ctypes, urllib). Windows. Run: `python main.py`.
Colours/fonts come from app/theme.py.

## Overlay: main.py, app/config.py, app/winapi.py, app/ui.py, README.md, tests/test_overlay.py
- config.Config: `get(key, default=None)`, `set(key, value)` (saves atomically to %APPDATA%-independent `data/settings.json` beside main.py;
  corrupt file -> defaults). Keys: league, client_log, hotkey_price="ctrl+d", hotkey_guide="ctrl+g", window geometry/opacity,
  guide_done (list of step ids), timer (dict).
- ui.App is the `ctx` given to panels: `ctx.config`, `ctx.root` (tk.Tk), `ctx.post(fn)` (thread-safe: run fn on the Tk thread),
  `ctx.show_tab("price"|"guide")`, `ctx.set_status(text, error=False)`.
- Hotkeys active only while PoE2 or the overlay is foreground. Price hotkey: copy hovered item, read clipboard, restore the
  previous clipboard text, call `price_panel.check_text(text)`. Exactly one Ctrl+C per key press; nothing else is ever sent to the game.
- `python main.py --demo` runs without the game and without global hotkeys.

## Price: app/items.py, app/trade.py, app/price_panel.py, tests/test_items.py, tests/test_trade.py, tests/fixtures/
- price_panel.PricePanel(parent, ctx): tk.Frame with `check_text(text: str)` (Tk thread; network goes to a worker, results via ctx.post)
  and `close()`.
- Settings: `league` (default: first league returned by the live leagues endpoint).

## Guide: app/campaign.py, app/logwatch.py, app/guide_panel.py, tests/test_guide.py
- guide_panel.GuidePanel(parent, ctx): tk.Frame with `close()`. Owns its LogWatcher thread, delivers via ctx.post.
- logwatch.find_client_log(config) -> path or None. Settings: client_log, guide_done, timer.

Panels must work at 420x640 and when resized, and must be constructible in tests with a fake ctx.

## Stash: app/stash_panel.py, app/stash_store.py, app/ninja.py, tests/test_stash.py
- Prices on the stash in the game: stash_watch.py finds the open tab by the frames of its slots, live_prices.py watches the
  screen on its own thread and draws the labels, capture.py takes the pictures. Tests in tests/test_live.py.
- stash_panel.StashPanel(parent, ctx): tk.Frame with `close()`. Third tab; `ctx.show_tab("stash")`.
- stash_view.StashView draws the in-game tabs. `arrange(entries)` puts every entry in exactly one tab. The list (`panel.tree`) holds the selection, the tabs only show it.
- stash_tabs.json and item_sizes.json are made by tools/build_stash_tabs.py.
- Scan mode (off by default): polls the clipboard sequence number and adds items the USER copies with their own Ctrl+C.
  Sends no input to the game. Ignores clipboard changes while `ctx.copying` is True.
- Uses app/items.py for parsing (read-only) and `ctx.check_price(text)` to send an item to the Price tab.

## Overlay additions
- `ctx.copying`: bool, True from just before the price hotkey's copy until the old clipboard text is restored.
- `ctx.check_price(text)`: show the Price tab and call its `check_text(text)`.

## Craft: app/craft_panel.py, app/craft_data.py, app/craft.py, tests/test_craft.py, tests/fixtures/craft_*
- craft_panel.CraftPanel(parent, ctx): tk.Frame with `set_item(text)` (Tk thread, never switches tab) and `close()`.
  Fourth tab; `ctx.show_tab("craft")`. App.check_price(text) also calls `set_item(text)`.
- Uses app/items.py read-only and trade.ssl_context() for HTTPS.

## Farm: app/farm_panel.py, app/farm_<method>.json, tools/build_farm.py, tests/test_farm.py
- farm_panel.FarmPanel(parent, ctx): tk.Frame with `close()`. Fifth tab; `ctx.show_tab("farm")`. Setting: `farm` (method, page, womb, goals, points).
- farm_<method>.json holds the trees and the best points per goal; both are made by tools/build_farm.py.
- Nodes are [name, text, x, y, kind, options, picture]; `bends` has the curve of each link and `back` the place of the background.
  paint.py draws them with GDI+. Pictures: app/tree_art, made by tools/build_tree_art.py (add the method's name there).
- A new method with an atlas tree needs its file in the form of farm_delirium.json, a name in farm_panel.METHODS and its pages in PAGES.
  `drops` ([[name, where it comes from]]) in that file fills a "drops" page with live prices.
- farm_main.json is the tree that belongs to no mechanic: `free` has points that cost nothing, `kinds` which Essences an option brings
  (the page picks the best selling one), `start` how wide the compass behind the first point is. Its orders come from `good_order`, because
  it has too many sets of points to try them all like `best_order` does.

## Pictures and tray
- `ctx.icons` (app/icons.py, Tk thread only): `get(item name, size=None)` and `unit("10 div")` return a PhotoImage that fills in
  later, or None. Panels take it through `icons.of(ctx)`, which works without the app too.
- app/tray.py `Tray(menu, on_click)`: own thread, so its callbacks must go through `ctx.post`.
