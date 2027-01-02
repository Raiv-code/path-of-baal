"""Rebuilds app/farm_breach.json (the Genesis Tree and the Breach atlas tree), farm_delirium.json, farm_ritual.json and farm_abyss.json, with the best points for each thing to farm.
Usage: python tools/build_farm.py BrequelTree.min.json Atlas.min.json
Both come from https://repoe-fork.github.io/poe2/passive_skill_trees/ (the game's own data; Brequel is its name for the Genesis Tree).

The game doesn't say how likely each drop is, so a plan is the set of points with the highest score: how much the points
multiply what you farm. The factors in GOALS that aren't in the game's texts (what a guaranteed modifier is worth) are estimates.
"""
import json
import math
import re
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
WOMBS = {"currency": ("Currency", "Lavish Wombgift", 22), "amulets": ("Amulets", "Ornate Wombgift", 22),
         "rings": ("Rings", "Signet Wombgift", 12), "belts": ("Belts", "Banded Wombgift", 12)}      # title, wombgift, most points
BEAM = 14

# ---------------------------------------------------------------- what a point does, in words

WORDS = [
    (r"additional_item_chance_%", "{}% chance to grow one more item"), (r"convert_items_to_gold", "Everything you grow turns into gold"),
    (r"5_additional_items_same_type_chance_%", "{}% chance to grow 5 more of the same item"),
    (r"desecration_chance_%", "{}% chance to grow an Altered Collarbone"), (r"essence_chance_%", "{}% chance to grow an Essence of the Breach"),
    (r"breachlord_sac_chance_%", "0.3% chance to grow a Breachlord Sac"), (r"breach_splinters_chance_%", "{}% chance to grow Breach Splinters"),
    (r"16_to_24_additional_splinters_chance_%", "{}% chance for 16 to 24 more splinters"),
    (r"special_catalyst_chance_%", "{}% chance for a catalyst to be a Refined one, for jewels"), (r"only_catalysts", "Grows only catalysts"),
    (r"catalyst_chance_%", "{}% chance to grow a catalyst"), (r"additional_catalyst_same_type_chance_%", "{}% chance to grow the same catalyst again"),
    (r"additional_catalyst_different_type_chance_%", "{}% chance to grow another kind of catalyst too"), (r"additional_jewel_.*", ""),
    (r"consume_no_resource_chance_%", "{}% chance to use no Hiveblood"), (r"resource_cost_\+%", "Uses {}% Hiveblood"),
    (r"2_additional_quality_currency_same_type_chance_%", "Quality currency always comes twice"),
    (r"additional_exalted_orb_chance_%", "Exalted Orbs always come twice"), (r"additional_regal_orb_chance_%", "Regal Orbs always come twice"),
    (r"additional_alchemy_orb_chance_%", "Orbs of Alchemy always come twice"), (r"10_additional_exalted_orb_chance_%", "{}% chance for 10 more Exalted Orbs"),
    (r"3_to_7_additional_chaos_or_vaal_chance_%", "{}% chance for 3 to 7 more Chaos or Vaal Orbs"),
    (r"orb_of_anunulment_chance_\+%", "{}% more likely to grow Orbs of Annulment"),
    (r"display_birthed_items_always_greater_or_perfect", "One kind of orb is always Greater or Perfect"),
    (r"disable_base_(\w+)_orb", "Orbs of [1] are always Greater or Perfect"), (r"(lament|portent|absent)_amulet_chance_\+%", "{}% more likely to be a [1] Amulet"),
    (r"(\w+)_chance_\+%", "{}% more likely to grow [1]"), (r"reservation_amulet_chance_%", "{}% chance for a Lament, Portent or Absent Amulet"),
    (r"breach_ring_additional_quality", "5% chance for a Breach Ring to be a Refined one"),
    (r"biostatic_ring_chance_%|(\w+_(?:amulet|ring|belt))_chance_%", "{}% chance to be a [1]"),
    (r"minimum_modifier_level[a-c]?", "Modifiers are at least level {}"), (r"minimum_(\w+?)_modifier_level[a-c]?", "[1] modifiers are at least level {}"),
    (r"modifier_value_lucky_rolls_\+", "Rolls values {} more times and keeps the best"),
    (r"(\w+)_modifier_value_lucky_rolls_\+", "Rolls [1] values {} more times and keeps the best"),
    (r"(\w+)_modifier_values_always_max", "[1] values are always the highest"), (r"guarantee_open_(\w+)", "Always has a free [1]"),
    (r"guarantee_two_(\w+)_modifiers", "Always has two [1] modifiers"), (r"guarantee_x_(\w+)_modifiers?", "Always has a [1] modifier"),
    (r"guarantee_(\w+)_modifier", "Always has a [1] modifier"), (r"enable_(\w+)_modifiers", "Can roll extra [1] modifiers"),
    (r"no_(\w+)_modifiers", "Never has [1] modifiers"), (r"no_(\w+)", "Never grows [1]"), (r".*crafted.*_%.*", "{}% chance to have this crafted modifier"),
    (r"display_cannot_have_modifiers_of_type", "Blocks one kind of modifier"), (r"display_item_cannot_be_base_type", "Blocks one kind"),
    (r"display_has_modifier_of_type", "Always has the modifier you pick"), (r"display_empty_modifier", "Always has a free prefix or suffix"),
    (r"display_base_type_chance_%", "{}% chance for the base you pick")]
SPELL = {"gem cutters prisms": "Gemcutter's Prisms", "jewellers orb": "Jeweller's Orbs", "perfect jewellers orbs": "Perfect Jeweller's Orbs",
         "orb of transmutation": "Orbs of Transmutation", "orb of augmentation": "Orbs of Augmentation", "orb of alchemy": "Orbs of Alchemy",
         "regal orb": "Regal Orbs", "exalted orb": "Exalted Orbs", "divine orb": "Divine Orbs", "chaos orb": "Chaos Orbs", "vaal orb": "Vaal Orbs",
         "chance orbs": "Orbs of Chance", "quality currency": "quality currency", "resource": "life or mana", "defence": "armour, evasion or energy shield",
         "speed catalysts": "Skittering Catalysts", "attack catalysts": "Reaver Catalysts", "caster catalysts": "Sibilant Catalysts",
         "minion catalysts": "Necrotic Catalysts", "fire catalysts": "Xoph's Catalysts", "cold catalysts": "Tul's Catalysts",
         "lightning catalysts": "Esh's Catalysts", "physical catalysts": "Uul-Netol's Catalysts", "chaos catalysts": "Chayula's Catalysts",
         "life catalysts": "Flesh Catalysts", "mana catalysts": "Neural Catalysts", "attribute catalysts": "Adaptive Catalysts",
         "defences catalysts": "Carapace Catalysts", "caster crit": "caster critical"}
TITLED = r"orbs?\b|amulets?\b|rings?\b|belts?\b|transmutation|augmentation|lament|portent|absent"


def words(stats):
    if "guarantee_two_minion_modifiers" in stats or "guarantee_two_caster_modifiers" in stats:
        stats = {k: v for k, v in stats.items() if "_x_" not in k}
    if stats.get("no_divine_orbs") or stats.get("no_orbs_of_annulment"):
        return "Never grows " + " or ".join(sorted("Orbs of " + k[11:].title() if k.startswith("no_orbs_of_") else k[3:].replace("_", " ").title() for k in stats))
    told = []
    for key, value in stats.items():
        for pattern, text in WORDS:
            found = re.fullmatch(pattern, key)
            if found:
                what = (found[1] if found.groups() and found[1] else "biostatic_ring").replace("_", " ")
                what = SPELL.get(what, what.title() if re.search(TITLED, what) else what)
                text = text.replace("{}", str(value) if "Uses" not in text else str(-value) + "% less").replace("less%", "less")
                text = text.replace("[1]", what).replace("a armour", "an armour").replace("a att", "an att").replace("a int", "an int").replace("a ev", "an ev").replace("a en", "an en")
                text = re.sub(r"\ba (?=(?:Invoking|Oneiric|Absent|Altered)\b)", "an ", text)
                if text:
                    told.append(text[0].upper() + text[1:])
                break
        else:
            raise SystemExit("no words for " + key)
    return ". ".join(dict.fromkeys(told))


# ---------------------------------------------------------------- the trees

def tree(source, wanted, text):
    """-> nodes {hash: {...}}, neighbours {hash: set}. Choices of a node are inside it."""
    place, near, curves = {}, defaultdict(set), defaultdict(dict)
    for group in source["groups"]:
        for p in group["passives"]:
            turn = 2 * math.pi * p["position_clockwise"] / source["skills_per_orbit"][p["radius"]]
            reach = source["orbit_radii"][p["radius"]]
            place[p["hash"]] = group["x"] + reach * math.sin(turn), group["y"] - reach * math.cos(turn)
            for other, bend in zip(p["connections"], p["splines"]):
                if abs(bend) < len(source["orbit_radii"]):          # a part of a circle, to the left or the right
                    radius = math.copysign(source["orbit_radii"][abs(bend)], bend) if bend else 0
                    curves[p["hash"]][other], curves[other][p["hash"]] = radius, -radius
                near[p["hash"]].add(other)
                near[other].add(p["hash"])
    chosen = {p["hash"]: p for p in source["passives"].values() if wanted(p)}
    for p in chosen.values():
        if isinstance(p["stats"], dict):
            p["stats"] = {re.sub("^brequel_(reward_)?", "", k): v for k, v in p["stats"].items()}
    nodes = {h: {"id": p["id"], "name": p["name"], "text": text(p), "at": place[h], "big": 2 if p["is_keystone"] else int(p["is_notable"]),
                 "icon": (p.get("icon") or "").split("/")[-1].removesuffix(".dds"), "curves": curves[h],
                 "stats": p["stats"] if isinstance(p["stats"], dict) else {}, "options": [], "free": bool(p.get("is_free"))} for h, p in chosen.items() if h in place}
    by_id = {re.sub(r"_+$", "", n["id"]): n for n in nodes.values()}
    parents = {option: nodes[h] for h, p in chosen.items() if h in nodes for option in p.get("variants", ())}
    for h, p in sorted(chosen.items(), key=lambda x: x[1]["id"]):
        if h not in place:
            parent = parents.get(h) or by_id[re.fullmatch(r"(.*\d)[a-z]_*", p["id"])[1]]
            parent["options"].append([p["name"].split(": ")[-1], text(p)])
    return nodes, {h: {o for o in near[h] if o in nodes} for h in nodes}


# ---------------------------------------------------------------- what can be farmed
# (id, title, group, {stat: factor}, needed point, options to pick, items to price, tip)
# A factor is per point that has the stat. "+stat" adds value% of what you farm; "x" forbids the stat.

OTHER_WAYS = ("convert_items_to_gold", "only_catalysts")
QUALITY = {"minimum_modifier_level": 1.15, "minimum_modifier_levelb": 1.15, "modifier_value_lucky_rolls_+": 1.08}


def orbs(*stats, **more):
    return {**{s: "%" for s in stats}, **{s: "x" for s in OTHER_WAYS}, **more}


CATALYSTS = {"convert_items_to_gold": "x", "@block_catalyst": 1.06}
GOALS = {"currency": [
    ("divine", "Divine Orbs", "Orbs", orbs("divine_orb_chance_+%", no_divine_orbs="x", no_orbs_of_annulment=1.04), "", {}, ["Divine Orb"], ""),
    ("annulment", "Orbs of Annulment", "Orbs", orbs("orb_of_anunulment_chance_+%", no_orbs_of_annulment="x", no_divine_orbs=1.04), "", {}, ["Orb of Annulment"], ""),
    ("exalted", "Exalted Orbs", "Orbs", {**orbs("exalted_orb_chance_+%"), "additional_exalted_orb_chance_%": "again", "10_additional_exalted_orb_chance_%": "ten"}, "", {},
     ["Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb"], ""),
    ("chaos", "Chaos Orbs", "Orbs", {**orbs("chaos_orb_chance_+%"), "3_to_7_additional_chaos_or_vaal_chance_%": "five", "@Selectively Bred": 1.15}, "", {"Selectively Bred": "Vaal Orbs"},
     ["Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb"], ""),
    ("vaal", "Vaal Orbs", "Orbs", {**orbs("vaal_orb_chance_+%"), "3_to_7_additional_chaos_or_vaal_chance_%": "five", "@Selectively Bred": 1.15}, "", {"Selectively Bred": "Chaos Orbs"}, ["Vaal Orb"], ""),
    ("regal", "Regal Orbs", "Orbs", {**orbs("regal_orb_chance_+%", no_chance_orbs=1.0), "additional_regal_orb_chance_%": "again"}, "", {},
     ["Regal Orb", "Greater Regal Orb", "Perfect Regal Orb"], ""),
    ("alchemy", "Orbs of Alchemy", "Orbs", {**orbs("orb_of_alchemy_chance_+%"), "additional_alchemy_orb_chance_%": "again"}, "", {}, ["Orb of Alchemy"], ""),
    ("jeweller", "Jeweller's Orbs", "Orbs", orbs("jewellers_orb_chance_+%", no_perfect_jewellers_orbs="x"), "", {},
     ["Perfect Jeweller's Orb", "Greater Jeweller's Orb", "Lesser Jeweller's Orb"], "Settle for Less is left out on purpose: it stops Perfect Jeweller's Orbs, the ones worth money."),
    ("quality", "Quality currency", "Orbs", {**orbs("quality_currency_chance_+%"), "2_additional_quality_currency_same_type_chance_%": "again"}, "", {},
     ["Gemcutter's Prism", "Glassblower's Bauble", "Arcanist's Etcher", "Armourer's Scrap", "Blacksmith's Whetstone"], "Virtueless stops Gemcutter's Prisms, but makes all the others far more likely."),
    ("transmutation", "Orbs of Transmutation", "Orbs", {**orbs("orb_of_transmutation_chance_+%", no_orbs_of_transmutation="x"), "display_birthed_items_always_greater_or_perfect": 3.0, "no_orbs_of_augmentation": 1.1}, "",
     {"Cut Off the Lesser": "Improved Orbs of Transmutation"}, ["Perfect Orb of Transmutation", "Greater Orb of Transmutation"], ""),
    ("augmentation", "Orbs of Augmentation", "Orbs", {**orbs("orb_of_augmentation_chance_+%", no_orbs_of_augmentation="x"), "display_birthed_items_always_greater_or_perfect": 3.0, "no_orbs_of_transmutation": 1.1}, "",
     {"Cut Off the Lesser": "Improved Orbs of Augmentation"}, ["Perfect Orb of Augmentation", "Greater Orb of Augmentation"], ""),
    ("everything", "A bit of everything", "Orbs", orbs(), "", {}, [], "The most items per Wombgift, without steering what they are."),
    ("catalysts", "Catalysts", "Breach items", {**CATALYSTS, "only_catalysts": "all", "catalyst_chance_%": "share", "additional_catalyst_same_type_chance_%": "more", "additional_catalyst_different_type_chance_%": "more"}, "", {},
     ["Reaver Catalyst", "Sibilant Catalyst", "Xoph's Catalyst", "Flesh Catalyst", "Esh's Catalyst", "Tul's Catalyst"], "The most Catalysts per Wombgift."),
    ("refined", "Refined Catalysts", "Breach items", {**CATALYSTS, "only_catalysts": "all", "catalyst_chance_%": "share", "special_catalyst_chance_%": "of", "additional_jewel_catalyst_same_type_chance_%": "more", "additional_jewel_catalyst_different_type_chance_%": "more"}, "Enhanced Creation", {},
     ["Refined Necrotic Catalyst", "Refined Reaver Catalyst", "Refined Skittering Catalyst", "Refined Chayula's Catalyst", "Refined Sibilant Catalyst", "Refined Xoph's Catalyst"], ""),
    ("splinters", "Breach Splinters and Sacs", "Breach items", {"convert_items_to_gold": "x", "only_catalysts": "x", "16_to_24_additional_splinters_chance_%": 1.5, "breachlord_sac_chance_%": 1.6}, "Scavenge the Remains", {},
     ["Breachlord Sac", "Breachstone", "Breach Splinter"], "300 splinters become a Revelatory Wombgift, which grows into a Breachstone."),
    ("rare", "Collarbones and Breach Essences", "Breach items", {"convert_items_to_gold": "x", "only_catalysts": "x", "essence_chance_%": 1.35}, "Curse of the Abyss", {}, ["Altered Collarbone", "Essence of the Breach"], ""),
    ("gold", "Gold", "Other", {"only_catalysts": "x"}, "Overgrown Greed", {}, [], ""),
], "amulets": [], "rings": [], "belts": []}


