# Path of Ba'al

Price checker, campaign guide, stash value tab and crafting planner that sits on top of Path of Exile 2. Windows, nothing to install.

## Download

Get `PathOfBaal.zip` from the newest release (**Releases**, on the right of the GitHub page), unpack it anywhere and start
`Path of Ba'al.exe`. Windows may warn about an unknown publisher, because the exe isn't signed.

New versions show up in the app as an **Update** button at the bottom. It keeps your stash, settings and progress.
You can also look for one in Settings.

## Using it

Start it with `Path of Ba'al.exe`. Keep the exe in this folder, next to `app`, `runtime` and `main.py`; to start it from
elsewhere, make a shortcut to it. With Python 3.12+ installed, `python main.py` works too. In the game's graphics options use **Windowed Fullscreen**; exclusive fullscreen hides overlays.

| Key | What it does |
| --- | --- |
| Ctrl+D | Price check the item under the cursor |
| Ctrl+G | Show or hide the guide |
| Ctrl+Shift+S | Turn the prices on your stash in the game on or off |
| Esc | Hide the overlay (when it has focus) |

- Drag the top bar to move, the bottom right corner to resize. Keys, league, log path and opacity are in Settings.
- The keys work only while the game or the overlay is the active window.
- The overlay has an icon under "Show hidden icons" beside the clock. Click it to show or hide the overlay, right-click it
  for the tabs and Quit. Starting the exe again also shows the running copy.
- If the game runs as administrator, run the overlay as administrator too, or Windows blocks the copy.
- `python main.py --demo` opens it without the game or hotkeys.

The **Stash** tab adds up what your items are worth. It only collects items you copy yourself with Ctrl+C. It is laid out like the game's stash tabs: hover a slot to see what one is worth and what the whole stack is worth, in exalted and divine; click it to change the amount or set your own price. **List** shows everything in one list, most valuable first.

**Prices in game** (a button in the Stash tab, or Ctrl+Shift+S) writes what one of each item is worth right onto the open stash
tab in the game: currency, essence, fragments, augment, breach, delirium, ritual, abyss and expedition tabs. Grey is under 0.02
divine, white under 0.2, yellow under 1, orange from 1 divine; the most valuable one is green. It only looks at the screen: it
presses nothing in the game, and no picture is saved or sent anywhere. The slots that take any item get no price. The prices
don't show up in screenshots, recordings or streams. It needs Windows 10 version 2004 or newer to work best.

The **Farm** tab has the main atlas tree, Breach, Delirium, Ritual, Abyss, Expedition and the Vaal Temple: choose what you want to farm
and how many points you have, and it shows which points to take and in which order, on the Genesis Tree and on the atlas, drawn with the
game's own pictures. Where a point lets you choose something, it shows every option and what we would pick; click another one to keep it.
There is a page about tablets and maps for each farm, and one with what the drops sell for today. Ritual shows which rewards are worth
your Tribute. The game doesn't publish drop chances, so the orders are worked out from what each point does and from what guides agree on.

The **Craft** tab plans an item: pick a base, where you are in the game and the stats you want, then tick off the steps.

Currency prices are averages of real trades from GGG's public exchange history. Uniques and tablets come from poe.ninja.
Currency pictures come from the game's image server, all others from the RePoE data export. They are kept in `data/cache/icons`.
The tree pictures in `app/tree_art` come from poe2db through `tools/build_tree_art.py`.

A price check sends the game a single Ctrl+C, then puts your previous clipboard text back. Images and files on the
clipboard are not restored. Nothing else is ever sent to the game.

Settings and progress are in `data/settings.json`, errors in `data/error.log`.
Tests: run each file in `tests` on its own, for example `python -m unittest discover -s tests -p "test_items.py"`.

New uniques or items without a picture: run `python tools/build_art.py`.

The window frame and its statues are drawn by `python tools/build_frame.py` (needs gcc).

Changes to `main.py` and `app` work without rebuilding the exe. After changing `app/icon.ico` or `tools/launcher.c`, close the
overlay and run `python tools/build_exe.py` with MSYS2's UCRT64 Python and gcc. To take the runtime
from a newer, unpacked set of MSYS2 packages, run it with that folder's Python: `python tools/build_exe.py <its ucrt64 folder> <ucrt64 folder with gcc>`.

Stash slot positions and the idea of prices on the stash come from [poe2pricer](https://github.com/saxe78/poe2pricer) (MIT, licence in `app/licenses`).

## Making a new version

Push to `main`. GitHub runs the tests, packs the zip and publishes it as the next version (`.github/workflows/release.yml`).
Changes to only the readme or tests don't make one. The project folder itself never updates, so your work isn't overwritten.

Not affiliated with or endorsed by Grinding Gear Games. Item and tree pictures and names belong to them.
