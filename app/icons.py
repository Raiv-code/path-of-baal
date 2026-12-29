"""Item pictures, downloaded once each and shrunk to text size.

Currency comes from the game's own image server, uniques and base items from the RePoE game data export.

get() answers at once with an empty picture of the right size and fills it in when the download arrives,
so nothing has to be redrawn. Every picture is kept until the app closes: Tk may only free them on its own thread.
"""
import functools
import hashlib
import json
import os
import queue
import struct
import threading
import time
import tkinter as tk
import traceback
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

HOST = "https://web.poecdn.com"
ART = "https://repoe-fork.github.io/poe2/Art/2DItems/%s.png"
WORKERS = 4
RETRY_AFTER = 300
MAX_BYTES = 2_000_000
FAINT = 0.28
UNITS = {"div": "Divine Orb", "ex": "Exalted Orb"}
SIGNATURE = b"\x89PNG\r\n\x1a\n"


@functools.cache
def catalogue():
    """{"names": {item name: image path}, "ids": {trade site id: item name}}"""
    return json.loads(Path(__file__).with_name("icon_paths.json").read_text("utf-8"))


@functools.cache
def art():
    """{"uniques": {name: picture}, "bases": {name: picture}}, made by tools/build_art.py"""
    return json.loads(Path(__file__).with_name("icon_art.json").read_text("utf-8"))


@functools.lru_cache(4096)
def item_picture(name, base="", rarity=""):
    """Address of an item's picture, or None. Magic names hold their base: 'Tough Waystone (Tier 15)'."""
    known, drawn = catalogue()["names"], art()
    if rarity == "Unique" and name in drawn["uniques"]:
        return ART % urllib.parse.quote(drawn["uniques"][name])
    for text in (name, base):
        if text in known:
            return HOST + known[text]
    for text in (base, name):
        if text in drawn["bases"]:
            return ART % urllib.parse.quote(drawn["bases"][text])
    padded = f" {base or name} "
    inside = max((b for b in drawn["bases"] if f" {b} " in padded), key=len, default=None)
    return ART % urllib.parse.quote(drawn["bases"][inside]) if inside else None


def currency_name(text):
    """'div', 'divine' or 'Divine Orb' -> 'Divine Orb'; None when there is no picture for it."""
    known = catalogue()
    name = UNITS.get(text) or known["ids"].get(text, text)
    return name if name in known["names"] else None


def unit_of(amount):
    """The currency at the end of an amount: '1.2 to 3 div' -> 'Divine Orb'."""
    words = str(amount).replace("?", "").split()
    return currency_name(words[-1]) if words else None


# ---------------------------------------------------------------- PNG, so pictures can be shrunk smoothly

