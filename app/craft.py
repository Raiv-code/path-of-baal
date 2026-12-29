"""Crafting logic without any UI: which affixes an item has, what is open, what can still roll."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import count

from . import items

KINDS = ("prefix", "suffix")
AFFIXES = ("explicit", "fractured", "desecrated", "crafted")
VALUE = re.compile(r"\((-?\d+(?:\.\d+)?)\s*[-–]\s*(-?\d+(?:\.\d+)?)\)|(?<![\w.])-?\d+(?:\.\d+)?|(?<=[-–])\d+(?:\.\d+)?")
HEADER = re.compile(r'^\{\s*(?P<words>[^"{}(]*?)\s*(?:"(?P<name>[^"]*)")?\s*(?:\((?P<extra>[^)]*)\))?\s*(?:[—–-].*)?\}$')
SEARCH_LIMIT = 40000


class CraftError(ValueError):
    """Message is fit to show to the user."""


def template(line):
    """'+(10-19) to Life' -> ('# to life', [(10, 19)])"""
    ranges = []

    def slot(match):
        low, high = match.group(1), match.group(2)
        values = (float(low), float(high)) if low else (float(match.group(0)),) * 2
        ranges.append((min(values), max(values)))
        return "#"
    key = VALUE.sub(slot, line.replace("\u2212", "-"))
    return re.sub(r"\s+", " ", key.replace("+#", "#")).strip().lower(), ranges


@dataclass
class Affix:
    """One mod found on the item. `options` holds every tier it could be; one option means it is certain."""
    lines: list
    source: str = "explicit"
    kind: str | None = None
    options: list = field(default_factory=list)      # mod ids
    tier: int | None = None
    tier_count: int | None = None
    name: str = ""
    certain: bool = False
    note: str = ""
    quality: int | None = None                       # how good the roll is within its tier, percent
    same_type: bool = False                          # options differ only in tier


@dataclass
class Analysis:
    item: items.Item
    item_class: str
    tags: str
    pool: dict
    limits: dict                                     # kind -> most affixes at this rarity
    affixes: list
    counts: list                                     # possible (prefixes, suffixes) pairs
    advanced: bool
    notes: list
    blocked: str = ""                                # why nothing can be crafted, or ""

    def used(self, kind):
        values = [c[KINDS.index(kind)] for c in self.counts]
        return min(values), max(values)

    def open(self, kind):
        low, high = self.used(kind)
        return max(0, self.limits[kind] - high), max(0, self.limits[kind] - low)

    @property
    def total(self):
        """Smallest and largest number of affixes the item can have."""
        sums = [a + b for a, b in self.counts]
        return min(sums), max(sums)


class Model:
    def __init__(self, data):
        self.data = data
        self.mods = data["mods"]
        self.lines = {}

    def mod_lines(self, mod_id):
        found = self.lines.get(mod_id)
        if found is None:
            found = self.lines[mod_id] = [template(l) for l in self.mods[mod_id]["text"].split("\n") if l]
        return found

    def find_base(self, item):
        """(class, tags, note) for the item's base, or None."""
        homes = self.data["bases"].get(item.base, [])
        same = [h for h in homes if h[0].lower() == item.item_class.lower()] or homes
        normal = [h for h in same if "not_for_sale" not in h[1].split(",")] or same
        if not normal:
            return None
        # A few names are shared by variants. The plainest one lists what they have in common.
        best = min(normal, key=lambda h: len(h[1]))
        pools = [self.data["classes"][c][t] for c, t in normal]
        note = "This base has several versions with slightly different mods, so the list may be off." \
            if any(p != pools[0] for p in pools) else ""
        return best[0], best[1], note

    def tier(self, pool, mod_id):
        """(tier, number of tiers). Tier 1 is the best, the way the game counts."""
        mod = self.mods[mod_id]
        ids = pool[mod["kind"]].get(mod["type"], [])
        if mod_id not in ids:
            return None, None
        ordered = sorted(ids, key=lambda i: self.mods[i]["level"], reverse=True)
        return ordered.index(mod_id) + 1, len(ordered)

    def spawns(self, mod_id, tags):
        for tag, weight in self.mods[mod_id]["spawn"]:
            if tag in tags:
                return weight > 0
        return False


