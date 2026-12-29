import copy
import gc
import gzip
import json
import queue
import random
import re
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from app import craft, craft_data, craft_panel, craft_plan as cp, items  # noqa: E402

DATA = json.loads(gzip.decompress((HERE / "fixtures/craft_model.json.gz").read_bytes()))
MODEL = craft.Model(DATA)
RULE = "\n--------\n"


def item(mods=(), rarity="Rare", cls="Rings", base="Gold Ring", level=82, name="Test Loop", after=()):
    title = [name, base] if rarity in ("Rare", "Unique") else [name if rarity == "Magic" else base]
    parts = ["\n".join([f"Item Class: {cls}", f"Rarity: {rarity}", *title]), f"Item Level: {level}"]
    if mods:
        parts.append("\n".join(mods))
    return RULE.join(parts + list(after))


def read(*args, **kw):
    return craft.analyse(item(*args, **kw), MODEL)


def report(analysis):
    return {name: (usable, why) for name, usable, why, _ in craft.currency_report(analysis, MODEL)}


class RealItems(unittest.TestCase):
    def test_tiers_match_the_trade_site(self):
        """Mod names, tiers and sides on real listings, rebuilt as simple clipboard text."""
        exact = total = 0
        for entry in json.loads((HERE / "fixtures/api_items.json").read_text("utf-8")):
            raw = entry["item"]
            if raw["rarity"] != "Rare" or raw["baseType"] not in DATA["bases"]:
                continue
            lines, truth = [], set()
            for mod in raw.get("explicitMods", []):
                lines += items.clean(mod["description"]).split("\n")
                truth |= {(m["name"], m["tier"]) for m in mod["mods"]}
            a = read(lines, cls="Bows", base=raw["baseType"], level=raw["ilvl"])
            got = {(x.name, f"{x.kind[0].upper()}{x.tier}") for x in a.affixes if x.certain}
            self.assertLessEqual(got, truth)
            sides = tuple(sum(tier[0] == s for _, tier in truth) for s in "PS")
            self.assertIn(sides, a.counts)
            exact, total = exact + len(got), total + len(truth)
        self.assertGreaterEqual(total, 20)
        self.assertGreaterEqual(exact / total, 0.9)