def decode(png):
    """8-bit PNG -> (width, height, RGBA bytes). ValueError for anything else."""
    if png[:8] != SIGNATURE:
        raise ValueError("not a PNG")
    at, data, palette, clear, head = 8, b"", b"", b"", None
    while at + 8 <= len(png):
        size, kind = struct.unpack(">I4s", png[at:at + 8])
        body = png[at + 8:at + 8 + size]
        at += size + 12
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            clear = body
        elif kind == b"IDAT":
            data += body
    if not head or head[2] != 8 or head[6] or head[3] not in (2, 3, 6) or not 0 < head[0] * head[1] <= 1 << 20:
        raise ValueError("unsupported PNG")
    width, height, step = head[0], head[1], {2: 3, 3: 1, 6: 4}[head[3]]
    line, raw = width * step, zlib.decompress(data)
    if len(raw) != (line + 1) * height:
        raise ValueError("damaged PNG")
    before, rows = bytearray(line), []
    for y in range(height):
        method, row = raw[y * (line + 1)], bytearray(raw[y * (line + 1) + 1:(y + 1) * (line + 1)])
        for i in range(line):
            left, up = row[i - step] if i >= step else 0, before[i]
            if method == 1:
                add = left
            elif method == 2:
                add = up
            elif method == 3:
                add = (left + up) // 2
            elif method == 4:
                corner = before[i - step] if i >= step else 0
                a, b, c = abs(up - corner), abs(left - corner), abs(left + up - 2 * corner)
                add = left if a <= b and a <= c else up if b <= c else corner
            else:
                break
            row[i] = (row[i] + add) & 255
        rows.append(row)
        before = row
    flat = b"".join(rows)
    if head[3] == 6:
        return width, height, flat
    if head[3] == 2:
        return width, height, b"".join(flat[i:i + 3] + b"\xff" for i in range(0, len(flat), 3))
    colours = [palette[i * 3:i * 3 + 3] + (clear[i:i + 1] or b"\xff") for i in range(len(palette) // 3)]
    return width, height, b"".join(colours[i] for i in flat)


def encode(width, height, rgba):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\0" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    return SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def _spans(old, new):
    """For each new pixel, the old pixels it covers and by how much."""
    ratio = old / new
    for i in range(new):
        start, end = i * ratio, min(old, (i + 1) * ratio)
        yield [(j, min(end, j + 1) - max(start, j)) for j in range(int(start), min(old, int(end - 1e-9) + 1))]


def shrink(png, size, strength=1.0):
    """The picture as a size x size PNG, centred and in proportion. Never enlarged. strength: 1 solid, 0 invisible."""
    width, height, rgba = decode(png)
    scale = min(1, size / max(width, height))
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    columns, out = list(_spans(width, w)), bytearray(size * size * 4)
    left, top = (size - w) // 2, (size - h) // 2
    for y, rows in enumerate(_spans(height, h)):
        for x, cols in enumerate(columns):
            r = g = b = a = area = 0.0
            for j, tall in rows:
                for i, wide in cols:
                    at, part = (j * width + i) * 4, tall * wide
                    alpha = rgba[at + 3] * part
                    r, g, b = r + rgba[at] * alpha, g + rgba[at + 1] * alpha, b + rgba[at + 2] * alpha
                    a, area = a + alpha, area + part
            if a:
                at = ((top + y) * size + left + x) * 4
                out[at:at + 4] = bytes(min(255, round(v)) for v in (r / a, g / a, b / a, a / area * strength))
    return encode(size, size, bytes(out))


# ---------------------------------------------------------------- loading

def download(url):
    from . import trade
    request = urllib.request.Request(url, headers={"User-Agent": trade.USER_AGENT})
    with urllib.request.urlopen(request, timeout=20, context=_context()) as reply:
        return reply.read(MAX_BYTES + 1)


@functools.cache
def _context():
    from . import trade
    return trade.ssl_context()


class Icons:
    """Use from the Tk thread only."""

    def __init__(self, root, post, cache_dir, fetch=download):
        self.root, self.post, self.folder, self.fetch = root, post, Path(cache_dir) / "icons", fetch
        self.size = max(16, int(root.tk.call("font", "metrics", ("Segoe UI", 10), "-linespace")) + 1)
        self._pictures, self._retry = {}, {}
        self._jobs, self._threads, self._closed = queue.SimpleQueue(), [], False

    def get(self, name, size=None):
        """PhotoImage for a currency-type item, or None when there is no picture under that name."""
        name = currency_name(name) if name else None
        return self._picture(HOST + catalogue()["names"][name], size) if name else None

    def item(self, name, base="", rarity="", size=None, faint=False):
        """PhotoImage for any item, or None. faint: the shadow of it that an empty stash slot shows."""
        return self._picture(item_picture(name or "", base or "", rarity or ""), size, faint)

    def _picture(self, url, size, faint=False):
        if not url or self._closed:
            return None
        key = (url, size or self.size, faint)
        picture = self._pictures.get(key)
        if picture is None:
            picture = self._pictures[key] = tk.PhotoImage(master=self.root, width=key[1], height=key[1])
            self._ask(key)
        elif time.monotonic() > self._retry.get(key, float("inf")):
            self._ask(key)
        return picture

    def unit(self, amount, size=None):
        """Picture of the currency an amount is in, such as '10 div'."""
        return self.get(unit_of(amount), size)

    def _ask(self, key):
        self._retry.pop(key, None)
        self._jobs.put(key)
        if len(self._threads) < WORKERS:
            thread = threading.Thread(target=self._work, daemon=True, name="icons")
            self._threads.append(thread)
            thread.start()

    def _work(self):
        while True:
            key = self._jobs.get()
            if key is None or self._closed:
                return
            png = None
            try:
                png = self._small(*key)
            except (OSError, ValueError, zlib.error):
                pass  # offline, or not a picture: the space stays empty and is tried again later
            except Exception:
                traceback.print_exc()
            self.post(lambda key=key, png=png: self._ready(key, png))

    def _small(self, url, size, faint):
        """Shrinking takes far longer than reading a file, and a stash tab shows up to 80 pictures: keep the result."""
        file = self._file(url, "-%d%s" % (size, "f" if faint else ""))
        try:
            png = file.read_bytes()
            if decode(png)[:2] == (size, size):
                return png
        except (OSError, ValueError, zlib.error):
            pass
        png = shrink(self._load(url), size, FAINT if faint else 1)
        self._keep(file, png)
        return png

    def _file(self, url, ending=""):
        path = url.removeprefix(HOST)      # names the file, as in earlier versions
        return self.folder / (hashlib.sha256(path.encode()).hexdigest()[:24] + ending + ".png")

    def _keep(self, file, data):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = file.with_suffix(".%d.tmp" % threading.get_ident())
            part.write_bytes(data)
            os.replace(part, file)
        except OSError:
            pass  # shown from memory this time

    def _load(self, url):
        file = self._file(url)
        try:
            data = file.read_bytes()
            decode(data)
            return data
        except (OSError, ValueError, zlib.error):
            pass
        data = self.fetch(url)
        if len(data) > MAX_BYTES:
            raise ValueError("too large")
        decode(data)
        self._keep(file, data)
        return data

    def _ready(self, key, png):
        if self._closed:
            return
        if png is None:
            self._retry[key] = time.monotonic() + RETRY_AFTER
        else:
            self._pictures[key].configure(data=png, format="png")

    def close(self):
        self._closed = True
        # A download still running may outlive the window, and must not be the last to hold anything of Tk's.
        self._pictures, self.root, self.post = {}, None, lambda fn: None
        for _ in self._threads:
            self._jobs.put(None)


class NoIcons:
    """Stands in where a panel runs without the app window."""
    size = 16

    def get(self, name, size=None):
        return None

    unit = get

    def item(self, name, base="", rarity="", size=None, faint=False):
        return None


def of(ctx):
    found = getattr(ctx, "icons", None)
    return found if isinstance(found, Icons) else NoIcons()
