"""Official exchange prices: reducing hours, averaging the currencies, caching, and use in the price book."""
import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path

from app import exchange, ninja
from app.exchange import CHAOS, DIVINE, EXALTED

RUNE = "Metadata/Items/SoulCores/X"
NAMES = {DIVINE: "Divine Orb", EXALTED: "Exalted Orb", CHAOS: "Chaos Orb", RUNE: "Test Rune"}


def market(a, b, sold, paid, league="L"):
    return {"league": league, "market_pair": [a, b], "volume_traded": {a: sold, b: paid}}


HOUR = {"markets": [
    market(DIVINE, EXALTED, 10, 4000), market(CHAOS, DIVINE, 200, 10),   # 400 exalted or 20 chaos per divine
    market(RUNE, EXALTED, 300, 300), market(CHAOS, RUNE, 20, 100),       # 1 ex each, or 0.2 chaos = 4 ex each
    market(RUNE, EXALTED, 5, 500, "Other"), market(RUNE, "Metadata/Other", 5, 5)]}


class Reduce(unittest.TestCase):
    def test_average_over_currencies(self):
        prices, rates = exchange.combine([exchange.reduce_hour(HOUR)] * 2, "L", NAMES)
        self.assertEqual(rates, {"exalted": 400, "chaos": 20})
        rune = prices["Test Rune"]
        self.assertAlmostEqual(rune.value * 400, (300 * 1 + 100 * 4) / 400)
        self.assertEqual(rune.units, 800)
        self.assertAlmostEqual(rune.by_currency["chaos"] * 400, 4)
        self.assertAlmostEqual(prices["Chaos Orb"].value, 1 / 20)
        self.assertEqual(prices["Divine Orb"].value, 1)

    def test_no_rate_means_no_prices(self):
        self.assertEqual(exchange.combine([exchange.reduce_hour(HOUR)], "Other", NAMES), ({}, {}))
        self.assertEqual(exchange.combine([], "L", NAMES), ({}, {}))

    def test_shipped_names_cover_the_basics(self):
        names = exchange.load_names()
        self.assertEqual([names[i] for i in (DIVINE, EXALTED, CHAOS)], ["Divine Orb", "Exalted Orb", "Chaos Orb"])
        self.assertGreater(len(names), 700)


class Client(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now, self.asked, self.fail = 1_000_000 * 3600 + 100, [], {}

        def opener(request):
            stamp = int(request.full_url.rsplit("/", 1)[1])
            self.asked.append(stamp)
            if stamp in self.fail:
                raise urllib.error.HTTPError(request.full_url, self.fail[stamp], "", {}, None)
            return io.BytesIO(json.dumps(HOUR).encode())
        self.client = exchange.ExchangeClient(folder.name, opener, lambda: self.now, NAMES)

    def test_only_new_hours_are_fetched_and_old_ones_dropped(self):
        self.assertEqual(self.client.refresh(), "")
        self.assertEqual(len(self.asked), exchange.HOURS)
        self.assertEqual(max(self.asked), 999_999 * 3600)
        self.client.refresh()
        self.assertEqual(len(self.asked), exchange.HOURS)
        self.now += 3600
        self.client.refresh()
        self.assertEqual(len(self.asked), exchange.HOURS + 1)
        self.assertEqual(len(list(self.client.folder.glob("*.gz"))), exchange.HOURS)
        prices, _, until = self.client.prices("L")
        self.assertEqual((prices["Test Rune"].units, until), (400 * exchange.HOURS, 1_000_000 * 3600 + 3600))

    def test_late_newest_hour_and_errors(self):
        self.fail = {999_999 * 3600: 404}
        self.assertEqual(self.client.refresh(), "")
        self.assertEqual(len(self.client.stored()), exchange.HOURS - 1)
        self.fail = {999_999 * 3600: 500}
        self.assertIn("error 500", self.client.refresh())
        count = len(self.asked)
        self.assertIn("trying again", self.client.refresh())  # backs off
        self.assertEqual(len(self.asked), count)
        self.assertIn("Test Rune", self.client.prices("L")[0])

    def test_damaged_file_is_ignored(self):
        self.client.refresh()
        next(self.client.folder.glob("*.gz")).write_bytes(b"broken")
        self.assertEqual(len(self.client.stored()), exchange.HOURS - 1)


class Book(unittest.TestCase):
    def entry(self, **kw):
        return dict({"name": "Test Rune", "base": "Test Rune", "rarity": "Currency", "class": "Augment", "group": "Runes",
                     "identified": True, "corrupted": False, "text": ""}, **kw)

    def test_official_price_wins_and_explains_the_spread(self):
        official = (*exchange.combine([exchange.reduce_hour(HOUR)], "L", NAMES), 5)
        types = {"Runes": {"rates": {}, "rows": [["Test Rune", 9, 999], ["Only Ninja", 2, 999]], "time": 1}}
        book = ninja.PriceBook("L", types, official)
        quote, _ = book.quote(self.entry())
        self.assertAlmostEqual(quote.low * book.exalted_rate, 1.75)
        self.assertTrue(quote.confident)
        self.assertIn("chaos 4, exalted 1", quote.note)
        self.assertEqual(book.quote(self.entry(name="Only Ninja"))[0].low, 2)

    def test_tablets(self):
        rows = [["T", "Abyss Tablet", "Normal", False, 0.5, 900], ["T", "Abyss Tablet", "Magic", False, 0.4, 900],
                ["T", "Abyss Tablet", "Rare", False, 9, 7]]
        book = ninja.PriceBook("L", {"PrecursorTablets": {"rates": {}, "rows": rows, "time": 1}})

        def quote(rarity, uses):
            return book.quote(self.entry(name="Abyss Tablet", base="Abyss Tablet", rarity=rarity, group="Waystones/Tablets",
                                         text="%d uses remaining" % uses, **{"class": "Tablet"}))
        fresh = quote("Normal", 10)[0]
        self.assertEqual((fresh.low, fresh.high, fresh.confident), (0.5, 0.5, True))
        used = quote("Normal", 2)[0]
        self.assertEqual((used.low, used.high, used.confident), (0.1, 0.5, False))
        self.assertFalse(quote("Magic", 10)[0].confident)
        self.assertEqual(quote("Rare", 10), (None, "too few are listed"))


if __name__ == "__main__":
    unittest.main()
