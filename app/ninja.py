"""Bulk PoE2 prices, in divine orbs per single item.

Stackable items use the official Currency Exchange history (exchange.py). poe.ninja covers uniques and tablets, and
stackables the official data has no trades for.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .exchange import ExchangeClient
from .trade import ssl_context

API = "https://poe.ninja/poe2/api/"
USER_AGENT = "poe2-overlay/0.1"
MAX_AGE = 3600
OLD_AFTER = 2 * 3600
MAX_BYTES = 20_000_000
LOW_LISTINGS = 10
LOW_TRADED = 10
FEW_UNITS = 20
TABLET_USES = 10  # a fresh normal, magic or rare tablet
# Type names as used by the site's own economy pages (read 2026-12-29).
EXCHANGE = ("Currency", "Fragments", "Abyss", "UncutGems", "LineageSupportGems", "Essences", "SoulCores", "Idols",
            "Runes", "Ritual", "Expedition", "Delirium", "Breach", "Verisium", "Forgemarks")
STASH = ("UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms", "UniqueJewels",
         "UniqueSanctumRelics", "UniqueTablets", "PrecursorTablets")
TABLETS = "PrecursorTablets"


class NinjaError(Exception):
    """Message is written for the user."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class Cancelled(Exception):
    pass


@dataclass
class Quote:
    """Price of one item in divine. low == high unless several versions could match."""
    low: float
    high: float
    confident: bool = True
    note: str = ""
    manual: bool = False


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < float("inf")


def reduce_reply(kind, reply):
    """Keeps names and prices only. Entries without a usable price are left out, never set to 0."""
    core = reply["core"]
    if core.get("primary") != "divine":
        raise NinjaError("poe.ninja now prices in %s, which this app doesn't understand yet." % core.get("primary"))
    rates = {k: v for k, v in (core.get("rates") or {}).items() if _positive(v)}
    rows = []
    if kind in EXCHANGE:
        names = {i["id"]: i["name"] for i in reply.get("items") or []}
        for line in reply.get("lines") or []:
            value = line.get("primaryValue")
            if line.get("id") in names and _positive(value):
                rows.append([names[line["id"]], value, (line.get("volumePrimaryValue") or 0) / value])
    else:
        for line in reply.get("lines") or []:
            if _positive(line.get("primaryValue")) and line.get("name"):
                rows.append([line["name"], line.get("baseType") or "", line.get("variant") or "",
                             bool(line.get("corrupted")), line["primaryValue"], line.get("listingCount") or 0])
    return {"rates": rates, "rows": rows}


