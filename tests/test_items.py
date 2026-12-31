import gzip
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import items  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def load(name):
    with gzip.open(FIXTURES / (name + ".json.gz"), "rb") as file:
        return json.load(file)["result"]


STATS = load("stats")
INDEX = items.StatIndex(STATS)
BASES = {e["type"] for g in load("items") for e in g["entries"]}
API_ITEMS = [x["item"] for x in json.loads((FIXTURES / "api_items.json").read_text("utf-8"))]
CLASS_OF = {"bow": "Bows", "Waystone": "Waystones"}


def item_class(raw):
    base = raw["baseType"]
    return "Waystones" if "Waystone" in base else "Bows" if base.lower().endswith("bow") else "Body Armours"


def clipboard(raw):
    """Real API item in the clipboard's layout (the layout itself is hand-made)."""
    clean = items.clean
    parts = [["Item Class: " + item_class(raw), "Rarity: " + raw["rarity"]]
             + ([raw["name"]] if raw.get("name") else []) + [raw["typeLine"]]]
    parts.append(["%s: %s" % (clean(p["name"]), p["values"][0][0]) if p["values"] else clean(p["name"])
                  for p in raw["properties"]] or ["Armour: 1"])
    parts.append(["Item Level: %d" % raw["ilvl"]])
    if raw.get("implicitMods"):
        parts.append([clean(m["description"]) + " (implicit)" for m in raw["implicitMods"]])
    if raw.get("explicitMods"):
        parts.append([clean(m["description"]) for m in raw["explicitMods"]])
    if raw.get("corrupted"):
        parts.append(["Corrupted"])
    return "\r\n--------\r\n".join("\r\n".join(p) for p in parts)


def parse(text):
    return items.parse(text, INDEX, BASES)


ADVANCED = """Item Class: Rings
Rarity: Rare
Gale Eye
Gold Ring
--------
Requires: Level 40
--------
Item Level: 53
--------
{ Implicit Modifier }
11(6-15)% increased Rarity of Items found (implicit)
--------
{ Prefix Modifier "Crackling" (Tier: 6) — Damage, Elemental, Lightning, Attack }
Adds 1 to 23(23-27) Lightning damage to Attacks
{ Fractured Prefix Modifier "Robust" (Tier: 3) — Life }
+84(80-99) to maximum Life (fractured)
(Maximum Life is how much damage
you can take)
{ Desecrated Suffix Modifier "of the Brute" (Tier: 8) — Attribute }
+5(5-8) to Strength (desecrated)
{ Suffix Modifier "of Nonsense" (Tier: 1) }
Wibbles 5 enemies sideways
--------
Fractured Item
--------
Note: ~b/o 1 alch
"""


class ApiItems(unittest.TestCase):
    def test_every_mod_gets_the_id_the_trade_site_gives_it(self):
        checked = 0
        for raw in API_ITEMS:
            item = parse(clipboard(raw))
            self.assertEqual(item.base, raw["baseType"])
            self.assertTrue(item.base_known, item.base)
            self.assertEqual(item.item_level, raw["ilvl"])
            self.assertEqual(item.corrupted, bool(raw.get("corrupted")))
            self.assertEqual(item.rarity, raw["rarity"])
            expected = [m["hash"][5:] for k in ("implicitMods", "explicitMods") for m in raw.get(k, [])]
            self.assertEqual(len(item.mods), len(expected))
            for mod, stat_id in zip(item.mods, expected):
                self.assertIn(stat_id, mod.stat_ids, mod.text)
                checked += 1
        self.assertGreater(checked, 50)

    def test_every_trade_stat_can_be_found_from_its_own_text(self):
        for group in STATS:
            if group["id"] == "pseudo":
                continue
            for entry in group["entries"]:
                text = items.STAT_SUFFIX.sub("", entry["text"]).replace("#", "17")
                self.assertTrue(INDEX.match(text, group["id"], "Rings").searchable, entry["text"])