class Reading(unittest.TestCase):
    def test_simple_text(self):
        a = read(["+84 to maximum Life", "+43% to Fire Resistance"])
        life, fire = a.affixes
        self.assertEqual((life.kind, life.tier, life.tier_count, life.certain), ("prefix", 3, 8, True))
        self.assertEqual((fire.kind, fire.tier, fire.quality), ("suffix", 1, 50))
        self.assertEqual((a.open("prefix"), a.open("suffix")), ((2, 2), (2, 2)))
        self.assertEqual(a.notes, [])

    def test_ambiguous_total_is_not_guessed(self):
        # Flat armour, increased armour and life can be made up of single mods or hybrids.
        a = read(["75% increased Armour", "+80 to maximum Life"], cls="Body Armours", base=self.armour())
        self.assertTrue(any(not x.certain for x in a.affixes))
        self.assertIn("Ctrl+Alt+C", " ".join(a.notes))
        low, high = a.used("prefix")
        self.assertLess(low, high + 1)
        self.assertEqual(a.used("suffix"), (0, 0))

    @staticmethod
    def armour():
        return next(b for b, h in DATA["bases"].items() if h[0][0] == "Body Armours")

    def test_advanced_text(self):
        a = read(['{ Prefix Modifier "Virile" (Tier: 1) — Life }', "+130(120-139) to maximum Life",
                  '{ Fractured Suffix Modifier "of Tzteosh" (Tier: 1) — Elemental, Fire, Resistance }',
                  "+41(41-45)% to Fire Resistance", "(Reminder text", "over two lines)",
                  '{ Suffix Modifier "of Nonsense" (Tier: 2) }', "Does something unheard of"])
        self.assertTrue(a.advanced)
        self.assertEqual([(x.kind, x.tier, x.source) for x in a.affixes],
                         [("prefix", 1, "explicit"), ("suffix", 1, "fractured"), ("suffix", 2, "explicit")])
        self.assertEqual((a.affixes[0].quality, a.affixes[1].quality), (53, 0))
        self.assertEqual(a.affixes[1].lines, ["+41% to Fire Resistance"])
        self.assertEqual(a.affixes[2].options, [])
        self.assertEqual(a.counts, [(1, 2)])

    def test_magic_name_settles_the_tier(self):
        a = craft.analyse(item(["+84 to maximum Life"], "Magic", name="Robust Gold Ring"), MODEL)
        self.assertEqual((a.affixes[0].tier, a.limits), (3, {"prefix": 1, "suffix": 1}))
        self.assertEqual((a.open("prefix"), a.open("suffix")), ((0, 0), (1, 1)))

    def test_item_level_limits_tiers(self):
        self.assertFalse(read(["+130 to maximum Life"], level=10).affixes[0].options)

    def test_unknown_and_tagged_mods(self):
        a = read(["+84 to maximum Life", "Something new 5", "+12% to Fire Resistance (desecrated)"])
        self.assertEqual(len(a.affixes), 3)
        self.assertEqual({x.source for x in a.affixes}, {"explicit", "desecrated"})
        self.assertEqual(a.total, (3, 3))

    def test_implicits_and_runes_take_no_slot(self):
        a = craft.analyse(item(after=["15% increased Rarity of Items found (implicit)", "+84 to maximum Life"]), MODEL)
        self.assertEqual(a.total, (1, 1))

    def test_limits(self):
        jewel = read(cls="Jewels", base="Ruby")
        self.assertEqual(jewel.limits, {"prefix": 2, "suffix": 2})
        self.assertEqual(craft.affix_limits("Normal", "Rings"), {"prefix": 0, "suffix": 0})

    def test_items_that_cannot_be_crafted(self):
        for flag, words in (("Corrupted", "Corrupted"), ("Mirrored", "Mirrored"), ("Sanctified", "sanctified"),
                            ("Unidentified", "Identify")):
            self.assertIn(words, read(["+84 to maximum Life"], after=[flag]).blocked)
        self.assertIn("Unique", read(["+84 to maximum Life"], "Unique").blocked)
        for text, words in ((item(cls="Waystones", base="Waystone (Tier 2)"), "covers equipment"),
                            (item(cls="Rings", base="Made Up Ring"), "isn't in the crafting data"),
                            ("Item Class: Stackable Currency\nRarity: Currency\nChaos Orb", "covers equipment"),
                            ("hello", "isn't a PoE2 item")):
            with self.subTest(text), self.assertRaisesRegex(craft.CraftError, words):
                craft.analyse(text, MODEL)

    def test_worst_case_is_quick(self):
        start = time.perf_counter()
        read(["75% increased Armour", "+150 to Armour", "+120 to maximum Life", "+30 to Strength"],
             cls="Body Armours", base=self.armour())
        self.assertLess(time.perf_counter() - start, 2)


