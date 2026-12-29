"""The scanned stash: what was added, how many, and how it is grouped. Saved per league."""
from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path

from . import items

GROUPS = ("Currency", "Relics", "Uniques", "Abyss", "Breach", "Delirium", "Ritual", "Expedition", "Essences",
          "Runes", "Fragments", "Waystones/Tablets", "Gems", "Gear", "Other")
FIELDS = {"id": int, "name": str, "base": str, "rarity": str, "class": str, "group": str, "count": int,
          "stack": int, "stackable": bool, "identified": bool, "corrupted": bool, "special": str, "text": str}
MAX_COUNT = 10_000_000


def _load_groups():
    """Item name -> group, generated from the trade site's own category list."""
    data = json.loads((Path(__file__).with_name("stash_groups.json")).read_text("utf-8"))
    return {name: group for group, names in data.items() for name in names}


KNOWN = _load_groups()
_INDEX = items.StatIndex([])


def group_of(name, item):
    category = item.category or ""
    if category == "sanctum.relic":
        return "Relics"
    if item.rarity == "Unique":
        return "Uniques"
    if name in KNOWN:
        return KNOWN[name]
    if category in ("map.waystone", "map.tablet"):
        return "Waystones/Tablets"
    if item.kind == "gem":
        return "Gems"
    if category.split(".")[0] in ("weapon", "armour", "accessory", "jewel", "flask"):
        return "Gear"
    return "Other"


def read_item(text):
    """Copied text -> entry dict, or None when it is not an item."""
    if not text or not text.lstrip().startswith(("Item Class:", "Rarity:")):
        return None
    try:
        item = items.parse(text, _INDEX, KNOWN)
    except items.ItemError:
        return None
    head = [l.strip() for l in text.replace("\r", "").split("\n--------")[0].split("\n") if l.strip()]
    title = [items.clean(l) for l in head
             if not l.startswith(("Item Class:", "Rarity:", "You cannot use this item"))]
    base = title[-1].removeprefix("Superior ")
    name = title[0] if len(title) > 1 else base
    # The game prints "Uncut Skill Gem", the trade and price sites "Uncut Skill Gem (Level 19)".
    if item.base.startswith(name + " (Level "):
        name = item.base
    if item.category == "map.waystone" and item.tier and name not in KNOWN and item.rarity == "Normal":
        name = "Waystone (Tier %d)" % item.tier
    stackable = item.stack is not None
    count = max(1, item.stack or 1)
    return {"name": name, "base": base, "rarity": item.rarity, "class": item.item_class,
            "group": group_of(name, item), "count": count, "stack": count, "stackable": stackable,
            "identified": item.identified, "corrupted": item.corrupted,
            "special": ", ".join(f for f in item.flags if f in ("mirrored", "sanctified")),
            "text": text.strip()}


