"""The Farm tab: the trees and points in farm_breach.json, and the panel."""
import gc
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import farm_panel, icons  # noqa: E402
from app.config import Config  # noqa: E402

PRICES = {"Divine Orb": 350.0, "Breachstone": 330.0, "Breach Splinter": 0.8, "Tul's Catalyst": 5.0, "Refined Tul's Catalyst": 90.0}


def neighbours(tree):
    near = {i: set() for i in range(len(tree["nodes"]))}
    for a, b in tree["links"]:
        near[a].add(b)
        near[b].add(a)
    return near


class Data(unittest.TestCase):
    def connected(self, tree, order):
        near, taken = neighbours(tree), {0}
        for h in order:
            if h in taken or not near[h] & taken:
                return False
            taken.add(h)
        return True

    def test_catalyst_setups(self):
        womb = farm_panel.data("breach")["wombs"]["currency"]
        names = {g["id"]: [womb["nodes"][h][0] for h in g["plans"]["15"]] for g in womb["goals"]}
        for ident, wanted in (("catalysts", False), ("refined", True)):
            self.assertIn("Complete Refinement", names[ident])
            for name in ("Jewel Catalyst Chance", "Enhanced Creation"):
                self.assertEqual(name in names[ident], wanted, (ident, name))

    def test_every_plan_can_be_taken_in_its_order(self):
        for name, womb in farm_panel.data()["wombs"].items():
            for goal in womb["goals"]:
                for points, order in goal["plans"].items():
                    self.assertTrue(0 < len(order) <= int(points), (name, goal["id"], points))
                    self.assertTrue(self.connected(womb, order), (name, goal["id"], points))
                self.assertEqual(max(map(int, goal["plans"])), womb["most"])

    def test_plans_never_block_what_they_farm(self):
        womb = farm_panel.data()["wombs"]["currency"]
        for goal, words in (("divine", "Never grows Divine"), ("annulment", "Never grows Orbs of Annulment"), ("jeweller", "Never grows Perfect Jeweller"),
                            ("divine", "Grows only catalysts"), ("exalted", "turns into gold")):
            plans = next(g for g in womb["goals"] if g["id"] == goal)["plans"].values()
            self.assertFalse([h for plan in plans for h in plan if words in womb["nodes"][h][1]], (goal, words))

    def test_picks_exist(self):
        for womb in farm_panel.data()["wombs"].values():
            choices = {n[0]: [o[0] for o in n[5]] for n in womb["nodes"]}
            for goal in womb["goals"]:
                for point, pick in goal["picks"].items():
                    self.assertIn(pick, choices[point])

    def test_atlas(self):
        tree = farm_panel.data()["atlas"]
        for plan in tree["orders"].values():
            self.assertEqual(sorted(plan["order"]), list(range(1, len(tree["nodes"]))))
            self.assertTrue(self.connected(tree, plan["order"]))
            self.assertIn(plan["fruit"], [o[0] for n in tree["nodes"] if n[0] == "Breeding Program" for o in n[5]])


    def test_every_point_says_what_it_does(self):
        for tree in (farm_panel.data()["atlas"], farm_panel.data("delirium")):
            self.assertEqual([n[0] for n in tree["nodes"][1:] if not n[1]], [])

    def test_delirium(self):
        tree = farm_panel.data("delirium")
        names = [n[0] for n in tree["nodes"]]
        self.assertTrue(set(tree["opens"]) <= set(names))
        for goal in tree["goals"]:
            self.assertEqual((len(goal["order"]), len(set(goal["order"]))), (30, 30))
            self.assertNotIn(names.index(farm_panel.FEARS), goal["order"])
            self.assertTrue(self.connected(tree, goal["order"]), goal["id"])
            self.assertTrue(goal["tablets"] and goal["maps"])
            if "ancient" in goal:
                self.assertEqual(sorted(goal["ancient"]), list(range(1, 32)))
                self.assertTrue(self.connected(tree, goal["ancient"]), goal["id"])

    def test_pictures_and_choices(self):
        trees = [farm_panel.data("breach")["atlas"], farm_panel.data("delirium"), farm_panel.data("ritual"), farm_panel.data("abyss"), farm_panel.data("expedition"), farm_panel.data("incursion"), farm_panel.data("main"),
                 *farm_panel.data("breach")["wombs"].values()]
        for tree in trees:
            self.assertEqual(len(tree["links"]), len(tree["bends"]))
            for node in tree["nodes"]:
                self.assertTrue((farm_panel.ART / (node[6] + ".png")).is_file(), node)
                if node[4] == 2 and node[1]:
                    self.assertGreater(len(node[5]), 1, node[0])        # something to choose, and what each does
                    self.assertTrue(all(effect for _name, effect in node[5]), node[0])
        for method in farm_panel.METHODS:
            for name in ("back_", "start_"):
                self.assertTrue((farm_panel.ART / (name + method + ".png")).is_file())
        for kind, frames in farm_panel.TreeMap.FRAMES.items():
            for name, _wide, _hole in frames:
                for state in ("allocated", "unallocated"):
                    self.assertTrue((farm_panel.ART / ("%s_%s_%s.png" % (kind, name, state))).is_file())

    def test_picked(self):
        ritual, woe = farm_panel.data("ritual"), farm_panel.data("ritual")["nodes"]
        node = next(n for n in woe if n[0] == "Traveller's Woe")
        self.assertEqual(farm_panel.picked(node, "Opens later. Pick Tainted, for the belts."), "Tainted")
        self.assertIsNone(farm_panel.picked(node, "Pick any."))
        for goal in ritual["goals"]:
            for name, told in goal["picks"].items():
                node = next(n for n in woe if n[0] == name)
                self.assertTrue(farm_panel.picked(node, told) or told == "Pick any.", (goal["id"], told))
        for name, tree, texts in (("breach", farm_panel.data("breach")["atlas"], farm_panel.NEEDS), ("delirium", farm_panel.data("delirium"), farm_panel.data("delirium")["opens"])):
            for node in tree["nodes"]:
                if node[5] and node[0] != "Breeding Program":
                    self.assertTrue(farm_panel.picked(node, texts[node[0]]), (name, node[0]))

    def test_bow(self):
        points = farm_panel.bow((0, 0), (10, 0), 10)
        self.assertAlmostEqual(points[0][0], 0)
        self.assertAlmostEqual(points[-1][0], 10)
        other = farm_panel.bow((10, 0), (0, 0), -10)                    # the same curve from its other end
        for a, b in zip(points, reversed(other)):
            self.assertAlmostEqual(a[0], b[0])
            self.assertAlmostEqual(a[1], b[1])
        self.assertLess(points[6][1] * farm_panel.bow((0, 0), (10, 0), -10)[6][1], 0)
        self.assertEqual(farm_panel.bow((0, 0), (10, 0), 0), [(0, 0), (10, 0)])

    def test_ritual(self):
        tree = farm_panel.data("ritual")
        names = [n[0] for n in tree["nodes"]]
        self.assertTrue(set(tree["opens"]) <= set(names))
        self.assertTrue(all(node[1] for node in tree["nodes"][1:]))
        for goal in tree["goals"]:
            self.assertEqual(sorted(goal["order"]), list(range(1, 37)), goal["id"])
            self.assertTrue(self.connected(tree, goal["order"]), goal["id"])
            self.assertTrue(goal["tablets"] and goal["maps"])
            self.assertEqual({"Traveller's Woe", "Invigorated Sacrifices"}, set(goal["picks"]))
            for place, h in enumerate(goal["order"], 1):    # nothing from the Bodach before the points you get without him
                self.assertTrue(place >= 19 or "Bodach" not in tree["opens"].get(names[h], ""), (goal["id"], names[h]))
            for _name, chance in goal.get("kill", {}).get("drops", []):
                self.assertTrue(0 < chance <= 1)
        self.assertFalse([name for name, _cost in tree["favours"] if "Chaotic" in name])      # can't be found since 1.0

    def test_abyss(self):
        tree = farm_panel.data("abyss")
        names = [n[0] for n in tree["nodes"]]
        self.assertTrue(set(tree["opens"]) <= set(names))
        self.assertTrue(all(node[1] for node in tree["nodes"][1:]))
        for goal in tree["goals"]:
            self.assertEqual(sorted(goal["order"]), list(range(1, 36)), goal["id"])
            self.assertTrue(self.connected(tree, goal["order"]), goal["id"])
            self.assertTrue(goal["tablets"] and goal["maps"] and goal["prices"])
            self.assertEqual({n[0] for n in tree["nodes"] if n[5]}, set(goal["picks"]))
            for name, told in goal["picks"].items():
                self.assertTrue(farm_panel.picked(next(n for n in tree["nodes"] if n[0] == name), told), (goal["id"], told))
            for place, h in enumerate(goal["order"], 1):    # nothing that is locked before you can have closed the Wounds
                told = tree["opens"].get(names[h], "")
                self.assertTrue(place >= (8 if "Northern" in told else 16 if told else 1), (goal["id"], names[h]))
        picks = {g["id"]: g["picks"] for g in tree["goals"]}
        for ident in ("invitations", "vessel"):             # Ulaman's maps never have the bosses that drop it
            self.assertTrue(picks[ident]["Balance of Power"].startswith("Pick Amanamu"))
        self.assertTrue(picks["chests"]["Balance of Power"].startswith("Pick Ulaman"))

    def complete(self, method, count):
        """Everything that holds for every goal of a method. -> (tree, names)"""
        tree = farm_panel.data(method)
        names, free = [n[0] for n in tree["nodes"]], tree.get("free", {})
        self.assertTrue(set(tree["opens"]) | set(free) | set(tree.get("kinds", {})) <= set(names))
        self.assertTrue(all(node[1] for node in tree["nodes"][1:]))
        for goal in tree["goals"]:
            self.assertEqual(sorted(goal["order"]), [h for h, name in enumerate(names) if h and name not in free], goal["id"])
            self.assertEqual(len(goal["order"]), count)
            self.assertTrue(self.connected(tree, goal["order"]), goal["id"])
            self.assertTrue(goal["tablets"] and goal["maps"] and goal["tip"])
            self.assertEqual({n[0] for n in tree["nodes"] if n[5]}, set(goal["picks"]))
            for name, told in goal["picks"].items():
                self.assertTrue(told == "Pick any." or farm_panel.picked(next(n for n in tree["nodes"] if n[0] == name), told), (goal["id"], name, told))
        return tree, names

    def test_expedition(self):
        tree, names = self.complete("expedition", 24)
        first = {g["id"]: {names[h] for h in g["order"][:6]} for g in tree["goals"]}      # a boss gives 6 points at once
        self.assertIn("Sown Seeds", first["logbooks"])
        self.assertIn("Gaining Traction", first["chains"])

    def test_temple(self):
        tree, names = self.complete("incursion", 36)
        for goal in tree["goals"]:                          # can't be undone, so it comes with the last points
            self.assertGreater(goal["order"].index(names.index("Secrets of the Ancients")), 32, goal["id"])

    def test_main_tree(self):
        tree, names = self.complete("main", 75)
        self.assertEqual(len(tree["free"]), 5)
        for goal in tree["goals"]:
            for place, h in enumerate(goal["order"], 1):    # nothing that the Fortress still locks by then
                told = tree["opens"].get(names[h], "")
                self.assertTrue(place >= (31 if "last boss" in told else 25 if "Halls" in told else 18 if "Monolith" in told else 16 if "Enigma" in told else 12 if told else 1), (goal["id"], names[h]))
        first = {g["id"]: names[g["order"][0]] for g in tree["goals"]}
        for ident, name in (("essences", "Edict's Aftermath"), ("strongboxes", "Treasured Caches"), ("exiles", "Fellow Outcasts"), ("bosses", "Serle's Legacy"), ("spirits", "Delwyn's Tracking"), ("shrines", "Scattered Relics")):
            self.assertEqual(first[ident], name)
        for point, kinds in tree["kinds"].items():
            self.assertEqual(set(kinds), {o[0] for n in tree["nodes"] if n[0] == point for o in n[5]})
            for name in (name for names in kinds.values() for name in names):
                self.assertTrue(icons.item_picture("Greater Essence of " + name), name)

    def test_every_item_has_a_picture(self):
        for method in farm_panel.METHODS:
            tree = farm_panel.data(method)
            goals = tree.get("goals") or [g for womb in tree["wombs"].values() for g in womb["goals"]]
            for name in {n for g in goals for n in g["prices"]} | {d[0] for d in tree.get("drops", [])}:
                self.assertTrue(icons.item_picture(name, rarity="Unique"), (method, name))


