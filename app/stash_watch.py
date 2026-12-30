"""Recognises the open special stash tab in a picture of the game, and which of its slots hold something.

Every item in these tabs has a fixed slot, so the place says what it is and nothing has to be read. The idea, the slot
places and the limits marked "measured" come from the MIT licensed poe2pricer (licence in app/licenses). It knows a tab by
its background; that differs between players, so here a tab is known by the frames of its slots.
"""
from dataclasses import dataclass

from .stash_view import layouts

HEIGHT = 1440                               # the slot places are for a game this high; everything scales with the height
FOLDER = 47                                 # a tab inside a stash folder is this much lower (measured)
CONTROLLER = (298, 55)                      # the same tab with a controller, at 2560 x 1440 (measured)
ALONG = (-18, -9, 0, 9, 18)                 # where a slot's edge is looked at, from its middle
LINE, DARK = (-4, -3, -2), (1, 2, 3)        # inwards from the slot's box: the frame's bright line, the dark edge inside it
CONTRAST = 14                               # how much brighter the line is
SPREAD = 10                                 # how much the dark edge may vary: it is even, scenery isn't
FOUND, KEPT = .62, .4                       # share of slot frames that must be seen: to find a tab, and to keep it (tooltips)
RING, INSET = 6, 5                          # the item's ground shows in this ring inside the frame (measured)
GROUND = .05                                # share of the ring with an item's ground: at least this when filled (measured)
BRIGHT, DIMMEST = 130, 75                   # how bright an item is in a bright and in a dark game (measured)
COVERED = .4                                # ground darker than this share of the usual: a tooltip lies on it (measured)


@dataclass
class Shot:
    """Part of the game's picture: 4 bytes per pixel (blue, green, red, -). left, top: its place in the game window."""
    left: int
    top: int
    width: int
    height: int
    data: bytes
    game: tuple                             # size of the game window


@dataclass(frozen=True)
class Tab:
    ident: str
    page: int
    dx: int
    dy: int
    score: float = 0.0

    @property
    def same(self):
        return self.ident, self.page, self.dx, self.dy


@dataclass(frozen=True)
class Slot:
    name: str
    box: tuple                              # left, top, width, height in the game window
    filled: bool
    covered: bool


def _places(width, height):
    wider = width * HEIGHT / height - 2560
    return (0, 0), (0, FOLDER), (round(CONTROLLER[0] + (wider / 2 if wider >= 0 else 5)), CONTROLLER[1])


def region(width, height):
    """(left, top, width, height) of the game window in which every tab lies."""
    s = height / HEIGHT
    right = max(dx for dx, _dy in _places(width, height)) + 880
    return 0, int(200 * s), min(width, int(right * s)), min(height, int(1110 * s)) - int(200 * s)


def _pages():
    for tab in layouts():
        for number, page in enumerate(tab["pages"]):
            yield tab["id"], number, page


def _boxes(page, dx, dy):
    """[(name, middle x, middle y, width, height, only drawn when filled)] at 1440."""
    left, top = page["at"]
    return [(name, x + left + dx, y + top + dy, w, h, hidden) for x, y, w, h, name, hidden in page["slots"]]


class _Look:
    """Where to look in pictures of one size. Made once per size, because working out the places is the slow part."""

    def __init__(self, geometry):
        self.left, self.top, self.width, self.height, game = geometry
        self.game, self.scale, self.frames, self.insides = game, game[1] / HEIGHT, {}, {}
        self.pages = [(ident, number, page, dx, dy) for dx, dy in _places(*game) for ident, number, page in _pages()]

    def index(self, x, y):
        x, y = round(x * self.scale) - self.left, round(y * self.scale) - self.top
        return (y * self.width + x) * 4 if 0 <= x < self.width and 0 <= y < self.height else None

    def frame(self, box):
        """[(places on the bright line, places on the dark edge)] of the four sides, each at three depths."""
        _name, cx, cy, w, h, _hidden = box
        sides = []
        for side in range(4):
            def places(depth):
                if side < 2:
                    x = cx - w / 2 + depth if side == 0 else cx + w / 2 - depth
                    return [self.index(x, cy + k) for k in ALONG]
                y = cy - h / 2 + depth if side == 2 else cy + h / 2 - depth
                return [self.index(cx + k, y) for k in ALONG]
            line, dark = [places(d) for d in LINE], [places(d) for d in DARK]
            sides.append(None if any(None in p for p in line + dark) else (line, dark))
        return sides

    def spread(self, key, page):
        """The frames of a tab, in an order that jumps over the whole tab."""
        if key not in self.frames:
            boxes = [b for b in _boxes(page, *key[2:]) if not b[5]]
            self.frames[key] = [self.frame(b) for b in boxes[::3] + boxes[1::3] + boxes[2::3]]
        return self.frames[key]

    def score(self, data, key, page, enough):
        """Share of the slot frames that are here, 0 when fewer than `enough`."""
        frames = self.spread(key, page)
        allowed, missing = (1 - enough) * len(frames), 0
        for frame in frames:
            missing += not _framed(data, frame)
            if missing > allowed:
                return 0.0
        return 1 - missing / len(frames)

    def inside(self, key, page):
        """Per slot: (name, box in the game, frame, [ring places], [middle places], [three parts of the ring's lower side])"""
        if key not in self.insides:
            self.insides[key] = [self._inside(b) for b in _boxes(page, *key[2:])]
        return self.insides[key]

    def _inside(self, box):
        name, cx, cy, w, h, _hidden = box
        half_w, half_h, s = w / 2 - INSET, h / 2 - INSET, self.scale
        ring, middle, low = [], [], ([], [], [])
        for row in range(int(half_h) + 1):
            for column in range(int(half_w) + 1):
                x, y = 2 * column, 2 * row
                i = self.index(cx - half_w + x, cy - half_h + y)
                if i is None:
                    continue
                if min(x, y, 2 * half_w - x, 2 * half_h - y) < RING:
                    ring.append(i)
                    if 2 * half_h - y < RING:
                        low[min(2, int(3 * x / (2 * half_w)))].append(i)
                elif not (row % 2 or column % 2):
                    middle.append(i)
        return (name, (round((cx - w / 2) * s), round((cy - h / 2) * s), round(w * s), round(h * s)), self.frame(box),
                ring, middle, low)


