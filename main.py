"""Path of Ba'al, a PoE2 overlay: price checker and campaign guide. `python main.py [--demo]`."""
import argparse
import sys
import traceback
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def main():
    parser = argparse.ArgumentParser(description="Path of Ba'al")
    parser.add_argument("--demo", action="store_true", help="run without the game and without global hotkeys")
    args = parser.parse_args()

    from app import update, winapi
    from app.config import Config
    from app.tray import Tray
    from app.ui import App

    instance = None
    if not args.demo:
        instance = winapi.SingleInstance()
        if not instance.is_first:
            return  # the running copy was told to show itself
    update.tidy()
    winapi.set_dpi_aware()  # must happen before Tk starts
    # Kept for the life of the process: Tcl aborts if a worker thread is the one to free the window.
    global _app
    _app = App(Config(), demo=args.demo, instance=instance, tray=Tray)
    _app.run()
    if _app.restart:
        if instance:
            instance.close()  # or the new copy would think this one is still running
        update.restart()


if __name__ == "__main__":
    if sys.stderr is None:  # started without a console
        DATA.mkdir(exist_ok=True)
        sys.stderr = open(DATA / "error.log", "w", encoding="utf-8", buffering=1)
    try:
        main()
    except Exception as exc:
        traceback.print_exc()
        from app.winapi import message_box
        message_box(f"Path of Ba'al could not start.\n\n{type(exc).__name__}: {exc}")
        sys.exit(1)