class StashStore:
    def __init__(self, path, league):
        self.path, self.league = Path(path), league
        self.entries = {}
        self.moved_aside = False
        self._all = self._load()
        for entry in self._all.get(league) or []:
            if self._valid(entry):
                self.entries[entry["id"]] = entry
        self._undo = []
        self._last_text = None

    @staticmethod
    def _valid(entry):
        return isinstance(entry, dict) and all(type(entry.get(k)) is t for k, t in FIELDS.items()) \
            and entry["count"] > 0 and entry["group"] in GROUPS

    def _load(self):
        try:
            data = json.loads(self.path.read_text("utf-8"))
            leagues = data["leagues"]
            if isinstance(leagues, dict):
                return leagues
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:  # keep the unreadable file instead of overwriting it
            os.replace(self.path, self.path.with_suffix(".corrupt.json"))
            self.moved_aside = True
        except OSError:
            pass
        return {}

    def save(self):
        self._all[self.league] = list(self.entries.values())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "leagues": self._all}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, self.path)
                return
            except PermissionError:  # briefly held by a virus scanner
                if attempt == 4:
                    raise
                time.sleep(0.02)

    # ------------------------------------------------------------ changes, each one undoable

    def _remember(self, *ids):
        self._undo.append({i: copy.deepcopy(self.entries.get(i)) for i in ids})
        del self._undo[:-200]

    def _match(self, new):
        for entry in self.entries.values():
            if entry.get("tab"):  # read from a picture; that count is replaced as a whole
                continue
            if new["stackable"] and entry["stackable"]:
                if (entry["name"], entry["class"]) == (new["name"], new["class"]):
                    return entry
            elif entry["text"] == new["text"]:
                return entry
        return None

    def add(self, new):
        """-> (what happened, entry). "added", "merged" (more of a stackable), or "again": the very same
        item was copied before, so it is not counted until the user says so."""
        entry = self._match(new)
        repeated = self._last_text == new["text"]
        self._last_text = new["text"]
        if entry and (repeated or not new["stackable"]):
            return "again", entry
        if entry:
            self._remember(entry["id"])
            entry["count"] = min(MAX_COUNT, entry["count"] + new["count"])
            entry["text"], entry["stack"] = new["text"], new["count"]
            self.save()
            return "merged", entry
        entry = dict(new, id=max(self.entries, default=0) + 1)
        self._remember(entry["id"])
        self.entries[entry["id"]] = entry
        self.save()
        return "added", entry

    def tab_counts(self, tab):
        """{name: count} of the last scan of this stash tab."""
        return {e["name"]: e["count"] for e in self.entries.values() if e.get("tab") == tab}

    def by_hand(self, names):
        """Ids of stackable items with these names that were added with Ctrl+C."""
        names = set(names)
        return [i for i, e in self.entries.items() if e["stackable"] and not e.get("tab") and e["name"] in names]

    def replace_tab(self, tab, rows, drop=()):
        """Swap everything the last scan of this tab found for rows [(name, count)]. One undo step."""
        old = {e["name"]: e for e in self.entries.values() if e.get("tab") == tab}
        gone = {e["id"] for e in old.values()} | set(drop)
        first = max(self.entries, default=0) + 1
        fresh = []
        for name, count in rows:
            if count <= 0:
                continue
            count = min(MAX_COUNT, int(count))
            entry = {"id": first + len(fresh), "name": name, "base": name, "rarity": "Currency", "class": "",
                     "group": KNOWN.get(name, "Other"), "count": count, "stack": count, "stackable": True,
                     "identified": True, "corrupted": False, "special": "", "text": "", "tab": tab}
            if name in old and "manual" in old[name]:  # the user's own price survives a rescan
                entry["manual"] = old[name]["manual"]
            fresh.append(entry)
        self._remember(*gone, *(e["id"] for e in fresh))
        for ident in gone:
            self.entries.pop(ident, None)
        self.entries.update((e["id"], e) for e in fresh)
        self._last_text = None
        self.save()
        return len(fresh)

    def add_more(self, ident, amount):
        self.set_count(ident, self.entries[ident]["count"] + amount)

    def set_count(self, ident, count):
        self._remember(ident)
        self.entries[ident]["count"] = max(1, min(MAX_COUNT, int(count)))
        self.save()

    def set_value(self, ident, amount, currency="divine"):
        """Own price per item; amount None goes back to the looked-up price."""
        self._remember(ident)
        if amount is None:
            self.entries[ident].pop("manual", None)
        else:
            self.entries[ident]["manual"] = [amount, currency]
        self.save()

    def delete(self, ident):
        self._remember(ident)
        del self.entries[ident]
        self._last_text = None
        self.save()

    def clear(self):
        self._remember(*self.entries)
        self.entries = {}
        self._last_text = None
        self.save()

    @property
    def can_undo(self):
        return bool(self._undo)

    def undo(self):
        if not self._undo:
            return False
        for ident, entry in self._undo.pop().items():
            if entry is None:
                self.entries.pop(ident, None)
            else:
                self.entries[ident] = entry
        self._last_text = None
        self.save()
        return True


def price_of(entry, book):
    """(Quote or None, reason it has none). A value typed by the user wins."""
    from .ninja import Quote
    manual = entry.get("manual")
    if isinstance(manual, list) and len(manual) == 2 and isinstance(manual[0], (int, float)):
        amount, currency = manual
        if currency == "divine":
            return Quote(amount, amount, True, "Your own value.", True), ""
        if book.exalted_rate:
            value = amount / book.exalted_rate
            return Quote(value, value, True, "Your own value.", True), ""
        return None, "waiting for the exalted rate"
    return book.quote(entry)


def summarise(entries, book):
    """Totals in divine: {"low", "high", "unpriced", "uncertain", "groups": {group: {..., "rows"}}}."""
    result = {"low": 0.0, "high": 0.0, "unpriced": 0, "uncertain": 0, "groups": {}}
    for entry in entries:
        quote, reason = price_of(entry, book)
        group = result["groups"].setdefault(
            entry["group"], {"low": 0.0, "high": 0.0, "unpriced": 0, "uncertain": 0, "rows": []})
        group["rows"].append((entry, quote, reason))
        for total in (result, group):
            if quote is None:
                total["unpriced"] += 1
            else:
                total["low"] += quote.low * entry["count"]
                total["high"] += quote.high * entry["count"]
                total["uncertain"] += not quote.confident
    for group in result["groups"].values():
        group["rows"].sort(key=lambda r: (r[1] is None, -(r[1].high * r[0]["count"]) if r[1] else 0, r[0]["name"]))
    result["groups"] = {g: result["groups"][g] for g in GROUPS if g in result["groups"]}
    return result