def can_be_rare(item_class):
    return item_class not in ("Life Flasks", "Mana Flasks", "Charms")


def affix_limits(rarity, item_class):
    """The game text gives the totals (magic two, rare six). The even split and the jewel limit are game rules
    the data does not state."""
    each = {"Magic": 1, "Rare": 2 if item_class == "Jewels" else 3}.get(rarity, 0)
    return {"prefix": each, "suffix": each}


def _advanced(text):
    """Affixes from Ctrl+Alt+C text, where the game names each one."""
    found, current, reminder = [], None, False
    for line in (l.strip() for l in text.replace("\r", "").split("\n")):
        if items.SEPARATOR.match(line) or not line:
            current, reminder = None, False
            continue
        match = HEADER.match(line)
        if match:
            words = match["words"].lower()
            kind = next((k for k in KINDS if k in words), None)
            current = None
            if kind:
                source = next((s for s in AFFIXES[1:] if s in words), "explicit")
                tier = re.search(r"Tier:?\s*(\d+)", match["extra"] or "", re.I)
                current = Affix([], source, kind, name=match["name"] or "", certain=True, same_type=True,
                                tier=int(tier[1]) if tier else None)
                found.append(current)
            continue
        if current is None:
            continue
        if reminder or (line.startswith("(") and not items.TAG_END.match(line)):
            reminder = not line.endswith(")")
            continue
        current.lines.append(line)
    return [a for a in found if a.lines]


def _strip(line):
    while items.TAG_END.search(line):
        line = items.TAG_END.sub("", line)
    return items.clean(line)


def _fits(values, ranges):
    return len(values) == len(ranges) and all(lo - 1e-6 <= v <= hi + 1e-6 for v, (lo, hi) in zip(values, ranges))


def _roll_quality(values, ranges):
    parts = [(v - lo) / (hi - lo) for v, (lo, hi) in zip(values, ranges) if hi > lo]
    if not parts or any(p < -0.001 or p > 1.001 for p in parts):
        return None
    return round(100 * sum(parts) / len(parts))


class Solver:
    """Explains the printed lines with a set of mods.

    The short item text adds equal stats together, so '92% increased Armour' can be one mod or two.
    Every combination that adds up is kept; what they agree on is certain, the rest is not.
    """

    def __init__(self, model, pool, item_level):
        self.model, self.pool = model, pool
        self.level = item_level if item_level is not None else 1000

    def _types(self, source, keys):
        types = defaultdict(list)
        if source not in ("explicit", "fractured"):
            return types
        for i in (i for kind in KINDS for group in self.pool[kind].values() for i in group):
            lines, mod = self.model.mod_lines(i), self.model.mods[i]
            if lines and mod["level"] <= self.level and all(k in keys for k, _ in lines):
                types[(mod["kind"], mod["type"])].append(i)
        return types

    def components(self, source, lines):
        """[(line numbers, solutions)]; a solution is a tuple of mod ids. No solutions: unknown."""
        keys = defaultdict(list)
        for number, (key, _values) in enumerate(lines):
            keys[key].append(number)
        types = self._types(source, keys)
        parent = {k: k for k in keys}

        def root(k):
            while parent[k] != k:
                k = parent[k]
            return k
        for ids in types.values():
            for i in ids:  # tiers of one type can differ in wording
                names = [k for k, _ in self.model.mod_lines(i)]
                for other in names[1:]:
                    parent[root(other)] = root(names[0])
        groups = defaultdict(list)
        for k in keys:
            groups[root(k)].append(k)
        result = []
        for members in groups.values():
            numbers = sorted(n for k in members for n in keys[k])
            if any(len(keys[k]) > 1 for k in members):  # the same stat printed twice: cannot be told apart
                result.append((numbers, []))
                continue
            targets = {k: [v[0] for v in lines[keys[k][0]][1]] for k in members}
            choices = [[i for i in ids if self.model.mod_lines(i)[0][0] in targets] for ids in types.values()]
            result.append((numbers, self._combine(targets, [c for c in choices if c])))
        return result

    def _combine(self, targets, choices):
        solutions, steps = [], count()
        mods, mod_lines = self.model.mods, self.model.mod_lines
        reach = [set() for _ in range(len(choices) + 1)]  # keys that later choices can still cover
        for at in range(len(choices) - 1, -1, -1):
            reach[at] = reach[at + 1] | {k for i in choices[at] for k, _ in mod_lines(i)}

        def walk(at, chosen, groups, sums):
            if next(steps) > SEARCH_LIMIT:
                raise OverflowError
            if any(k not in sums and k not in reach[at] for k in targets):
                return
            if at == len(choices):
                if all(_fits(v, sums[k]) for k, v in targets.items()):
                    solutions.append(tuple(chosen))
                return
            walk(at + 1, chosen, groups, sums)
            for i in choices[at]:
                if groups & set(mods[i]["groups"]):
                    continue
                new, fits = dict(sums), True
                for key, ranges in mod_lines(i):
                    old = new.get(key)
                    if len(ranges) != len(targets[key]):
                        fits = False
                        break
                    new[key] = [(a + c, b + d) for (a, b), (c, d) in zip(old, ranges)] if old else ranges
                    if any(lo >= 0 and x >= 0 and lo > x + 1e-6 for x, (lo, _hi) in zip(targets[key], new[key])):
                        fits = False
                        break
                if fits:
                    walk(at + 1, chosen + [i], groups | set(mods[i]["groups"]), new)
        try:
            walk(0, [], frozenset(), {})
        except OverflowError:
            return []
        return solutions