class Matching(unittest.TestCase):
    def test_local_and_global_follow_the_item_class(self):
        for text, local, other in (("12% increased Attack Speed", "Bows", "Gloves"),
                                   ("+50 to Accuracy Rating", "Spears", "Rings"),
                                   ("+40 to maximum Energy Shield", "Foci", "Amulets"),
                                   ("20% increased Armour", "Helmets", "Belts")):
            a, b = INDEX.match(text, "explicit", local), INDEX.match(text, "explicit", other)
            self.assertEqual((len(a.stat_ids), len(b.stat_ids)), (1, 1))
            self.assertNotEqual(a.stat_ids, b.stat_ids, text)
        self.assertEqual(INDEX.match("12% increased Attack Speed", "explicit", "Bows").stat_ids,
                         ["explicit.stat_210067635"])

    def test_inverted_wording(self):
        mod = INDEX.match("25% reduced Attack Speed", "explicit", "Bows")
        self.assertTrue(mod.inverted)
        self.assertEqual((mod.stat_ids, mod.value), (["explicit.stat_210067635"], 25))
        plain = INDEX.match("20% reduced Flask Charges used", "explicit", "Belts")
        self.assertFalse(plain.inverted)

    def test_values(self):
        self.assertEqual(INDEX.match("Adds 8 to 11 Physical Damage", "explicit", "Bows").value, 9.5)
        self.assertEqual(INDEX.match("+84 to maximum Life", "explicit", "Rings").default_min(), 75)
        self.assertEqual(INDEX.match("Leeches 7.1% of Physical Damage as Life", "explicit", "Bows").default_min(), 6.4)
        self.assertEqual(items.Mod("x", value=-10).default_min(), -11)

    def test_fixed_numbers_must_agree(self):
        text = next(e["text"] for e in STATS[1]["entries"] if "within 2 metres of the enemy killed" in e["text"])
        good = INDEX.match(text.replace("#", "30"), "explicit")
        self.assertEqual(good.value, 30)
        self.assertFalse(INDEX.match(text.replace("#", "30").replace("2 metres", "9 metres"), "explicit").searchable)

    def test_same_text_for_several_stats_keeps_all(self):
        self.assertEqual(len(INDEX.match("+50 to Spirit", "explicit", "Body Armours").stat_ids), 2)


class HandWritten(unittest.TestCase):
    def test_advanced_description(self):
        item = parse(ADVANCED)
        self.assertEqual([m.kind for m in item.mods],
                         ["implicit", "explicit", "fractured", "desecrated", "explicit"])
        self.assertEqual([m.value for m in item.mods], [11, 12, 84, 5, None])
        self.assertEqual([m.searchable for m in item.mods], [True, True, True, True, False])
        self.assertEqual(item.mods[4].text, "Wibbles 5 enemies sideways")
        self.assertEqual(item.notes, ["Note: ~b/o 1 alch"])
        self.assertIn("fractured", item.flags)

    def test_unmatched_mod_in_simple_text_is_kept(self):
        item = parse("Item Class: Rings\nRarity: Rare\nGale Eye\nGold Ring\n--------\nItem Level: 53\n--------\n"
                     "+84 to maximum Life\nWibbles 5 enemies sideways")
        self.assertEqual([m.searchable for m in item.mods], [True, False])

    def test_flavour_text_is_a_note_not_a_mod(self):
        item = parse("Item Class: Body Armours\nRarity: Unique\nBramblejack\nRusted Cuirass\n--------\nArmour: 30\n"
                     "--------\nItem Level: 20\n--------\n+87 to maximum Life\nCannot Evade Enemy Attacks\n--------\n"
                     "Safety cannot be found\nin solitude.\n--------\nCorrupted")
        self.assertEqual((item.name, item.base), ("Bramblejack", "Rusted Cuirass"))
        self.assertEqual([m.searchable for m in item.mods], [True, True])
        self.assertEqual(len(item.notes), 2)
        self.assertTrue(item.corrupted)

    def test_wrapped_mod(self):
        entry = next(e for e in STATS[1]["entries"] if e["text"].startswith("Ignites you inflict spread"))
        item = parse("Item Class: Rings\nRarity: Rare\nGale Eye\nGold Ring\n--------\nItem Level: 53\n--------\n"
                     "+84 to maximum Life\n" + entry["text"])
        self.assertEqual(len(item.mods), 2)
        self.assertEqual(item.mods[1].stat_ids, [entry["id"]])

    def test_normal_superior_item(self):
        item = parse("Item Class: Bows\nRarity: Normal\nSuperior Artillery Bow\n--------\nQuality: +10% (augmented)\n"
                     "Attacks per Second: 1.15\n--------\nRequires: Level 45, 80 Dex\n--------\nSockets: S S\n--------\n"
                     "Item Level: 50\n--------\nBow Rain Skills fire 50% increased number of Projectiles (implicit)")
        self.assertEqual((item.base, item.quality, item.sockets), ("Artillery Bow", 10, 2))
        self.assertEqual(item.mods[0].stat_ids, ["implicit.stat_625824234"])

    def test_unidentified(self):
        item = parse("Item Class: Rings\nRarity: Rare\nGold Ring\n--------\nItem Level: 80\n--------\nUnidentified")
        self.assertFalse(item.identified)
        self.assertEqual((item.base, item.mods), ("Gold Ring", []))

    def test_currency(self):
        item = parse("Item Class: Stackable Currency\nRarity: Currency\nDivine Orb\n--------\nStack Size: 1,012/10\n"
                     "--------\nRandomises the values of modifiers\n--------\nRight click this item then left click")
        self.assertEqual((item.kind, item.base, item.base_known, item.stack), ("currency", "Divine Orb", True, 1012))
        self.assertEqual(item.mods, [])
        self.assertEqual(len(item.notes), 2)

    def test_gems(self):
        item = parse("Item Class: Skill Gems\nRarity: Gem\nBlink\n--------\nSpell, Movement\nLevel: 19 (Max)\n"
                     "Quality: +20% (augmented)\n--------\nRequires: Level 78\n--------\nSockets: G G G \n--------\n"
                     "Teleport to a location.\n--------\nCorrupted")
        self.assertEqual((item.kind, item.gem_level, item.quality, item.sockets, item.corrupted),
                         ("gem", 19, 20, 3, True))
        uncut = parse("Item Class: Uncut Skill Gems\nRarity: Currency\nUncut Skill Gem\n--------\nLevel: 4\n--------\n"
                      "Item Level: 4\n--------\nCreates a Skill Gem")
        self.assertEqual(uncut.base, "Uncut Skill Gem (Level 4)")

    def test_not_an_item(self):
        for text in ("", "hello", "--------", "https://example.com"):
            with self.assertRaises(items.ItemError):
                parse(text)