class PriceBook:
    """Prices of one league at one moment. Immutable once built, so threads can share it."""

    def __init__(self, league="", types=None, official=None):
        """official: what ExchangeClient.prices returns."""
        self.league = league
        self.types = types or {}
        self.official, self.rates, self.official_time = official or ({}, {}, None)
        self.stackable, self.uniques, self.tablets = {}, {}, {}
        for kind, data in self.types.items():
            for row in data["rows"]:
                if kind in EXCHANGE:
                    self.stackable[row[0]] = (kind, row[1], row[2])
                elif kind == TABLETS:
                    self.tablets.setdefault(row[1], []).append(row)
                else:
                    self.uniques.setdefault(row[0], []).append(row)
        for name, traded in self.official.items():
            self.stackable[name] = ("Official", traded.value, traded.units)
        exalted, rate = self.stackable.get("Exalted Orb"), self.exalted_rate
        if exalted and rate:            # amounts are turned into exalted with this rate, so one must come out as 1 ex
            self.stackable["Exalted Orb"] = (exalted[0], 1 / rate, exalted[2])

    @property
    def exalted_rate(self):
        """Exalted orbs per divine, or None when unknown."""
        return self.rates.get("exalted") or self.types.get("Currency", {}).get("rates", {}).get("exalted")

    @property
    def oldest(self):
        return min((d["time"] for d in self.types.values()), default=None)

    @property
    def missing(self):
        return [k for k in EXCHANGE + STASH if k not in self.types]

    def __bool__(self):
        return bool(self.official) or any(d["rows"] for d in self.types.values())

    def spread(self, name):
        """[(currency, divine per item)], best paying first, when it matters which currency you sell for."""
        traded = self.official.get(name)
        found = sorted(traded.by_currency.items(), key=lambda p: -p[1]) if traded else []
        return found if len(found) > 1 and found[0][1] > found[-1][1] * 1.15 else []

    def _spread_note(self, name):
        found, rate = self.spread(name), self.exalted_rate
        if not found or not rate:
            return ""
        return "Average of real trades. By currency paid, in exalted: %s." % ", ".join(
            "%s %.3g" % (money, value * rate) for money, value in found)

    # ------------------------------------------------------------ lookup

    def quote(self, entry):
        """Quote for a stash entry, or (None, reason)."""
        if not self:
            return None, "no prices loaded"
        if entry["rarity"] == "Unique":
            return self._unique(entry)
        found = self.stackable.get(entry["name"])
        if found:
            source, value, traded = found
            if source == "Official":
                few = "" if traded >= FEW_UNITS else "Only %d traded in the last hours. " % traded
                return Quote(value, value, not few, few + self._spread_note(entry["name"])), ""
            if traded < LOW_TRADED:
                return Quote(value, value, False, "Few were traded recently, so this price is uncertain."), ""
            return Quote(value, value), ""
        if entry["class"].lower() in ("tablet", "tablets"):
            return self._tablet(entry)
        if entry["group"] == "Gear" or entry["rarity"] in ("Magic", "Rare"):
            return None, "depends on its mods"
        if self.missing:
            return None, "some prices didn't load"
        return None, "poe.ninja has no price for it"

    def _unique(self, entry):
        if not entry["identified"]:
            rows = [r for group in self.uniques.values() for r in group if r[1] == entry["base"]]
            if len(rows) != 1:
                return None, "unidentified"
            return Quote(rows[0][4], rows[0][4], False,
                         "Unidentified. Assumed to be %s, the only priced unique on this base." % rows[0][0]), ""
        rows = self.uniques.get(entry["name"], [])
        exact = [r for r in rows if r[1] == entry["base"]]
        notes = []
        if not exact and rows:
            notes.append("No price for this exact base, so other versions of this unique are used.")
        rows = exact or rows
        if not rows:
            return None, "some prices didn't load" if self.missing else "poe.ninja has no price for it"
        same = [r for r in rows if r[3] == entry["corrupted"]]
        if same:
            rows = same
        else:
            notes.append("The price is for %s copies." % ("uncorrupted" if entry["corrupted"] else "corrupted"))
        if len(rows) > 1:
            notes.append("Several versions exist, so this is a range.")
        if min(r[5] for r in rows) < LOW_LISTINGS:
            notes.append("Very few are listed.")
        if entry.get("special"):
            notes.append("The price ignores that it is %s." % entry["special"])
        values = [r[4] for r in rows]
        return Quote(min(values), max(values), not notes,
                     " ".join(notes + ["Good or bad rolls can change its value."])), ""

    def _tablet(self, entry):
        bases = [b for b in self.tablets if re.search(r"(?<!\w)%s(?!\w)" % re.escape(b), entry["base"])]
        if not bases:
            return None, "poe.ninja has no price for it"
        rows = [r for r in self.tablets[max(bases, key=len)] if r[2] == entry["rarity"]]
        if not rows:
            return None, "poe.ninja has no price for it"
        value = rows[0][4]
        if rows[0][5] < LOW_LISTINGS:
            return None, "too few are listed"
        # poe.ninja has one price per rarity. Mods and remaining uses change it, so only a fresh normal one is certain.
        notes, low = [], value
        uses = re.search(r"(\d+) uses? remaining", entry.get("text") or "")
        if uses and int(uses[1]) < TABLET_USES:
            low = value * int(uses[1]) / TABLET_USES
            notes.append("Only %s of %d uses left, so it is worth less than a fresh one." % (uses[1], TABLET_USES))
        if entry["rarity"] != "Normal":
            notes.append("Typical price for a %s one. Its mods can make it worth more or less." % entry["rarity"].lower())
        return Quote(low, value, not notes, " ".join(notes)), ""