class Picks(unittest.TestCase):
    NODE = ["X", "Blocks one kind", 0, 0, 1, [["Tul's Catalysts", ""], ["Esh's Catalysts", ""]]]

    def test_cheapest_catalyst(self):
        prices = {"Tul's Catalyst": 5, "Esh's Catalyst": 9, "Refined Tul's Catalyst": 90}
        self.assertIn("Tul's", farm_panel.pick_text(self.NODE, {"id": "catalysts", "picks": {}}, prices.get))
        self.assertIn("Esh's", farm_panel.pick_text(self.NODE, {"id": "refined", "picks": {}}, prices.get))
        self.assertEqual(farm_panel.pick_text(self.NODE, {"id": "catalysts", "picks": {}}, {}.get), "Pick the cheapest one")

    def test_plan_for_points(self):
        goal = {"plans": {"5": [1], "7": [2]}}
        self.assertEqual([farm_panel.points_for(goal, n) for n in (3, 5, 6, 9)], [[1], [1], [1], [2]])


class Context:
    def __init__(self, path):
        self.config, self.queue = Config(path), []

    def post(self, fn):
        self.queue.append(fn)


class Panel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        gc.collect()
        self.addCleanup(gc.collect)
        self.root = tk.Tk()
        self.root.geometry("420x640+0+0")
        self.addCleanup(self.root.destroy)
        self.ctx = Context(Path(folder.name) / "settings.json")
        self.panel = self.made()

    def made(self):
        panel = farm_panel.FarmPanel(self.root, self.ctx, lambda: PRICES.get)
        panel.pack(fill="both", expand=True)
        self.root.update()
        self.addCleanup(lambda: panel.close())
        return panel

    def told(self):
        return self.panel.text.get("1.0", "end")

    def test_every_page(self):
        self.panel._priced(PRICES.get)
        for page in ("genesis", "atlas"):
            self.panel.set_page(page)
            for womb in self.panel.wombs:
                self.panel.set_womb(womb)
                self.assertGreater(len(self.told()), 100, (page, womb))
        self.panel.set_page("genesis")
        for womb, tree in self.panel.data["wombs"].items():
            self.panel.set_womb(womb)
            for goal in tree["goals"]:
                self.panel.set_goal(goal["id"])
                self.assertEqual(self.panel.goal["id"], goal["id"])

    def test_choices_are_kept(self):
        self.panel.set_womb("belts")
        self.panel.set_goal("minion")
        self.panel.add_points(-4)
        again = self.made()
        self.assertEqual((again.womb, again.goal["id"], again.points), ("belts", "minion", 6))
        for _ in range(30):
            again.add_points(1)
        self.assertEqual(again.points, again.data["wombs"]["belts"]["most"])

    def test_too_few_points_and_broken_settings(self):
        self.panel.set_womb("amulets")
        self.panel.set_goal("armour")
        for _ in range(12):
            self.panel.add_points(-1)
        self.assertIn("needs at least 7 points. You have 3", self.told())
        for broken in (5, {"womb": 3, "points": 4, "goals": []}, {"womb": "rings", "points": {"rings": "x"}, "goals": {"rings": 9}}):
            self.ctx.config.set("farm", broken)
            self.assertGreater(self.made().points, 0)

    def test_breachstone(self):
        self.panel._priced(PRICES.get)
        self.panel.set_womb("breachstone")
        self.assertIn("Growing them makes 90 ex more", self.told())
        self.panel._priced({**PRICES, "Breachstone": 100.0}.get)
        self.assertIn("Sell the splinters", self.told())

    def test_delirium_pages(self):
        for prices in ({}.get, PRICES.get):
            self.panel._priced(prices)
            self.panel.set_method("delirium")
            for page in ("atlas", "maps"):
                self.panel.set_page(page)
                for goal in farm_panel.data("delirium")["goals"]:
                    self.panel.set_goal(goal["id"])
                    self.assertEqual(self.panel.goal["id"], goal["id"])
                    self.assertGreater(len(self.told()), 200)
        self.panel.set_page("atlas")
        self.panel.add_points(-20)
        again = self.made()
        self.assertEqual((again.method, again.page, again.goal["id"], again.points), ("delirium", "atlas", "everything", 11))
        again.set_method("breach")
        self.assertEqual((again.points, again.womb), (32, "currency"))

    def test_ritual_pages(self):
        for prices in ({}.get, PRICES.get):
            self.panel._priced(prices)
            self.panel.set_method("ritual")
            for page in ("atlas", "maps"):
                self.panel.set_page(page)
                for goal in farm_panel.data("ritual")["goals"]:
                    self.panel.set_goal(goal["id"])
                    self.assertEqual(self.panel.goal["id"], goal["id"])
                    self.assertGreater(len(self.told()), 200)
                    self.assertNotIn("Leave this one out", self.told())
            self.panel.set_page("favours")
            self.assertIn("Omens of Annulment", self.told())
        self.assertFalse(self.panel.row.winfo_manager())
        again = self.made()
        self.assertEqual((again.method, again.page), ("ritual", "favours"))
        for method, page in (("delirium", "maps"), ("breach", "genesis")):
            again.set_method(method)
            again.set_page(page)
            self.assertTrue(again.row.winfo_manager())
            self.assertEqual(bool(again.womb_row.winfo_manager()), method == "breach")

    def test_abyss_pages(self):
        self.panel.set_method("abyss")
        for prices in ({}.get, PRICES.get):
            self.panel._priced(prices)
            for page in ("atlas", "maps"):
                self.panel.set_page(page)
                for goal in farm_panel.data("abyss")["goals"]:
                    self.panel.set_goal(goal["id"])
                    self.assertGreater(len(self.told()), 200)
                    self.assertNotIn("Leave this one out", self.told())
        self.panel.set_page("drops")
        self.assertFalse(self.panel.row.winfo_manager())
        self.assertIn("There are no prices right now", self.told())
        self.panel._priced({"Divine Orb": 340, "Omen of Light": 6800, "Ancient Jawbone": 3400, "Preserved Collarbone": 24, "Omen of the Liege": 1.6}.get)
        text = self.told()
        places = [text.index(part) for part in ("Sell these", "Omen of Light", "Ancient Jawbone", "Worth selling", "Preserved Collarbone", "Use these yourself", "Omen of the Liege")]
        self.assertEqual(places, sorted(places))
        again = self.made()
        self.assertEqual((again.method, again.page), ("abyss", "drops"))
        again.set_page("maps")
        self.assertTrue(again.row.winfo_manager())

    def test_new_methods(self):
        for prices in ({}.get, {**PRICES, "Expedition Logbook": 20, "Architect's Orb": 600, "Origin Core": 1200}.get):
            self.panel._priced(prices)
            for method in ("expedition", "incursion", "main"):
                self.panel.set_method(method)
                for page in ("atlas", "maps"):
                    self.panel.set_page(page)
                    for goal in farm_panel.data(method)["goals"]:
                        self.panel.set_goal(goal["id"])
                        self.assertGreater(len(self.told()), 200, (method, goal["id"]))
                        self.assertNotIn("Leave this one out", self.told())
                self.panel.set_page("drops")
                self.assertEqual("There are no prices right now" in self.told(), prices("Divine Orb") is None)
        again = self.made()
        self.assertEqual((again.method, again.page), ("main", "drops"))

    def test_main_tree_page(self):
        self.panel.set_method("main")
        self.panel.set_page("atlas")
        self.panel.set_goal("essences")
        self.assertEqual(self.panel.points, 75)             # the five free ones don't count
        text = self.told()
        self.assertLess(text.index("These cost no point"), text.index("Mysteries of Silence"))
        self.assertIn("Pick Opulence.", text)
        self.panel._priced({"Divine Orb": 340, "Perfect Essence of Battle": 40, "Greater Essence of Opulence": 20, "Lesser Essence of Sorcery": 900, "Essence of Grounding": 5}.get)
        self.assertIn("Pick Battle. Its Essences sell best today.", self.told())        # Lesser ones don't count
        self.assertIn("Pick Electricity. Its Essences sell best today.", self.told())
        names = [n[0] for n in self.panel.map.tree["nodes"]]
        self.assertEqual(self.panel.map.chosen[names.index("Crystalline Patterns")], "Battle")
        for name in ("Mysteries of Silence", "Edict's Aftermath"):
            self.panel._go_to(names.index(name))

    def test_choosing_an_option(self):
        self.panel.set_method("breach")
        self.panel.set_page("atlas")
        self.panel.set_womb("amulets")
        h, node = next((h, n) for h, n in enumerate(self.panel.map.tree["nodes"]) if n[0] == "Breeding Program")
        shown = lambda: [self.panel.map.itemcget(i, "text") for i in self.panel.map.find_all() if self.panel.map.type(i) == "text"]
        self.assertEqual(self.panel.map.chosen[h], "Ornate Fruit")
        self.assertIn("Ornate Fruit", shown())
        self.assertIn("\N{FISHEYE} Ornate Fruit: 100% increased chance to find Ornate Wombgifts", self.told())
        self.panel.set_option(node, "Lavish Fruit", "Pick Ornate Fruit")
        self.assertIn("Lavish Fruit", shown())
        self.assertIn("\N{FISHEYE} Lavish Fruit", self.told())
        self.assertIn("Ornate Wombgifts  (our pick)", self.told())
        self.assertEqual(self.made().map.chosen[h], "Lavish Fruit")     # kept
        self.panel.set_womb("rings")
        self.assertEqual(self.panel.map.chosen[h], "Signet Fruit")      # the other farms keep theirs
        self.panel.set_womb("amulets")
        self.panel.set_option(node, "Ornate Fruit", "Pick Ornate Fruit")
        self.assertEqual(self.panel.map.chosen[h], "Ornate Fruit")
        self.panel._go_to(h)

    def test_ritual_rewards(self):
        self.panel.set_method("ritual")
        self.panel.set_page("favours")
        self.panel._priced({"Divine Orb": 300, "Omen of Whittling": 1500, "Omen of Sanctification": 200, "Omen of Bartering": 9, "Omen of Amelioration": 30,
                            "Omen of Gambling": 1, "Headhunter": 90000, "Dream Fragments": 20}.get)
        text = self.told()
        always, spare, skip, how = (text.index(part) for part in ("Always defer", "With Tribute to spare", "Skip these", "How to spend"))
        for name, start, end in (("Omen of Whittling", always, spare), ("Headhunter", always, spare), ("Omen of Sanctification", spare, skip),
                                 ("Omen of Amelioration", spare, skip), ("Omen of Gambling", skip, how)):
            self.assertTrue(start < text.index(name) < end, name)
        self.assertLess(text.index("Omen of Bartering"), text.index("Omen of Amelioration"))      # more for each Tribute
        self.assertNotIn("Dream Fragments", text)

    def test_boss_value(self):
        self.panel.set_method("ritual")
        self.panel.set_page("maps")
        self.panel.set_goal("bodach")
        self.panel._priced({"Divine Orb": 300}.get)
        self.assertNotIn("Is the fight worth it?", self.told())
        self.panel._priced({"Divine Orb": 300, "Call of the Shadows": 10, "Carved Majesty": 10000, "Vestige of Darkness": 2}.get)
        self.assertIn("Worth it.", self.told())
        self.assertIn("Most of that is Carved Majesty, from about 1 kill in 50", self.told())
        self.panel._priced({"Divine Orb": 300, "Call of the Shadows": 100, "Carved Majesty": 10000}.get)
        self.assertIn("Sell the way in instead", self.told())

    def test_ancient_emotions_follow_the_price(self):
        self.panel.set_method("delirium")
        self.panel.set_page("atlas")
        self.panel.set_goal("contempt")
        left_out = "Leave this one out"
        self.assertIn(left_out, self.told())
        self.panel._priced({"Divine Orb": 350, "Potent Liquid Contempt": 50, "Ancient Potent Liquid Contempt": 1000}.get)
        self.assertNotIn(left_out, self.told())
        self.assertIn(farm_panel.FEARS, self.told())
        self.panel._priced({"Divine Orb": 350, "Potent Liquid Contempt": 50, "Ancient Potent Liquid Contempt": 10}.get)
        self.assertIn(left_out, self.told())

    def test_better_catalyst_setup_follows_the_price(self):
        self.panel.set_method("breach")
        self.panel.set_page("genesis")
        self.panel.set_womb("currency")
        self.panel.set_goal("catalysts")
        self.assertNotIn("should earn more", self.told())
        for times, better in ((2, "so the Catalysts setup"), (6, "so the Refined Catalysts setup")):
            prices = {name: 10 for name in farm_panel.CATALYSTS}
            prices.update({"Refined " + name: 10 * times for name in farm_panel.CATALYSTS})
            self.panel._priced(prices.get)
            self.assertIn(better, self.told())
            self.assertNotIn("dry spells", self.told())
        prices["Refined Necrotic Catalyst"] = 5000
        self.panel._priced(prices.get)
        self.assertIn("Refined Necrotic Catalyst, so expect long dry spells", self.told())

    def test_splinters_and_reforging(self):
        self.panel.set_method("delirium")
        self.panel.set_page("maps")
        self.panel._priced({"Divine Orb": 350, "Simulacrum": 3800, "Simulacrum Splinter": 12, "Liquid Envy": 3, "Liquid Disgust": 13, "Liquid Despair": 20}.get)
        self.panel.set_goal("splinters")
        self.assertIn("Combine them before you sell", self.told())
        self.panel.set_goal("emotions")
        self.assertIn("3 Liquid Envy make 1 Liquid Disgust", self.told())
        self.assertNotIn("3 Liquid Disgust make", self.told())

    def test_point_at_the_map(self):
        x, y, h = self.panel.map.spots[3]
        self.panel.map._point_at(type("E", (), {"x": x, "y": y}))
        self.assertTrue(self.panel.map.told.cget("text").startswith(self.panel.map.tree["nodes"][h][0]))


if __name__ == "__main__":
    unittest.main()