def gear(womb, ident, title, group, factors, need="", picks=None, tip="", quality=QUALITY):
    GOALS[womb].append((ident, title, group, {**quality, **factors}, need, picks or {}, [], tip))


SUFFIX = {"minimum_suffix_modifier_level": 1.12, "suffix_modifier_value_lucky_rolls_+": 1.05, "suffix_modifier_values_always_max": 1.1}
PREFIX = {"minimum_prefix_modifier_level": 1.12, "prefix_modifier_value_lucky_rolls_+": 1.05, "prefix_modifier_values_always_max": 1.1}
for kind in ("Absent", "Portent", "Lament"):
    gear("amulets", kind.lower(), kind + " Amulets", "Special bases", {**SUFFIX, "%s_amulet_chance_+%%" % kind.lower(): "kind"}, "Forms Beyond Understanding",
         tip={"Absent": "The rarest of the three. +3 to a skill type is the jackpot and needs a Wombgift of level 75 or more.", "Portent": "Rarer than Lament, more common than Absent. +3 to a skill type needs a Wombgift of level 75 or more.", "Lament": "The most common of the three. +3 to a skill type needs a Wombgift of level 75 or more."}[kind])
gear("amulets", "corona", "Corona Amulets", "Special bases", {**SUFFIX, **PREFIX}, "The Burden of Authority")
gear("amulets", "lords", "Breachlord modifiers", "Only from the tree", {**SUFFIX, **PREFIX}, "Jewel of the Lords", tip="Pick one of the four. Each is a crafted modifier that only the Genesis Tree makes.")
gear("amulets", "rare", "Good rare amulets", "Rares", {**SUFFIX, **PREFIX, "@block_base": 1.05}, tip="For amulets with good modifiers in general, such as +levels to skills. Those stay a gamble.")
for kind in ("Fire", "Cold", "Lightning"):
    gear("amulets", kind.lower(), kind + " resistance", "Rares", {**SUFFIX, "guarantee_resistance_modifier": 2.5, "minimum_resistance_modifier_level": 1.3, "@Imbue the Body": 1.8,
         "minimum_%s_resistance_modifier_level" % kind.lower(): 1.3}, "Scarred Flesh", {"Imbue the Body": kind + " Resistance"})
gear("amulets", "chaosres", "Chaos resistance", "Rares", {**SUFFIX, "guarantee_resistance_modifier": 2.5, "minimum_resistance_modifier_level": 1.2, "minimum_chaos_resistance_modifier_levelb": 1.5}, "Scarred Flesh")
for kind in ("Strength", "Dexterity", "Intelligence"):
    gear("amulets", kind.lower(), kind, "Rares", {**SUFFIX, "guarantee_attribute_modifier": 2.0, "minimum_attribute_modifier_level": 1.3, "@Inherited Talents": 2.4,
         "minimum_%s_modifier_level" % kind.lower(): 1.3}, "Inherited Talents", {"Inherited Talents": kind})
for kind in ("Life", "Mana"):
    gear("amulets", kind.lower(), kind, "Rares", {**PREFIX, "guarantee_resource_modifier": 2.0, "@Form or Focus": 1.8, "minimum_%s_modifier_level%s" % (kind.lower(), "a" * (kind == "Mana")): 1.4}, "Form or Focus", {"Form or Focus": kind})
for kind in ("Armour", "Evasion", "Energy Shield"):
    gear("amulets", kind.lower().replace(" ", ""), kind, "Rares", {**PREFIX, "guarantee_defence_modifier": 2.0, "minimum_defence_modifier_levela": 1.3, "@Evolved Hide": 1.8,
         "minimum_%s_modifier_level" % kind.lower().replace(" ", "_"): 1.3}, "Evolved Hide", {"Evolved Hide": kind})

MINION = {"guarantee_x_minion_modifiers": 2.0, "guarantee_two_minion_modifiers": 1.8, "minimum_minion_modifier_level": 1.35, "minion_modifier_value_lucky_rolls_+": 1.1}
CASTER = {"guarantee_x_caster_modifier": 2.0, "guarantee_two_caster_modifiers": 1.8, "minimum_caster_modifier_levela": 1.35, "caster_modifier_value_lucky_rolls_+": 1.1}
LEAF = {"rings": ({"minimum_minion_%s_modifier_levelb" % k: 1.12 for k in ("damage", "speed", "resistance")}, {"minimum_caster_%s_modifier_levela" % k: 1.12 for k in ("speed", "crit", "prefix")}),
        "belts": ({"minimum_minion_%s_modifier_levela" % k: 1.12 for k in ("prefix", "suffix")}, {"minimum_caster_%s_modifier_levela" % k: 1.12 for k in ("prefix", "suffix")})}
CRAFTED = "Only from the tree"
for womb, one, minion, caster in (("rings", "rings", "Hand in the Grave", "First Working"), ("belts", "belts", "Stench of Carrion", "Imperfect Sacrifice")):
    gear(womb, "minion", "Minion " + one, "Minion and caster", {**MINION, **LEAF[womb][0]}, minion, tip="Two minion modifiers at once is what makes these sell." + (" Cheap Wombgifts work too: +2 to minion skills rolls from level 64." if womb == "belts" else ""))
    gear(womb, "caster", "Caster " + one, "Minion and caster", {**CASTER, **LEAF[womb][1]}, caster)
for ident, title, need, base in (
        ("multitudes", "More temporary minions", "Legion from Beyond: Multitudes", MINION), ("effigies", "Offerings and puppet master", "Augmented Effigies", MINION),
        ("pets", "Minion commands and cooldown", "Disciplined Pets", MINION), ("skin", "Minion armour break, ailments", "Under Their Skin", MINION),
        ("morbid", "Extra chaos damage, spell impale", "Morbid Magic", CASTER), ("body", "Mana before life, invocation", "Beyond the Body", CASTER),
        ("unrestrained", "More infusions and exposure", "Unrestrained", CASTER), ("master", "Spell damage as extra elemental", "Master of One", CASTER)):
    gear("rings", ident, title, CRAFTED, base, need)
gear("rings", "breach", "Breach Rings", "Special bases", {"breach_ring_additional_quality": 1.25}, "Otherworldly Clutch")
for ident, title, need in (("limbs", "Biostatic or Grasping Rings", "Prime Appendages"), ("pulp", "Kinetic or Oneiric Rings", "Beaten to a Pulp"), ("engorged", "Vitalic or Mnemonic Rings", "Engorged")):
    gear("rings", ident, title, "Special bases", {}, need)
for womb, rows in (("rings", (("damage", "Damage", "minimum_damage_modifier_level"), ("resist", "Resistances", "minimum_resistance_modifier_level"),
                             ("resource", "Life and mana", "minimum_resource_modifier_levela"), ("attribute", "Attributes", "minimum_attribute_modifier_level"))),
                   ("belts", (("resist", "Resistances", "minimum_resistance_modifier_level"), ("resource", "Life and mana", "minimum_resource_modifier_levela"),
                              ("flask", "Flasks", "minimum_flask_modifier_level"), ("charm", "Charms", "minimum_charm_modifier_level")))):
    for ident, title, stat in rows:
        gear(womb, ident, title, "Rares", {stat: 1.5}, tip="Guides say these belts are cheaper to buy than to grow." if womb == "belts" and ident in ("resist", "resource") else "")
for ident, title, need in (("death", "Archon of Undeath, spectres", "Beyond Death"), ("crypt", "Gigantic minions, projectiles", "Strength of the Crypt"),
                           ("shepherd", "Minion splash, reservation", "Shepherd's Touch")):
    gear("belts", ident, title, CRAFTED, MINION, need)
for ident, title, need in (("elements", "Infusion damage modifiers", "Extract the Elements"), ("power", "Ailment strength and seals", "Abberant Power"), ("arcane", "Archon duration and effect", "Arcane Possession")):
    gear("belts", ident, title, CRAFTED, CASTER, need)
for title, need in (("Stalking", "Twisted Pursuit"), ("Sinew", "Muscular Amalgamation"), ("Invoking", "Unexpected Finesse"), ("Forking", "Surprise Spark")):
    gear("belts", title.lower(), title + " Belts", "Special bases", {}, need)


# ---------------------------------------------------------------- finding the best points

def score(factors, nodes, taken):
    total, names = defaultdict(int), []
    for h in taken:
        for stat, value in nodes[h]["stats"].items():
            total[stat] += value
        names.append(h)
    extra, five = total["additional_item_chance_%"] / 100, 5 * total["5_additional_items_same_type_chance_%"] / 100
    result = ((1 + total["resource_cost_+%"] / 100) * (1 - total["consume_no_resource_chance_%"] / 100)) ** -.5     # Hiveblood is half of the cost
    if "@block_catalyst" in factors or "@block_base" in factors:
        blocks = sum(nodes[h]["stats"].get("display_item_cannot_be_base_type", 0) for h in names if nodes[h]["name"] != "Selectively Bred")
        result *= factors.get("@block_catalyst", factors.get("@block_base")) ** blocks
    again, share, all_of, more, of = 1, .08, False, 1, None
    kinds = {"lament": .5, "portent": .3, "absent": .2}          # guides agree on the order, not on numbers
    for stat, factor in factors.items():
        if stat.startswith("@"):
            if not stat.startswith("@block") and any(nodes[h]["name"] == stat[1:] for h in names):
                result *= factor
            continue
        value = total[stat]
        if factor == "x":
            if value:
                return 0
        elif factor == "%":
            result *= 1 + value / 100
        elif factor == "again":
            again += value / 100
        elif factor == "ten":
            again += 10 * value / 100
        elif factor == "five":
            again += 5 * value / 100
        elif factor == "share":
            share += value / 100
        elif factor == "all":
            all_of = bool(value)
        elif factor == "more":
            more += value / 100
        elif factor == "of":
            of = value / 100
        elif factor == "kind":
            own = kinds[stat.split("_")[0]]
            weights = {k: w * (1 + total[k + "_amulet_chance_+%"] / 100) for k, w in kinds.items()}
            result *= weights[stat.split("_")[0]] / sum(weights.values()) / own
        elif value:
            result *= factor ** sum(stat in nodes[h]["stats"] for h in names)
    if any(f == "all" for f in factors.values()):
        result *= 1 if all_of else min(1, share)
    # Nobody knows if extra items can bring extra items themselves, so a plan has to be good both ways.
    times, plus = (1 + extra) * (1 + five) * more, extra + five + more
    return result * again * math.sqrt(times * plus) * (1 if of is None else of)


def paths(near, taken):
    """{point: shortest list of points to reach it from the taken ones}"""
    reached, queue = {h: [] for h in taken}, list(taken)
    for h in queue:
        for other in sorted(near[h]):
            if other not in reached:
                reached[other] = reached[h] + [other]
                queue.append(other)
    return reached


def plan(job):
    """The best points for 1 to `most` points, each in the order to take them."""
    nodes, near, start, factors, need, most = job
    first = frozenset([start])
    if need:
        goal = next(h for h, n in nodes.items() if n["name"] == need)
        first |= set(paths(near, first)[goal])
    names = [n["name"] for n in nodes.values()]
    rare = {name for name in names if names.count(name) == 1}
    states = defaultdict(dict)
    states[len(first) - 1][first] = score(factors, nodes, first)
    best, plans = {}, {}
    for count in range(len(first) - 1, most + 1):
        ranked = sorted(states.pop(count, {}).items(), key=lambda s: (-s[1], sorted(s[0])))
        # Some points only pay off together, so the best few with each special point stay in the race too.
        kept, room = [], defaultdict(int)
        for place, state in enumerate(ranked):
            special = [h for h in state[0] if nodes[h]["name"] in rare]
            if place < BEAM or any(room[h] < 3 for h in special):
                kept.append(state)
                for h in special:
                    room[h] += 1
        for taken, value in kept:
            if count and value > best.get("value", 0) * (1 + 1e-9):
                best = {"value": value, "taken": taken}
            for path in paths(near, taken).values():
                if path and count + len(path) <= most:
                    now = taken | set(path)
                    if now not in states[count + len(path)]:
                        states[count + len(path)][now] = score(factors, nodes, now)
        if best:
            plans[count] = order(nodes, near, start, factors, best["taken"], need), round(best["value"] / max(score(factors, nodes, first), 1e-9), 3)
    return plans


def order(nodes, near, start, factors, wanted, need):
    """Strongest first, always connected."""
    inside, taken, done = {h: near[h] & wanted for h in wanted}, frozenset([start]), []
    while len(taken) < len(wanted):
        now = score(factors, nodes, taken)

        def worth(path):
            gain = score(factors, nodes, taken | set(path)) / now if now else 1 + score(factors, nodes, taken | set(path))
            return math.log(max(gain, 1e-9)) / len(path)
        options = [p for p in paths(inside, taken).values() if p]
        path = max(options, key=lambda p: (any(nodes[h]["name"] == need for h in p) if need else 0, worth(p), -len(p), str(p)))
        done += path
        taken |= set(path)
    return done


# ---------------------------------------------------------------- the Breach atlas: points stay spent, so one order each