class Rolling(unittest.TestCase):
    def test_what_can_roll(self):
        a = read(["+84 to maximum Life"], level=40)
        rolls = {r.type: r for r in craft.rollable(a, MODEL)}
        self.assertEqual(rolls["IncreasedLife"].blocked, "already on the item")
        fire = rolls["FireResistance"]
        self.assertEqual((fire.blocked, len(fire.tiers), len(fire.available)), ("", 8, 4))
        self.assertEqual(MODEL.mods[fire.tiers[0]]["level"], 82)
        low = {r.type: r for r in craft.rollable(read(level=5), MODEL)}
        self.assertEqual(low["AllResistances"].blocked, "needs item level 12")

    def test_group_clash(self):
        bow = next(b for b, h in DATA["bases"].items() if h[0][0] == "Bows")
        a = read(["+300 to Accuracy Rating"], cls="Bows", base=bow)
        self.assertTrue(all(r.blocked for r in craft.rollable(a, MODEL)
                            if set(MODEL.mods[r.tiers[0]]["groups"]) & {"IncreasedAccuracy"}))

    def test_a_mod_can_rule_out_others(self):
        rollable = {i for p in DATA["classes"]["Wands"].values() for ids in p["prefix"].values() for i in ids}
        source = next(i for i in sorted(rollable) if "no_cold_spell_mods" in DATA["mods"][i]["adds"])
        base = next(b for b, h in DATA["bases"].items() if h[0][0] == "Wands" and any(
            source in ids for ids in DATA["classes"]["Wands"][h[0][1]]["prefix"].values())
            and any("no_cold_spell_mods" in dict(DATA["mods"][i]["spawn"])
                    for k in craft.KINDS for ids in DATA["classes"]["Wands"][h[0][1]][k].values() for i in ids))
        a = read(cls="Wands", base=base)
        before = {r.key for r in craft.rollable(a, MODEL) if not r.blocked}
        a.affixes = [craft.Affix(["x"], kind="prefix", options=[source], certain=True, same_type=True)]
        ruled = [r for r in craft.rollable(a, MODEL) if r.blocked.startswith("ruled out")]
        self.assertTrue(ruled)
        self.assertTrue(all(r.key in before for r in ruled))

    def test_no_odds_in_the_data(self):
        self.assertFalse(craft_data.has_real_weights(DATA))


class Currency(unittest.TestCase):
    def test_by_rarity(self):
        normal, magic = report(read(rarity="Normal")), report(read(["+84 to maximum Life"], "Magic", name="Robust Gold Ring"))
        rare = report(read(["+84 to maximum Life"]))
        for name, wanted in {"Orb of Transmutation": (True, False, False), "Orb of Alchemy": (True, True, False),
                             "Orb of Augmentation": (False, True, False), "Regal Orb": (False, True, False),
                             "Exalted Orb": (False, False, True), "Chaos Orb": (False, False, True),
                             "Orb of Annulment": (False, True, True), "Orb of Chance": (True, False, False),
                             "Preserved Collarbone": (False, False, True), "Preserved Rib": (False, False, False),
                             "Armourer's Scrap": (False, False, False), "Vaal Orb": (True, True, True),
                             "Architect's Orb": (False, False, False)}.items():
            self.assertEqual((normal[name][0], magic[name][0], rare[name][0]), wanted, name)
        self.assertIn("suffix", magic["Orb of Augmentation"][1])

    def test_full_fractured_and_corrupted(self):
        six = ["+84 to maximum Life", "+100 to maximum Mana", "+100 to Evasion Rating",
               "+43% to Fire Resistance", "+43% to Cold Resistance", "+43% to Lightning Resistance"]
        full = read(six)
        self.assertEqual(full.total, (6, 6))
        self.assertEqual(report(full)["Exalted Orb"][0], False)
        self.assertEqual(report(full)["Fracturing Orb"][0], True)
        self.assertEqual(report(read(six[:3]))["Fracturing Orb"][0], False)
        self.assertEqual(report(read([six[0] + " (fractured)", *six[1:]], after=["Fractured Item"]))["Fracturing Orb"][0], False)
        corrupted = report(read(six, after=["Corrupted"]))
        self.assertEqual([n for n, (ok, _) in corrupted.items() if ok is not False], ["Architect's Orb"])

    def test_flasks_never_become_rare(self):
        rows = report(read(rarity="Normal", cls="Life Flasks", base="Lesser Life Flask"))
        self.assertFalse(rows["Orb of Alchemy"][0])
        self.assertTrue(rows["Orb of Transmutation"][0])