def _outside_kind(model, source, key):
    """prefix/suffix for a mod outside the normal pool (essence, desecrated), if every match agrees."""
    domains = ("desecrated",) if source == "desecrated" else ("item", "crafted", "misc", "flask")
    kinds = {m["kind"] for i, m in model.mods.items()
             if m["domain"] in domains and any(k == key for k, _ in model.mod_lines(i))}
    return kinds.pop() if len(kinds) == 1 else None


def analyse(text, model):
    """Clipboard text -> Analysis. Raises CraftError when it can't be crafted on at all."""
    try:
        item = items.parse(text, items.StatIndex([]), model.data["bases"])
    except items.ItemError as exc:
        raise CraftError(str(exc)) from exc
    if item.rarity in ("Rare", "Unique") and item.base_known:
        # These print the base alone on its line. Part of an unknown base's name matching a known one is not enough.
        title = [l.strip() for l in text.strip().split("\n--------")[0].split("\n") if l.strip()][-1]
        if re.sub(r"^Superior ", "", items.clean(title)) != item.base:
            item.base, item.base_known = title, False
    home = model.find_base(item)
    if not home:
        if item.kind != "gear" or item.category in ("map.tablet", "sanctum.relic") or not item.category:
            raise CraftError("The crafting helper covers equipment, jewels, flasks and charms, not this kind of item.")
        raise CraftError(f"{item.base} isn't in the crafting data, so its mods can't be looked up.")
    item_class, tags, note = home
    pool = model.data["classes"][item_class][tags]
    limits = affix_limits(item.rarity, item_class)
    notes = [note] if note else []
    blocked = ""
    if not item.identified:
        blocked = "Identify this item first. Its mods are hidden until then."
    elif "mirrored" in item.flags:
        blocked = "Mirrored items can't be modified."
    elif "sanctified" in item.flags:
        blocked = "This item is sanctified, so it can't be crafted further."
    elif item.corrupted:
        blocked = "Corrupted items can't be modified again, apart from the few currencies made for them."
    elif item.rarity == "Unique":
        blocked = "Unique items have fixed mods, so there are no prefixes or suffixes to craft."
    if item.rarity == "Unique" or not item.identified:
        return Analysis(item, item_class, tags, pool, limits, [], [(0, 0)], False, notes, blocked)

    affixes = _advanced(text)
    if affixes:
        for affix in affixes:
            _identify(model, pool, affix)
        counts = [tuple(sum(a.kind == k for a in affixes) for k in KINDS)]
        return Analysis(item, item_class, tags, pool, limits, affixes, counts, True, notes, blocked)

    affixes, counts, unsure = _infer(model, pool, item, limits)
    if unsure:
        notes.append("Some mods can't be told apart in this text. For exact tiers, hover the item in game, "
                     "press Ctrl+Alt+C, then click Paste item.")
    return Analysis(item, item_class, tags, pool, limits, affixes, counts, False, notes, blocked)