TABLET = """Item Class: Tablet
Rarity: Magic
Challenger's Breach Tablet of the Invasion
--------
Item Level: 66
--------
{ Implicit Modifier }
Adds an Otherworldy Breach to a Map
10 uses remaining
--------
{ Prefix Modifier "Challenger's" (Tier: 1) }
Monsters have 14(10-15)% increased Effectiveness
{ Suffix Modifier "of the Invasion" (Tier: 1) }
Unstable Breaches in Map spawn 2(1-2) additional Rare Monsters when Stabilised
--------
Can be used in a personal Map Device to add modifiers to a Map."""


class Counted(unittest.TestCase):
    """Trade words these for one only."""

    def test_tablet(self):
        item = parse(TABLET)
        self.assertEqual([m.searchable for m in item.mods], [True] * 3)
        uses, _effect, rares = item.mods
        self.assertTrue(uses.uses_left)
        self.assertEqual((uses.default_min(), rares.default_min()), (10, 2))
        self.assertEqual(rares.stat_ids, INDEX.match("Unstable Breaches in Map spawn an additional Rare Monster when Stabilised", "explicit").stat_ids)

    def test_more_than_one(self):
        for text, value in (("Breach Hives in Map have 3 additional waves of Hiveborn Monsters", 3),
                            ("Unstable Breaches in Map take 120 additional seconds to collapse after timer is filled", 120),
                            ("Expeditions contain 2 buried Strongboxes in Map", 2), ("Map contains 2 additional Shrines", 2),
                            ("Ritual Altars in Map allow rerolling Favours 2 additional times", 2)):
            mod = INDEX.match(text, "explicit", "Tablet")
            self.assertEqual((mod.searchable, mod.value), (True, value), text)

    def test_mod_name_is_not_its_kind(self):
        text = TABLET.replace("of the Invasion", "of Runes").replace("Unstable Breaches in Map spawn 2(1-2) additional Rare Monsters when Stabilised",
                                                                      "Map contains 16(15-25)% increased number of Runic Monster Markers")
        self.assertEqual([m.kind for m in parse(text).mods], ["implicit", "explicit", "explicit"])

    def test_other_wordings_stay_apart(self):
        self.assertFalse(INDEX.match("Unstable Breaches in Map eat 2 additional Rare Monsters", "explicit").searchable)


if __name__ == "__main__":
    unittest.main()
