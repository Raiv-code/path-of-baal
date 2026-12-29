"""The crafting planner, without any UI: wanted stats on a base -> ordered steps.

What each currency does comes from the game's own descriptions (craft_data) and tooltips (craft_rules.json).
The export hides how likely each mod is, so steps say how many mods are possible, never a chance.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import craft, craft_data, items
from .craft import KINDS

STAGES = {"early": ("Early game", "Campaign. Basic orbs and cheap essences."),
          "mid": ("Mid game", "Maps. Greater orbs, essences and some omens."),
          "end": ("Endgame", "Perfect orbs and the best tiers.")}
TIER_CAP = {"early": 45, "mid": 75, "end": 1000}   # highest mod level worth aiming for at each stage
GRADES = {"early": ("",), "mid": ("Greater ", ""), "end": ("Perfect ", "Greater ", "")}
SIDE = {"prefix": "Sinistral", "suffix": "Dextral"}
CATEGORIES = ("Life", "Mana", "Defence", "Resistance", "Attributes", "Damage", "Critical", "Speed", "Skill levels",
              "Other")
LICH = {"ulaman": "Omen of the Sovereign", "amanamu": "Omen of the Liege", "kurgal": "Omen of the Blackblooded"}
DESECRATE = "An item can only be desecrated once"

ONE_HAND = {"One Hand Axes", "One Hand Maces", "One Hand Swords", "Spears", "Flails", "Claws", "Daggers"}
TWO_HAND = {"Two Hand Axes", "Two Hand Maces", "Two Hand Swords", "Quarterstaves", "Talismans"}
SHIELDS = {"Bucklers", "Tower Shields", "Targes", "Crest Shields"}
ARMOUR = {"Helmets", "Body Armours", "Gloves", "Boots", "Foci"} | SHIELDS
CASTER = {"Wands", "Staves", "Sceptres"}
MARTIAL = ONE_HAND | TWO_HAND | {"Bows", "Crossbows", "Traps"}
# The words essences use for item types, as the game's keyword texts define them.
WORDS = {
    "One Handed Melee Weapon": ONE_HAND, "Two Handed Melee Weapon": TWO_HAND, "Melee Weapon": ONE_HAND | TWO_HAND,
    "Ranged Weapon": {"Bows", "Crossbows"}, "Martial Weapon": MARTIAL, "Bow": {"Bows"}, "Crossbow": {"Crossbows"},
    "Trap": {"Traps"}, "Wand": {"Wands"}, "Staff": {"Staves"}, "Sceptre": {"Sceptres"}, "Focus": {"Foci"},
    "Quiver": {"Quivers"}, "Shield": SHIELDS, "Armour": ARMOUR, "Body Armour": {"Body Armours"},
    "Helmet": {"Helmets"}, "Gloves": {"Gloves"}, "Boots": {"Boots"}, "Belt": {"Belts"}, "Amulet": {"Amulets"},
    "Ring": {"Rings"}, "Jewellery": {"Amulets", "Rings"},
    "Equipment": MARTIAL | CASTER | ARMOUR | {"Belts", "Amulets", "Rings"}}


def fits_class(phrase, item_class):
    """'Belt, Body Armour or Shield' -> does it cover this item class?"""
    return any(item_class in WORDS.get(word.strip(), ()) for word in re.split(r",| or ", phrase))


def category(mod):
    text, tags = mod["text"].lower(), set(mod["tags"])
    if re.search(r"\+\(?[\d-]+\)? to level of", text):
        return "Skill levels"
    if "resistance" in tags and "penetrate" not in text:
        return "Resistance"
    if "critical" in tags or "critical" in text:
        return "Critical"
    if "speed" in tags or re.search(r"(attack|cast|movement|skill) speed", text):
        return "Speed"
    if "attribute" in tags or re.search(r"to (strength|dexterity|intelligence|all attributes)", text):
        return "Attributes"
    if "damage" in tags or "accuracy" in text:
        return "Damage"
    for tag, name in (("life", "Life"), ("mana", "Mana"), ("defences", "Defence"), ("block", "Defence")):
        if tag in tags:
            return name
    return "Other"


def plain_name(text):
    """'#% increased Physical Damage' -> 'Increased Physical Damage'"""
    text = re.sub(r"\bAdds # to # ", "Adds ", text)
    text = re.sub(r"\+?#%? to (?=\w)", "", text)
    text = re.sub(r"#% (?=(?:increased|reduced|more|less)\b)", "", text)
    text = text.replace("+#", "X").replace("#", "X")
    return text[:1].upper() + text[1:]


@dataclass
class Stat:
    key: str
    kind: str
    text: str
    category: str
    groups: set
    tiers: list                       # mod ids, best first
    source: str = "normal"            # or "desecrated", "essence": can't roll from orbs
    lich: str = ""                    # omen that guarantees this stat's family

    def __hash__(self):
        return hash(self.key)


@dataclass
class Step:
    id: str
    title: str
    text: str
    why: list = field(default_factory=list)
    uses: list = field(default_factory=list)    # currency names, one each
    optional: bool = False                      # not in the cost


@dataclass
class Plan:
    steps: list
    summary: str
    difficulty: str
    difficulty_why: str
    item_level: int
    cost: float | None
    unpriced: list


class Planner:
    """Everything about one base. Building it takes a moment; planning is instant."""

    def __init__(self, model, item_class, base, rules=None):
        self.model, self.item_class, self.base = model, item_class, base
        self.rules = rules or craft_data.load_rules()
        homes = [h for h in model.data["bases"].get(base, []) if h[0] == item_class]
        if not homes:
            raise craft.CraftError(f"{base} isn't in the crafting data.")
        plain = [h for h in homes if "not_for_sale" not in h[1].split(",")] or homes
        self.tags = min((h[1] for h in plain), key=len)
        self.tag_set = set(self.tags.split(","))
        self.pool = model.data["classes"][item_class][self.tags]
        self.level = model.data["levels"].get(base, 1)
        self.rare = craft.can_be_rare(item_class)
        self.limits = craft.affix_limits("Rare" if self.rare else "Magic", item_class)
        self.stats, self.essences = {}, {}          # key -> Stat; stat key -> [(essence, mod id or None)]
        self._load_stats()
        self._load_essences()
        self._name_stats()

    # ------------------------------------------------------------ what this base can have

    def _name_stats(self):
        """Plain names for people. Two stats that would read the same keep their exact wording."""
        names = {}
        for stat in self.stats.values():
            names.setdefault((stat.kind, plain_name(stat.text)), []).append(stat)
        for (_, name), same in names.items():
            if len(same) == 1:
                same[0].text = name

    def _add(self, source, kind, type_, ids, lich=""):
        mods = self.model.mods
        ids = sorted(ids, key=lambda i: mods[i]["level"], reverse=True)
        stat = Stat(f"{source}:{kind}:{type_}", kind, craft.VALUE.sub("#", mods[ids[0]]["text"].replace("\n", " and ")),
                    category(mods[ids[0]]), set(mods[ids[0]]["groups"]), ids, source, lich)
        self.stats[stat.key] = stat
        return stat

    def _load_stats(self):
        for kind in KINDS:
            for type_, ids in self.pool[kind].items():
                self._add("normal", kind, type_, ids)
        if not self.rare:
            return
        normal = {(s.kind, s.text) for s in self.stats.values()}
        found = {}
        for i, mod in self.model.mods.items():
            if mod["domain"] == "desecrated" and mod["kind"] in KINDS and mod["text"] and self.model.spawns(i, self.tag_set):
                text = craft.VALUE.sub("#", mod["text"].replace("\n", " and "))
                if (mod["kind"], text) not in normal:
                    found.setdefault((mod["kind"], text), []).append(i)
        for (kind, text), ids in found.items():
            family = next((omen for word, omen in LICH.items() if all(word in i.lower() for i in ids)), "")
            if self.item_class not in MARTIAL | CASTER | {"Rings", "Amulets"}:
                family = ""                        # those omens only name weapons and jewellery
            self._add("desecrated", kind, ids[0], ids, family)

    def _load_essences(self):
        lines = self.model.mod_lines
        inside = [(s, i) for s in self.stats.values() if s.source == "normal" for i in s.tiers]
        for name, essence in self.rules["essences"].items():
            for phrase, text in essence["gives"].items():
                if not fits_class(phrase, self.item_class):
                    continue
                key, ranges = craft.template(text)
                hits = [(s, i) for s, i in inside if lines(i) == [(key, ranges)]]
                if not hits and key == "#% increased armour, evasion and energy shield":
                    # One wording for every armour type; the base decides which defences it means.
                    hits = [(s, i) for s, i in inside if len(lines(i)) == 1 and lines(i)[0][1] == ranges
                            and re.fullmatch(r"#% increased (armour|evasion|energy shield|evasion rating|, | and |,)+",
                                             lines(i)[0][0])]
                if not hits:
                    # Same stat with other numbers than any tier: still that stat, just not a normal tier.
                    hits = [(s, None) for s in self.stats.values()
                            if s.source == "normal" and [k for k, _ in lines(s.tiers[0])] == [key]]
                if len({s.key for s, _ in hits}) == 1:
                    self.essences.setdefault(hits[0][0].key, []).append((name, hits[0][1]))
                elif not hits and essence["on"] == "Rare":
                    outside = [i for i, m in self.model.mods.items() if m["kind"] in KINDS and lines(i) == [(key, ranges)]]
                    if len({self.model.mods[i]["kind"] for i in outside}) == 1:
                        stat = self._add("essence", self.model.mods[outside[0]]["kind"], key, outside[:1])
                        self.essences.setdefault(stat.key, []).append((name, outside[0]))
                break

    # ------------------------------------------------------------ choosing stats

    def refuse(self, picked, key, item_level=None):
        """Why this stat can't be added to the picked ones, or ""."""
        stat = self.stats[key]
        chosen = [self.stats[k] for k in picked]
        if stat in chosen:
            return "You already picked this."
        lowest = min(self.model.mods[i]["level"] for i in stat.tiers)
        if item_level is not None and lowest > item_level:
            return f"This needs item level {lowest}. Yours is {item_level}."
        limit = self.limits[stat.kind]
        if sum(s.kind == stat.kind for s in chosen) >= limit:
            several = "es" if limit > 1 else ""
            return f"This item holds {limit} {stat.kind}{several}, and you have picked {limit}. Remove one first."
        if stat.source == "desecrated" and any(s.source == "desecrated" for s in chosen):
            return DESECRATE + ", so it can have only one of these."
        for other in chosen:
            if stat.groups & other.groups:
                return f"Can't be on the same item as {other.text}."
            if self._ruled_out(stat, other) or self._ruled_out(other, stat):
                return f"{other.text} rules this out."
        return ""

    def _ruled_out(self, stat, other):
        if stat.source != "normal":
            return False
        mods = self.model.mods
        added = set.intersection(*(set(mods[i]["adds"]) for i in other.tiers))
        return bool(added) and not any(self.model.spawns(i, self.tag_set | added) for i in stat.tiers)

    # ------------------------------------------------------------ planning

    def plan(self, picked, stage, item_level=None, price=lambda name: None):
        return _Build(self, [self.stats[k] for k in picked], stage, item_level, price).run()