def _framed(data, frame, sides=3):
    """At least three of the four sides of a slot's frame: a line that is brighter than the edge inside it all along."""
    seen = 0
    for number, side in enumerate(frame):
        if side:
            line, dark = side
            inner = [min(data[a + 1], data[b + 1], data[c + 1]) + CONTRAST for a, b, c in zip(*dark)]
            seen += any(sum(data[i + 1] >= least for i, least in zip(places, inner)) >= len(ALONG) - 1 for places in line) \
                and all(sum(data[i + 1] for i in places) < sum(inner) + SPREAD * len(ALONG) for places in dark[1:2])
        if seen + 3 - number < sides:
            return False
    return True


_looks = {}


def _look(shot):
    geometry = shot.left, shot.top, shot.width, shot.height, shot.game
    if geometry not in _looks:
        _looks.clear()                      # the game's window changed its size
        _looks[geometry] = _Look(geometry)
    return _looks[geometry]


def find(shot, last=None):
    """The open tab, or None. last: the tab found before, which may be partly covered by a tooltip now."""
    look, best = _look(shot), None
    for ident, number, page, dx, dy in look.pages:
        key = ident, number, dx, dy
        score = look.score(shot.data, key, page, KEPT if last and last.same == key else FOUND)
        if score and (best is None or (score, len(page["slots"])) > (best[0].score, best[1])):
            best = Tab(*key, score), len(page["slots"])
    return best and best[0]


def _ground(b, g, r):
    """The colour behind an item: blue, red when your character can't use it, green under the mouse (measured)."""
    return (b > r * 1.3 + 4 and b > g * 1.15 + 3) or (r > b * 1.3 + 4 and r > g * 1.3 + 4) or (g > b * 1.3 + 4 and g > r * 1.3 + 4)


def _middle(values):
    return sorted(values)[len(values) // 2] if values else 0


def read(shot, tab):
    """[Slot] of a found tab."""
    data, rows = shot.data, []
    page = next(p for i, n, p in _pages() if (i, n) == (tab.ident, tab.page))

    def brightest(places):
        return [max(data[i], data[i + 1], data[i + 2]) for i in places]
    for name, box, frame, ring, middle, low in _look(shot).inside(tab.same, page):
        ground = brightest(i for i in ring if _ground(data[i], data[i + 1], data[i + 2]))
        light = _middle(ground)
        peak = sorted(brightest(ring) + brightest(middle) * 2)
        # An empty slot shows a dim drawing of its item, sometimes on a coloured ground. How dim depends on the brightness
        # of the player's game, which the ground shows.
        filled = len(ground) >= GROUND * len(ring) > 0 and peak[-len(peak) // 20] >= max(DIMMEST, min(BRIGHT, light * 2.4))
        rows.append((name, box, frame, filled, light, low))
    usual = _middle([light for _n, _b, _f, filled, light, _l in rows if filled])
    slots = []
    for name, box, frame, filled, light, low in rows:
        covered = filled and (light < usual * .7 or not _framed(data, frame, 1) or any(p and _middle(brightest(p)) < usual * COVERED for p in low))
        slots.append(Slot(name, box, filled, covered))
    return slots
