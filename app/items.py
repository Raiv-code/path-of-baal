"""Reads the text PoE2 puts on the clipboard for an item, and matches its mods to trade stat ids."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SEPARATOR = re.compile(r"^-{4,}$")
NUMBER = re.compile(r"(?<![\w.])[+-]?\d+(?:\.\d+)?|(?<=[-–])\d+(?:\.\d+)?")
MARKUP = re.compile(r"\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]")
ROLL_RANGE = re.compile(r"(\d)\(-?\d+(?:\.\d+)?\s*[-–]\s*-?\d+(?:\.\d+)?\)")
FIXED_ROLL = re.compile(r"(\d)\(-?\d+(?:\.\d+)?\)")
TAGS = ("implicit", "rune", "enchant", "fractured", "desecrated", "crafted", "augmented", "mutated")
TAG_END = re.compile(r"\s*\((%s)\)$" % "|".join(TAGS), re.I)
ADVANCED = re.compile(r"^\{\s*(.*?)\s*\}$")
STAT_SUFFIX = re.compile(r"\s*\((Local|Jewellery|Armour|Weapons|Jewel|Charm|Global|Gold Piles|Tablets)\)$")
STATUS = {"corrupted": "corrupted", "twice corrupted": "corrupted", "mirrored": "mirrored",
          "unidentified": "unidentified", "sanctified": "sanctified", "fractured item": "fractured",
          "desecrated item": "desecrated", "split": "split"}
COUNTED = re.compile(r"\b(?:an?|1) (?=(?:additional|extra)\b)|(?<=\bcontain )1 ", re.I)
OPPOSITE = {"increased": "reduced", "reduced": "increased", "more": "less", "less": "more"}

CATEGORIES = {
    "bows": "weapon.bow", "crossbows": "weapon.crossbow", "wands": "weapon.wand",
    "sceptres": "weapon.sceptre", "staves": "weapon.staff", "quarterstaves": "weapon.warstaff",
    "spears": "weapon.spear", "flails": "weapon.flail", "claws": "weapon.claw",
    "daggers": "weapon.dagger", "talismans": "weapon.talisman", "traps": "weapon.trap",
    "one hand swords": "weapon.onesword", "one hand axes": "weapon.oneaxe",
    "one hand maces": "weapon.onemace", "two hand swords": "weapon.twosword",
    "two hand axes": "weapon.twoaxe", "two hand maces": "weapon.twomace",
    "fishing rods": "weapon.rod", "helmets": "armour.helmet", "body armours": "armour.chest",
    "gloves": "armour.gloves", "boots": "armour.boots", "quivers": "armour.quiver",
    "shields": "armour.shield", "bucklers": "armour.buckler", "foci": "armour.focus",
    "amulets": "accessory.amulet", "belts": "accessory.belt", "rings": "accessory.ring",
    "jewels": "jewel", "life flasks": "flask.life", "mana flasks": "flask.mana",
    "charms": "flask.charm", "waystones": "map.waystone", "tablet": "map.tablet",
    "tablets": "map.tablet", "relics": "sanctum.relic", "skill gems": "gem.activegem",
    "support gems": "gem.supportgem", "meta gems": "gem.metagem",
}


@dataclass
class Mod:
    text: str
    kind: str = "explicit"
    stat_ids: list = field(default_factory=list)  # several when trade uses one text for several stats
    value: float | None = None   # as printed on the item; "Adds 8 to 12" is the average, as trade does
    inverted: bool = False       # printed "reduced", trade only knows "increased" (or the reverse)

    @property
    def searchable(self):
        return bool(self.stat_ids)

    @property
    def uses_left(self):
        """A tablet's "10 uses remaining"."""
        return self.kind == "implicit" and self.text.endswith(("use remaining", "uses remaining"))

    def default_min(self):
        if self.value is None:
            return None
        if self.uses_left or float(self.value).is_integer() and abs(self.value) <= 5:
            return int(self.value)      # one less of a small count is a much cheaper item
        wanted = self.value * (0.9 if self.value >= 0 else 1.1)
        return int(wanted) if float(self.value).is_integer() else round(wanted, 1)