class _Build:
    def __init__(self, planner, wanted, stage, item_level, price):
        self.p, self.wanted, self.stage, self.price = planner, wanted, stage, price
        self.mods = planner.model.mods
        self.given = item_level
        self.perfect = self.perfect_essences(wanted)
        plain = [s for s in wanted if s.source == "normal" and s not in self.perfect]
        self.essence = self.start_essence(plain) if planner.rare else None
        self.target = {s.key: self._target(s) for s in wanted}
        if self.essence and self.essence[2]:        # its tier is fixed, so aiming higher would be pointless
            self.target[self.essence[1].key] = self.essence[2]
        need = [self.mods[i]["level"] for i in self.target.values()]
        self.have = item_level if item_level is not None else max([planner.level, 1, *need])
        if item_level is None:  # room for the better orbs this stage is about
            self.have = max(self.have, {"early": 1, "mid": 44, "end": 70}[stage])
        self.need = max([planner.level, *need]) if item_level is not None else self.have
        self.placed, self.steps, self.lucky = [], [], 0

    def _target(self, stat):
        cap = min(TIER_CAP[self.stage], self.given if self.given is not None else 1000)
        return next((i for i in stat.tiers if self.mods[i]["level"] <= cap), stat.tiers[-1])

    # ---- small helpers
    def orb(self, name):
        """The best version of an orb this stage and item level allow."""
        for grade in GRADES[self.stage]:
            low, high = self.p.rules["limits"].get(grade + name, (None, None))
            if (low is None or self.have >= low) and (high is None or self.have <= high):
                return grade + name
        return name

    def floor(self, orb):
        low = self.p.rules["limits"].get(orb, (None, None))[0]
        return [f"{orb} only adds mods of level {low} or higher, so the weakest tiers drop out. A mod whose tiers "
                "are all below that can still appear."] if low else []

    def pool(self, kinds=KINDS):
        """How many different mods could land, given what is already on the item."""
        taken = set().union(*(s.groups for s in self.placed)) if self.placed else set()
        return sum(1 for s in self.p.stats.values() if s.source == "normal" and s.kind in kinds
                   and not s.groups & taken and self.mods[s.tiers[-1]]["level"] <= self.have)

    def luck(self, stats, kinds=KINDS):
        hits = [s for s in stats if s.kind in kinds and s.source == "normal"]
        number = self.pool(kinds)
        what = f"{kinds[0]}es" if len(kinds) == 1 else "mods"
        return f"It adds one of {number} possible {what}, and {len(hits)} of them " \
               f"{'is' if len(hits) == 1 else 'are'} on your list. The game hides how likely each one is."

    def add(self, *args, **kw):
        self.steps.append(Step(*args, **kw))

    def worth(self, names):
        values = [self.price(n) for n in names]
        return None if None in values else sum(values)

    # ---- the plan
    def run(self):
        self.base()
        self.quality()
        summary = self.rare_plan() if self.p.rare else self.magic_plan()
        self.divine()
        if not self.wanted:
            return Plan([], "", "", "", self.need, None, [])
        uses = [name for s in self.steps if not s.optional for name in s.uses]
        unpriced = sorted({n for n in uses if self.price(n) is None})
        cost = sum(self.price(n) or 0 for n in uses)
        level = "Easy" if self.lucky <= 1 else "Medium" if self.lucky <= 3 else "Hard"
        why = "Every stat you picked is guaranteed." if not self.lucky else \
            f"{self.lucky} of your {len(self.wanted)} stat{'s' * (len(self.wanted) > 1)} " \
            f"depend{'s' * (self.lucky == 1)} on luck."
        return Plan(self.steps, summary, level, why, self.need, cost if len(unpriced) < len(set(uses)) else None, unpriced)

    def base(self):
        why = []
        for s in self.wanted:
            tier = s.tiers.index(self.target[s.key]) + 1
            best = f"tier {tier} of {len(s.tiers)}" if len(s.tiers) > 1 else "its only tier"
            why.append(f"{s.text}: {best} needs item level {self.mods[self.target[s.key]]['level']}.")
        if self.p.item_class == "Jewels":
            why.append("Jewels are planned with two prefixes and two suffixes. The game files don't state that limit.")
        text = f"Start with a Normal (white) {self.p.base} of item level {self.need} or higher."
        if self.given is not None:
            text += f" Yours is {self.given}, so tiers above that are left out."
        self.add("base", f"Get a white {self.p.base}", text, why)

    def quality(self):
        cls = self.p.item_class
        orb = "Blacksmith's Whetstone" if cls in MARTIAL else "Arcanist's Etcher" if cls in CASTER else \
            "Armourer's Scrap" if cls in ARMOUR else "Glassblower's Bauble" if "Flask" in cls else None
        if orb:
            self.add("quality", "Raise its quality to 20%", f"Use {orb} until the quality is 20%.",
                     ["20% is the normal maximum. The cost below counts one, because how much each adds depends on the item."],
                     [orb])

    # ---- magic only: flasks and charms
    def magic_plan(self):
        self.lucky = len(self.wanted)
        left = list(self.wanted)
        self.magic_steps(left)
        self.add("retry", "If it misses, try again", "Remove a mod with an Orb of Annulment and augment again, or start "
                 "on a new base.", ["Which mod goes is random. Flasks and charms can't be made Rare."],
                 ["Orb of Annulment"], True)
        return "Flasks and charms stay Magic, so this is one prefix and one suffix."

    def magic_steps(self, left, skip=()):
        """Transmute, then augment. Assumes each lands a wanted stat; the steps say what to do otherwise."""
        hopes = [s for s in left if s.source == "normal" and s not in skip]
        if not hopes:
            return self.add("transmute", "Make it Magic", "Use Orb of Transmutation. Any mod will do here.",
                            ["Your stats come from later steps."], ["Orb of Transmutation"])
        orb = self.orb("Orb of Transmutation")
        self.add("transmute", "Make it Magic", f"Use {orb}. Keep the item if it rolls one of the stats you want.",
                 [self.luck(hopes), *self.floor(orb), "If nothing you want lands, a new white base is usually cheapest."], [orb])
        first = hopes[0]
        self.place(left, first)
        other = "suffix" if first.kind == "prefix" else "prefix"
        orb = self.orb("Orb of Augmentation")
        second = next((s for s in hopes if s.kind == other), None)
        if second:
            self.add("augment", "Add the second Magic mod", f"Use {orb}. It fills the side that is still open.",
                     [self.luck(hopes, (other,)), f"If a {other} landed first, this adds a {first.kind} instead.", *self.floor(orb)], [orb])
            self.place(left, second)
        else:
            self.add("augment", "Try once more for the first stat", f"If {first.text} didn't land and its side is still "
                     f"open, use {orb}.", [self.luck([first], (first.kind,)), *self.floor(orb)], [orb], True)

    def place(self, left, stat, lucky=False):
        left.remove(stat)
        self.placed.append(stat)
        self.lucky += lucky

    # ---- rare items
    def start_essence(self, left):
        """The Magic to Rare essence that helps most: the strongest result, then the cheapest."""
        prefix = {"early": ("Essence of", "Lesser "), "mid": ("Greater ",), "end": ("Greater ",)}[self.stage]
        best = None
        for stat in left:
            for name, mod_id in self.p.essences.get(stat.key, []):
                if self.p.rules["essences"][name]["on"] != "Magic" or not name.startswith(prefix):
                    continue
                rank = stat.tiers.index(mod_id) / len(stat.tiers) if mod_id else 1
                rarest = -len(stat.tiers)
                option = (rank, rarest, self.price(name) or 1e9, name, stat, mod_id)
                if best is None or option[:4] < best[:4]:
                    best = option
        return best and best[3:]

    def rare_plan(self):
        left = list(self.wanted)
        special = next((s for s in left if s.source == "desecrated"), None)
        perfect, essence = self.perfect, self.essence
        plain = [s for s in left if s.source == "normal" and s not in perfect]
        if essence:
            name, stat, mod_id = essence
            others = [s for s in plain if s is not stat]
            orb = self.orb("Orb of Transmutation") if others else "Orb of Transmutation"
            self.placed.append(stat)
            self.add("transmute", "Make it Magic", f"Use {orb}. The essence in the next step only works on Magic items.",
                     [self.luck(others) if others else "Any mod will do here.", *self.floor(orb),
                      "Leave the other Magic slot empty, so more room is left for stats you want."], [orb])
            self.placed.remove(stat)
            also = [s for s in self.wanted if s is not stat and any(
                self.p.rules["essences"][n]["on"] == "Magic" for n, _ in self.p.essences.get(s.key, []))]
            why = [f"The essence always gives: {self.essence_text(name)}."]
            if mod_id:
                tier = stat.tiers.index(mod_id) + 1
                why.append(f"That is tier {tier} of {len(stat.tiers)}." + (
                    " Better tiers only come from orbs, with no guarantee." if tier > 1 and self.stage == "end" else ""))
            if also:
                why.append("An essence like this could also give " + " or ".join(s.text for s in also) +
                           ", but it only works once: afterwards the item is Rare.")
            why.append("Not confirmed: what happens if the Magic mod is already of the same kind. Use a new base then.")
            self.add("essence", f"Use {name}", f"It turns the item Rare and guarantees {stat.text}.", why, [name])
            self.place(left, stat)
            summary = f"{name} guarantees {stat.text}."
        elif self.stage == "early" and len(plain) >= 3 and sum(self.p.limits.values()) >= 6:  # its four mods fill a jewel
            orb = "Orb of Alchemy"
            room = min(2, len(plain) - 1)
            self.add("alchemy", "Make it Rare in one go", f"Use {orb} on the white base. It adds four random mods. "
                     f"Continue when at least {len(plain) - room} of your stats landed, otherwise try a new base.",
                     [f"Four of {self.pool()} possible mods land, and {len(plain)} are on your list. The game hides how "
                      "likely each one is.", "No essence for this stage gives one of your stats, and white bases are cheap."], [orb])
            for s in plain[:len(plain) - room]:
                self.place(left, s, True)
            summary = "Orb of Alchemy on several cheap bases until most stats land together."
        else:
            before = len(self.placed)
            self.magic_steps(left, perfect)
            self.lucky += len(self.placed) - before
            self.regal(left, perfect, special)
            summary = "Build it up mod by mod: Magic first, then Regal Orb."
        for stat, name in perfect.items():
            self.perfect_step(left, stat, name)
        exalts = [s for s in left if s.source == "normal"]
        if special:
            self.desecrate(left, special)
            summary += " Desecration adds the stat orbs can't."
        elif len(exalts) > 1 and self.bone_pays(exalts[-1]):
            self.desecrate(left, exalts[-1])
            summary += " A bone gives you a choice of three for one more."
        for stat in [s for s in left if s.source == "normal"]:
            self.exalt(left, stat)
        if self.lucky:
            self.repair()
        self.extras()
        return summary

    def essence_text(self, name):
        return next(t for phrase, t in self.p.rules["essences"][name]["gives"].items()
                    if fits_class(phrase, self.p.item_class))

    def perfect_essences(self, left):
        """{stat: essence} for stats taken from an essence that works on Rare items."""
        found = {}
        for stat in left:
            if stat.source != "essence" and self.stage != "end":
                continue
            names = [n for n, _ in self.p.essences.get(stat.key, []) if self.p.rules["essences"][n]["on"] == "Rare"]
            if names:
                found[stat] = min(names, key=lambda n: self.price(n) or 1e9)
        return found

    def regal(self, left, perfect, special):
        orb = self.orb("Regal Orb")
        hopes = [s for s in left if s.source == "normal" and s not in perfect]
        uses, text, why = [orb], f"Use {orb}. It keeps both Magic mods and adds one.", []
        if hopes:
            stat = hopes[0]
            text += f" You want {stat.text}."
            if self.stage != "early":
                omen = f"Omen of {SIDE[stat.kind]} Coronation"
                uses.append(omen)
                text += f" With {omen} active it can only add a {stat.kind}."
                why.append(self.luck(hopes, (stat.kind,)))
            else:
                why.append(self.luck(hopes))
            self.add("regal", "Make it Rare", text, why + self.floor(orb), uses)
            self.place(left, stat, True)
        elif perfect or special:
            self.add("regal", "Make it Rare", text, ["The next step only works on Rare items.", *self.floor(orb)], uses)
        else:
            self.add("regal", "Make it Rare", text + " Do this if you want more mods on it.", self.floor(orb), uses, True)

    def perfect_step(self, left, stat, name):
        kept = [s.kind for s in self.placed]
        side = min(KINDS, key=kept.count)               # remove from the side with least to lose
        omen = f"Omen of {SIDE[side]} Crystallisation"
        why = [f"The essence always gives: {self.essence_text(name)}.",
               f"It removes one random mod first. {omen} makes that a {side}."]
        if side in kept:
            why.append(f"You may already have a wanted {side}, so this can remove it.")
        self.add("perfect:" + stat.key, f"Use {name}", f"With {omen} active, use it on the Rare item. "
                 f"It guarantees {stat.text}.", why, [name, omen])
        self.place(left, stat)

    # ---- desecration
    def bone(self):
        cls = self.p.item_class
        if cls == "Jewels":
            return "Preserved Cranium"
        part = "Jawbone" if cls in MARTIAL | CASTER | {"Quivers"} else "Rib" if cls in ARMOUR else \
            "Collarbone" if cls in ("Amulets", "Rings", "Belts") else None
        grades = {"early": ("Gnawed", "Preserved"), "mid": ("Preserved",), "end": ("Ancient", "Preserved")}[self.stage]
        for grade in grades if part else ():
            low, high = self.p.rules["limits"].get(f"{grade} {part}", (None, None))
            if (low is None or self.have >= low) and (high is None or self.have <= high):
                return f"{grade} {part}"
        return None

    def bone_pays(self, stat):
        """Three choices are worth about three exalts."""
        if self.stage == "early" or not self.bone() or self.p.item_class == "Jewels":
            return False
        bone = self.worth([self.bone(), f"Omen of {SIDE[stat.kind]} Necromancy"])
        exalt = self.worth([self.orb("Exalted Orb"), f"Omen of {SIDE[stat.kind]} Exaltation"])
        return bone is not None and exalt is not None and bone <= 3 * exalt

    def desecrate(self, left, stat):
        bone, side = self.bone(), f"Omen of {SIDE[stat.kind]} Necromancy"
        uses, active = [bone, side], [side]
        if stat.lich:
            uses.append(stat.lich)
            active.append(stat.lich)
        why = ["The mod stays hidden until you reveal it. Then you pick one of three."]
        if stat.source == "desecrated":
            family = [s for s in self.p.stats.values() if s.source == "desecrated" and s.kind == stat.kind
                      and (not stat.lich or s.lich == stat.lich)]
            why.append(f"{len(family)} {'mod' if len(family) == 1 else 'mods'} like this can appear as a {stat.kind} here"
                       + (f" with {stat.lich} active." if stat.lich else "."))
            why.append("According to the wiki, at least one of the three is a desecration-only mod when the item level "
                       "is high enough. Not confirmed by the game files.")
            if stat.lich:
                why.append("Not confirmed: that both omens work on the same bone.")
        else:
            why.append(self.luck([stat], (stat.kind,)).replace("It adds one of", "The choices come from about"))
        why.append("If it misses, Omen of Light makes an Orb of Annulment remove only this mod. Then desecrate again.")
        why.append("Do this while a slot is open: on a full item it removes a random mod.")
        self.add("desecrate:" + stat.key, f"Desecrate it for {stat.text}",
                 f"Use {bone} with {' and '.join(active)} active, then reveal the mod at the Well of Souls.", why, uses)
        self.place(left, stat, True)

    # ---- exalts and finishing
    def exalt(self, left, stat):
        orb, omen = self.orb("Exalted Orb"), f"Omen of {SIDE[stat.kind]} Exaltation"
        same = [s for s in left if s.kind == stat.kind]
        if self.stage == "early":
            text, uses = f"Use {orb}. It adds one random mod.", [orb]
            why = [self.luck(left), f"{omen} would limit it to {stat.kind}es, if you can spare one."]
        else:
            text, uses = f"Use {orb} with {omen} active, so it only adds a {stat.kind}.", [orb, omen]
            why = [self.luck(same, (stat.kind,))]
        self.add("exalt:" + stat.key, f"Add {stat.text}", text, why + self.floor(orb), uses)
        self.place(left, stat, True)

    def repair(self):
        chaos = self.orb("Chaos Orb")
        text = "Take out a wrong mod and go back to the step you were on."
        why = ["Orb of Annulment removes one random mod. Omen of Sinistral Annulment limits it to prefixes, "
               "Omen of Dextral Annulment to suffixes.",
               f"{chaos} removes one random mod and adds another. Omen of Sinistral Erasure limits what it removes to "
               "prefixes, Omen of Dextral Erasure to suffixes.",
               "Both can hit a mod you want, so use the side where you have least to lose."]
        if self.stage == "end":
            why.append("Omen of Whittling makes a Chaos Orb remove the lowest level mod, which is often the bad one.")
        self.add("repair", "If a wrong mod lands", text, why, ["Orb of Annulment"], True)

    def extras(self):
        room = sum(self.p.limits.values()) - len(self.wanted)
        if room:
            orb = self.orb("Exalted Orb")
            self.add("fill", "Fill the slots that are left", f"Up to {room} more mod{'s' * (room > 1)} fit. "
                     f"Use {orb} for each open slot.", self.floor(orb), [orb], True)
        cls = self.p.item_class
        part = "Iron" if cls in MARTIAL | CASTER | {"Quivers"} else "Hide" if cls in ARMOUR | {"Belts"} else \
            "Gold" if cls in ("Amulets", "Rings") else None
        if self.stage == "early" or not part:
            return
        names = {"Iron": ("Sanguine", "Sovereign"), "Hide": ("Incurable", "Undying"), "Gold": ("Auric", "Eternal")}[part]
        mark = f"{names[self.stage == 'end' and self.have >= 50]} {part}"
        self.add("forgemark", "Replace the last bad mod", f"Use {mark} on a mod you don't want, then reforge the item at "
                 "the Reforging Bench. You choose what goes. What comes back is random.",
                 ["The new mod comes back fractured: it can never be changed or removed.",
                  "This doesn't work on an item that already has a fractured mod."] +
                 (["The other option is a Fracturing Orb, which locks one random mod on an item with at least four. "
                   "You can only do one of the two."] if len(self.wanted) >= 3 else []), [mark], True)

    def divine(self):
        self.add("divine", "Improve the numbers", "Use Divine Orb last. It rerolls the values of the mods, not the mods "
                 "themselves.", ["Values can also get worse. Stop when you're happy with them."], ["Divine Orb"], True)


def as_text(plan, base, stage, stats, done=()):
    lines = [f"{base}, {STAGES[stage][0].lower()}", "Stats: " + "; ".join(stats), ""]
    for number, step in enumerate(plan.steps, 1):
        mark = "x" if step.id in done else " "
        lines.append(f"[{mark}] {number}. {step.title}{' (optional)' if step.optional else ''}")
        lines.append(f"      {step.text}")
    return "\n".join(lines)


def classes(model):
    """Item classes in a sensible order."""
    order = ["weapon", "armour", "accessory", "jewel", "flask"]

    def place(name):
        found = craft.SHIELDS.get(name) or items.CATEGORIES.get(name.lower(), "")
        return order.index(found.split(".")[0]) if found.split(".")[0] in order else len(order), name
    return sorted((c for c in model.data["classes"] if c != "Fishing Rods"), key=place)


def bases(model, item_class):
    """[(base, drop level)] best first."""
    names = {b for b, homes in model.data["bases"].items() if not b.startswith("[") and any(h[0] == item_class for h in homes)}
    return sorted(((b, model.data["levels"].get(b, 1)) for b in names), key=lambda r: (-r[1], r[0]))
