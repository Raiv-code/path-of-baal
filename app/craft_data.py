"""Game data for the Craft tab: which mods each base can roll, and what crafting currency says it does.

Source: the community repoe-fork export of the game files. It is reduced to one small cache file.
In that export every spawn weight is 0 or 1, so it tells what CAN roll but never how likely it is.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

from . import items

URL = "https://repoe-fork.github.io/poe2/%s.json"
FILES = ("mods", "base_items", "mods_by_base")
AGENT = "poe2-overlay/0.1"
MAX_AGE = 24 * 3600
VERSION = 2
KINDS = ("prefix", "suffix")
CLASSES = tuple(sorted(name.title() for name, cat in items.CATEGORIES.items()
                       if cat.split(".")[0] in ("weapon", "armour", "accessory"))) + \
    ("Tower Shields", "Targes", "Crest Shields", "Jewels", "Life Flasks", "Mana Flasks", "Charms")
DOMAINS = ("item", "desecrated", "crafted", "misc", "flask")
# The export also holds PoE1 currency that PoE2 does not use, so only names on the PoE2 trade list are kept.
CURRENCY = [
    "Orb of Transmutation", "Greater Orb of Transmutation", "Perfect Orb of Transmutation",
    "Orb of Augmentation", "Greater Orb of Augmentation", "Perfect Orb of Augmentation",
    "Orb of Alchemy", "Regal Orb", "Greater Regal Orb", "Perfect Regal Orb",
    "Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb",
    "Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb", "Orb of Annulment", "Divine Orb",
    "Fracturing Orb", "Vaal Orb", "Orb of Chance", "Artificer's Orb", "Hinekora's Lock", "Mirror of Kalandra",
    "Blacksmith's Whetstone", "Arcanist's Etcher", "Armourer's Scrap", "Glassblower's Bauble",
    "Preserved Jawbone", "Preserved Rib", "Preserved Collarbone", "Preserved Cranium",
    "Architect's Orb"]
OMENS = [
    "Omen of Sinistral Exaltation", "Omen of Dextral Exaltation", "Omen of Greater Exaltation",
    "Omen of Homogenising Exaltation", "Omen of Homogenising Coronation", "Omen of Whittling",
    "Omen of Sinistral Erasure", "Omen of Dextral Erasure", "Omen of Sinistral Annulment",
    "Omen of Dextral Annulment", "Omen of Light", "Omen of the Blessed", "Omen of Sanctification",
    "Omen of Corruption", "Omen of Chance", "Omen of Sinistral Necromancy", "Omen of Dextral Necromancy",
    "Omen of Sinistral Coronation", "Omen of Dextral Coronation", "Omen of Sinistral Alchemy",
    "Omen of Dextral Alchemy", "Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation",
    "Omen of Abyssal Echoes", "Omen of the Sovereign", "Omen of the Liege", "Omen of the Blackblooded"]
ESSENCE = re.compile(r"\bEssence of\b")


class DataError(Exception):
    """Message is fit to show to the user."""


def _text(value):
    return items.MARKUP.sub(r"\1", value or "").strip()


def build(mods, bases, by_base):
    """The three export files -> the reduced model."""
    model = {"version": VERSION, "classes": {}, "bases": {}, "mods": {}, "currency": {}, "omens": {}, "essences": {},
             "levels": {}}
    used = set()
    for name in CLASSES:
        pools = {}
        for tags, entry in (by_base.get(name) or {}).items():
            names = {bases[b]["name"] for b in entry["bases"]
                     if b in bases and bases[b]["release_state"] == "released" and not b.endswith("Base")}
            affixes = {kind: (entry["mods"] or {}).get(kind) or {} for kind in KINDS}
            if not names or not any(affixes.values()):
                continue
            pools[tags] = {kind: {t: list(ids) for t, ids in affixes[kind].items()} for kind in KINDS}
            for kind in KINDS:
                for ids in affixes[kind].values():
                    used.update(ids)
            for b in entry["bases"]:
                if b in bases and bases[b]["name"] in names:
                    level = bases[b].get("drop_level") or 1
                    model["levels"][bases[b]["name"]] = min(level, model["levels"].get(bases[b]["name"], level))
            for base in sorted(names):
                model["bases"].setdefault(base, []).append([name, tags])
        if pools:
            model["classes"][name] = pools
    for key, mod in mods.items():
        if key not in used and not (mod["generation_type"] in KINDS and mod["domain"] in DOMAINS and mod["text"]):
            continue
        model["mods"][key] = {
            "name": mod["name"], "kind": mod["generation_type"], "level": mod["required_level"],
            "groups": mod["groups"], "text": _text(mod["text"]), "type": mod["type"], "domain": mod["domain"],
            "adds": mod["adds_tags"], "tags": mod.get("implicit_tags") or [], "spawn": [[s["tag"], s["weight"]] for s in mod["spawn_weights"]]}
    wanted = {**dict.fromkeys(CURRENCY, "currency"), **dict.fromkeys(OMENS, "omens")}
    for base in bases.values():
        name = base["name"]
        target = wanted.get(name) or ("essences" if ESSENCE.search(name or "") else None)
        properties = base["properties"] or {}
        if target and base["release_state"] == "released" and properties.get("description"):
            model[target].setdefault(name, [_text(properties["description"]).replace("\n", " "),
                                            _text(properties.get("directions")).replace("\n", " ")])
    if not model["classes"] or not model["currency"]:
        raise DataError("The crafting data has changed format, so the Craft tab can't read it.")
    return model


def load_rules():
    """Essence results and level limits, which the export lacks. See "sources" in the file."""
    return json.loads(Path(__file__).with_name("craft_rules.json").read_text("utf-8"))


def has_real_weights(model):
    """True only if the data says how likely mods are, not just whether they can appear."""
    return any(weight not in (0, 1) for mod in model["mods"].values() for _tag, weight in mod["spawn"])


def _download(name):
    from . import trade
    request = urllib.request.Request(URL % name, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=30, context=trade.ssl_context()) as reply:
        return json.loads(trade.read_reply(reply, 200_000_000))


class CraftData:
    """Loads the model. Slow, so call load() on a worker thread."""

    def __init__(self, cache_dir, download=_download, clock=time.time):
        self.path = Path(cache_dir) / "craft_data.json.gz"
        self.download, self.clock = download, clock
        self.lock = threading.Lock()
        self.stale = False

    def _read(self):
        try:
            with gzip.open(self.path, "rt", encoding="utf-8") as file:
                model = json.load(file)
            if model.get("version") == VERSION and isinstance(model.get("saved"), (int, float)):
                return model
        except (OSError, ValueError, EOFError, AttributeError):
            pass
        return None

    def load(self):
        with self.lock:
            self.stale = False
            model = self._read()
            if model and 0 <= self.clock() - model["saved"] < MAX_AGE:
                return model
            try:
                fresh = build(*(self.download(name) for name in FILES))
            except Exception as exc:
                if model:  # old data beats no data, and the panel says how old it is
                    self.stale = True
                    return model
                if isinstance(exc, DataError):
                    raise
                raise DataError("Couldn't download the crafting data. Check your connection and try again.") from exc
            fresh["saved"] = self.clock()
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                part = self.path.with_suffix(".part")
                with gzip.open(part, "wt", encoding="utf-8") as file:
                    json.dump(fresh, file, separators=(",", ":"))
                os.replace(part, self.path)
            except OSError:
                pass  # still usable this session
            return fresh
