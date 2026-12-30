import gc
import io
import json
import sys
import tempfile
import time
import tkinter as tk
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import ninja, stash_panel  # noqa: E402
from app.stash_store import GROUPS, KNOWN, StashStore, read_item, summarise  # noqa: E402

SEP = "\n--------\n"


def stack(name, count="3/20", cls="Stackable Currency"):
    return "Item Class: %s\nRarity: Currency\n%s%sStack Size: %s%sShift click to unstack." % (cls, name, SEP, count, SEP)


def unique(name, base, cls="Belts", extra=""):
    return "Item Class: %s\nRarity: Unique\n%s\n%s%sItem Level: 80%s+50 to maximum Life%s" % (
        cls, name, base, SEP, SEP, extra)


RARE = "Item Class: Rings\nRarity: Rare\nGale Eye\nGold Ring" + SEP + "Item Level: 53" + SEP + "+84 to maximum Life"
UNCUT = "Item Class: Uncut Skill Gems\nRarity: Currency\nUncut Skill Gem" + SEP + "Level: 19"
TABLET = "Item Class: Tablet\nRarity: %s\nBrimming Abyss Tablet of Doom" + SEP + "Item Level: 70"


def book(**types):
    base = {"Currency": [["Divine Orb", 1, 1e5], ["Exalted Orb", 0.0025, 1e6], ["Rare Orb", 2, 3]],
            "UncutGems": [["Uncut Skill Gem (Level 19)", 0.5, 500]],
            "UniqueAccessories": [["Mageblood", "Utility Belt", "", False, 540, 3000],
                                  ["Twin", "Gold Ring", "", False, 2, 50], ["Twin", "Iron Ring", "", False, 5, 50]],
            "PrecursorTablets": [["Abyss Tablet", "Abyss Tablet", "Magic", False, 0.4, 900]]}
    base.update(types)
    full = {k: {"rates": {"exalted": 400.0, "chaos": 17.0}, "rows": base.get(k, []), "time": time.time()}
            for k in ninja.EXCHANGE + ninja.STASH}
    return ninja.PriceBook("L", full)


class Reading(unittest.TestCase):
    def test_groups(self):
        for text, name, group, count in [
            (stack("Exalted Orb", "1,234/20"), "Exalted Orb", "Currency", 1234),
            (stack("Gnawed Jawbone"), "Gnawed Jawbone", "Abyss", 3),
            (stack("Breach Splinter"), "Breach Splinter", "Breach", 3),
            (stack("Simulacrum Splinter"), "Simulacrum Splinter", "Delirium", 3),
            (stack("Lesser Storm Rune", cls="Augment"), "Lesser Storm Rune", "Runes", 3),
            (stack("Never Seen Orb of Alchemy"), "Never Seen Orb of Alchemy", "Other", 3),
            (unique("Mageblood", "Utility Belt"), "Mageblood", "Uniques", 1),
            (unique("The Last Flame", "Incense Relic", "Relics"), "The Last Flame", "Relics", 1),
            (RARE, "Gale Eye", "Gear", 1),
            (TABLET % "Magic", "Brimming Abyss Tablet of Doom", "Waystones/Tablets", 1),
            (UNCUT, "Uncut Skill Gem (Level 19)", "Gems", 1),
        ]:
            with self.subTest(name):
                entry = read_item(text)
                self.assertEqual((entry["name"], entry["group"], entry["count"]), (name, group, count))
        self.assertTrue(set(KNOWN.values()) <= set(GROUPS))

    def test_other_text_is_ignored(self):
        for text in ("", "hunter2", "http://x", "Rarity:", "Item Class: Rings"):
            self.assertIsNone(read_item(text))