@dataclass
class Item:
    item_class: str = ""
    rarity: str = ""
    name: str = ""
    base: str = ""
    base_known: bool = False
    item_level: int | None = None
    quality: int | None = None
    stack: int | None = None
    gem_level: int | None = None
    sockets: int = 0
    tier: int | None = None
    identified: bool = True
    corrupted: bool = False
    flags: list = field(default_factory=list)
    properties: list = field(default_factory=list)
    mods: list = field(default_factory=list)
    notes: list = field(default_factory=list)  # text that is not a mod, still shown to the user

    @property
    def category(self):
        return CATEGORIES.get(self.item_class.lower())

    @property
    def kind(self):
        cls = self.item_class.lower()
        if self.rarity == "Gem" or cls.endswith("skill gems") and not cls.startswith("uncut"):
            return "gem"
        if self.category == "map.waystone":
            return "waystone"
        if self.rarity == "Currency" or cls in ("stackable currency", "socketable", "augment", "omen"):
            return "currency"
        return "gear"


def clean(text):
    """Drops [Tag|Shown] markup and advanced-description roll ranges."""
    text = MARKUP.sub(r"\1", text.replace("\u2212", "-"))
    text = re.sub(r"\s+[—–-]+\s*Unscalable Value$", "", text)
    return FIXED_ROLL.sub(r"\1", ROLL_RANGE.sub(r"\1", text)).strip()