class NinjaClient:
    def __init__(self, cache_dir, opener=None, sleep=time.sleep, clock=time.time, exchange=None):
        self.exchange = exchange or (None if opener else ExchangeClient(cache_dir, clock=clock))
        self.cache_dir = Path(cache_dir)
        self.sleep, self.clock = sleep, clock
        self._opener = opener
        self._context = None
        self._lock = threading.Lock()  # one refresh at a time
        self._failures = 0
        self.retry_at = 0.0

    def _get(self, path, **params):
        url = API + path + ("?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote) if params else "")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            if self._opener:
                response = self._opener(request)
            else:
                if self._context is None:
                    self._context = ssl_context()
                response = urllib.request.urlopen(request, timeout=20, context=self._context)
            with response:
                body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise ValueError("too large")
            return json.loads(body)
        except urllib.error.HTTPError as error:
            retry = (error.headers or {}).get("Retry-After", "")
            raise NinjaError("poe.ninja answered with error %d." % error.code,
                             int(retry) if str(retry).isdigit() else None) from error
        except (OSError, ValueError) as error:
            raise NinjaError("Couldn't get prices from poe.ninja.") from error

    def _failed(self, error):
        self._failures += 1
        wait = error.retry_after or min(1800, 60 * 2 ** (self._failures - 1))
        self.retry_at = self.clock() + wait

    def default_league(self):
        """The league poe.ninja currently tracks, used only when none is chosen in Settings."""
        path = self.cache_dir / "ninja_league.json"
        cached = _read(path)
        if cached and self.clock() - cached.get("time", 0) < 24 * 3600:
            return cached["league"]
        try:
            leagues = self._get("data/index-state")["economyLeagues"]
            name = next(l["name"] for l in leagues if l.get("indexed") and not l.get("hardcore"))
        except (NinjaError, KeyError, TypeError, StopIteration) as error:
            if cached and cached.get("league"):
                return cached["league"]
            raise error if isinstance(error, NinjaError) else NinjaError("poe.ninja lists no league.")
        _write(path, {"league": name, "time": self.clock()})
        return name

    def _path(self, league):
        safe = "".join(c if c.isalnum() else "_%x_" % ord(c) for c in league)
        return self.cache_dir / ("ninja_%s.json" % safe)

    def cached(self, league):
        data = _read(self._path(league)) or {}
        now = self.clock()
        types = {}
        for kind, entry in (data.get("types") or {}).items():
            if kind in EXCHANGE + STASH and isinstance(entry, dict) and {"rows", "rates", "time"} <= entry.keys():
                entry["time"] = min(entry["time"], now)  # a clock change must not freeze the cache
                types[kind] = entry
        return self._book(league, types)

    def _book(self, league, types):
        return PriceBook(league, types, self.exchange.prices(league) if self.exchange else None)

    def refresh(self, league, force=False, cancelled=lambda: False, on_book=None):
        """Fetches what is over an hour old. Returns (PriceBook, problem or "")."""
        with self._lock:
            official = self.exchange.refresh(cancelled) if self.exchange else ""
            types = dict(self.cached(league).types)
            now = self.clock()
            due = [k for k in EXCHANGE + STASH if force or k not in types or now - types[k]["time"] >= MAX_AGE]
            if due and now < self.retry_at:
                return self._book(league, types), "poe.ninja had a problem. Next try in %d min." % (
                    max(1, round((self.retry_at - now) / 60)))
            problem = ""
            for number, kind in enumerate(due):
                if cancelled():
                    raise Cancelled()
                if number:
                    self.sleep(0.3)
                path = "economy/exchange/current/overview" if kind in EXCHANGE else \
                    "economy/stash/current/item/overview"
                try:
                    reply = self._get(path, league=league, type=kind)
                    try:
                        fresh = reduce_reply(kind, reply)
                    except (KeyError, TypeError, AttributeError) as error:
                        raise NinjaError("poe.ninja's data has changed and can't be read.") from error
                except NinjaError as error:
                    self._failed(error)
                    problem = str(error)
                    break  # do not keep asking a site that is having trouble
                if not fresh["rows"] and types.get(kind, {}).get("rows"):
                    problem = "poe.ninja sent no %s prices, so older ones are kept." % kind
                    continue
                types[kind] = dict(fresh, time=self.clock())
            else:
                self._failures = 0
            if due:
                try:
                    _write(self._path(league), {"types": types})
                except OSError:
                    problem = problem or "Couldn't save the price cache."
            book = self._book(league, types)
            problem = problem or official
            if not book and not problem:
                problem = "poe.ninja has no prices for %s." % league
            return book, problem


def _read(path):
    try:
        data = json.loads(path.read_text("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    os.replace(temporary, path)