ATLAS = {"currency": ("Lavish Fruit", ["Breeding Program", "Moment of Risk", "Diverse Control", "Growing Wealth", "Shape the Chains"]),
         "amulets": ("Ornate Fruit", ["Breeding Program", "Diverse Control", "Exquisite Design", "Moment of Risk", "Shape the Chains"]),
         "rings": ("Signet Fruit", ["Breeding Program", "Diverse Control", "Moment of Risk", "Shape the Chains"]),
         "belts": ("Banded Fruit", ["Breeding Program", "Diverse Control", "Moment of Risk", "Shape the Chains"]),
         "breachstone": ("Lavish Fruit", ["Moment of Risk", "Shape the Chains", "Reality Wound", "Breeding Program", "Diverse Control"])}
LATER = ["Reality Wound", "Frantic Invasion", "Study the Chains", "Swelling Hives", "Essence Transference", "Growing Wealth", "Exquisite Design", "Reactive Hiveseeding",
         "Flesh Flower", "Provoke the Swarm", "Tear Open the Rift", "Sole Purpose"]


def atlas_order(nodes, near, start, names, later=LATER):
    done = []
    for name in names + later:
        goal = next(h for h, n in nodes.items() if n["name"] == name)
        done += paths(near, [start] + done)[goal]
    return done + [h for h in nodes if h not in done and h != start]


def packed(nodes, near, start):
    """Lists instead of hashes, places from 0 to 1000 wide. -> (data, {hash: number})"""
    number = {h: i for i, h in enumerate(sorted(nodes, key=lambda h: (h != start, nodes[h]["id"])))}
    xs, ys = [n["at"][0] for n in nodes.values()], [n["at"][1] for n in nodes.values()]
    scale = 1000 / (max(xs) - min(xs))
    rows = [[n["name"], n["text"], round((n["at"][0] - min(xs)) * scale), round((n["at"][1] - min(ys)) * scale), n["big"], n["options"], n["icon"]]
            for n in sorted(nodes.values(), key=lambda n: number[next(h for h in nodes if nodes[h] is n)])]
    links = sorted({tuple(sorted((number[a], number[b]))) for a in nodes for b in near[a]})
    hashes = {i: h for h, i in number.items()}
    bends = [round(nodes[hashes[a]]["curves"].get(hashes[b], 0) * scale) for a, b in links]
    return {"nodes": rows, "links": links, "bends": bends, "unit": round(scale, 4)}, number


MAIN, COMPASS = "Main", 1012
BACK = 2675         # how wide the game draws a background, measured


# no text in the data, only numbers or nothing at all
UNSAID = {"Armaments of Evil: Double Desecration": "Tier 5 Rare Equipment dropped by Abyssal monsters has a 10% chance for 2 Desecrated Modifiers",
          "Armaments of Evil: Sockets": "Tier 5 Rare Equipment dropped by Abyssal monsters has the most sockets it can have",
          "Steady Development: Remnants": "Expeditions contain an additional Verisium Remnant", "Steady Development: Explosives": "You have an additional Explosive in Expeditions",
          "Double or Nothing: Double": "Remnants have 25% chance to add an additional Runic Modifier to later ones", "Double or Nothing: Nothing": "Remnants don't add Runic Modifiers to later ones",
          "Double or Nothing: Default": "Remnants add one Runic Modifier to later ones, as always",
          **{"Cultivate the Sea: " + biome: "Ocean and Island Areas also count as %s Areas" % biome for biome in ("Water", "Mountain", "Grass", "Forest", "Swamp", "Desert")},
          "History of the Precursors: Citadels": "Defeat 5 Powerful Map Bosses to cause the Citadel Boss to reach their Pinnacle of Power",
          "History of the Precursors: Outskirts": "Every second map you complete gathers a Fragment of Precursor Power in the Citadel. Beating its boss adds extra content to a map around it for each Fragment",
          "Craftsman's Creed: Starkness of Heart": "No additional Prefix Modifiers", "On the Wind: Speed": "Azmeri Spirits have 50% increased Movement Speed",
          "On the Wind: Stability": "Azmeri Spirits no longer vanish when no player is near"}
LEAGUES = "Breach|Delirium|Ritual|Abyss|Expedition|Incursion"


def atlas_tree(atlas, name):
    """The points of one mechanic, with the game's own text. MAIN: the tree that belongs to none."""
    def text(p):
        if p["name"].startswith(WOE + ": "):            # the game's text is only the name
            return "100% increased chance to find {} Rituals. 20% increased chance for the Queen's Ritual".format(p["name"].split(": ")[1])
        if p["name"] == "Tear Open the Rift: Minor Breach":
            return "Doesn't use an additional Breachstone"
        if p["name"] in UNSAID:
            return UNSAID[p["name"]]
        return re.sub(r"\[(?:[^\]|]*\|)?([^\]]*)\]", r"\1", ". ".join(p["stat_text"])).replace("\nThe Queen", ". The Queen").replace("\n25%", ". 25%").replace("\nEach", ". Each").replace("\nThe selected", ". The selected").replace("\nDoes not", ". Does not").replace("\n", " ").replace(":. ", ": ").replace(": - ", ": ").replace(" - ", ", ")
    def wanted(p):
        if name == MAIN:
            return not p.get("atlas_subtree") and not re.match("Atlas(%s)Notable" % LEAGUES, p["id"])
        return (p.get("atlas_subtree") or {}).get("id") == name or p["id"].startswith("Atlas%sNotable" % name)
    return tree(atlas, wanted, text)


def atlas_packed(atlas, name, nodes, near, start):
    """Like packed, with the place of the background: its middle and how wide it is."""
    data, number = packed(nodes, near, start)
    if name == MAIN:            # a sky behind all of it, and the compass that the tree starts in
        data["back"], data["start"] = [500, round(max(row[3] for row in data["nodes"]) / 2), 2900], round(COMPASS * data["unit"])
        return data, number
    place = next(p["atlas_subtree"]["illustration"] for p in atlas["passives"].values() if (p.get("atlas_subtree") or {}).get("id") == name)
    x, y = data["nodes"][0][2:4]
    data["back"] = [round(x + place["x"] * data["unit"]), round(y + place["y"] * data["unit"]), round(BACK * data["unit"])]
    return data, number