def _describe(model, pool, affix, values):
    mod_id = affix.options[0]
    tier, affix.tier_count = model.tier(pool, mod_id)
    affix.tier = affix.tier or tier
    affix.name = affix.name or model.mods[mod_id]["name"]
    pairs = [(values[k], r) for k, r in model.mod_lines(mod_id) if k in values and len(values[k]) == len(r)]
    affix.quality = _roll_quality([v for vs, _ in pairs for v in vs], [r for _, rs in pairs for r in rs])


def _identify(model, pool, affix):
    """Finds the data entry behind an affix the game already named."""
    affix.lines = [_strip(l) for l in affix.lines]
    values = {k: [v[0] for v in r] for k, r in map(template, affix.lines)}
    inside = {i for ids in pool[affix.kind].values() for i in ids}
    # A desecrated or essence mod is often outside the base's normal pool.
    found = [i for i, m in model.mods.items()
             if m["kind"] == affix.kind and (not affix.name or m["name"] == affix.name)
             and {k for k, _ in model.mod_lines(i)} == set(values)]
    found = [i for i in found if i in inside] or found
    fitting = [i for i in found if all(_fits(values[k], r) for k, r in model.mod_lines(i))]
    affix.options = (fitting or found)[:1]
    if affix.options:
        _describe(model, pool, affix, values)


def _shape(model, mod_ids):
    return tuple(sum(model.mods[i]["kind"] == k for i in mod_ids) for k in KINDS)


def _infer(model, pool, item, limits):
    solver = Solver(model, pool, item.item_level)
    parts = []  # [source, line texts, solutions, values, possible (prefix, suffix) counts]
    for source in AFFIXES:
        texts = [_strip(m.text) for m in item.mods if m.kind == source]
        lines = [template(t) for t in texts]
        for numbers, solutions in solver.components(source, lines) if lines else []:
            if item.rarity == "Magic":  # a magic item's name spells out its mods
                solutions = [s for s in solutions if all(model.mods[i]["name"] in item.name for i in s)] or solutions
            values = {lines[n][0]: [v[0] for v in lines[n][1]] for n in numbers}
            parts.append([source, [texts[n] for n in numbers], solutions, values])

    def sizes(part):
        source, texts, solutions, values = part
        if solutions:
            return {_shape(model, s) for s in solutions}
        if len(texts) == 1:
            kind = _outside_kind(model, source, next(iter(values)))
            return {"prefix": {(1, 0)}, "suffix": {(0, 1)}}.get(kind, {(1, 0), (0, 1)})
        n = len(texts)
        return {(a, b) for a in range(n + 1) for b in range(n + 1) if 0 < a + b <= n}

    shapes = [sizes(p) for p in parts]

    def totals(skip=None):
        reach = {(0, 0)}
        for number, options in enumerate(shapes):
            if number != skip:
                reach = {(a + c, b + d) for a, b in reach for c, d in options
                         if a + c <= limits["prefix"] and b + d <= limits["suffix"]}
        return reach

    # Drop explanations that would need more prefixes or suffixes than the item can hold.
    for number, part in enumerate(parts):
        if part[2]:
            others = totals(number)
            room = {s for s in shapes[number] if any(s[0] + a <= limits["prefix"] and s[1] + b <= limits["suffix"]
                                                     for a, b in others)}
            if room:
                part[2] = [s for s in part[2] if _shape(model, s) in room]
                shapes[number] = room

    affixes, unsure = [], False
    for source, texts, solutions, values in parts:
        if not solutions:
            unsure = True
            for text in texts:
                affixes.append(Affix([text], source, _outside_kind(model, source, template(text)[0]),
                                     note="not a normal roll on this base"))
            continue
        kinds_types = {frozenset((model.mods[i]["kind"], model.mods[i]["type"]) for i in s) for s in solutions}
        if len(kinds_types) > 1:
            unsure = True
            kinds = {k for shape in kinds_types for k, _ in shape}
            numbers = sorted({len(s) for s in kinds_types})
            note = "two or more different mods fit" if numbers == [1] else \
                "%s mods add up to this" % (numbers[0] if len(numbers) == 1 else f"{numbers[0]} to {numbers[-1]}")
            affixes.append(Affix(texts, source, kinds.pop() if len(kinds) == 1 else None,
                                 sorted({i for s in solutions for i in s}), note=note))
            continue
        for kind, type_ in sorted(next(iter(kinds_types))):
            options = sorted({i for s in solutions for i in s
                              if (model.mods[i]["kind"], model.mods[i]["type"]) == (kind, type_)},
                             key=lambda i: model.mods[i]["level"])
            keys = {k for k, _ in model.mod_lines(options[0])}
            affix = Affix([t for t in texts if template(t)[0] in keys], source, kind, options,
                          certain=len(options) == 1, same_type=True)
            if affix.certain:
                # Only a stat this mod has to itself shows how well it rolled.
                own = {k: v for k, v in values.items()
                       if sum(k in {x for x, _ in model.mod_lines(i)} for i in solutions[0]) == 1}
                _describe(model, pool, affix, own)
            else:
                unsure = True
                tiers = sorted(model.tier(pool, i)[0] for i in options)
                affix.tier_count = model.tier(pool, options[0])[1]
                affix.note = f"tier {tiers[0]} to {tiers[-1]}"
            affixes.append(affix)
    return affixes, sorted(totals()) or [(limits["prefix"], limits["suffix"])], unsure


