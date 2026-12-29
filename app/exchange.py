"""What stackable items really traded for: GGG's public Currency Exchange history (documented, no login).

Each file covers one finished hour and never changes, so it is fetched once and kept in a reduced form.
The same item often trades at different values in exalted, chaos and divine orbs. The price used is the average
over all units traded, and the separate ones stay available as `by_currency`.
"""
from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .trade import read_reply, ssl_context

URL = "https://web.poecdn.com/api/currency-exchange/poe2/%d"
AGENT = "poe2-overlay/0.1"
HOURS = 6
MAX_BYTES = 40_000_000
PREFIX = "Metadata/Items/Currency/"
DIVINE, EXALTED, CHAOS = PREFIX + "CurrencyModValues", PREFIX + "CurrencyAddModToRare", PREFIX + "CurrencyRerollRare"
MONEY = {DIVINE: "divine", EXALTED: "exalted", CHAOS: "chaos"}
SPREAD_SHARE = 0.05  # a currency needs this share of the units before its price is worth showing


class ExchangeError(Exception):
    pass


@dataclass
class Traded:
    value: float        # divine per item
    units: int
    by_currency: dict   # {"chaos": divine per item, ...}, only currencies with a fair share of the trades


def load_names():
    """Item id in the exchange data -> item name, taken from the game files."""
    return json.loads(Path(__file__).with_name("exchange_names.json").read_text("utf-8"))


def reduce_hour(reply):
    """-> {league: {item id: {money: [items traded, money paid]}}}"""
    leagues = {}
    for market in reply["markets"]:
        first, second = market["market_pair"]
        volume = market["volume_traded"]
        for item, money in ((first, second), (second, first)):
            if money in MONEY and volume.get(item) and volume.get(money):
                spot = leagues.setdefault(market["league"], {}).setdefault(item, {}).setdefault(MONEY[money], [0, 0])
                spot[0] += volume[item]
                spot[1] += volume[money]
    return leagues


def combine(hours, league, names):
    """Reduced hours -> ({item name: Traded}, {"exalted": per divine, "chaos": per divine})."""
    total = {}
    for hour in hours:
        for item, paid in hour.get(league, {}).items():
            for money, (units, amount) in paid.items():
                spot = total.setdefault(item, {}).setdefault(money, [0, 0])
                spot[0] += units
                spot[1] += amount
    rates = {"divine": 1.0}
    for money in ("exalted", "chaos"):
        units, amount = total.get(DIVINE, {}).get(money, (0, 0))
        if units and amount:
            rates[money] = amount / units
    prices = {}
    if "exalted" in rates:
        for item, paid in total.items():
            usable = {m: v for m, v in paid.items() if m in rates}
            units = sum(v[0] for v in usable.values())
            if item in names and units and item != DIVINE:
                value = sum(v[1] / rates[m] for m, v in usable.items()) / units
                prices[names[item]] = Traded(value, units, {
                    m: v[1] / v[0] / rates[m] for m, v in usable.items() if v[0] >= units * SPREAD_SHARE})
        prices[names.get(DIVINE, "Divine Orb")] = Traded(1.0, total[DIVINE]["exalted"][0], {})
    rates.pop("divine")
    return prices, rates


class ExchangeClient:
    def __init__(self, cache_dir, opener=None, clock=time.time, names=None):
        self.folder = Path(cache_dir) / "exchange"
        self.clock, self._opener = clock, opener
        self._context = None
        self.names = names if names is not None else load_names()
        self.retry_at = 0.0

    def _fetch(self, stamp):
        request = urllib.request.Request(URL % stamp, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
        if self._opener:
            response = self._opener(request)
        else:
            self._context = self._context or ssl_context()
            response = urllib.request.urlopen(request, timeout=20, context=self._context)
        with response:
            return reduce_hour(json.loads(read_reply(response, MAX_BYTES)))

    def _wanted(self):
        this_hour = int(self.clock()) // 3600 * 3600
        return [this_hour - 3600 * n for n in range(1, HOURS + 1)]  # the running hour isn't published

    def _read(self, stamp):
        try:
            data = json.loads(gzip.decompress((self.folder / ("%d.json.gz" % stamp)).read_bytes()))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError, EOFError):
            return None

    def stored(self):
        """{hour: data} on disk, newest HOURS only, even when they are old."""
        try:
            stamps = sorted((int(p.name.split(".")[0]) for p in self.folder.glob("*.json.gz")), reverse=True)[:HOURS]
        except (OSError, ValueError):
            return {}
        return {s: d for s in stamps if (d := self._read(s))}

    def prices(self, league):
        """(prices, rates, time the newest data ends) from disk."""
        hours = self.stored()
        prices, rates = combine(hours.values(), league, self.names)
        return prices, rates, max(hours, default=0) + 3600 if prices else None

    def refresh(self, cancelled=lambda: False):
        """Fetches the finished hours that are missing. Returns a problem text or ""."""
        if self.clock() < self.retry_at:
            return "The official price history had a problem, trying again soon."
        missing = [s for s in self._wanted() if not (self.folder / ("%d.json.gz" % s)).exists()]
        for stamp in missing:
            if cancelled():
                return ""
            try:
                data = self._fetch(stamp)
                self.folder.mkdir(parents=True, exist_ok=True)
                path = self.folder / ("%d.json.gz" % stamp)
                temporary = path.with_suffix(".tmp")
                temporary.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":")).encode()))
                temporary.replace(path)
            except urllib.error.HTTPError as error:
                if error.code == 404 and stamp == missing[0]:
                    continue  # the newest hour can appear a little late
                self.retry_at = self.clock() + 300
                return "The official price history answered with error %d." % error.code
            except (OSError, ValueError, KeyError, TypeError, EOFError):
                self.retry_at = self.clock() + 300
                return "Couldn't get the official price history."
        mine = sorted((p for p in self.folder.glob("*.json.gz") if p.name.split(".")[0].isdigit()),
                      key=lambda p: int(p.name.split(".")[0]))
        for path in mine[:-HOURS]:
            path.unlink(missing_ok=True)
        return ""