def save(name, data):
    (APP / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8", newline="\n")
    print(name, (APP / name).stat().st_size, "bytes")


# ---------------------------------------------------------------- Delirium

DEMONS, MIRRORS, TRUE, BEST = "These demons are all your own...", "The mirrors... the mirrors!", "I see your true nature now!", "Is that the best you've got?!"
FACE, SCARE, WAKE, NIGHTMARES = "Come on! Face me!", "You can't scare me anymore!", "You can't just wake up from this one.", "Recurring Nightmares"
HIDE, FREE, YOU, SURE = "There's nowhere to hide...", "You thought you were free?", "Is this about me... or you?", "Are you sure you want to do that?"
HEAD, ALONE, FEARS = "Get out of my head!", "I'm not alone anymore!", "I know your childhood fears..."
REST = [MIRRORS, TRUE, BEST, FACE, WAKE, HIDE, FREE, NIGHTMARES, YOU, SCARE, SURE, DEMONS, HEAD, ALONE]
OPENS = {TRUE: "Opens after you use a Grand Mirror.", SCARE: "Opens after you use a Grand Mirror.", SURE: "Opens after you use a Grand Mirror.", BEST: "Opens after you use a Grand Mirror.",
         YOU: "Opens after you finish a Simulacrum.", FREE: "Opens after you finish a Simulacrum.", NIGHTMARES: "Opens after you beat the Raven Trickster. Pick Always the Same."}

STACK, GLASS = ["% increased Stack size of Simulacrum Splinters", "bigger splinter stacks"], ["% increased Fracturing Mirrors", "more monsters in the fog"]
BOSSES, SHARDS = ["% more likely to spawn Unique Bosses", "more bosses"], ["% increased Mirror Shards", "more shards with a reward behind them"]
RARES, PACKS = ["% increased number of Rare Monsters", "rares give the big drops"], ["Delirium Monsters have % increased Pack Size", "more kills"]
SLOW = "If your build is slow, look for more time: fog lasts longer, fog dissipates slower, or rares pause the timer."
LEVEL = "Splinters only drop in level 75+ maps."
BANK = ["Kill a map boss while you are in the fog. That can put a Grand Mirror on a map close by.",
        "Beat the boss of the Grand Mirror map, click the mirror and choose a map. The fog spreads from there.",
        "Every rare you kill in the fog adds 1% Deliriousness, a unique 3% and a finished map 10%. Stay in one fog until it's done.",
        "At 100% one of the maps becomes a Simulacrum. At 200% run your best Waystones and tablets."]
WAVES = ["You need a map at 100% Deliriousness or more, and 300 splinters for a Simulacrum. Every fog that reaches 100% gives one for free.",
         "There are 7 waves. Between them pick Apex Predators for more bosses. If bosses take you long, pick Pure Emotions."]
WILLOW = "Fastest first points: the foggy maps around the Withered Willow give 1 each when you kill the boss in the fog. The Raven Trickster gives 3."


def potent(kind, monster):
    name = "Potent Liquid " + kind
    return dict(id=kind.lower(), title=name, group="Liquid Emotions", first=[SCARE, TRUE, WAKE, NIGHTMARES, BEST], fears=name, prices=[name, "Ancient " + name],
                tip="Only %s bosses drop it, 5%% of the time, when you kill them in the fog." % monster, tablets=[BOSSES, SHARDS, GLASS],
                maps=["Choose maps whose boss is a %s, or spread the fog over them." % monster, "Simulacrums count too: pick Apex Predators between waves for more bosses."] + BANK[:2])


DELIRIUM = [
    dict(id="splinters", title="Simulacrum Splinters", group="Simulacrum", first=[YOU, MIRRORS, TRUE, NIGHTMARES, BEST, DEMONS], prices=["Simulacrum", "Simulacrum Splinter"],
         tip="No splinters drop in maps without \"Is this about me... or you?\", so go straight to it.", tablets=[STACK, GLASS, RARES, PACKS], maps=[LEVEL, SLOW] + BANK, combine=True),
    dict(id="simulacrum", title="Running Simulacrums", group="Simulacrum", first=[WAKE, FREE, SCARE, NIGHTMARES, SURE, YOU],
         prices=["Raven's Reflection", "Potent Liquid Ferocity", "Voices", "Megalomaniac", "Simulacrum"], tip="\"You can't just wake up from this one.\" lets you pick a shard between the waves, where most of the loot comes from.",
         tablets=[STACK, GLASS, RARES], maps=WAVES + ["Voices is very rare. Don't count on it."], combine=True),
    dict(id="raven", title="Raven Trickster", group="Simulacrum", first=[WAKE, FREE, NIGHTMARES, YOU, SURE], prices=["Raven-Touched Shard", "Raven's Reflection", "The Raven's Flock"],
         tip="You need a Raven's Reflection for each fight. It drops in the last wave of a Simulacrum, or you can buy it.", tablets=[STACK, GLASS, RARES],
         maps=["Take the Raven's Reflection to the mirror in the Withered Willow.", "The Raven-Touched Shard is what pays. One player guessed about 1 in 50 kills, so expect long dry runs.", "Each kill also gives 3 Delirium atlas points."] + WAVES),
    dict(id="jewels", title="Megalomaniac and Voices", group="Simulacrum", first=[YOU, WAKE, NIGHTMARES, SURE], prices=["Voices", "Megalomaniac"],
         tip="\"Is this about me... or you?\" gives a Megalomaniac a 10% chance to have 3 notables.", tablets=[STACK, GLASS, RARES],
         maps=["Both come from the last wave of a Simulacrum, and both are rare.", "A Megalomaniac's price depends on its notables, so use the price key on each one."] + WAVES, combine=True),
    dict(id="emotions", title="All Liquid Emotions", group="Liquid Emotions", first=[MIRRORS, TRUE, SCARE, DEMONS, BEST, HEAD], fears="all",
         prices=["Concentrated Liquid Isolation", "Concentrated Liquid Suffering", "Concentrated Liquid Fear", "Liquid Despair", "Liquid Disgust", "Liquid Paranoia", "Liquid Envy"],
         tip="More monsters in the fog means more emotions.", tablets=[PACKS, GLASS, RARES, BOSSES],
         maps=["The best three only drop in high level maps: Fear from level 69, Suffering from 73 and Isolation from 77.", SLOW] + BANK, reforge=True),
    potent("Ferocity", "Beast"), potent("Contempt", "Construct"), potent("Melancholy", "Humanoid"),
    dict(id="mirrors", title="Grand Mirrors and 200% fog", group="Other", first=[TRUE, NIGHTMARES, FREE, SURE, FACE], prices=["Simulacrum", "Simulacrum Splinter"],
         tip="Every small point adds 5% to the chance for a Grand Mirror, so all 31 help here.", tablets=[RARES, SHARDS, GLASS],
         maps=BANK + ["Clear Skies keeps the fog up for the whole map, so you always reach the boss in time. Good for cheap travel maps."]),
    dict(id="mire", title="Amulets with two instilled notables", group="Other", first=[MIRRORS, TRUE, WAKE], prices=[], tip="They come from the Loathsome Mire, a small side area behind the red shards. No atlas point makes it more common.",
         tablets=[SHARDS], maps=["Walk into a red shard to enter the Mire, then follow the flowing blood to the display case.", "Use the price key on the amulet. The notables decide what it's worth.", SLOW]),
    dict(id="everything", title="A bit of everything", group="Other", first=[SCARE, YOU, TRUE, NIGHTMARES, MIRRORS, FACE, WAKE], prices=["Simulacrum", "Potent Liquid Ferocity", "Concentrated Liquid Isolation"],
         tip="The order most guides agree on.", tablets=[STACK, GLASS, RARES, BOSSES],
         maps=["One Delirium Tablet is enough for the fog. Use the other two for something else, like Breach or Abyss.", LEVEL] + BANK[:2]),
]


def delirium(atlas):
    nodes, near = atlas_tree(atlas, "Delirium")
    start = next(h for h, n in nodes.items() if n["id"].endswith("Start"))
    data, number = atlas_packed(atlas, "Delirium", nodes, near, start)
    fears = next(h for h, n in nodes.items() if n["name"] == FEARS)
    spare = paths(near, [start])[fears][-2:]                # this point and the one that leads only to it
    data.update(title="Delirium", opens=OPENS, note=WILLOW, goals=[])
    for goal in DELIRIUM:
        first = goal.pop("first")
        order = [h for h in atlas_order(nodes, near, start, first, REST) if h not in spare] + spare[:1]
        goal["order"] = [number[h] for h in order]
        if goal.get("fears"):           # the order to use when Ancient emotions are worth it
            goal["ancient"] = [number[h] for h in (order + spare[1:] if goal["fears"] == "all" else atlas_order(nodes, near, start, first[:1] + [FEARS] + first[1:], REST))]
        data["goals"].append(goal)
    return data


# ---------------------------------------------------------------- Ritual

DEFER, PAGES, TITHE, PLEDGE, SIXTH = "Patient Devotion", "Tempting Offers", "Royal Tithe", "Prayer and Pledge", "Ongoing Chants"
UMBRAL, HOUR, LENIENCE, SHADOW, UNSEEN = "Umbral Gathering", "Hour of the Nameless", "Royal Lenience", "Reborn in Shadow", "Bring Forth the Unseen"
MISTS, WISP, SPIRITS, WOE, DARKNESS = "From the Mists", "Between Two Worlds", "Ancient Enmities", "Traveller's Woe", "Spreading Darkness"
SACRIFICES, GENEROUS, QUEEN = "Invigorated Sacrifices", "Magnanimous Offerings", "Mysterious Rites"
RITE = {name: "Opens after you start the Rite of the Nameless." for name in (TITHE, PLEDGE, SIXTH, UMBRAL, HOUR, LENIENCE)}
BODACH = {name: "Opens after you beat the Bodach." for name in (SACRIFICES, GENEROUS, QUEEN, DARKNESS)}
# Quests and maps give 18 points, so the first Bodach kill pays for point 19. The first Rite comes somewhere before that.
OPENS_AT = {**dict.fromkeys(RITE, 7), **dict.fromkeys(BODACH, 19)}

# How much more each point brings, in %. Estimates, from what the game says a point does and what guides agree on.
TRIBUTE = {"small": 3, SHADOW: 15, UNSEEN: 10, MISTS: 10, SACRIFICES: 10, WISP: 3, SPIRITS: 3}
FAVOURS = {**TRIBUTE, PAGES: 35, DEFER: 30, GENEROUS: 9, TITHE: 3, PLEDGE: 3, SIXTH: 3, UMBRAL: 1, HOUR: 1, LENIENCE: 1, WOE: 1, DARKNESS: 1}
OMENS = {**FAVOURS, QUEEN: 9}
UNIQUES = {**FAVOURS, PAGES: 40, WOE: 15, DARKNESS: 35, QUEEN: 1, HOUR: 6}
KING = {**TRIBUTE, "small": 5, SHADOW: 20, UNSEEN: 12, MISTS: 12, SACRIFICES: 15, TITHE: 15, PLEDGE: 3, PAGES: 2, DEFER: 2, GENEROUS: 1, QUEEN: 1, WOE: 0, DARKNESS: 0, HOUR: 0, UMBRAL: 0, LENIENCE: 0, SIXTH: 2}
CHAIN = {**OMENS, PAGES: 18, DEFER: 25, GENEROUS: 12, SIXTH: 25, UMBRAL: 8, HOUR: 8, TITHE: 5, LENIENCE: 3}
CALLS = {**CHAIN, SIXTH: 35, TITHE: 10, PLEDGE: 6, PAGES: 10, DEFER: 15}
IDOLS = {**OMENS, QUEEN: 100}

MORE_OMENS, MORE_PAGES = ["% increased chance to be Omens", "the best one for Omens"], ["rerolling Favours additional times", "more pages to look through. 3 more is rare and expensive"]
CHEAP_PAGES, CHEAP_DEFER = ["Rerolling Favours costs % reduced Tribute", "rerolls eat your Tribute otherwise"], ["Deferring Favours costs % reduced Tribute", "two of these with Patient Devotion make deferring free"]
MORE_TRIBUTE, FREEDOM = ["% increased Tribute", "more of everything"], ["Freedom of Faith", "this unique tablet doubles your rerolls. Use one in every setup"]
BASICS = ["Clear the circle before you click the altar. Only monsters that die inside it come back and pay Tribute.",
          "Finish every altar, then open the Favours. The last altar pays the most.",
          "Reroll to the end and defer what you want to keep. It gets cheaper every time it comes back, as long as you defer it again.",
          "Keep 1,000 to 1,500 Tribute for the last page, so you can still defer something good.",
          "Offer the rest to the King. Tribute is lost when you leave the map."]
PACK = "Look for pack size on Waystones. Rarity hardly matters here."
RITES = ["Place the Head of the King in Caer Tarth and pick connected maps in an open part of the Atlas, or the chain ends early.",
         "Take Foretold Proliferations first: 20% more Favours, then more Tribute, then cheaper rerolls. They count for every later map.",
         "Kill the map boss inside the circle. He comes back in the last altar of the next map, so the end is the hardest part.",
         "Every finished map adds a reroll, so save your best tablets and Waystones for the last two maps.",
         "You can't offer Tribute to the King in the Rite, so spend it all."]
ATTRITION, CONTRITION = "Pick Attrition if your build is strong: more Tribute, tougher monsters. Otherwise Contrition.", "Pick Contrition for more Favours. If the altars kill you, pick Repetition."


def uniques(ident, title, kind, prices, tip="", hour=UNIQUES[HOUR]):
    return dict(id=ident, title=title, group="Uniques", worth={**UNIQUES, HOUR: hour}, prices=prices, picks={WOE: "Pick %s." % kind, SACRIFICES: CONTRITION},
                tip=tip or "In %s Rituals half of the uniques are of this kind, once you have Spreading Darkness." % kind, tablets=[FREEDOM, MORE_PAGES, CHEAP_PAGES, CHEAP_DEFER],
                maps=["Leave Omen chance off your tablets. Every extra Omen takes a place where a unique could be.",
                      "Check a unique's price before you spend Tribute. Most are worth nothing."] + BASICS)


RITUAL = [
    dict(id="omens", title="Crafting Omens", group="Omens", worth=OMENS, prices=["Omen of Chance", "Omen of Sinistral Annulment", "Omen of Sinistral Erasure", "Omen of Dextral Annulment", "Omen of Dextral Erasure", "Omen of Whittling"],
         picks={WOE: "Pick Tainted. It changes only which uniques you see.", SACRIFICES: CONTRITION}, tip="The steady way to earn with Ritual, and the one to start with.",
         tablets=[FREEDOM, MORE_OMENS, CHEAP_PAGES, MORE_TRIBUTE], maps=["The best Omens only show up at area level 79 and above, so use your top Waystones.", PACK] + BASICS),
    dict(id="idols", title="Queen's Ritual and her Idols", group="Omens", worth=IDOLS, prices=["Idol of the Sycophant", "Idol of the Martyr", "Idol of the Pharisee"],
         picks={WOE: "Pick Tainted. It changes only which uniques you see.", SACRIFICES: CONTRITION}, tip="Only Mysterious Rites makes the Queen's Ritual, in 8% of Rituals. The 10 extra Omens are worth more than the Idol.",
         tablets=[FREEDOM, MORE_OMENS, CHEAP_DEFER, MORE_TRIBUTE], maps=["The 10 extra Omens are only on the first page. Buy or defer them before you reroll.", PACK] + BASICS),
    uniques("belts", "Headhunter and Mageblood", "Tainted", ["Mageblood", "Headhunter"], "A jackpot. Most days you won't see one, so sell Omens to pay for the maps.", 14),
    uniques("amulets", "Amulets and helmets", "Smothered", ["Astramentis", "Alpha's Howl", "Defiance of Destiny", "Yoke of Suffering"]),
    uniques("rings", "Rings and gloves", "Sapping", ["Kalandra's Touch", "Original Sin", "Dream Fragments"]),
    uniques("bodies", "Body armour and boots", "Infested", ["Queen of the Forest"]),
    uniques("weapons", "Weapons and offhands", "Contaminated", []),
    dict(id="rite", title="Rite of the Nameless", group="Rite and bosses", worth=CHAIN, prices=["Head of the King", "Call of the Shadows", "Omen of Whittling", "Divine Orb"],
         picks={WOE: "Pick Tainted, for the belts.", SACRIFICES: ATTRITION}, tip="Ritual pays the most in here: Tribute and rerolls grow with every map of the chain.", tablets=[FREEDOM, MORE_OMENS, MORE_PAGES, MORE_TRIBUTE], maps=RITES),
    dict(id="king", title="King in the Mists", group="Rite and bosses", worth=KING, prices=["Head of the King", "Pragmatism", "Ritualistic Reliquary Key", "From Nothing", "An Audience with the King"],
         picks={WOE: "Pick any.", SACRIFICES: ATTRITION}, tip="Offer all your Tribute until you get An Audience with the King, or buy one.", tablets=[MORE_TRIBUTE, ["% increased Pack Size", "more monsters, more Tribute"], ["% increased chance to be Rare", "rares pay the most Tribute"]],
         maps=["Keep the Audience in your inventory. The Crux of Nothingness shows up on the Atlas, next to a map you have cleared.", "Use a Waystone with a high Waystone drop chance. Players report a second Head in about 4 of 10 kills at 140%.",
               "Hardly move while his red curse is on you, or he stuns you. When he sends you into the maze, follow the wisps."] + BASICS[:2] + [BASICS[4]],
         kill=dict(name="The King", cost=[["An Audience with the King", 1]], drops=[["Head of the King", 1], ["Ingenuity", .28], ["From Nothing", .11], ["The Burden of Shadows", .08], ["Pragmatism", .06], ["Ritualistic Reliquary Key", .005]])),
    dict(id="bodach", title="The Bodach", group="Rite and bosses", worth=CALLS, prices=["Carved Majesty", "M\N{LATIN SMALL LETTER O WITH ACUTE}rrigan's Insight", "Carved Tenacity", "Carved Cunning", "Carved Mischief", "Sylvan's Effigy", "Liminal Coil"],
         picks={WOE: "Pick Tainted, for the belts.", SACRIFICES: ATTRITION}, tip="Every kill gives 3 Ritual points, so this is also the fastest way to finish the tree.", tablets=[FREEDOM, MORE_OMENS, MORE_TRIBUTE],
         maps=["Put 5 Call of the Shadows into the effigy in Caer Tarth. Each Rite map gives one, or you can buy them.", "Open the fight yourself. Only the one who opens it gets the 3 points.", "Nearly all his damage is chaos and physical, so bring 75% chaos resistance."] + RITES[:1],
         kill=dict(name="The Bodach", cost=[["Call of the Shadows", 5]], drops=[["Vestige of Darkness", .56], ["Forgotten Warden", .26], ["Sylvan's Effigy", .1], ["Liminal Coil", .05], ["Periphery", .05], ["M\N{LATIN SMALL LETTER O WITH ACUTE}rrigan's Insight", .05],
                                                                         ["Carved Mischief", .06], ["Carved Majesty", .02], ["Carved Tenacity", .01], ["Carved Cunning", .005]])),
]
# Rough Tribute prices from guides. They change with tablets and deferring. None: nobody has written one down.
RITUAL_OMENS = [["Omen of " + name, cost] for cost, names in (
    (14000, ("Chance", "Sinistral Annulment", "Dextral Annulment", "Sinistral Erasure", "Dextral Erasure", "Sanctification")),
    (5000, ("Whittling", "the Blessed", "Sinistral Crystallisation", "Dextral Crystallisation")), (2500, ("Catalysing Exaltation",)),
    (1300, ("Amelioration", "Sinistral Exaltation", "Dextral Exaltation")), (300, ("Resurgence", "Refreshment", "Greater Exaltation", "the Ancients", "Bartering", "Gambling")),
    (None, ("the Hunt", "Secret Compartments", "Reinforcements", "Answered Prayers"))) for name in names]


def times(place, count, every=1):
    """Over how many point counts a point helps. every: how many points the game gives at once."""
    return count - place + 1 if every == 1 else (count // every - (place - 1) // every) * 1000 + count - place + 1


def order_value(order, gain, every=1):
    """Points can't be taken back, so an order is as good as it is on average over all point counts."""
    return sum(gain[h] * times(place, len(order), every) for place, h in enumerate(order, 1))


def as_bits(nodes, near, worth, opens):
    """(points, {point: bit}, {bit: points beside it}, {bit: what it brings}, {bit: how many points you need first})"""
    hashes = sorted(nodes, key=lambda h: nodes[h]["id"])
    bit = {h: 1 << i for i, h in enumerate(hashes)}
    return hashes, bit, {bit[h]: sum(bit[o] for o in near[h] if o in bit) for h in hashes}, \
        {bit[h]: worth.get(nodes[h]["name"] if nodes[h]["big"] or nodes[h]["name"] in worth else "small", 0) for h in hashes}, {bit[h]: opens.get(nodes[h]["name"], 0) for h in hashes}


def each_bit(bits):
    while bits:
        b = bits & -bits
        bits ^= b
        yield b


def best_order(job):
    """The best of all possible orders. Goes through every set of points you can have (1.7 million for Ritual), from the full tree back to none."""
    nodes, near, start, worth, opens, every = job
    hashes, bit, beside, gain, first = as_bits(nodes, near, worth, opens)
    count = len(nodes) - 1
    layers = [{bit[start]: beside[bit[start]]}]             # taken -> the points next to them
    for step in range(1, count + 1):
        fresh = {}
        for taken, edge in layers[-1].items():
            for b in each_bit(edge):
                if first[b] <= step and taken | b not in fresh:
                    fresh[taken | b] = (edge | beside[b]) & ~(taken | b)
        layers.append(fresh)
    best = [dict.fromkeys(layers[-1], 0)]
    for step in range(count, 0, -1):
        after, now, often = best[-1], {}, times(step, count, every)
        for taken, edge in layers[step - 1].items():
            now[taken] = max((after[taken | b] + gain[b] * often for b in each_bit(edge) if first[b] <= step and taken | b in after), default=-math.inf)
        layers[step] = None
        best.append(now)
    order, taken = [], bit[start]
    for step, after in enumerate(reversed(best[:-1]), 1):
        options = [h for h in hashes if taken | bit[h] in after and not taken & bit[h] and first[bit[h]] <= step]
        h = max(options, key=lambda h: after[taken | bit[h]] + gain[bit[h]] * times(step, count, every))
        order.append(h)
        taken |= bit[h]
    return order


KEPT = 400


def good_order(job):
    """For trees with too many sets of points to go through: keeps the most promising sets at every step."""
    nodes, near, start, worth, opens, _every = job
    hashes, bit, beside, gain, first = as_bits(nodes, near, worth, opens)
    count, ranked = len(nodes) - 1, sorted((b for b in gain), key=lambda b: -gain[b])

    def hope(taken, edge, step):
        """The most the other points can still bring: each as soon as you could get there if it was the only one you wanted."""
        soon, far, seen, now = {}, step, taken, edge
        while now:
            far += 1
            seen |= now
            after = 0
            for b in each_bit(now):
                soon[b] = max(far, first[b])
                after |= beside[b]
            now = after & ~seen
        used, total = set(), 0
        for b in ranked:
            if b in soon:
                place = soon[b]
                while place in used:
                    place += 1
                used.add(place)
                total += gain[b] * (count - place + 1)
        return total
    states = {bit[start]: (0, beside[bit[start]], ())}
    for step in range(1, count + 1):
        fresh = {}
        for taken, (value, edge, order) in states.items():
            for b in each_bit(edge):
                if first[b] <= step:
                    now, worthy = taken | b, value + gain[b] * (count - step + 1)
                    if now not in fresh or fresh[now][0] < worthy:
                        fresh[now] = worthy, (edge | beside[b]) & ~now, order + (b,)
        if len(fresh) > KEPT:
            fresh = dict(sorted(fresh.items(), key=lambda s: -s[1][0] - hope(s[0], s[1][1], step))[:KEPT])
        states = fresh
    back = {b: h for h, b in bit.items()}
    return [back[b] for b in max(states.values())[2]]


def with_orders(atlas, name, goals, from_point, every=1, find=best_order, **more):
    """A method's atlas tree, with the best order for each goal."""
    nodes, near = atlas_tree(atlas, name)
    start = next(h for h, n in nodes.items() if "Start" in n["id"])
    data, number = atlas_packed(atlas, name, nodes, near, start)
    data.update(goals=[], **more)
    paid = {h: n for h, n in nodes.items() if not n["free"]}
    different = {tuple(sorted(goal["worth"].items())): None for goal in goals}
    with Pool(3) as pool:                                   # each one can take about 300 MB
        orders = dict(zip(different, pool.map(find, [(paid, near, start, dict(worth), from_point, every) for worth in different], 1)))
    for goal in goals:
        order = orders[tuple(sorted(goal["worth"].items()))]
        data["goals"].append({**{k: v for k, v in goal.items() if k != "worth"}, "order": [number[h] for h in order]})
    return data


def ritual(atlas):
    return with_orders(atlas, "Ritual", RITUAL, OPENS_AT, title="Ritual", opens={**RITE, **BODACH}, favours=RITUAL_OMENS,
                       note="Fastest points: 5 Call of the Shadows open the Bodach, and each kill gives 3. The maps around Caer Tarth give 1 each, and the quest gives books with more.")


# ---------------------------------------------------------------- Abyss

SWARM, IRE, SURFACE, RUPTURE, UNHOLY, BLOOD = "Stir the Swarm", "Abyssal Ire", "Close to the Surface", "Sprawling Rupture", "Unholy Influence", "Dark Bloodlines"
UNDEATH, BALANCE, VILE, RELICS, WELL, BELOW = "Shadow of Undeath", "Balance of Power", "Vile Treasures", "Ghastly Relics", "Blessing of the Source", "From Below"
DEPTHS, PIT, AVERSIONS, BONES, EVIL, WAR = "Dark Depths", "Lord of the Pit", "Strange Aversions", "Rotting Bones", "Armaments of Evil", "Endless War"
NORTH = {name: "Opens after you close the Northern Abyssal Wounds." for name in (UNHOLY, BLOOD, UNDEATH, WELL, EVIL)}
SOUTH = {name: "Opens after you close the Southern Abyssal Wounds." for name in (SWARM, WAR)}
# The quest closes the Northern Wounds first, the Southern ones after that. How many points you have by then is an estimate.
WOUNDS_AT = {**dict.fromkeys(NORTH, 8), **dict.fromkeys(SOUTH, 16)}

# How much more each point brings, in %. Estimates, from what the game says a point does and what guides agree on.
DEEP = {"small": 6, SURFACE: 25, UNHOLY: 15, BELOW: 5, DEPTHS: 6, RUPTURE: 4, BLOOD: 5, PIT: 8, BALANCE: 8, IRE: 3, AVERSIONS: 1, BONES: 3, RELICS: 2, UNDEATH: 2, SWARM: 2, WAR: 2, WELL: 0, EVIL: 1, VILE: 3}
LICH = {**DEEP, VILE: 50, UNHOLY: 30, PIT: 10, RUPTURE: 6, BALANCE: 12}
GAZE = {**DEEP, VILE: 50, "small": 8, SURFACE: 8, UNHOLY: 6, IRE: 5}
BOSS = {**DEEP, IRE: 100, BALANCE: 60, "small": 7, SURFACE: 5, VILE: 10, UNHOLY: 5}
PITS = {**DEEP, "small": 2, BELOW: 25, DEPTHS: 30, RELICS: 10, PIT: 12, SURFACE: 5, UNHOLY: 4}
COFFER = {**PITS, AVERSIONS: 25, BALANCE: 35}
BONE = {**PITS, BONES: 25, AVERSIONS: 1, BALANCE: 2}
EXILE = {**DEEP, "small": 1, UNDEATH: 50, PIT: 25, BELOW: 15, DEPTHS: 18, WELL: 5, SURFACE: 2, UNHOLY: 3, VILE: 2, BALANCE: 1, RUPTURE: 2}
MIX = {**DEEP, "small": 4, VILE: 30, BELOW: 15, DEPTHS: 18, UNHOLY: 20, SURFACE: 15, PIT: 12, BALANCE: 15, AVERSIONS: 8, IRE: 8, BONES: 8, RUPTURE: 8}

MORE_DEPTHS = ["Abysses have % increased chance to lead to an Abyssal Depths", "take it when it costs the same as a plain tablet"]
MORE_ABYSS, FOUR = ["Map contains an additional Abyss", "always works"], ["% chance to contain four additional Abysses", "the best one when it's cheap"]
REWARDS = ["Abyss Pits are twice as likely to have Rewards", "two of these tablets and every closed pit should give a chest"]
ABYSS_RARES, MODDED = ["2 to 3 additional Rare Monsters are spawned from Abysses", "more rares that can drop an Omen"], ["% increased chance for Abyssal Modifiers", "harder rares with more loot"]
DESECRATED, FIND = ["% increased chance for Desecrated Currency", "more bones"], ["% increased Rarity of Items found in Map", "better loot from the chests"]
PER_PIT = ["% increased Effectiveness for each closed Pit", "close the small pits first and the one with the best rare last"]
CHEAP = "Cheap Abyss Tablets are enough here. Each one makes the Depths better once you have Close to the Surface, whatever is written on it."
PLAY = ["Kill the monsters right where they stand, next to the green cracks. Don't drag others over, they don't count.",
        "Kill every rare next to a crack. What comes out of the pit copies its rarity and modifiers.",
        "Close every pit. Only the last one can open the way into the Abyssal Depths."]
INSIDE = ["In the Depths, kill the last rare before you open the chests. It nearly always drops an Omen.", "Don't die in the Depths. You can't go back in."]
SPLIT = "Ulaman's rares can split into copies. Each copy can drop its own loot, so kill them all."
OUTSIDE = "Rares with Amanamu's Void stand in a dark cloud. Lure them out first: you can't hurt them from outside, and a kill outside the cloud can drop the good Omens."
WAYSTONE = "The modifiers of your Waystone count in the Depths with Close to the Surface. Look for monster effectiveness and item rarity."
TIER = "Pick Desecration. It works on every Tier 5 rare, the double one only on 1 in 10."
AGITATE, SCATTER = "Pick Agitation. If the last pits kill you, use Proliferation.", "Pick Proliferation. It spreads the pits, so more of them open next to something good."
ULAMAN, AMANAMU = "Pick Ulaman", "Pick Amanamu"


def picks(faction, treasure="Omens", pit=AGITATE):
    return {BALANCE: faction, VILE: "Pick %s." % treasure, PIT: pit, EVIL: TIER}


EITHER = ULAMAN + ". A test of 150 maps found Amanamu just as good. Choose Amanamu if you also want Invitations."
LIGHT = ["Omen of Light", "Omen of Abyssal Echoes", "Omen of Dextral Necromancy", "Omen of Sinistral Necromancy"]
ANCIENT = ["Ancient Jawbone", "Ancient Collarbone", "Ancient Rib"]
ABYSS = [
    dict(id="omens", title="Omens of Light and Echoes", group="Omens and currency", worth=LICH, prices=LIGHT, picks=picks(EITHER),
         tip="Nearly all of them come from the last rare of an Abyssal Depths, so open as many Depths as you can.", tablets=[MORE_DEPTHS, ABYSS_RARES, MODDED],
         maps=[CHEAP, WAYSTONE] + PLAY + INSIDE + [SPLIT, "Omen of Light is rare. One in 20 maps is normal, so don't judge it after a few.", "Check that your loot filter shows Abyss Omens. Some hide them."]),
    dict(id="chests", title="Currency chests", group="Omens and currency", worth=COFFER, prices=["Divine Orb", "Chaos Orb", "Exalted Orb"],
         picks=picks(ULAMAN + ". With Strange Aversions only he has currency chests.", pit="Pick Proliferation. Pits that are too close can give one chest instead of two. Use Agitation if you want harder monsters."),
         tip="Steady raw currency from closed pits. It needs less damage than the other Abyss farms.", tablets=[REWARDS, FOUR, MORE_ABYSS, FIND],
         maps=["Item rarity on your gear and Waystones makes the chests better.", "With Ghastly Relics big chests become strongboxes. Use an Orb of Alchemy on them before you open them."] + PLAY),
    dict(id="bones", title="Bones for desecrating", group="Omens and currency", worth=BONE, prices=ANCIENT + ["Preserved Cranium", "Preserved Collarbone"], picks=picks(ULAMAN + ", he is the easiest to kill."),
         tip="Ancient bones are rare in maps. The Vessel of Kulemak drops one every time.", tablets=[DESECRATED, REWARDS, FOUR, MORE_ABYSS],
         maps=["Ancient bones only drop at area level 75 and above.", "Preserved Jawbones and Ribs are cheap, so use them yourself."] + PLAY),
    dict(id="eyes", title="Abyssal Eyes", group="Abyssal Depths", worth=GAZE, prices=["Tecrod's Gaze", "Ulaman's Gaze", "Amanamu's Gaze", "Kurgal's Gaze"], picks=picks(EITHER, "Eyes"),
         tip="A jackpot. They only come from the big chest at the end of an Abyssal Depths.", tablets=[MORE_DEPTHS, MORE_ABYSS, FOUR], maps=[CHEAP, WAYSTONE] + PLAY + INSIDE),
    dict(id="lineage", title="Lineage Supports", group="Abyssal Depths", worth=GAZE, prices=["Amanamu's Tithe", "Tecrod's Revenge", "Kurgal's Leash", "Kulemak's Dominion"], picks=picks(EITHER, "Lineage Supports"),
         tip="They only come from the big chest at the end of an Abyssal Depths, and very rarely. Omens usually pay more.", tablets=[MORE_DEPTHS, MORE_ABYSS, FOUR], maps=[CHEAP, WAYSTONE] + PLAY + INSIDE),
    dict(id="invitations", title="Kulemak's Invitation", group="Bosses", worth=BOSS, prices=["Kulemak's Invitation"] + LIGHT[:2],
         picks=picks(AMANAMU + ". In a test, 77 of his maps gave 14 Invitations and 76 Ulaman maps gave none."),
         tip="Tasgul and Vandroth always drop one. They wait at the end of some Abyssal Depths.", tablets=[MORE_DEPTHS, MORE_ABYSS, FOUR],
         maps=["Use Tier 15 Waystones or better. Below area level 79 the bosses don't show up.", CHEAP] + PLAY[2:] +
              ["With the full tree expect about one boss in 7 maps.", OUTSIDE, "Tasgul: stand close to him when he marks a ring around himself, and keep off the tracks of the stone balls.",
               "Vandroth: nearly all his damage is cold, so bring 75% cold resistance."]),
    dict(id="vessel", title="Vessel of Kulemak", group="Bosses", worth=BOSS, prices=["The Master's Reach"] + ANCIENT + ["Undying Hate", "Kulemak's Invitation"], picks=picks(AMANAMU + ", the one who leads to Invitations."),
         tip="Every kill gives 3 Abyss points, so this is also the fastest way to finish the tree.", tablets=[MORE_DEPTHS, MORE_ABYSS, FOUR],
         maps=["Put a Kulemak's Invitation in your inventory, go to the Well of Souls and choose Jump In.", "Open the fight yourself. Only the one who opens it gets the 3 points.",
               "After the first kill, Take the Finger ends it. You keep the Ancient bone either way.",
               "For The Master's Reach and Undying Hate, steal the power of a Lich three times and then Return the Finger. Each round is harder."],
         kill=dict(name="The Vessel at full strength", cost=[["Kulemak's Invitation", 1]], drops=[["Ancient Collarbone", .39], ["Ancient Jawbone", .32], ["Ancient Rib", .29], ["The Master's Reach", .033], ["Grip of Kulemak", 1]])),
    dict(id="exiles", title="Heart of the Well", group="Other", worth=EXILE, prices=["Heart of the Well"], picks=picks(ULAMAN + ", he is the easiest to kill.", pit=SCATTER),
         tip="Rogue Exiles next to an Abyss can turn Lichborn, and those can drop the jewel.", tablets=[["Map contains an additional Rogue Exile", "the one that matters. It can be expensive"], FOUR, MORE_ABYSS, ABYSS_RARES],
         maps=["Take the Rogue Exile points on the main atlas tree too: Fellow Outcasts and The Chosen Path.", "Only Exiles that spawn next to an Abyss can turn. Dragging one over does nothing.",
               "The jewel's price depends on its modifiers, so use the price key on each one."] + PLAY[:1] + PLAY[2:]),
    dict(id="everything", title="A bit of everything", group="Other", worth=MIX, prices=LIGHT[:2] + ANCIENT[:1] + ["Tecrod's Gaze", "Kulemak's Invitation"], picks=picks(ULAMAN + ", for the currency chests."),
         tip="For normal mapping with an Abyss Tablet or two.", tablets=[MORE_ABYSS, FOUR, MORE_DEPTHS, REWARDS],
         maps=["Two Abyss Tablets and one Delirium Tablet go well together. Run the fog first, then finish the Depths.", WAYSTONE] + PLAY + INSIDE),
]
LAST, TROVE, LICHES = "The last rare of a Depths", "The big chest at the end of a Depths", "Rares with a Lichborn modifier"
ABYSS_DROPS = [*([name, LAST] for name in LIGHT), *([name, LICHES] for name in ("Omen of Putrefaction", "Omen of the Blackblooded", "Omen of the Sovereign", "Omen of the Liege")),
               *([name, "Vessel of Kulemak, or a chest from area level 75"] for name in ANCIENT), ["Preserved Cranium", "Chests from pits"], ["Preserved Collarbone", "Chests from pits"],
               ["Preserved Rib", "Chests from pits"], ["Preserved Jawbone", "Chests from pits"], ["Gnawed Rib", "Chests up to area level 64"], ["Gnawed Collarbone", "Chests up to area level 64"], ["Gnawed Jawbone", "Chests up to area level 64"],
               *([name, TROVE] for name in ("Tecrod's Gaze", "Ulaman's Gaze", "Amanamu's Gaze", "Kurgal's Gaze", "Amanamu's Tithe", "Tecrod's Revenge", "Kurgal's Leash", "Kulemak's Dominion")),
               ["Kulemak's Invitation", "Tasgul and Vandroth"], ["Essence of the Abyss", "Essence monsters next to an Abyss"], ["Heart of the Well", "Lichborn Rogue Exiles"],
               ["The Master's Reach", "Vessel of Kulemak at full strength"], ["Undying Hate", "Vessel of Kulemak at full strength"]]


def abyss(atlas):
    return with_orders(atlas, "Abyss", ABYSS, WOUNDS_AT, title="Abyss", opens={**NORTH, **SOUTH}, drops=ABYSS_DROPS,
                       note="The maps along the three green fissures around the Well of Souls give points. Start with the northern one: it opens five points of this tree. "
                            "A Lightless Book of Knowledge gives 2, and each Vessel of Kulemak kill gives 3. Balance of Power does nothing in maps on a fissure.")


# ---------------------------------------------------------------- Expedition

SEA, SEEDS, TOMB, TRACTION, DOUBLE, GRAND = "Cultivate the Sea", "Sown Seeds", "Face the Past", "Gaining Traction", "Double or Nothing", "The Quest Continues"
LUCKY, SENTRIES, INVEST, STEADY, EDGE, SITES = "Feeling Lucky?", "Buried Ambition", "Calculated Investment", "Steady Development", "Strategic Advantage", "Expanding Territory"

# How much more each point brings, in %. Estimates, from what the game says a point does and what guides agree on.
LOGBOOKS = {"small": 5, SEEDS: 50, SITES: 25, STEADY: 15, TOMB: 12, DOUBLE: 8, SENTRIES: 8, EDGE: 6, INVEST: 3, TRACTION: 2, GRAND: 1, LUCKY: 1, SEA: 1}
CHAINS = {"small": 0, TRACTION: 50, DOUBLE: 30, GRAND: 20, INVEST: 20, STEADY: 12, LUCKY: 12, SEA: 12, SITES: 10, EDGE: 4, SENTRIES: 4, TOMB: 2, SEEDS: 1}
CHESTS = {"small": 0, GRAND: 20, SEA: 15, STEADY: 8, LUCKY: 6, EDGE: 6, INVEST: 5, SITES: 5, TRACTION: 4, DOUBLE: 2, TOMB: 2, SENTRIES: 1, SEEDS: 1}
SAGAS = {**LOGBOOKS, SEEDS: 40, TOMB: 20, GRAND: 8, EDGE: 10, SEA: 2}
FROZEN = {**LOGBOOKS, SITES: 40, SEA: 25, STEADY: 15, SEEDS: 20, SENTRIES: 15, TRACTION: 15, INVEST: 12, "small": 2}
VOYAGE = {**LOGBOOKS, SEEDS: 40, TRACTION: 20, INVEST: 10, GRAND: 12, LUCKY: 8, SEA: 6, DOUBLE: 12}


def sails(sites, steady, edge, double, invest, sea):
    return {SITES: sites, STEADY: steady, EDGE: edge, DOUBLE: double, INVEST: invest, SEA: sea}


LAND, OCEAN = "Pick Expeditions. They only help in normal maps, so change to Remnants once you mostly sail.", "Pick Remnants."
REMNANT = "Pick Remnants. If you can't reach everything with your explosives, pick Explosives."
IMPACT, NOTHING = "Pick Impact. Speed does nothing for the monsters of a Remnant.", "Pick Nothing until your build is strong, then Double."
AMOUNT, WATER = "Pick Quantity. It pays well without making the monsters harder.", "Pick Water, and Currency in Water Mastery on the main tree."
IRRADIATED = ["Irradiated Tablets: % increased Rarity of Items found in Map", "Expedition Tablets do nothing in a Grand Expedition"]
MORE_REMNANTS, MORE_RUNIC = ["% Surpassing chance to contain an additional Verisium Remnant", "the most wanted one, so a good one also sells"], ["% increased number of Runic Monster Markers", "more monsters that can drop a Logbook"]
MORE_BOOKS = ["% increased Quantity of Expedition Logbooks dropped by Runic Monsters", "more trips out to sea"]
CHAIN_RULES = ["Look at every Remnant before you place anything. Each one passes a rune on to all that come after it.",
               "Start with small Remnants that carry Opulent or Power, and end on the big ones with 7 to 10 slots.",
               "Hold the mouse over each Remnant first. One immunity that your build can't handle spoils everything after it.",
               "Use Liquid Verisium on Remnants with bad rewards, but only in Grand Expeditions."]
RUMOURS = "Open Uncharted Waters with three rumours or more. \"Fallen stars...\" is always worth it: you can choose a Perfect Flux there."
DEATH = "One death at the end of a chain costs you the whole region. Four or five modifiers on the Waystone give you more tries."
EXPEDITION = [
    dict(id="everything", title="A bit of everything", group="Start here", worth=VOYAGE, prices=["Expedition Logbook", "Uhtred's Saga", "Olroth's Saga", "Medved's Saga", "Liquid Verisium"],
         picks=sails(LAND, REMNANT, IMPACT, NOTHING, AMOUNT, WATER), tip="Find Logbooks in normal maps, then sail out with them. Logbooks are cheap, so you can also buy them.", tablets=[MORE_REMNANTS, MORE_RUNIC, MORE_BOOKS],
         maps=["Put an Expedition Tablet on your map. A second one adds a Remnant, a third one another Expedition.", "Look at the whole site first. Each explosive has to sit close to the last one.",
               "Reach a Remnant early. Only what you dig up after it gets better.", "End on the big monster markers. Runic Monsters drop the Logbooks.",
               "Use the Logbook at a Logbook Expedition on the Atlas. It opens a stretch of ocean with a Grand Expedition.", RUMOURS]),
    dict(id="chests", title="Currency chests", group="Grand Expeditions", worth=CHESTS, prices=["Divine Orb", "Chaos Orb", "Exalted Orb", "Expedition Logbook"],
         picks=sails(OCEAN, "Pick Remnants.", IMPACT, "Pick Nothing. You skip most fights, so keep the others easy.", AMOUNT, WATER), tip="The best farm for a fresh character. You blow up the chests and skip the hard fights.",
         tablets=[IRRADIATED], maps=["Use Tier 15 Waystones with an Orb of Alchemy. Greater and Perfect orbs don't drop in low maps.", "Open every yellow chest first. The glowing ones hold much more.",
                                     "Only fight a Remnant if you want its reward.", "Item rarity on your gear makes the chests better too.", DEATH, RUMOURS]),
    dict(id="chains", title="Long Remnant chains", group="Grand Expeditions", worth=CHAINS, prices=["Perfect Flux", "Divine Orb", "Celestial Alloy", "Liquid Verisium", "Expedition Logbook"],
         picks=sails(OCEAN, "Pick Remnants.", IMPACT, "Pick Double. If a wave kills you, go back to Nothing before you change anything else.", AMOUNT, "Pick Forest for more Rare Monsters. Swamp is easier."),
         tip="Earns the most, but you need a strong build. The last packs of a chain drop most of the loot.",
         tablets=[["Irradiated Tablets: 1 additional random modifier", "the one that makes a tablet expensive"], ["Irradiated Tablets: increased Effectiveness of Monsters", "harder monsters with more loot"],
                  ["Irradiated Tablets: increased number of Rare Monsters", "more rares in every wave"]],
         maps=CHAIN_RULES + ["Kill every monster of a wave. The next one doesn't start before that, so check the edges.", DEATH, RUMOURS]),
    dict(id="logbooks", title="Expedition Logbooks", group="Normal maps", worth=LOGBOOKS, prices=["Expedition Logbook", "Uhtred's Saga", "Olroth's Saga", "Medved's Saga"],
         picks=sails("Pick Expeditions.", REMNANT, IMPACT, "Pick Double if your build can take it. Every Runic Modifier makes a Logbook more likely.", AMOUNT, WATER),
         tip="Only worth it if you play without trading. Logbooks sell for very little.", tablets=[MORE_BOOKS, MORE_RUNIC, MORE_REMNANTS],
         maps=["Use two to four Expedition Tablets on each map.", "Cover every red flag. Runic Monsters drop the Logbooks, but not inside Grand Expeditions.",
               "Styrn in the Tomb of the Fallen Knight always drops one.", "Forgotten By Time doubles Runic Monsters and lets them start at half life. It's the best tablet for this."]),
    dict(id="ice", title="Bosses encased in ice", group="Normal maps", worth=FROZEN, prices=["Divine Orb"], picks=sails("Pick Expeditions.", REMNANT, IMPACT, NOTHING, AMOUNT, "Pick Swamp, for more loot from unique monsters."),
         tip="A side farm for the ocean maps between two Grand Expeditions. It pays in raw currency.", tablets=[["1 Additional Boss encased in ice", "two tablets with this one"], ["Clear Skies", "keeps the fog up, so the bosses also drop Liquid Emotions"]],
         maps=["The tablets are expensive. Check their price first, because selling them is often the better deal.", "Ocean maps already have an Expedition, so two tablets do there what three do on land."]),
    dict(id="bosses", title="Olroth and the other bosses", group="Bosses", worth=SAGAS, prices=["Heroic Tragedy", "Svalinn", "Twisted Empyrean", "Uhtred's Rite", "Uhtred's Chalice", "Shattered Triskelion", "Olroth's Saga", "Uhtred's Saga"],
         picks=sails(LAND, REMNANT, IMPACT, NOTHING, AMOUNT, "Pick Swamp, for more loot from unique monsters."), tip="Four of these kills finish the tree, because each one gives 6 points.", tablets=[MORE_BOOKS, MORE_RUNIC, MORE_REMNANTS],
         maps=["Put a Saga in your inventory and use it before the Logbook. Its boss is then sure to be in the area you open.", "You can use several Sagas for one Logbook.",
               "Uhtred is worth a visit until he drops his quest item. Each character finds it only once.", "Olroth drops the Shattered Triskelion. Repair it at the Verisium Anvil and bring it to Makoru to fight the Aberration.",
               "Bring cold resistance for Olroth and keep moving."]),
]
EXPEDITION_DROPS = [["Perfect Flux", "You can choose it at the Remnant with 10 slots in the Moor of Fallen Skies"], ["Aldur's Legacy", "Grand Expeditions, very rare"],
                    ["Heroic Tragedy", "Expedition bosses"], ["Svalinn", "Expedition bosses"], ["Twisted Empyrean", "Expedition bosses"], ["Uhtred's Chalice", "Uhtred"], ["Uhtred's Rite", "Expedition bosses"],
                    ["Olroth's Resolve", "Olroth"], ["Keeper of the Arc", "Expedition bosses"], ["Olrovasara", "Olroth"], ["Shattered Triskelion", "Olroth"], ["The Triskelion Reforged", "A repaired Shattered Triskelion. Repair it before you sell it"],
                    ["Uhtred's Saga", "Expeditions"], ["Olroth's Saga", "Expeditions"], ["Medved's Saga", "Expeditions"], ["Vorana's Saga", "Expeditions"], ["Expedition Logbook", "Runic Monsters in normal maps"],
                    ["Liquid Verisium", "Expeditions, and Farrow sells it with Feeling Lucky?"], *([name, "Rewards of Remnants"] for name in (
                        "Celestial Alloy", "Transcendent Alloy", "Sovereign Alloy", "The Runebinder's Alloy", "The Runefather's Alloy", "Void Flux", "Chilling Flux", "Blazing Flux", "Crackling Flux"))]


def expedition(atlas):
    return with_orders(atlas, "Expedition", EXPEDITION, {}, 6, title="Expedition", opens={}, drops=EXPEDITION_DROPS,
                       note="Each Expedition boss gives 6 points: Medved, Vorana, Uhtred, Olroth and the Aberration. So the order looks at what you have after 6, 12 and 18 points.")


# ---------------------------------------------------------------- the Vaal Temple, called Incursion inside the game

TRAINING, ASSETS, VESTMENTS, MILITARY, OFFERINGS, KEEPERS = "Training and Preparation", "Atziri's Assets", "Bloodrite Vestments", "Military Reinforcements", "Offerings to the Queen", "Loyal Gatekeepers"
EMPIRE, ARTERIES, LEGIONS, ARCHITECT, AUTHORITY, MACHINES = "Riches of the Empire", "Efficient Arteries", "Patrolling Legions", "The Lost Architect", "Stolen Authority", "Xipocado's Machinations"
RELAYS, TIER_4, BIOMES, TREASURES, ROYAL, DESIGNS = "Power Relays", "Transcendent Progress", "Secrets of the Ancients", "Protected Treasures", "Royal Prerogative", "Expanded Designs"

# How much more each point brings, in %. Estimates, from what the game says a point does and what guides agree on.
QUEEN_RUNS = {"small": 3, ASSETS: 35, EMPIRE: 15, DESIGNS: 20, TRAINING: 10, AUTHORITY: 10, TREASURES: 10, VESTMENTS: 8, ROYAL: 4, RELAYS: 4, ARTERIES: 2, MACHINES: 2, TIER_4: 2, ARCHITECT: 2,
              LEGIONS: 1, MILITARY: 1, OFFERINGS: 1, KEEPERS: 1, BIOMES: -30}
SMITHY = {**QUEEN_RUNS, "small": 4, ASSETS: 2, VESTMENTS: 1, EMPIRE: 15, TIER_4: 30, AUTHORITY: 15, RELAYS: 8, ARTERIES: 12, MACHINES: 5, DESIGNS: 8, TREASURES: 4}
VAULTS = {**QUEEN_RUNS, DESIGNS: 50, TREASURES: 40, ROYAL: 12, AUTHORITY: 12, ASSETS: 10, EMPIRE: 8}
GUARDS = {**QUEEN_RUNS, "small": 1, LEGIONS: 20, MILITARY: 25, OFFERINGS: 12, KEEPERS: 15, ASSETS: 10, DESIGNS: 8, EMPIRE: 8}
TRAP = "Left for last on purpose. Biome rooms can take the place of better rooms, and the extra room it should give has been switched off since December 25."
WEALTH = {ASSETS: "Pick Wealth. Temple currency always sells."}
CRYSTAL, CALM = ["% chance to gain an additional Crystal from Vaal Beacons", "only if it costs about as much as a plain one"], ["Any plain Temple Tablet", "three of them on each map. They cost next to nothing"]
FILL = ["Run from beacon to beacon and leave. Kill the monsters around one and you get its crystal. You don't need the chest.", "You can store 60 Energised Crystals, and each temple costs 6. So fill up first, then do 10 temples in a row."]
PATH = ["Lay a straight line of Path tiles from the entrance to the Architect and Atziri. Not enough tiles? Enter, leave and close the temple to get new ones.",
        "Put other rooms along the sides and at the far ends. They break first and protect your line."]
SELL = "Take the bench of a finished room as an orb instead of using it. The orb is what you sell."
TEMPLE = [
    dict(id="atziri", title="Atziri every second run", group="The temple", worth=QUEEN_RUNS, prices=["Atziri's Communion", "Atziri's Splendour", "Flesh Crucible", "Architect's Orb", "Vaal Cultivation Orb"], picks=WEALTH,
         tip="Cheap to run and easy to build. Each Atziri kill also gives Temple points.", tablets=[CALM, CRYSTAL],
         maps=FILL + PATH + ["Clear half of the rooms to open the Architect's door. The temple has to be level 75 or more when you beat him, so use crystals from high maps.",
                             "Place the Royal Access Chamber where your line can reach it, then close the temple.", "Next run: clear that chamber and kill Atziri. It's gone once you leave.",
                             "Put the medallion she drops into the middle of the room. Without it you lose most of the loot.", "If she kills you, the temple stays open and you can try again."]),
    dict(id="currency", title="Temple currency (Smithies)", group="The temple", worth=SMITHY, prices=["Vaal Catalysing Infuser", "Architect's Orb", "Vaal Blacksmith's Infuser", "Vaal Cultivation Orb", "Core Destabiliser", "Crystallised Corruption"],
         picks={ASSETS: "Pick Designs. You need the medallions to raise rooms."}, tip="Pays the most here, but building it takes 3 to 4 hours. After that every run brings orbs you can sell.", tablets=[CALM, CRYSTAL],
         maps=FILL + ["Build lines of Smithies with Golem Works between them, and a Generator close by.", "A Smithy, Corruption Chamber, Sacrificial Chamber, Alchemy Lab or Thaumaturge gives its orb at tier 3.", SELL,
                      "Don't kill Atziri or the Architect here. Each of them destroys about 30% of your rooms instead of 10%.", "Quipolatl's Medallion raises a room by one tier. Juatalotli's Medallion saves a room once, so keep it for your best one.",
                      "Put rooms you don't need near the entrance. The temple breaks there first."]),
    dict(id="vaults", title="Restricted Rooms", group="The temple", worth=VAULTS, prices=["Orb of Extraction", "Atziri's Communion", "Ancient Infuser", "Divine Orb"], picks=WEALTH,
         tip="Every Architect kill lets you place one of these rooms, and two with Expanded Designs.", tablets=[CALM, CRYSTAL],
         maps=FILL + PATH + ["Extraction Chamber: take the Orb of Extraction.", "Vault of Reverence: a random Lineage Support Gem. Ancient Reliquary Vault: one unique.", "Kishara's Vault: currency. Jiquani's Vault: runes.",
                             "Use the room on the visit you open it. It's gone when you leave.", "Hayoxi's Medallion rerolls a room you don't want. Estazunti's Medallion lets you place one more."]),
    dict(id="beacons", title="Beacons on the way", group="Next to another farm", worth=GUARDS, prices=["Architect's Orb", "Vaal Catalysing Infuser", "Atziri's Communion"], picks=WEALTH,
         tip="For your travel maps. The beacons add monsters, and the crystals come for free.", tablets=[CRYSTAL, CALM],
         maps=["Put Temple Tablets on maps you run anyway, like the way to a Citadel or a castle."] + FILL + PATH[:1] + ["The maps in Lira Vaal always have crystals."]),
]
TEMPLE_DROPS = [["Atziri's Communion", "Atziri, very rare"], ["Atziri's Splendour", "Atziri"], ["Flesh Crucible", "Atziri"], ["Orb of Extraction", "Extraction Chamber"], ["Vaal Catalysing Infuser", "Smithy at tier 3"],
                ["Architect's Orb", "Corruption Chamber at tier 3"], ["Vaal Blacksmith's Infuser", "Smithy at tier 3"], ["Vaal Armourer's Infuser", "Smithy at tier 3"], ["Vaal Arcanist's Infuser", "Smithy at tier 3"],
                ["Vaal Cultivation Orb", "Sacrificial Chamber at tier 3"], ["Core Destabiliser", "Alchemy Lab at tier 3"], ["Crystallised Corruption", "Thaumaturge at tier 3"], ["Ancient Infuser", "Tablet Research Vault"],
                *([name + " Orb of Sacrifice", "Inside the temple"] for name in ("Kamasa's", "Kopec's", "Yugul's", "Yaomac's")), ["Vaal Siphoner", "Inside the temple"]]


def temple(atlas):
    return with_orders(atlas, "Incursion", TEMPLE, {}, title="Vaal Temple", opens={BIOMES: TRAP}, drops=TEMPLE_DROPS,
                       note="Points come from the maps around the Vaal Ruins, and each Atziri kill gives 3. The small points only slow the decay by 1% each, but there are 18 of them.")


# ---------------------------------------------------------------- the main atlas tree

MAGIC, MANY_RARES, DOMINATION = "Eons of Contamination", "Eons of Escalation", "Eons of Domination"
MUTATING, ADAPTIVE, JOURNEY, NEMESIS, THRONGS = "Mutating Monsters", "Adaptive Biology", "The Journey Ahead", "Nemesis Rising", "Evolving Throngs"
POWER_1, POWER_2, CHOSEN, EXCEPTIONAL = "Overlord's Influence", "Overlord's Domain", "The Chosen Path", "Environment of the Exceptional"
MATRIARCH, PATRIARCH, DIVINE, SPIRES, ANCIENTS = "Matriarch's Power", "Patriarch's Power", "Divine Power", "Spires of the Precursors", "Precursor Influence"
ESSENCE = EDICT, LATTICE, DOWSING, OVERGROWTH, PATTERNS, ENERGIES, CORRUPTED = \
    "Edict's Aftermath", "Multi-Dimensional Lattice", "Essence Dowsing", "Crystalline Overgrowth", "Crystalline Patterns", "Intensifying Energies", "Corrupted Lattices"
BOXES = CACHES, BARDIYAN, CREED, SYMBIOTIC, HOARD = "Treasured Caches", "Bardiyan Craftsmanship", "Craftsman's Creed", "Symbiotic Strongboxes", "Adversary's Hoard"
SHRINES = ALTARS, SEASONAL, BLESSING, CURIOUS, SHOWDOWN, MASSES = "Scattered Relics", "Seasonal Blessing", "Divined Blessing", "Curious Spirits", "Fabled Showdown", "Gathered Masses"
CIRCLES = SERLE, ENERGISED, STONES, IRREGULAR, RUNELORD = "Serle's Legacy", "Energised Runes", "Blood on the Stones", "Irregular Stones", "Lord of the Runes"
EXILES = OUTCASTS, DRESSED, EQUIPPED, ALLIANCES, DUELS, LOCALS = "Fellow Outcasts", "Dressed in Fineries", "Well-equipped Opponents", "Uncommon Alliances", "Legendary Duels", "Famous Locals"
WISPS = DELWYN, LIGHTS, RIVERS, VIRIDI, WIND, SPOILS, SAP = \
    "Delwyn's Tracking", "Light of the Dra\N{LATIN SMALL LETTER I WITH ACUTE}ocht", "Unseen Rivers", "Viridi's Sacrifice", "On the Wind", "Spirit-Touched Spoils", "Sacred Sap"
TURMOIL, INVADED, PRECURSORS = "Civil Turmoil", "Civil Contentment", "History of the Precursors"
EZOMYTES, FARIDUN, VAAL = "History of the Ezomytes", "History of the Faridun", "History of the Vaal"
CLEANSED, GIFT, CATACLYSM, HEART = "Healing the Land", "Gift of the Cleansed", "Cataclysm's Wake", "Heart of Corruption"
LANDS = ("Desert", "Water", "Grass", "Mountain", "Swamp", "Forest")
DESERT, WATERS, GRASS, MOUNTAIN, SWAMP, FOREST = (land + " Adept" for land in LANDS)
DESERT_2, WATERS_2, GRASS_2, MOUNTAIN_2, SWAMP_2, FOREST_2 = (land + " Mastery" for land in LANDS)

GATEWAY = (MUTATING, ADAPTIVE, JOURNEY, NEMESIS, THRONGS, CURIOUS, SHOWDOWN, SYMBIOTIC, OVERGROWTH, PATTERNS, IRREGULAR, ALLIANCES, DUELS, VIRIDI, WIND)
MONOLITH = (SPIRES, ANCIENTS, EXCEPTIONAL, CLEANSED, GIFT, CATACLYSM, HEART, TURMOIL, INVADED, PRECURSORS, EZOMYTES, FARIDUN, VAAL, ENERGIES, CORRUPTED, MASSES, RUNELORD, LOCALS, SPOILS, SAP, HOARD,
            DESERT_2, WATERS_2, GRASS_2, MOUNTAIN_2, SWAMP_2, FOREST_2)
FORTRESS = {**{name: "Opens after the Eastern or Western Gateway." for name in GATEWAY}, **{name: "Opens after the Burning Monolith." for name in MONOLITH},
            POWER_1: "Opens after the Eastern Enigma Chamber.", POWER_2: "Opens after the Western Enigma Chamber.", CHOSEN: "Opens after either Enigma Chamber.",
            MATRIARCH: "Opens after the Matriarch Halls.", PATRIARCH: "Opens after the Patriarch Halls.", DIVINE: "Opens after you beat the last boss of the Fortress."}
# The Fortress quest alone ends at 25 to 30 points. Where each part of it falls is an estimate.
FORTRESS_AT = {**dict.fromkeys(GATEWAY, 12), POWER_1: 16, POWER_2: 16, CHOSEN: 16, **dict.fromkeys(MONOLITH, 18), MATRIARCH: 25, PATRIARCH: 25, DIVINE: 31}
ENTERED = {"Greater Gifts": "Free: open a Moment of Zen once.", "Mysteries of Silence": "Free: open The Silent Cave once.", "Verdant Growth": "Free: open an Untainted Paradise once.",
           "Shattered Questions": "Free: open The Fractured Lake once.", "Distant Origins": "Free: open The Ezomyte Megaliths once."}

# How much more each point brings, in %. Estimates, from what the game says a point does and what guides agree on.
LOOT = {MUTATING: 20, ADAPTIVE: 20, MANY_RARES: 18, MAGIC: 12, DOMINATION: 12, JOURNEY: 10, NEMESIS: 10, THRONGS: 7, EXCEPTIONAL: 14, MATRIARCH: 14, PATRIARCH: 12, DIVINE: 10, SPIRES: 12, ANCIENTS: 14,
        CHOSEN: 6, POWER_1: 4, POWER_2: 4, OUTCASTS: 5, SERLE: 5, EDICT: 6, CACHES: 5, ALTARS: 4, DELWYN: 1,
        LATTICE: 3, DOWSING: 2, OVERGROWTH: 3, PATTERNS: 1, ENERGIES: 2, CORRUPTED: 1, BARDIYAN: 2, CREED: .5, SYMBIOTIC: 4, HOARD: 3, SEASONAL: 3, BLESSING: 1, CURIOUS: 3, SHOWDOWN: 1.5, MASSES: 1,
        ENERGISED: 2, STONES: 1, IRREGULAR: 2, RUNELORD: 2, DRESSED: 1, EQUIPPED: .5, ALLIANCES: 1.5, DUELS: .5, LOCALS: 1, LIGHTS: .5, RIVERS: .3, VIRIDI: .5, WIND: .2, SPOILS: .5, SAP: .2,
        DESERT: 3, WATERS: 3, GRASS: 3, MOUNTAIN: 3, SWAMP: 2.5, FOREST: 4, DESERT_2: 2, WATERS_2: 3, GRASS_2: 4, MOUNTAIN_2: 3, SWAMP_2: 2, FOREST_2: 3,
        TURMOIL: 5, INVADED: 4, PRECURSORS: 2, EZOMYTES: 1, FARIDUN: .8, VAAL: 1, CLEANSED: 5, GIFT: 1, CATACLYSM: 1, HEART: 1}
HALF = {name: value / 2 for name, value in LOOT.items()}
SUPPLY = {**HALF, MAGIC: 25, MANY_RARES: 20, DOMINATION: 25, OUTCASTS: 14, MUTATING: 30, ADAPTIVE: 30, EXCEPTIONAL: 35, MATRIARCH: 15, DIVINE: 15, SPIRES: 20, ANCIENTS: 20, ALLIANCES: 5, MOUNTAIN_2: 10, SERLE: 8}
FIGHTS = {**LOOT, MUTATING: 35, ADAPTIVE: 35, MANY_RARES: 30, JOURNEY: 22, NEMESIS: 22, MAGIC: 15, THRONGS: 12, TURMOIL: 10, FOREST: 8, FOREST_2: 6, GRASS_2: 6, PATRIARCH: 15, MATRIARCH: 14, INVADED: 7, OUTCASTS: 3, SERLE: 2, EDICT: 2, CACHES: 2}
CRYSTALS = {**HALF, EDICT: 60, LATTICE: 35, DOWSING: 15, OVERGROWTH: 25, PATTERNS: 12, ENERGIES: 30, CORRUPTED: 20, CHOSEN: 45, POWER_2: 20, DESERT: 20, HEART: 8, CATACLYSM: 4, IRREGULAR: 5, DESERT_2: 2, FARIDUN: 4, DOMINATION: 10}
LOCKED = {**HALF, CACHES: 60, BARDIYAN: 25, SYMBIOTIC: 40, HOARD: 25, CHOSEN: 45, POWER_1: 20, MOUNTAIN: 18, HEART: 15, CATACLYSM: 4, CREED: 3, DOMINATION: 10, FARIDUN: 3, MATRIARCH: 8}
STRANGERS = {**HALF, OUTCASTS: 60, DRESSED: 30, EQUIPPED: 10, ALLIANCES: 20, DUELS: 20, LOCALS: 30, CHOSEN: 45, POWER_2: 20, FOREST: 18, HEART: 8, CATACLYSM: 4, VAAL: 3, DOMINATION: 10, MASSES: 4}
HUNT = {**HALF, SERLE: 50, ENERGISED: 25, STONES: 20, IRREGULAR: 15, RUNELORD: 30, CHOSEN: 40, POWER_2: 20, SWAMP: 20, DOMINATION: 35, INVADED: 30, MATRIARCH: 20, PATRIARCH: 15, GIFT: 8, CLEANSED: 8, EZOMYTES: 4, SWAMP_2: 1}
WOODS = {**HALF, DELWYN: 60, LIGHTS: 25, RIVERS: 8, VIRIDI: 35, WIND: 8, SPOILS: 40, SAP: 15, CHOSEN: 45, POWER_1: 20, GRASS: 20, GIFT: 12, CURIOUS: 5, IRREGULAR: 1, DOMINATION: 8, EZOMYTES: 3}
GLOW = {**HALF, ALTARS: 60, SEASONAL: 30, BLESSING: 10, CURIOUS: 30, SHOWDOWN: 10, MASSES: 15, CHOSEN: 40, POWER_1: 20, WATERS: 20, MOUNTAIN: 8, GIFT: 10}

STRONG = " Once your build is strong, pick Effectiveness."
ANY = "Pick any."
SAFE = {JOURNEY: "Pick Pack Size." + STRONG, NEMESIS: "Pick Rarity. Once your build is strong, pick Additional Rare Monster.", THRONGS: "Pick Swarm.", POWER_1: "Pick Strongbox.", POWER_2: "Pick Essence.",
        CHOSEN: "Pick Essences.", DOWSING: "Pick Abrasion.", PATTERNS: "Pick Opulence.", CORRUPTED: "Pick Stable Prison. The monster can't break out while you corrupt it.",
        CREED: "Pick Starkness of Heart. The others only change which attribute armour and weapons need.", BLESSING: "Pick Seeking Shrine.", SHOWDOWN: "Pick Favour the Hero. For an extra reward, pick Favour the Villain.",
        STONES: "Pick Bosses.", EQUIPPED: ANY, DUELS: "Pick Renowned Jewelry. The most expensive uniques are rings and amulets.", RIVERS: ANY, WIND: "Pick Trapped. You gather a pack first and then free the spirit.",
        SAP: "Pick Purified.", DESERT_2: "Pick Effectiveness. If that's too hard, pick Regal.", WATERS_2: "Pick Currency.", GRASS_2: "Pick Greater Currency.", MOUNTAIN_2: "Pick Rarity.", SWAMP_2: "Pick Pack Size.", FOREST_2: "Pick Rare Monsters.",
        PRECURSORS: "Pick Outskirts.", EZOMYTES: "Pick Eastern Phaaryl.", FARIDUN: "Pick Mutewind Alliance.", VAAL: "Pick Grand Waterways.", GIFT: "Pick Shrines.", HEART: "Pick Essences."}
BOSSY = {POWER_2: "Pick Summoning Circle.", CHOSEN: "Pick Summoning Circles.", GIFT: "Pick Summoning Stones.", EZOMYTES: "Pick Northern Ezomyr.", PRECURSORS: "Pick Citadels."}
OVERSEER = ["Overseer Tablets", "they make the map boss Powerful. Only Powerful bosses drop a Waystone of a higher tier"]


def extra(name):
    return [["Overseer Tablets: 1 to 2 additional " + name, "also makes the map boss Powerful"], ["1 additional " + name.removesuffix("s").removesuffix("xe") + ("x" if name.endswith("xes") else ""), "any tablet can have it"],
            ["% increased chance to contain " + name, "good on top of the others"]]


CLIMB = ["Follow the Fortress quest: a Gateway, an Enigma Chamber, the Burning Monolith, the Halls. Each step opens more of this tree.", "Only maps with an icon give a point. Skip the ones your build can't handle, there are more than you need.",
         "Precursor Towers give points too and show you more of the Atlas."]
GUARDIANS = ["% increased Rarity of Items found in Map", "works on everything that drops"]
MAIN_GOALS = [
    dict(id="maps", title="All kinds of maps", group="Every map", worth=LOOT, prices=["Divine Orb", "Fracturing Orb", "Ancient Crisis Fragment", "Origin Core"], picks=SAFE,
         tip="Start here if you don't farm one thing. Waystones and tablets first, then more and better monsters.", tablets=[OVERSEER, ["Irradiated Tablets: increased number of Rare Monsters", "more rares, more loot"], GUARDIANS],
         maps=CLIMB + ["Use all tablet slots, even with cheap ones. Matriarch's Power and Patriarch's Power get better with each tablet."]),
    dict(id="supply", title="Waystones and Tablets", group="Every map", worth=SUPPLY, prices=[], picks={**SAFE, MOUNTAIN_2: "Pick Tablets.", POWER_2: "Pick Rogue Exile. They can drop a Waystone.", PRECURSORS: "Pick Cartography.", CHOSEN: "Pick Rogue Exiles."},
         tip="For when you run out of high Waystones.", tablets=[OVERSEER, ["% increased Waystones found in Map", "more to choose from"]],
         maps=["Put an Overseer Tablet on your highest Waystone. Only a Powerful boss can drop one of the next tier.", "Run Cartographer's Strongboxes. They hold Waystones and tablets.", "Use Orbs of Alchemy in the middle tiers. Keep Exalted Orbs for Tier 15."] + CLIMB[1:]),
    dict(id="rares", title="Strong build: hard monsters", group="Every map", worth=FIGHTS, prices=["Divine Orb", "Perfect Exalted Orb", "Perfect Chaos Orb"],
         picks={**SAFE, JOURNEY: "Pick Effectiveness.", NEMESIS: "Pick Additional Rare Monster.", GRASS_2: "Pick Effectiveness.", DESERT_2: "Pick Effectiveness."},
         tip="Harder monsters drop more. Only for builds that clear Tier 15 maps with ease.", tablets=[["Irradiated Tablets: increased number of Rare Monsters", "rares drop the most"], ["Irradiated Tablets: increased Effectiveness of Monsters", "harder monsters with more loot"], GUARDIANS],
         maps=["If rares start to kill you, set Nemesis Rising back to Rarity.", "Nodes behind a Gateway only work from Tier 6, nodes behind the Burning Monolith from Tier 11."] + CLIMB[:2]),
    dict(id="essences", title="Essences", group="One kind of content", worth=CRYSTALS, prices=["Essence of Horror", "Essence of Hysteria", "Bloodbound Essence", "Essence of the Sanguar", "Essence of Insanity", "Perfect Essence of Battle", "Perfect Essence of Command"],
         picks={**SAFE, FARIDUN: "Pick Vastiri Woes. Desert maps have more Essences."}, tip="Easy to add to every map, and always useful for your own crafting.", tablets=extra("Essences"),
         maps=["Run Desert maps when you can. They have more Essences and more Perfect ones.", "With Multi-Dimensional Lattice, use an Exalted Orb on the monster while it's still in the crystal. It adds an Essence.",
               "Then use a Vaal Orb on it. That can add or upgrade Essences. With Stable Prison the monster can't break out.", "More modifiers on the Waystone bring more Essences once you have Intensifying Energies.",
               "Three Lesser or normal Essences of a kind make one of the next tier at the Forgemaster's Bench."]),
    dict(id="strongboxes", title="Strongboxes", group="One kind of content", worth=LOCKED, prices=["Cryptic Key", "Divine Orb", "Djinn Barya", "Inscribed Ultimatum"],
         picks={**SAFE, CHOSEN: "Pick Strongboxes.", HEART: "Pick Strongboxes."}, tip="Cheap to add to any farm. The orbs you put into the good boxes decide what you get.", tablets=extra("Strongboxes"),
         maps=["Run Mountain maps when you can. They have more Strongboxes.", "Researcher's Strongboxes hold currency, so spend your orbs on those. Cartographer's and Ornate ones come next.",
               "Use an Orb of Alchemy, then Exalted Orbs until the box is full. With the points here it holds up to 9 modifiers.", "Look for more Quantity and more Rarity. Together they are worth more than on two boxes.",
               "A Vaal Orb goes last, and only if you want corrupted items.", "An Omen of Secret Compartments or a Cryptic Key lets you open a good box twice."]),
    dict(id="exiles", title="Rogue Exiles", group="One kind of content", worth=STRANGERS, prices=["Headhunter", "Astramentis", "Kalandra's Touch", "Divine Orb"],
         picks={**SAFE, CHOSEN: "Pick Rogue Exiles.", POWER_2: "Pick Rogue Exile.", HEART: "Pick Rogue Exiles.", VAAL: "Pick Reign of the First Queen. Forest maps have more exiles."},
         tip="They wear real items and drop what they wear. Mostly small finds with a rare big one.", tablets=extra("Rogue Exiles"),
         maps=["Run Forest and City maps. Both have more exiles with the points here.", "Use the price key on every unique they drop.", "More modifiers on the Waystone make their items better in cities once you have Famous Locals.", "They fight like players, so keep moving."]),
    dict(id="bosses", title="Map bosses and Summoning Circles", group="One kind of content", worth=HUNT, prices=["Sevira's Second Signet", "Ancient Crisis Fragment", "Faded Crisis Fragment", "Weathered Crisis Fragment", "Head of the King", "Origin Spark", "Origin Cradle"],
         picks={**SAFE, **BOSSY}, tip="Cross the Atlas fast and stop only for bosses. Their keys sell for several Divine Orbs.", tablets=[OVERSEER, *extra("Summoning Circles")[1:]],
         maps=["Each Citadel boss drops a Crisis Fragment. Look for coloured beams in the fog, and use Precursor Towers to see further.", "Castle warlords drop one of Sevira's Signets nearly every time.",
               "Keep An Audience with the King and a Breachstone in your inventory, or the Crux of Nothingness and the Strongholds don't show up.", "Put the Waystones with the best Waystone drop chance into Citadels and Halls. They bring more fragments.",
               "Sell the keys. The last bosses cost more than they give on most days."]),
    dict(id="spirits", title="Azmeri Spirits", group="One kind of content", worth=WOODS, prices=["Idol of Ralakesh", "Idol of Greust", "Bat Idol", "Primate Idol", "Idol of Sirrius", "Fox Idol"],
         picks={**SAFE, CHOSEN: "Pick Azmeri Spirits.", POWER_1: "Pick Azmeri Spirit.", GIFT: "Pick Azmeri Spirits."}, tip="Possessed monsters drop Idols. Most are cheap, a few sell for many Divine Orbs.", tablets=extra("Azmeri Spirits"),
         maps=["Push the spirit through a big pack first, and into a rare or the boss last. Every monster it touches makes it stronger.", "Run Grass maps when you can. They have more spirits, and more Sacred ones.",
               "A possessed rare hits much harder, so don't fight two at once.", "An Omen of the Hunt makes the next possessed monster you kill release every spirit."]),
    dict(id="shrines", title="Shrines", group="One kind of content", worth=GLOW, prices=[], picks={**SAFE, CHOSEN: "Pick Shrines.", POWER_1: "Pick Shrine."},
         tip="Shrines make you stronger and faster, but they don't drop much. Good while your character is weak. Later change the picks to something that pays.", tablets=extra("Shrines"),
         maps=["Kill the monsters around the shrine first, then take it on your way to the next pack.", "Run Water maps when you can. They have more shrines."] + CLIMB[:2]),
]
MAIN_DROPS = [["Sevira's Second Signet", "Castle warlords"], ["Sevira's Third Signet", "Castle warlords"], ["Sevira's First Signet", "Castle warlords"], ["Ancient Crisis Fragment", "Count Geonor in the Iron Citadel"],
              ["Faded Crisis Fragment", "Jamanra in the Copper Citadel"], ["Weathered Crisis Fragment", "Doryani in the Stone Citadel"], ["Origin Core", "Origin Spark and Origin Cradle put together"], ["Origin Spark", "Patriarch Halls"],
              ["Origin Cradle", "Matriarch Halls"], ["Head of the King", "The King in the Mists"], ["Fracturing Orb", "Cleansed Monsters, with Healing the Land"], ["Cryptic Key", "Strongbox monsters, with Jado's Mysterious Gifts"],
              *([name, "Possessed monsters"] for name in ("Idol of Ralakesh", "Idol of Greust", "Bat Idol", "Primate Idol", "Idol of Sirrius", "Fox Idol", "Idol of Maxarius")),
              *(["Essence of " + name, "Corrupted Essence monsters"] for name in ("Horror", "Hysteria", "Insanity", "Delirium")), *([name, "Sanguar Essence monsters"] for name in ("Bloodbound Essence", "Essence of the Sanguar")),
              *(["Perfect Essence of " + name, "Essence monsters"] for name in ("Battle", "Command", "Haste", "Opulence"))]
# which Essences an option brings: the page picks the one that sells best
KINDS = {DOWSING: {"Body": ["the Body"], "Mind": ["the Mind"], "Enhancement": ["Enhancement"], "Abrasion": ["Abrasion"], "Flames": ["Flames", "Insulation"], "Ice": ["Ice", "Thawing"], "Electricity": ["Electricity", "Grounding"], "Ruin": ["Ruin"]},
         PATTERNS: {"Battle": ["Battle"], "Sorcery": ["Sorcery"], "Alacrity": ["Alacrity", "Haste"], "Infinite": ["the Infinite"], "Seeking": ["Seeking"], "Opulence": ["Opulence"], "Command": ["Command"]}}


def main_tree(atlas):
    return with_orders(atlas, MAIN, MAIN_GOALS, FORTRESS_AT, find=good_order, title="Main atlas", opens=FORTRESS, free=ENTERED, kinds=KINDS, drops=MAIN_DROPS,
                       note="Fastest points: each Crystalline Core of Knowledge from the Fortress quest gives 5 (right-click it), and each Arbiter kill 3. Maps with an icon give 1. Plain maps give nothing.")


def main(genesis, atlas):
    genesis, atlas = (json.loads(Path(p).read_text("utf-8")) for p in (genesis, atlas))
    data = {"wombs": {}, "atlas": {}}
    jobs, where = [], []
    for womb, (title, gift, most) in WOMBS.items():
        nodes, near = tree(genesis, lambda p: p["id"].startswith("BrequelTree" + title) and "Start" not in p["id"], lambda p: words(p["stats"]))
        start = next(h for h, n in nodes.items() if n["id"].endswith("Slot"))
        # points the game stacks on one spot are spread out, so all can be seen
        spots = defaultdict(list)
        for h, n in nodes.items():
            spots[round(n["at"][0] / 60), round(n["at"][1] / 60)].append(h)
        data["wombs"][womb], number = packed(nodes, near, start)
        data["wombs"][womb].update(title=title, gift=gift, most=most, goals=[])
        print(womb, len(nodes), "points,", sum(len(v) - 1 for v in spots.values()), "on the same spot")
        for goal in GOALS[womb]:
            jobs.append((nodes, near, start, goal[3], goal[4], most))
            where.append((womb, goal, number))
    with Pool() as pool:
        for (womb, goal, number), plans in zip(where, pool.map(plan, jobs, 1)):
            ident, title, group, _factors, need, picks, prices, tip = goal
            data["wombs"][womb]["goals"].append({"id": ident, "title": title, "group": group, "picks": picks, "prices": prices, "tip": tip,
                                                 "plans": {str(n): [number[h] for h in points] for n, (points, _v) in plans.items()}})
            print("  %-9s %-46s from %2d points, best at %d" % (womb, title, min(plans), max(plans)))
    nodes, near = atlas_tree(atlas, "Breach")
    start = next(h for h, n in nodes.items() if n["id"].endswith("Start"))
    data["atlas"], number = atlas_packed(atlas, "Breach", nodes, near, start)
    data["atlas"]["orders"] = {womb: {"fruit": fruit, "order": [number[h] for h in atlas_order(nodes, near, start, names)]} for womb, (fruit, names) in ATLAS.items()}
    save("farm_breach.json", data)
    save("farm_delirium.json", delirium(atlas))
    save("farm_ritual.json", ritual(atlas))
    save("farm_abyss.json", abyss(atlas))
    save("farm_expedition.json", expedition(atlas))
    save("farm_incursion.json", temple(atlas))
    save("farm_main.json", main_tree(atlas))


if __name__ == "__main__":
    main(*sys.argv[1:3])