# ---------------------------------------------------------------- what can still roll

@dataclass
class Roll:
    kind: str
    type: str
    tiers: list          # mod ids, best first
    available: list      # those the item level allows
    blocked: str = ""    # reason it can't be added now

    @property
    def key(self):
        return self.kind, self.type


def rollable(analysis, model):
    tags = set(analysis.tags.split(","))
    taken, present, maybe = {}, set(), set()
    for affix in analysis.affixes:
        for i in affix.options:
            mod = model.mods[i]
            (present if affix.same_type else maybe).add((mod["kind"], mod["type"]))
            for group in mod["groups"] if affix.same_type else ():
                taken[group] = affix
            if affix.certain:
                tags.update(mod["adds"])
    level = analysis.item.item_level or 0
    result = []
    for kind in KINDS:
        for type_, ids in analysis.pool[kind].items():
            tiers = sorted(ids, key=lambda i: model.mods[i]["level"], reverse=True)
            roll = Roll(kind, type_, tiers, [i for i in tiers if model.mods[i]["level"] <= level])
            clash = next((taken[g] for g in model.mods[tiers[0]]["groups"] if g in taken), None)
            if (kind, type_) in present:
                roll.blocked = "already on the item"
            elif clash:
                roll.blocked = "blocked by " + clash.lines[0]
            elif (kind, type_) in maybe:
                roll.blocked = "may already be on the item"
            elif not roll.available:
                roll.blocked = f"needs item level {model.mods[tiers[-1]]['level']}"
            elif not any(model.spawns(i, tags) for i in roll.available):
                roll.blocked = "ruled out by another mod on the item"
            result.append(roll)
    return result


def label(model, roll):
    """Short name of a mod type, for example '+# to maximum Life'."""
    return VALUE.sub("#", model.mods[roll.tiers[0]]["text"].replace("\n", " and "))


# ---------------------------------------------------------------- currency

CASTER = {"weapon.wand", "weapon.staff", "weapon.sceptre"}
SHIELDS = {"Tower Shields": "armour.towershield", "Targes": "armour.targe", "Crest Shields": "armour.crestshield"}


def _right_type(description, item_class):
    """Reads the item types out of the currency's own text. None when it names none."""
    text = description.lower()
    cat = SHIELDS.get(item_class) or items.CATEGORIES.get(item_class.lower(), "")
    group = cat.split(".")[0]
    checks = []
    if "martial weapon" in text:
        checks.append(group == "weapon" and cat not in CASTER)
    elif re.search(r"\bweapon\b", text):
        checks.append(group == "weapon")
    for word in ("wand", "staff", "sceptre", "quiver", "amulet", "ring", "belt"):
        if re.search(rf"\b{word}\b", text):
            checks.append(cat.endswith("." + word))
    if re.search(r"\barmour\b", text):
        checks.append(group == "armour" and cat != "armour.quiver")
    if re.search(r"\bequipment\b", text):
        checks.append(group in ("weapon", "armour", "accessory"))
    if re.search(r"\bflask\b", text):
        checks.append(cat in ("flask.life", "flask.mana"))
    if re.search(r"\bjewel\b", text):
        checks.append(cat == "jewel")
    return any(checks) if checks else None


