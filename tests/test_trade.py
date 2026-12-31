import gc
import io
import json
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
import urllib.error
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import exchange, ninja, price_panel, trade  # noqa: E402
from tests.test_items import API_ITEMS, INDEX, TABLET, clipboard, load, parse  # noqa: E402

RAW = json.loads((ROOT / "tests/fixtures/api_items.json").read_text("utf-8"))


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(seconds, 0.01)


class Reply(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(json.dumps(data).encode())
        self.headers = headers or {}


def http_error(code, headers=None, body=b"{}"):
    message = Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError("https://x", code, "x", message, io.BytesIO(body))


class Limits(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.limiter = trade.RateLimiter(self.clock)

    def test_leaves_one_request_spare(self):
        self.assertEqual([self.limiter.reserve("search") for _ in range(4)], [0, 0, 0, 0])
        self.assertAlmostEqual(self.limiter.reserve("search"), 10)
        self.clock.now += 10.1
        self.assertEqual(self.limiter.reserve("search"), 0)

    def test_counts_requests_made_elsewhere(self):
        self.limiter.update("search", {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "5:10:60,15:60:300",
                                       "X-Rate-Limit-Ip-State": "4:10:0,14:60:0"})
        self.assertGreater(self.limiter.reserve("search"), 40)

    def test_penalty_and_retry_after(self):
        self.limiter.update("search", {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "5:10:60",
                                       "X-Rate-Limit-Ip-State": "6:10:60"})
        self.assertAlmostEqual(self.limiter.reserve("search"), 60)
        self.limiter.update("fetch", {"Retry-After": "7"}, 429)
        self.assertAlmostEqual(self.limiter.reserve("fetch"), 7)


class Client(unittest.TestCase):
    def client(self, replies):
        self.clock, self.requests, self.waits = Clock(), [], []

        def opener(request):
            self.requests.append(request)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return trade.TradeClient(folder.name, opener, trade.RateLimiter(self.clock), self.clock.sleep)

    def test_search_fetches_at_most_ten(self):
        client = self.client([Reply({"id": "abc", "total": 50, "result": ["h%d" % i for i in range(50)]}),
                              Reply({"result": RAW + [None]})])
        result = client.search("HC League", {"query": {}})
        self.assertEqual(self.requests[1].full_url.split("fetch/")[1].split("?")[0].count(","), 9)
        self.assertIn("HC%20League", self.requests[0].full_url)
        self.assertEqual(len(result["listings"]), len(RAW))
        for request in self.requests:
            self.assertEqual(request.get_header("User-agent"), trade.USER_AGENT)
            self.assertIsNone(request.get_header("Cookie"))

    def test_no_results_skips_the_fetch(self):
        client = self.client([Reply({"id": "abc", "total": 0, "result": []})])
        self.assertEqual(client.search("L", {})["listings"], [])
        self.assertEqual(len(self.requests), 1)

    def test_429_waits_then_retries_once(self):
        client = self.client([http_error(429, {"Retry-After": "12"}), Reply({"id": "a", "total": 0, "result": []})])
        client.search("L", {}, self.waits.append)
        self.assertGreaterEqual(self.waits[0], 12)
        self.assertGreaterEqual(self.clock.now, 1012)

    def test_long_ban_is_an_error_not_a_hang(self):
        client = self.client([http_error(429, {"Retry-After": "1800"})])
        with self.assertRaisesRegex(trade.TradeError, "30 min"):
            client.search("L", {})

    def test_cancel_while_waiting(self):
        client = self.client([http_error(429, {"Retry-After": "12"})])
        with self.assertRaises(trade.Cancelled):
            client.search("L", {}, self.waits.append, lambda: bool(self.waits))

    def test_errors_are_readable(self):
        for reply, text in ((http_error(400, body=b'{"error":{"message":"Unknown item"}}'), "Unknown item"),
                            (http_error(503), "having problems"), (urllib.error.URLError("no net"), "no net")):
            with self.assertRaisesRegex(trade.TradeError, text):
                self.client([reply]).search("L", {})

    def test_data_cache_and_stale_fallback(self):
        client = self.client([Reply({"result": [1]}), urllib.error.URLError("down")])
        self.assertEqual(client.data("stats"), [1])
        self.assertEqual(client.data("stats"), [1])
        self.assertEqual(len(self.requests), 1)
        path = client.cache_dir / "stats.json"
        old = time.time() - 3 * trade.CACHE_SECONDS
        import os
        os.utime(path, (old, old))
        self.assertEqual(client.data("stats"), [1])
        self.assertEqual(len(self.requests), 2)


class Queries(unittest.TestCase):
    def test_unique(self):
        raw = next(i for i in API_ITEMS if i.get("name") == "Bramblejack")
        query = trade.build_query(parse(clipboard(raw)), match_corrupted=True)["query"]
        self.assertEqual((query["name"], query["type"]), ("Bramblejack", "Rusted Cuirass"))
        self.assertEqual(query["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "false"})

    def test_rare_by_category_with_some_mods(self):
        item = parse(clipboard(API_ITEMS[0]))
        chosen = [(m, m.default_min()) for m in item.mods if m.kind == "explicit"]
        query = trade.build_query(item, chosen, 2, exact_base=False)["query"]
        self.assertNotIn("type", query)
        self.assertEqual(query["filters"]["type_filters"]["filters"]["category"], {"option": "weapon.bow"})
        self.assertEqual((query["stats"][0]["type"], query["stats"][0]["value"]), ("count", {"min": 2}))
        self.assertEqual(trade.build_query(item, chosen)["query"]["stats"][0]["type"], "and")

    def test_tablet_uses_are_always_needed(self):
        item = parse(TABLET)
        chosen = [(m, m.default_min()) for m in item.mods]
        some = trade.build_query(item, chosen, 1)["query"]
        self.assertEqual(some["type"], "Breach Tablet")
        count, always = some["stats"]
        self.assertEqual((count["type"], count["value"], len(count["filters"])), ("count", {"min": 1}, 2))
        self.assertEqual((always["type"], always["filters"][0]["value"]), ("and", {"min": 10}))

    def test_inverted_minimum_becomes_a_maximum(self):
        mod = INDEX.match("30% reduced Attack Speed", "explicit", "Bows")
        query = trade.build_query(parse(clipboard(API_ITEMS[0])), [(mod, 27)])["query"]
        self.assertEqual(query["stats"][0]["filters"][0]["value"], {"max": -27})

    def test_summary_never_mixes_currencies(self):
        rows = [{"currency": c, "amount": a} for c, a in (("exalted", 5), ("divine", 1), ("exalted", 9), ("exalted", 6))]
        self.assertEqual(trade.summarise(rows), [("exalted", 3, 5, 6), ("divine", 1, 1, 1)])

    def test_age_and_url(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(trade.age("2026-12-29T09:00:00Z", now), "3 h")
        self.assertEqual(trade.age(None, now), "?")
        self.assertTrue(trade.search_url("A B", "x/../y").endswith("/A%20B"))


class FakeConfig(dict):
    def set(self, key, value):
        self[key] = value


class FakeContext:
    def __init__(self, root):
        import queue
        self.root, self.config, self.queue = root, FakeConfig(), queue.Queue()
        self.post = self.queue.put

    def set_status(self, *args, **kw):
        pass


class FakeClient:
    def __init__(self):
        self.bodies, self.gate = [], None

    def data(self, name, cancelled=None):
        return load(name)

    def leagues(self, cancelled=None):
        return ["New League", "Standard"]

    def search(self, league, body, on_wait=None, cancelled=None):
        self.bodies.append((league, body))
        if self.gate and len(self.bodies) == 1:
            self.gate.wait(10)
        listings = [x for x in map(trade.read_listing, RAW) if x][:10]
        return {"id": "id%d" % len(self.bodies), "total": 10000, "listings": listings}


class Panel(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.ctx, self.client = FakeContext(self.root), FakeClient()
        traded = lambda *a: exchange.Traded(*a)
        self.book = ninja.PriceBook("New League", {}, ({
            "Divine Orb": traded(1.0, 900, {}), "Body Rune": traded(0.05, 400, {"chaos": 0.1, "exalted": 0.02})},
            {"exalted": 400}, 1))
        self.prices = mock.Mock(cached=lambda league: self.book)
        self.prices.exchange.stored.return_value = [1, 2]
        self.panel = price_panel.PricePanel(self.root, self.ctx, self.client, self.prices)
        self.panel.pack(fill="both", expand=True)
        self.addCleanup(self.finish)

    def finish(self):
        """Tk objects must be freed on this thread, so wait for the workers and collect here."""
        self.panel.close()
        for thread in threading.enumerate():
            if thread.name == "price-check":
                thread.join(10)
        self.root.destroy()
        self.root = self.panel = self.ctx = self.client = None
        gc.collect()

    def until(self, condition):
        end = time.time() + 15
        while not condition():
            self.assertLess(time.time(), end, "timed out: " + self.panel.message["text"])
            while not self.ctx.queue.empty():
                self.ctx.queue.get()()
            self.root.update()
            time.sleep(0.01)

    def texts(self, widget=None):
        widget = widget or self.panel
        own = [widget["text"]] if isinstance(widget, (tk.Label, tk.Checkbutton)) else []
        return own + [t for child in widget.winfo_children() for t in self.texts(child)]

    def test_rare_item_flow(self):
        self.panel.check_text(clipboard(API_ITEMS[2]))
        self.until(lambda: self.panel.search_id)
        self.assertEqual(self.ctx.config["league"], "New League")
        shown = "\n".join(self.texts())
        for text in ("Viper Branch", "Asking prices", "regal: low 1", "10,000+"):
            self.assertIn(text, shown)
        self.panel.rows[1][2].set("abc")
        self.panel.rows[1][1].set(True)
        self.panel.search()
        self.assertIn("isn't a number", self.panel.message["text"])
        self.assertEqual(len(self.client.bodies), 1)

    def test_every_sample_item_renders(self):
        for number, raw in enumerate(API_ITEMS, 1):
            self.panel.check_text(clipboard(raw))
            self.until(lambda: self.panel.search_id == "id%d" % number)

    def test_newer_check_wins(self):
        self.client.gate = threading.Event()
        self.panel.check_text(clipboard(API_ITEMS[0]))
        self.until(lambda: self.client.bodies)
        self.panel.check_text(clipboard(API_ITEMS[1]))
        self.until(lambda: self.panel.search_id)
        self.client.gate.set()
        end = time.time() + 0.5
        self.until(lambda: time.time() > end)
        self.assertEqual((self.panel.item.name, self.panel.search_id), (API_ITEMS[1]["name"], "id2"))

    def test_required_count_follows_ticks_on_uniques(self):
        self.panel.check_text(clipboard(next(i for i in API_ITEMS if i.get("name") == "Bramblejack")))
        self.until(lambda: self.panel.search_id)
        self.assertEqual(self.client.bodies[0][1]["query"]["stats"][0]["filters"], [])
        ticks = [w for row in self.panel.item_box.winfo_children() for w in row.winfo_children()
                 if isinstance(w, tk.Checkbutton) and not w["text"]]
        for tick in ticks:
            tick.invoke()
        self.assertEqual(self.panel.at_least.get(), "5")

    def test_currency_uses_exchange_history_without_searching(self):
        text = "Item Class: %s\nRarity: Currency\n%s\n--------\nStack Size: 3/10"
        self.panel.check_text(text % ("Augment", "Body Rune"))
        self.until(lambda: "Exchange price found" in self.panel.message["text"])
        shown = "\n".join(self.texts())
        for part in ("20 exalted each", "60 exalted for your 3", "chaos: 40", "exalted: 8", "last 2 finished hours"):
            self.assertIn(part, shown)
        self.panel.check_text(text % ("Stackable Currency", "Chaos Orb"))
        self.until(lambda: "No price found" in self.panel.message["text"])
        self.assertEqual(self.client.bodies, [])
        self.assertEqual(str(self.panel.site_button["state"]), "normal")

    def test_only_one_mod_may_miss(self):
        self.panel.check_text(clipboard(API_ITEMS[2]))
        self.until(lambda: self.panel.search_id)
        ticked = sum(t.get() for _, t, _ in self.panel.rows)
        self.assertGreater(ticked, 3)
        self.assertEqual(self.panel.at_least.get(), str(ticked - 1))

    def test_bad_text_says_so(self):
        self.panel.check_text("hello")
        self.until(lambda: "isn't a PoE2 item" in self.panel.message["text"])
        self.assertEqual(str(self.panel.search_button["state"]), "disabled")


if __name__ == "__main__":
    unittest.main()