class Pricing(unittest.TestCase):
    def quote(self, text, prices=None):
        return (prices or book()).quote(read_item(text))

    def test_total_leaves_out_unpriced(self):
        texts = stack("Divine Orb"), stack("Exalted Orb", "400/20"), RARE, stack("Gnawed Jawbone")
        result = summarise([dict(read_item(x), id=n) for n, x in enumerate(texts)], book())
        self.assertAlmostEqual(result["low"], 4.0)
        self.assertEqual(result["unpriced"], 2)
        self.assertEqual(list(result["groups"]), ["Currency", "Abyss", "Gear"])

    def test_missing_prices_are_not_zero(self):
        quote, reason = ninja.PriceBook("L").quote(read_item(stack("Exalted Orb")))
        self.assertIsNone(quote)
        self.assertEqual(reason, "no prices loaded")

    def test_uniques(self):
        self.assertEqual(self.quote(unique("Mageblood", "Utility Belt"))[0].low, 540)
        self.assertTrue(self.quote(unique("Mageblood", "Utility Belt"))[0].confident)
        corrupted = self.quote(unique("Mageblood", "Utility Belt", extra=SEP + "Corrupted"))[0]
        self.assertFalse(corrupted.confident)
        self.assertIn("uncorrupted", corrupted.note)
        other = self.quote(unique("Twin", "Pearl Ring", "Rings"))[0]
        self.assertEqual((other.low, other.high, other.confident), (2, 5, False))
        self.assertEqual(self.quote(unique("Twin", "Gold Ring", "Rings"))[0].high, 2)
        self.assertIsNone(self.quote(unique("Unheard Of", "Gold Ring", "Rings"))[0])

    def test_thin_market_tablet_and_gem(self):
        self.assertFalse(self.quote(stack("Rare Orb"))[0].confident)
        self.assertEqual(self.quote(TABLET % "Magic")[0].low, 0.4)
        self.assertIsNone(self.quote(TABLET % "Normal")[0])
        self.assertEqual(self.quote(UNCUT)[0].low, 0.5)

    def test_manual_value(self):
        entry = dict(read_item(RARE), id=1, manual=[200, "exalted"])
        self.assertEqual(summarise([entry], book())["low"], 0.5)
        self.assertEqual(summarise([entry], ninja.PriceBook())["unpriced"], 1)

    def test_money_never_shows_zero_for_something(self):
        self.assertEqual(stash_panel.money(0.0000001, 400), "<0.01 ex")
        self.assertEqual(stash_panel.money(0.0025, 400), "1 ex")
        self.assertEqual(stash_panel.money(1234.4, 400), "1,234 div")