class Targets(unittest.TestCase):
    def plan(self, analysis, **wanted):
        rolls = craft.rollable(analysis, MODEL)
        keys = {r.type: r.key for r in rolls}
        return craft.plan(analysis, MODEL, {keys[k]: v for k, v in wanted.items()}, rolls)

    def test_fits_and_next_step(self):
        p = self.plan(read(["+84 to maximum Life"]), IncreasedLife=3, FireResistance=1)
        self.assertEqual((p.problems, p.item_level, len(p.met), len(p.missing)), ([], 82, 1, 1))
        self.assertIn("Exalted Orb", p.steps[0])
        self.assertIn("Dextral Exaltation", p.steps[1])

    def test_problems(self):
        low = self.plan(read(level=50), FireResistance=1)
        self.assertIn("Needs item level 82, this item is 50", low.problems[0])
        self.assertEqual(low.steps, [])
        many = self.plan(read(), FireResistance=8, ColdResistance=8, LightningResistance=8, Strength=8)
        self.assertIn("You picked 4 suffixes", many.problems[0])
        worse = self.plan(read(["+84 to maximum Life"]), IncreasedLife=1)
        self.assertIn("at tier 3", worse.problems[0])
        self.assertIn("Corrupted", self.plan(read(after=["Corrupted"]), Strength=8).problems[0])

    def test_steps_by_rarity(self):
        self.assertIn("Transmutation", self.plan(read(rarity="Normal"), Strength=8).steps[0])
        magic = read(["+84 to maximum Life"], "Magic", name="Robust Gold Ring")
        self.assertIn("there is room", self.plan(magic, Strength=8).steps[0])
        self.assertIn("wrong side", self.plan(magic, IncreasedMana=12).steps[0])
        full = read(["+43% to Fire Resistance", "+43% to Cold Resistance", "+43% to Lightning Resistance"])
        self.assertIn("no open suffix", self.plan(full, Strength=8).steps[0])


class Data(unittest.TestCase):
    RAW = ({"L1": {"name": "Hale", "generation_type": "prefix", "required_level": 1, "groups": ["Life"], "domain": "item",
                   "text": "+(1-2) to [Life|maximum Life]", "type": "Life", "adds_tags": [],
                   "spawn_weights": [{"tag": "ring", "weight": 1}]}},
           {"r": {"name": "Gold Ring", "release_state": "released", "properties": {}},
            "c": {"name": "Chaos Orb", "release_state": "released",
                  "properties": {"description": "Removes [A|a]", "directions": None}},
            "f": {"name": "Jagged Fossil", "release_state": "released", "properties": {"description": "Old game"}}},
           {"Rings": {"ring,default": {"bases": ["r"], "mods": {"prefix": {"Life": {"L1": 1}}}}}})

    def test_build_cache_refresh_and_offline(self):
        now, calls, broken = [1e9], [], [False]

        def download(name):
            calls.append(name)
            if broken[0]:
                raise OSError("offline")
            return copy.deepcopy(self.RAW[craft_data.FILES.index(name)])
        with tempfile.TemporaryDirectory() as folder:
            store = craft_data.CraftData(folder, download, lambda: now[0])
            model = store.load()
            self.assertEqual(model["mods"]["L1"]["text"], "+(1-2) to maximum Life")
            self.assertEqual(list(model["currency"]), ["Chaos Orb"])
            store.load()
            self.assertEqual(len(calls), 3)
            now[0] += craft_data.MAX_AGE + 1
            broken[0] = True
            self.assertEqual(store.load()["bases"], model["bases"])
            self.assertTrue(store.stale)
            store.path.write_bytes(b"junk")
            with self.assertRaisesRegex(craft_data.DataError, "Check your connection"):
                store.load()
            broken[0] = False
            store.load()
            self.assertFalse(store.stale)


PRICES = {"Divine Orb": 365.0, "Greater Exalted Orb": 10.0, "Greater Essence of Abrasion": 3.0,
          "Blacksmith's Whetstone": 2.0, "Greater Orb of Transmutation": 0.5, "Omen of Sinistral Exaltation": 20.0}
HAMMER = ["normal:prefix:LocalPhysicalDamage", "normal:prefix:LocalPhysicalDamagePercent",
          "normal:suffix:GlobalIncreaseMeleeSkillGemLevelWeapon"]


def planner(cls, base=None):
    return cp.Planner(MODEL, cls, base or cp.bases(MODEL, cls)[0][0])