def judge(words, analysis):
    """(usable, explanation) for one currency on this item. usable is None when the data can't settle it."""
    description, directions = words
    item, text = analysis.item, f"{description} {directions}".lower()
    if re.search(r"modifies a corrupted", text):
        if not item.corrupted:
            return False, "Only for corrupted items."
        if "mirrored" in item.flags:
            return False, "Mirrored items can't be modified."
    elif analysis.blocked and not analysis.blocked.startswith("Unique"):
        return False, analysis.blocked
    if _right_type(description, analysis.item_class) is False:
        return False, "Wrong type of item."
    # The click instruction names the rarities it accepts.
    target = re.search(r"left click (?:on )?(?:an? )?(.*?) to ", directions.lower())
    named = re.findall(r"\b(normal|magic|rare|unique)\b", target[1]) if target else []
    if "non-unique" in text:
        named = ["normal", "magic", "rare"]
    if text.startswith("desecrates a rare"):
        named = ["rare"]
    if named and item.rarity.lower() not in named:
        return False, "Only for %s items." % " or ".join(dict.fromkeys(named))
    if "upgrades" in text and "rare item" in description.lower() and not can_be_rare(analysis.item_class):
        return False, "Flasks and charms can't be rare."
    low, high = analysis.total
    room = sum(analysis.limits.values())
    if "removes a random modifier" in text:
        if high == 0:
            return False, "There is no mod to remove."
        return True, "Removes one random mod, then adds one." if "augments" in text else "Removes one random mod."
    if text.startswith("augments"):
        if low >= room:
            return False, f"Full: all {room} mod slots are used."
        sides = [k for k in KINDS if analysis.open(k)[1]]
        side = f", which has to be a {sides[0]}" if len(sides) == 1 else ""
        return (True, f"Adds one random mod{side}.") if high < room else \
            (None, "Adds one random mod, but the item may already be full.")
    if text.startswith("desecrates"):
        return True, "Desecrates the item. The data doesn't say which hidden mods it can offer."
    if text.startswith("fracture"):
        if "fractured" in item.flags or any(a.source == "fractured" for a in analysis.affixes):
            return False, "Already has a fractured mod."
        if high < 4:
            return False, f"Needs at least 4 mods, this has {high}."
        return (True if low >= 4 else None), "Locks one random mod in place."
    if "randomises the numeric values" in text:
        return (True, "Rerolls the numbers within each mod's tier.") if item.mods else \
            (False, "There are no mod values to reroll.")
    if "quality" in text:
        return None, f"Quality is {item.quality or 0}% now. The data doesn't give the maximum."
    if "augment socket" in text:
        return None, f"Sockets now: {item.sockets}. The data doesn't give the maximum."
    return True, description.rstrip(".") + "."


def currency_report(analysis, model):
    """[(name, usable, explanation, game text)] with usable ones first."""
    rows = []
    known = model.data["currency"]
    from .craft_data import CURRENCY
    for name in (n for n in CURRENCY if n in known):
        if re.match(r"(Greater|Perfect) ", name):
            continue  # same text as the basic orb, shown on its row
        usable, why = judge(known[name], analysis)
        if f"Greater {name}" in known and usable is not False:
            why += " There are Greater and Perfect versions, but the data doesn't say how they differ."
        rows.append((name, usable, why, known[name][0]))
    essences = defaultdict(list)
    for name, words in model.data["essences"].items():
        essences[words[0]].append((name, words))
    for description, group in essences.items():
        usable, why = judge(group[0][1], analysis)
        if usable is not False and "guaranteed" in description:
            why = why.replace("then adds one.", "then adds a guaranteed one.") if "Removes" in description else \
                "Makes it rare and adds a guaranteed mod."
            why += " The data doesn't say which mod, so check the essence in game."
        name = group[0][0]
        if len(group) > 1:
            name = f"{name} and {len(group) - 1} similar essences"
        rows.append((name, usable, why, description))
    return sorted(rows, key=lambda r: {True: 0, None: 1, False: 2}[r[1]])


# ---------------------------------------------------------------- targets

@dataclass
class Plan:
    problems: list
    steps: list
    item_level: int
    met: list
    missing: list


