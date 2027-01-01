"""Draws the window frame with its statues: app/frame/<percent>/<piece>.png. Run after changing the design.

The shapes are in frame.c, which needs gcc. It takes a minute or two.
"""
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from app import frame, icons  # noqa: E402

PIECES = (*frame.CORNERS, "top", "bottom", "left", "right")


def make(program, piece, scale):
    raw = subprocess.run([program, piece, str(scale / 100)], capture_output=True, check=True).stdout
    width, height = struct.unpack("ii", raw[:8])
    folder = APP / "app/frame" / str(scale)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{piece}.png").write_bytes(icons.encode(width, height, raw[8:]))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        program = str(Path(temp) / "frame.exe")
        subprocess.run(["gcc", "-O3", "-ffast-math", "-static", "-Wall", "-o", program, str(APP / "tools/frame.c")], check=True)
        jobs = [(piece, scale) for scale in sorted(frame.SCALES, reverse=True) for piece in PIECES]
        with ThreadPoolExecutor(6) as pool:
            print(len(list(pool.map(lambda job: make(program, *job), jobs))), "pictures")