class Essences(unittest.TestCase):
    def test_every_class_phrase_is_known(self):
        for name, essence in craft_data.load_rules()["essences"].items():
            for phrase in essence["gives"]:
                for word in re.split(r",| or ", phrase):
                    self.assertIn(word.strip(), cp.WORDS, name)

    def test_real_tooltips_find_the_right_mod(self):
        """Tooltips copied from the game, against the mods in the game export."""
        for cls, stat, essence, tier in (
                ("Two Hand Maces", "LocalPhysicalDamage", "Greater Essence of Abrasion", 3),
                ("Rings", "FireResistance", "Greater Essence of Insulation", 3),
                ("Rings", "ChaosResistance", "Greater Essence of Ruin", 3)):
            p = planner(cls)
            key = next(k for k in p.essences if k.split(":")[2] == stat)
            mod = dict(p.essences[key])[essence]
            self.assertEqual(p.stats[key].tiers.index(mod) + 1, tier, essence)
        mace = planner("Two Hand Maces")
        extra = next(s for s in mace.stats.values() if s.source == "essence" and "Extra Physical" in s.text)
        self.assertEqual(mace.essences[extra.key][0][0], "Perfect Essence of Abrasion")


class Planning(unittest.TestCase):
    def steps(self, plan):
        return [s.id.split(":")[0] for s in plan.steps]

    def test_the_linked_example(self):
        p = planner("Two Hand Maces", "Giant Maul")
        plan = p.plan(HAMMER, "mid", None, PRICES.get)
        self.assertEqual(self.steps(plan), ["base", "quality", "transmute", "essence", "exalt", "exalt", "repair", "fill",
                                            "forgemark", "divine"])
        uses = {s.id.split(":")[0] + s.id[-3:]: s.uses for s in plan.steps}
        self.assertEqual(uses["essencence"], ["Greater Essence of Abrasion"])
        self.assertIn(["Greater Exalted Orb", "Omen of Sinistral Exaltation"], uses.values())
        self.assertIn(["Greater Exalted Orb", "Omen of Dextral Exaltation"], uses.values())
        self.assertEqual((plan.item_level, plan.difficulty), (75, "Medium"))
        self.assertAlmostEqual(plan.cost, 2 + 0.5 + 3 + 10 + 20 + 10)
        self.assertEqual(plan.unpriced, ["Omen of Dextral Exaltation"])
        self.assertIsNone(p.plan(HAMMER, "mid").cost)
        text = " ".join(line for s in plan.steps for line in s.why)
        self.assertNotRegex(text, r"\d+% (chance|odds)|1 in \d+")
        self.assertIn("The game hides how likely", text)

    def test_every_class_stage_and_stat(self):
        """Any legal choice gives a plan whose required steps place every stat once and use currency that exists."""
        rules = craft_data.load_rules()
        known = set(DATA["currency"]) | set(DATA["omens"]) | set(DATA["essences"]) | set(rules["limits"])
        rng = random.Random(4)
        for cls in cp.classes(MODEL):
            p = planner(cls)
            for stage in cp.STAGES:
                for _ in range(12):
                    picked = []
                    for key in rng.sample(sorted(p.stats), min(len(p.stats), 14)):
                        if len(picked) < rng.randint(1, 6) and not p.refuse(picked, key):
                            picked.append(key)
                    plan = p.plan(picked, stage, None, lambda n: 1.0)
                    with self.subTest(cls=cls, stage=stage, picked=picked):
                        ids = [s.id for s in plan.steps]
                        self.assertEqual(len(ids), len(set(ids)))
                        self.assertEqual(ids[0], "base")
                        self.assertEqual(ids[-1], "divine")
                        self.assertLessEqual({n for s in plan.steps for n in s.uses} - known, set())
                        self.assertIsNotNone(plan.cost)
                        if p.rare:
                            self.assertLessEqual(ids.index("transmute") if "transmute" in ids else 0, len(ids))
                            for key in picked:
                                source = p.stats[key].source
                                if source == "essence":
                                    self.assertIn("perfect:" + key, ids)
                                if source == "desecrated":
                                    self.assertIn("desecrate:" + key, ids)
                        else:
                            self.assertFalse({"regal", "alchemy", "essence"} & set(ids))

    def test_grades_respect_item_level(self):
        rules = craft_data.load_rules()["limits"]
        for cls in ("Rings", "Body Armours", "Wands", "Jewels"):
            p = planner(cls)
            for level in (1, 36, 50, 66, 82):
                picked = []
                for key in p.stats:
                    if len(picked) < 3 and not p.refuse(picked, key, level):
                        picked.append(key)
                for stage in cp.STAGES:
                    for step in p.plan(picked, stage, level).steps:
                        for name in step.uses:
                            low, high = rules.get(name, (None, None))
                            self.assertFalse(low and "Forge" not in step.id and step.id != "forgemark" and level < low, (name, level))
                            self.assertFalse(high and level > high, (name, level))

    def test_routes(self):
        ring = planner("Rings")
        fire = next(k for k in ring.stats if k.endswith(":FireResistance"))
        self.assertIn("essence", self.steps(ring.plan([fire], "mid")))
        abyss = next(k for k, s in ring.stats.items() if s.source == "desecrated" and s.lich)
        plan = ring.plan([abyss], "end")
        step = next(s for s in plan.steps if s.id.startswith("desecrate"))
        self.assertEqual(step.uses[0], "Ancient Collarbone")
        self.assertIn(ring.stats[abyss].lich, step.uses)
        body = planner("Body Armours")
        self.assertIn("Preserved Rib", [n for k in [next(k for k, s in body.stats.items() if s.source == "desecrated")]
                                        for s in body.plan([k], "mid").steps for n in s.uses])
        jewel = planner("Jewels", "Ruby")
        keys = []
        for key in jewel.stats:
            if len(keys) < 3 and jewel.stats[key].source == "normal" and not jewel.refuse(keys, key):
                keys.append(key)
        self.assertNotIn("alchemy", self.steps(jewel.plan(keys, "early")))  # four mods would leave no room
        maul = planner("Two Hand Maces", "Giant Maul")
        bare = [k for k, s in maul.stats.items() if s.source == "normal" and k not in maul.essences]
        keys3 = []
        for key in bare:
            if len(keys3) < 3 and not maul.refuse(keys3, key):
                keys3.append(key)
        self.assertIn("alchemy", self.steps(maul.plan(keys3, "early")))
        self.assertIn("regal", self.steps(jewel.plan(keys, "mid")))
        self.assertNotIn("forgemark", self.steps(jewel.plan(keys, "mid")))

    def test_plain_stat_names(self):
        p = planner("Two Hand Maces", "Giant Maul")
        self.assertEqual([p.stats[k].text for k in HAMMER],
                         ["Adds Physical Damage", "Increased Physical Damage", "Level of all Melee Skills"])
        for cls in cp.classes(MODEL):
            q = planner(cls)
            names = [(s.kind, s.text) for s in q.stats.values() if "#" not in s.text]
            self.assertEqual(len(names), len(set(names)), cls)

    def test_refusals(self):
        p = planner("Two Hand Maces", "Giant Maul")
        self.assertIn("already picked", p.refuse(HAMMER, HAMMER[0]))
        prefixes = []
        for key, stat in p.stats.items():
            if stat.kind == "prefix" and not p.refuse(prefixes, key):
                prefixes.append(key)
        self.assertEqual(len(prefixes), 3)
        other = next(k for k, s in p.stats.items() if s.kind == "prefix" and k not in prefixes)
        self.assertIn("holds 3 prefixes", p.refuse(prefixes, other))
        clash = [(a, b) for a in p.stats.values() for b in p.stats.values() if a is not b and a.groups & b.groups]
        for a, b in clash[:5]:
            self.assertIn("same item as", p.refuse([a.key], b.key))
        abyss = [k for k, s in p.stats.items() if s.source == "desecrated"]
        self.assertIn("only be desecrated once", p.refuse(abyss[:1], next(k for k in abyss if k != abyss[0])))
        self.assertIn("needs item level", p.refuse([], abyss[0], 40))
        with self.assertRaises(craft.CraftError):
            cp.Planner(MODEL, "Rings", "Made Up Ring")

    def test_low_item_level_lowers_the_tiers(self):
        p = planner("Two Hand Maces", "Giant Maul")
        plan = p.plan(HAMMER[1:2], "end", 62)
        self.assertLessEqual(plan.item_level, 62)
        self.assertNotIn("Perfect Orb of Transmutation", [n for s in plan.steps for n in s.uses])