def plan(analysis, model, wanted, rolls):
    """wanted: {(kind, type): worst acceptable tier}. Says whether they fit together and what to do next."""
    table = {r.key: r for r in rolls}
    picked = [(table[k], min(tier, len(table[k].tiers))) for k, tier in wanted.items() if k in table]
    problems, steps, met, missing, level = [], [], [], [], 0
    item_class = analysis.item_class
    limits = affix_limits("Rare" if can_be_rare(item_class) else "Magic", item_class)
    for kind in KINDS:
        number = sum(r.kind == kind for r, _ in picked)
        if number > limits[kind]:
            problems.append(f"You picked {number} {kind}es, but this item can hold {limits[kind]}.")
    groups = {}
    for roll, _tier in picked:
        for group in model.mods[roll.tiers[0]]["groups"]:
            if group in groups:
                problems.append(f"{label(model, roll)} and {label(model, groups[group])} can't be on the same item.")
            groups[group] = roll
    current = {}
    for affix in analysis.affixes:
        for i in affix.options:
            current.setdefault((model.mods[i]["kind"], model.mods[i]["type"]), affix)
    for roll, tier in picked:
        level = max(level, model.mods[roll.tiers[tier - 1]]["level"])
        affix = current.get(roll.key)
        if affix and affix.certain and affix.tier and affix.tier <= tier:
            met.append(roll)
            continue
        missing.append(roll)
        if affix and affix.certain:
            problems.append(f"{label(model, roll)} is on the item at tier {affix.tier}. "
                            "That one has to go before a better one can roll.")
        elif affix:
            problems.append(f"{label(model, roll)} may already be on the item, but this text can't confirm it.")
        elif roll.blocked.startswith(("blocked by", "ruled out")):
            problems.append(f"{label(model, roll)} is {roll.blocked}.")
    have = analysis.item.item_level
    too_low = have is not None and level > have
    if too_low:
        problems.insert(0, f"Needs item level {level}, this item is {have}. "
                           "Use a higher level item or accept lower tiers.")
    if analysis.blocked:
        problems.insert(0, analysis.blocked)
    elif picked and not missing:
        steps.append("Every mod you picked is on the item. A Divine Orb rerolls the numbers within their tiers.")
    elif missing and not too_low:
        steps = _steps(analysis, missing)
    return Plan(problems, steps, level, met, missing)


def _steps(analysis, missing):
    kinds = {r.kind for r in missing}
    rarity, steps = analysis.item.rarity, []
    rare = can_be_rare(analysis.item_class)
    if rarity == "Normal":
        steps.append("Use an Orb of Transmutation to make it magic with one random mod.")
        if rare:
            steps.append("Or use an Orb of Alchemy to go straight to rare with four random mods.")
        return steps
    if rarity == "Magic":
        if any(analysis.open(k)[0] for k in kinds):
            steps.append("Use an Orb of Augmentation: there is room for a mod you want.")
        elif any(analysis.open(k)[0] for k in KINDS):
            steps.append("The open slot is on the wrong side, so an Orb of Augmentation can't add a mod you want.")
        if not rare:
            steps.append("If the roll misses, use an Orb of Annulment and try again.")
            return steps
        steps.append("When you like the magic mods, use a Regal Orb. It keeps them and adds one.")
        steps.append("An essence also makes it rare, with a guaranteed mod. Check in game which essence gives one you want.")
        return steps
    omen = {"prefix": "Sinistral", "suffix": "Dextral"}
    free = [k for k in KINDS if k in kinds and analysis.open(k)[0]]
    if free:
        steps.append("Use an Exalted Orb to add a random mod.")
        if len(kinds) == 1:
            steps.append(f"With an Omen of {omen[free[0]]} Exaltation in your inventory, it adds only {free[0]}es.")
    full = [k for k in KINDS if k in kinds and k not in free]
    for kind in full:
        sure = analysis.open(kind)[1] == 0
        steps.append(f"{'There is' if sure else 'There may be'} no open {kind}, so one has to be removed first. "
                     f"An Orb of Annulment with an Omen of {omen[kind]} Annulment removes only {kind}es.")
    if full:
        steps.append("Which mod goes is random, so you can lose a good one.")
    return steps