class Store(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "data" / "stash.json"
        self.store = StashStore(self.path, "L")

    def test_repeat_merge_undo_and_reload(self):
        a, b = read_item(stack("Exalted Orb", "10/20")), read_item(stack("Exalted Orb", "5/20"))
        self.assertEqual(self.store.add(a)[0], "added")
        what, entry = self.store.add(a)
        self.assertEqual((what, entry["count"]), ("again", 10))
        self.store.add_more(entry["id"], 10)
        self.assertEqual(self.store.add(b)[0], "merged")
        self.assertEqual(entry["count"], 25)
        self.store.undo()
        self.assertEqual([e["count"] for e in StashStore(self.path, "L").entries.values()], [20])
        self.assertEqual(StashStore(self.path, "Other").entries, {})

    def test_same_rare_later_is_still_the_same_rare(self):
        self.store.add(read_item(RARE))
        self.store.add(read_item(stack("Exalted Orb")))
        self.assertEqual(self.store.add(read_item(RARE))[0], "again")

    def test_leagues_do_not_overwrite_each_other(self):
        self.store.add(read_item(RARE))
        StashStore(self.path, "M").add(read_item(stack("Exalted Orb")))
        self.assertEqual(len(StashStore(self.path, "L").entries), 1)

    def test_clear_delete_and_undo(self):
        self.store.add(read_item(RARE))
        self.store.add(read_item(stack("Exalted Orb")))
        self.store.delete(1)
        self.store.clear()
        self.assertEqual(self.store.entries, {})
        self.store.undo()
        self.store.undo()
        self.assertEqual(sorted(self.store.entries), [1, 2])

    def test_corrupt_file_is_kept(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", "utf-8")
        self.assertTrue(StashStore(self.path, "L").moved_aside)
        self.assertEqual(self.path.with_suffix(".corrupt.json").read_text("utf-8"), "{broken")


def exchange_reply(primary="divine"):
    return {"core": {"primary": primary, "rates": {"exalted": 400}},
            "items": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
            "lines": [{"id": "a", "primaryValue": 2, "volumePrimaryValue": 100}, {"id": "b", "primaryValue": 0},
                      {"id": "gone", "primaryValue": 1}]}


class Fetching(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.now, self.calls, self.error = 10_000.0, [], None

        def opener(request):
            self.calls.append(request.full_url)
            self.agent = request.get_header("User-agent")
            if self.error:
                raise self.error
            stash = {"core": exchange_reply()["core"], "lines": [
                {"name": "U", "baseType": "B", "primaryValue": 3, "listingCount": 40, "corrupted": False}]}
            return io.BytesIO(json.dumps(stash if "/stash/" in request.full_url else exchange_reply()).encode())
        self.client = ninja.NinjaClient(self.folder.name, opener, lambda s: None, lambda: self.now)

    def test_fetch_cache_and_expiry(self):
        prices, problem = self.client.refresh("Some League")
        self.assertEqual((len(self.calls), problem, prices.missing), (24, "", []))
        self.assertEqual(prices.exalted_rate, 400)
        self.assertNotIn("B", prices.stackable)  # a price of 0 is no price
        self.assertIn("league=Some%20League", self.calls[0])
        self.assertEqual(self.agent, "poe2-overlay/0.1")
        self.client.refresh("Some League")
        self.assertEqual(len(self.calls), 24)
        self.now += 3601
        self.client.refresh("Some League")
        self.assertEqual(len(self.calls), 48)

    def test_failure_keeps_old_prices_and_backs_off(self):
        self.client.refresh("L")
        self.now += 4000
        self.error = urllib.error.HTTPError("u", 429, "slow", {"Retry-After": "300"}, None)
        self.addCleanup(self.error.close)
        prices, problem = self.client.refresh("L")
        self.assertTrue(prices and problem)
        self.assertEqual(prices.oldest, 10_000.0)
        self.assertEqual(len(self.calls), 25)
        self.client.refresh("L", force=True)
        self.assertEqual(len(self.calls), 25)
        self.now += 301
        self.error = None
        self.assertEqual(self.client.refresh("L")[1], "")

    def test_other_primary_currency_is_refused(self):
        with self.assertRaises(ninja.NinjaError):
            ninja.reduce_reply("Currency", exchange_reply("chaos"))


class FakeClipboard:
    def __init__(self):
        self.number, self.content, self.busy, self.on_read = 5, "old", False, None

    def copy(self, text):
        self.number += 1
        self.content = text

    def seq(self):
        return self.number

    def text(self):
        if self.busy:
            raise stash_panel.Busy
        text = self.content
        if self.on_read:
            self.on_read()
        return text


class Settings(dict):
    set = dict.__setitem__


class Ctx:
    copying, copy_seq = False, None

    def __init__(self, root=None):
        self.root, self.checked, self.status = root, [], ""
        self.config = Settings(league="L")
        self.check_price = self.checked.append

    def set_status(self, text, error=False):
        self.status = text


class Ranges(unittest.TestCase):
    def test_short(self):
        self.assertEqual([stash_panel.short(x) for x in ("140 ex to 156 ex", "90 ex to 1.2 div", "3 div", "")],
                         ["140 to 156 ex", "90 ex to 1.2 div", "3 div", ""])


class Scanning(unittest.TestCase):
    def setUp(self):
        self.ctx, self.clip = Ctx(), FakeClipboard()
        self.scanner = stash_panel.Scanner(self.ctx, self.clip)

    def test_only_new_copies(self):
        self.assertIsNone(self.scanner.poll())
        self.clip.copy("a")
        self.assertEqual(self.scanner.poll(), "a")
        self.assertIsNone(self.scanner.poll())

    def test_fast_price_key_copy_is_ignored(self):
        # The whole price-key copy (item, then restored text) happened between two polls.
        self.clip.copy(RARE)
        self.clip.copy(stack("Exalted Orb"))
        self.ctx.copy_seq = self.clip.number
        self.assertIsNone(self.scanner.poll())
        self.assertIsNone(self.scanner.poll())
        self.clip.copy("mine")
        self.assertEqual(self.scanner.poll(), "mine")

    def test_price_key_copy_in_progress(self):
        self.ctx.copying = True
        self.clip.copy(RARE)
        self.assertIsNone(self.scanner.poll())
        self.ctx.copy_seq, self.ctx.copying = self.clip.number, False
        self.assertIsNone(self.scanner.poll())

    def test_change_while_reading_and_busy_clipboard(self):
        self.clip.copy("first")
        self.clip.on_read = lambda: self.clip.copy("second")
        self.assertIsNone(self.scanner.poll())
        self.clip.on_read = None
        self.clip.busy = True
        self.assertIsNone(self.scanner.poll())
        self.clip.busy = False
        self.assertEqual(self.scanner.poll(), "second")

    def test_context_without_copy_fields_and_counter_wrap(self):
        scanner = stash_panel.Scanner(object(), self.clip)
        self.clip.copy("a")
        self.assertEqual(scanner.poll(), "a")
        self.ctx.copy_seq, self.clip.number = 0xFFFFFFFF, 3
        self.assertEqual(self.scanner.poll(), "a")


class FakeClient:
    retry_at = 0

    def cached(self, league):
        return book()

    def refresh(self, league, force=False, cancelled=None):
        return book(), ""


class Panel(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        # Old Tk objects must be freed on this thread: Tcl aborts if a worker's garbage collection does it.
        gc.collect()
        self.addCleanup(gc.collect)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.jobs = []
        self.ctx, self.clip = Ctx(self.root), FakeClipboard()
        self.ctx.post = self.jobs.append  # results are only run on this thread
        self.panel = self.make()

    def make(self):
        panel = stash_panel.StashPanel(self.root, self.ctx, FakeClient(), self.clip, self.folder.name)
        panel.pack(fill="both", expand=True)
        return panel

    def test_prices_in_game_button(self):
        made = []

        class Live:
            def __init__(self, parent, ctx, on_state):
                self.books, self.closed, self.tell = [], False, on_state
                made.append(self)

            def use(self, book):
                self.books.append(book)

            def close(self):
                self.closed = True
        with mock.patch.object(stash_panel, "LivePrices", Live):
            self.panel.toggle_live()
            self.assertIs(self.ctx.config.get("live_prices"), True)
            self.assertIs(made[0].books[-1], self.panel.book)
            made[0].tell("Currency")
            self.assertIn("Currency tab", self.panel.live_note.cget("text"))
            self.panel.toggle_live()
            self.assertEqual((made[0].closed, self.panel.live, self.ctx.config.get("live_prices")), (True, None, False))

    def copy(self, text):
        self.clip.copy(text)
        self.panel._poll()

    def test_scan_to_total(self):
        panel = self.panel
        self.clip.copy(stack("Divine Orb"))  # before scanning starts, so not added
        panel.toggle_scan()
        self.copy("my password")
        self.assertEqual(panel.store.entries, {})
        self.copy(stack("Divine Orb"))
        self.assertEqual((panel.total["text"], panel.total_ex["text"]), ("3 div", "1,200 ex"))
        self.assertFalse(panel.check_button.winfo_manager())  # currency can't be searched
        self.copy(stack("Divine Orb"))
        self.assertIn("Already counted", panel.feedback["text"])
        panel.again_button.invoke()
        self.assertIn("6 div", panel.total["text"])
        self.copy(RARE)
        self.assertIn("1 not priced", panel.sub["text"])
        self.assertTrue(panel.check_button.winfo_manager())
        panel._check_price()
        self.assertEqual(self.ctx.checked, [RARE])
        panel.value_entry.insert(0, "2")
        panel._set_value("divine")
        self.assertIn("8 div", panel.total["text"])
        panel.undo_button.invoke()
        self.assertIn("6 div", panel.total["text"])
        panel._ask_clear()
        self.assertEqual(len(panel.store.entries), 2)
        panel._clear()
        self.assertEqual(panel.store.entries, {})
        self.assertNotIn("password", (Path(self.folder.name) / "stash.json").read_text("utf-8"))
        panel.toggle_scan()
        self.copy(RARE)
        self.assertEqual(panel.store.entries, {})

    def test_bad_input_changes_nothing(self):
        self.panel.add(read_item(stack("Divine Orb")))
        for text in ("0", "-4", "abc", ""):
            self.panel.count_entry.delete(0, "end")
            self.panel.count_entry.insert(0, text)
            self.panel._set_count()
        self.panel.value_entry.insert(0, "nan")
        self.panel._set_value("divine")
        self.assertIn("3 div", self.panel.total["text"])

    def test_rebuild_keeps_items(self):
        self.panel.add(read_item(RARE))
        self.panel.load_prices()
        self.panel.close()
        for job in list(self.jobs):  # late results must not touch a closed panel
            job()
        self.panel = self.make()
        self.assertEqual(len(self.panel.store.entries), 1)
        self.panel.close()


if __name__ == "__main__":
    unittest.main()