class Config(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value):
        self[key] = json.loads(json.dumps(value))


class Ctx:
    def __init__(self):
        self.queue, self.status, self.config = queue.SimpleQueue(), [], Config()

    def post(self, fn):
        self.queue.put(fn)

    def set_status(self, text, error=False):
        self.status.append((text, error))


class Store:
    stale = False

    def load(self):
        return DATA


class Panel(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("420x640+0+0")
        self.root.attributes("-alpha", 0.0)
        self.ctx = Ctx()
        gc.collect()
        self.panel = self.make()

    def make(self):
        panel = craft_panel.CraftPanel(self.root, self.ctx, Store(), lambda: PRICES.get)
        panel.pack(fill="both", expand=True)
        self.root.update()
        self.run_until(lambda: panel.planner.model and panel.planner.priced_at)
        return panel

    def run_until(self, ready):
        end = time.time() + 20
        while not ready():
            self.assertLess(time.time(), end)
            while not self.ctx.queue.empty():
                self.ctx.queue.get()()
            self.root.update()
            time.sleep(0.005)

    def tearDown(self):
        self.panel.close()
        self.root.destroy()
        gc.collect()

    def feed(self, text):
        self.panel.mode("item")
        self.panel.set_item(text)
        self.ctx.queue.get(timeout=20)()
        self.root.update()

    def shown(self, view=None):
        if view:
            self.panel.show(view)
        return self.panel.text.get("1.0", "end")

    def test_every_view(self):
        self.assertIn("Ctrl+Alt+C", self.shown())
        self.feed(item(["+84 to maximum Life", "+43% to Fire Resistance"]))
        self.assertIn("Prefixes: 2 of 3 open", self.shown("item"))
        self.assertIn("Tier 3 of 8", self.shown())
        self.assertIn("Works on this item", self.shown("currency"))
        self.panel.search.insert(0, "cold res")
        text = self.shown("mods")
        self.assertIn("Cold Resistance", text)
        self.assertNotIn("Strength", text)
        roll = next(r for r in self.panel.rolls if r.type == "ColdResistance")
        self.panel._click(lambda: self.panel.toggle(roll))
        self.assertIn("☑", self.shown())
        target = self.shown("target")
        self.assertIn("These mods fit together", target)
        self.assertIn("Odds aren't shown", target)
        self.assertNotRegex(target, r"\d+(\.\d+)?% chance")
        for size in ("340x360", "900x900"):
            self.root.geometry(size)
            self.root.update()

    def test_targets_survive_a_new_copy_of_the_base(self):
        self.feed(item())
        self.panel.toggle(self.panel.rolls[0])
        self.feed(item(["+84 to maximum Life"]))
        self.assertEqual(len(self.panel.wanted), 1)
        self.feed(item(cls="Jewels", base="Ruby"))
        self.assertEqual(self.panel.wanted, {})

    def test_planner_from_clicks_to_saved_steps(self):
        view = self.panel.planner
        page = view.page
        self.assertIn("What are you crafting?", page.region_text("item"))
        page.click("item", " Two Hand Maces ")
        page.entries["base"].insert(0, "giant maul")
        view._draw_item_list()
        page.click("bases", "Giant Maul")
        self.assertEqual((view.item_class, view.base, view.choosing), ("Two Hand Maces", "Giant Maul", False))
        self.assertIn("drops from level 61", page.region_text("item"))
        for words in ("adds physical", "increased physical", "melee skills"):
            page.entries["stat"].delete(0, "end")
            page.entries["stat"].insert(0, words)
            view._draw_stats()
            page.click("stats", {"adds physical": "Adds Physical Damage", "increased physical": "Increased Physical Damage",
                                 "melee skills": "Level of all Melee"}[words])
        self.assertEqual(set(view.stats), set(HAMMER))
        self.assertIn("2 of 3 prefixes and 1 of 3 suffixes", page.region_text("stage"))
        plan = page.region_text("plan")
        for words in ("Greater Essence of Abrasion", "Medium", "Not included: the base, retries", "No price for"):
            self.assertIn(words, plan)
        page.click("plan", "☐")
        self.assertEqual(view.done, {"base"})
        page.click("plan", "Show all details")
        self.assertIn("The game hides how likely", page.region_text("plan"))
        page.click("plan", "Copy steps")
        copied = self.panel.clipboard_get()
        self.assertIn("[x] 1. Get a white Giant Maul", copied)
        page.click("stage", " Endgame ")
        self.assertIn("Perfect Exalted Orb", page.region_text("plan"))
        self.panel.close()
        self.panel.destroy()
        self.panel = self.make()
        view = self.panel.planner
        self.assertEqual((view.base, view.stage, view.done, set(view.stats)), ("Giant Maul", "end", {"base"}, set(HAMMER)))
        view.page.click("stage", "✕")
        self.assertEqual(len(view.stats), 2)
        view.page.click("plan", "Reset")
        self.assertEqual((view.stats, view.done, view.page.region_text("plan")), ([], set(), ""))

    def test_refused_stat_is_explained(self):
        view = self.panel.planner
        view.choose_base("Two Hand Maces", "Giant Maul", 40)
        view._filter("All")
        view.pick(next(k for k, s in view.planner.stats.items() if s.source == "desecrated"))
        self.assertEqual(view.stats, [])
        self.assertIn("needs item level", view.page.region_text("stage"))

    def test_plan_from_the_last_item(self):
        self.feed(item(["+84 to maximum Life"], level=52))
        self.panel.plan_button.invoke()
        self.root.update()
        view = self.panel.planner
        self.assertEqual((view.item_class, view.base, view.item_level), ("Rings", "Gold Ring", 52))
        self.assertTrue(view.winfo_ismapped())
        self.assertIn("Item level 52, from your item", view.page.region_text("item"))

    def test_bad_saved_plan_and_failed_download(self):
        self.ctx.config["craft_plan"] = {"class": "Rings", "base": "Gone", "stage": 5, "stats": [1, "x"], "level": "a", "done": 3}
        panel = self.make()
        self.assertEqual((panel.planner.base, panel.planner.stats), ("", []))
        panel.close()
        panel.destroy()
        self.panel.pack_forget()

        class Broken:
            stale = False

            def load(self):
                raise craft_data.DataError("Couldn't download the crafting data.")
        broken = craft_panel.CraftPanel(self.root, self.ctx, Broken(), lambda: PRICES.get)
        broken.pack()
        self.run_until(lambda: broken.planner.problem)
        self.assertIn("Try again", broken.planner.page.region_text("item"))
        broken.close()

    def test_errors_stale_results_and_paste(self):
        self.feed("hello")
        self.assertIn("isn't a PoE2 item", self.shown())
        self.panel.show("mods")
        self.panel._done(self.panel.generation - 1, None, "old")
        self.assertNotIn("old", self.shown())
        self.panel.clipboard_get = lambda: "my secret"
        self.panel.paste()
        self.assertTrue(self.ctx.status[-1][1])
        self.assertNotIn("secret", self.ctx.status[-1][0])
        self.feed(item(["+84 to maximum Life"], after=["Corrupted"]))
        self.assertIn("Corrupted items", self.shown("item"))


if __name__ == "__main__":
    unittest.main()