def _key(text):
    text = re.sub(r"[+-](?=#)", "", text)
    text = NUMBER.sub("#", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _loose(text):
    """Trade lists some mods for one only ("an additional Rare Monster") while the item says "2 additional Rare Monsters"."""
    text = COUNTED.sub("# ", text)
    words = _key(text).split()
    return " ".join(re.sub(r"(?<=x|h)es$|(?<=[a-z]{2})s$", "", word) for word in words)


def class_group(item_class):
    category = CATEGORIES.get(item_class.lower(), "")
    if category in ("armour.quiver", "flask.charm"):
        return {"armour.quiver": "quiver", "flask.charm": "charm"}[category]
    if category == "map.tablet":
        return "tablet"
    return category.split(".")[0]


def _suffix_fits(suffix, text, item_class):
    group = class_group(item_class)
    if suffix == "Local":
        if re.search(r"attack speed|accuracy|damage|critical", text, re.I):
            return group == "weapon"
        if re.search(r"block", text, re.I):
            return CATEGORIES.get(item_class.lower()) in ("armour.shield", "armour.buckler")
        return group == "armour"
    return {"Jewellery": "accessory", "Armour": "armour", "Weapons": "weapon", "Jewel": "jewel",
            "Charm": "charm", "Tablets": "tablet"}.get(suffix) == group


class StatIndex:
    """Looks up trade stat ids from the wording printed on an item."""

    def __init__(self, stats_result):
        self.groups, self.loose = {}, {}
        for group in stats_result:
            table = self.groups.setdefault(group["id"], {})
            loose = self.loose.setdefault(group["id"], {})
            for entry in group["entries"]:
                match = STAT_SUFFIX.search(entry["text"])
                suffix = match.group(1) if match else ""
                bare = clean(STAT_SUFFIX.sub("", entry["text"]))
                table.setdefault(_key(bare), []).append((entry["id"], bare, suffix))
                counted = COUNTED.sub("# ", bare)
                loose.setdefault(_loose(bare), []).append((entry["id"], counted, suffix))

    @staticmethod
    def _values(template, text):
        """Numbers of `text` standing where `template` has '#'; None if a fixed number differs."""
        slots = re.findall(r"#|(?<![\w.])[+-]?\d+(?:\.\d+)?|(?<=[-–])\d+(?:\.\d+)?", template)
        numbers = NUMBER.findall(text)
        if len(slots) != len(numbers):
            return None
        values = []
        for slot, number in zip(slots, numbers):
            if slot == "#":
                values.append(float(number))
            elif float(slot) != float(number):
                return None
        return values

    def _lookup(self, text, kind, item_class, loose=False):
        fitting, plain, other = {}, {}, {}
        table, key = (self.loose, _loose(text)) if loose else (self.groups, _key(text))
        for stat_id, template, suffix in table.get(kind, {}).get(key, []):
            values = self._values(template, text)
            if values is None:
                continue
            bucket = plain if not suffix else fitting if _suffix_fits(suffix, template, item_class) else other
            bucket[stat_id] = values
        # An entry with fewer '#' names this exact wording (for example a fixed "2 additional").
        found = fitting or plain or other
        if not found:
            return [], None
        fewest = min(len(v) for v in found.values())
        ids = [i for i, v in found.items() if len(v) == fewest]
        values = found[ids[0]]
        return ids, (sum(values) / len(values) if values else None)

    def match(self, text, kind, item_class=""):
        text = clean(text)
        kinds = ([kind] + (["sanctum"] if item_class.lower() == "relics" and kind == "explicit" else []))[::-1]    # relics have a list of their own
        for loose in (False, True):
            for group in kinds:
                ids, value = self._lookup(text, group, item_class, loose)
                if ids:
                    return Mod(text, kind, ids, value)
            for word, opposite in OPPOSITE.items():
                swapped, count = re.subn(r"\b%s\b" % word, opposite, text, count=1)
                for group in kinds if count else ():
                    ids, value = self._lookup(swapped, group, item_class, loose)
                    if ids and value is not None:
                        return Mod(text, kind, ids, value, inverted=True)
        return Mod(text, kind)


class ItemError(ValueError):
    pass


def _find_base(line, bases):
    """Longest known base type standing as whole words in a normal/magic item's name."""
    best = ""
    for base in bases:
        if len(base) > len(best) and base in line:
            if re.search(r"(?<!\w)%s(?!\w)" % re.escape(base), line):
                best = base
    return best


def _number(text):
    match = re.search(r"\d[\d,.\u00a0 ]*", text)
    digits = re.sub(r"\D", "", match.group(0).split(".")[0]) if match else ""
    return int(digits) if digits else None


def _mods_from(lines, index, item_class, default_kind):
    mods, position, kind = [], 0, default_kind
    entries = []
    in_reminder = False
    for line in lines:
        header = ADVANCED.match(line)
        if header:
            words = re.sub(r'"[^"]*"', "", header.group(1)).lower()     # the mod's own name can hold "Runes"
            kind = next((t for t in TAGS if t in words), default_kind)
            continue
        if in_reminder or (line.startswith("(") and not TAG_END.match(line)):
            in_reminder = not line.endswith(")")
            continue  # rules reminder printed under a mod, not a mod
        tag = TAG_END.search(line)
        line_kind = kind
        while tag:
            if tag.group(1).lower() not in ("augmented", "mutated"):
                line_kind = tag.group(1).lower()
            line = line[:tag.start()]
            tag = TAG_END.search(line)
        if line.startswith("Grants Skill:"):
            line_kind = "skill"
        entries.append((line, line_kind if line_kind not in ("augmented", "mutated") else "explicit"))
    while position < len(entries):
        for size in (3, 2, 1):  # some stats are printed over several lines
            part = entries[position:position + size]
            if len(part) < size:
                continue
            # Only the last line of a wrapped mod carries the tag.
            mod = index.match("\n".join(t for t, _ in part), part[-1][1], item_class)
            if mod.searchable or size == 1:
                mods.append(mod)
                position += size
                break
    return mods


def parse(text, index, bases):
    """Clipboard text -> Item. Raises ItemError when it is not a PoE2 item in English."""
    lines = [line.strip() for line in text.replace("\r", "").split("\n")]
    sections = [[]]
    for line in lines:
        if SEPARATOR.match(line):
            sections.append([])
        elif line:
            sections[-1].append(line)
    sections = [s for s in sections if s]
    if not sections or not any(line.startswith("Rarity:") for line in sections[0]):
        raise ItemError("That isn't a PoE2 item. Hover an item in game and press the price hotkey. "
                        "Only the English game client is supported.")

    item, title = Item(), []
    for line in sections[0]:
        if line.startswith("Item Class:"):
            item.item_class = line.split(":", 1)[1].strip()
        elif line.startswith("Rarity:"):
            item.rarity = line.split(":", 1)[1].strip()
        elif not line.startswith("You cannot use this item"):
            title.append(clean(line))
    if not title:
        raise ItemError("The item text has no name in it. Try copying the item again.")

    for section in sections[1:]:
        for line in section:
            status = STATUS.get(line.lower())
            if status and status not in item.flags:
                item.flags.append(status)
    item.identified = "unidentified" not in item.flags
    item.corrupted = "corrupted" in item.flags

    last = re.sub(r"^Superior ", "", title[-1])
    item.base = last if last in bases else _find_base(last, bases) or last
    item.base_known = item.base in bases
    item.name = title[0] if len(title) > 1 else last

    level_at = next((i for i, s in enumerate(sections) if any(l.startswith("Item Level:") for l in s)), None)
    explicit_done = item.rarity in ("Normal", "Currency", "Gem") or not item.identified
    for number, section in enumerate(sections[1:], 1):
        body = [l for l in section if l.lower() not in STATUS]
        if not body:
            continue
        if body[0].startswith("Note:"):
            item.notes += body
            continue
        if any(l.startswith("Item Level:") for l in body):
            item.item_level = _number(next(l for l in body if l.startswith("Item Level:")))
            continue
        if body[0].startswith(("Requirements:", "Requires")):
            item.properties.append(" ".join(clean(l) for l in body))
            continue
        if body[0].startswith("Sockets:"):
            item.sockets = len(body[0].split(":", 1)[1].split())
            item.properties += body
            continue
        tagged = any(TAG_END.search(l) and not l.endswith("(augmented)") for l in body)
        skill = body[0].startswith("Grants Skill:")
        headed = any(ADVANCED.match(l) for l in body)
        after_level = level_at is not None and number > level_at
        if after_level and (tagged or skill or headed):
            mods = _mods_from(body, index, item.item_class, "explicit")
            item.mods += mods
            explicit_done = explicit_done or any(
                m.kind in ("explicit", "fractured", "desecrated", "crafted") for m in mods)
        elif after_level and not explicit_done:
            item.mods += _mods_from(body, index, item.item_class, "explicit")
            explicit_done = True
        elif not after_level and number <= 2 and item.kind != "currency" or \
                body[0].startswith(("Stack Size:", "Level:", "Quality:")):
            for line in body:
                _property(item, clean(line))
        else:
            item.notes += [clean(l) for l in body]

    # Trade names some stackables by level, e.g. "Uncut Skill Gem (Level 19)".
    levelled = "%s (Level %s)" % (item.base, item.gem_level)
    if levelled in bases:
        item.base, item.base_known = levelled, True
    tier = re.search(r"\(Tier (\d+)\)", item.base)
    if tier:
        item.tier = int(tier.group(1))
    return item


def _property(item, line):
    item.properties.append(line)
    label, _, value = line.partition(":")
    if not value:
        return
    if label == "Quality":
        item.quality = _number(value)
    elif label == "Stack Size":
        item.stack = _number(value.split("/")[0])
    elif label == "Level":
        item.gem_level = _number(value)
    elif label == "Waystone Tier":
        item.tier = _number(value)
