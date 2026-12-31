"""Read-only client for the public PoE2 trade site endpoints. No login, no cookies."""
from __future__ import annotations

import json
import os
import re
import ssl
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

SITE = "https://www.pathofexile.com"
API = SITE + "/api/trade2/"
USER_AGENT = "poe2-overlay/0.1"
MAX_LISTINGS = 10
CACHE_SECONDS = 24 * 3600
LONGEST_WAIT = 65
MAX_REPLY = 60_000_000     # far above any real reply; stops a broken or hostile one from filling the memory
# Limits seen on 2026-12-29, used until the first response states the current ones.
DEFAULT_RULES = {"search": "5:10:60,15:60:300,30:300:1800", "fetch": "12:4:10,16:12:300,50:300:300",
                 "data": "5:5:10"}


class TradeError(Exception):
    """Message is written for the user."""


class Cancelled(Exception):
    pass


def ssl_context():
    """Certificate checking always stays on. Some Pythons (MSYS2) ship no CA list, so point those at one."""
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"]:
        base = Path(sys.base_prefix)
        for bundle in (base / "etc/ssl/certs/ca-bundle.crt", base.parent / "usr/ssl/certs/ca-bundle.crt"):
            if bundle.is_file():
                context.load_verify_locations(str(bundle))
                break
    return context


def read_reply(response, limit=MAX_REPLY):
    """The whole reply, unpacked when it is gzip. ValueError when it is over the limit."""
    body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("reply too large")
    if body[:2] == b"\x1f\x8b":
        unpacker = zlib.decompressobj(31)
        try:
            body = unpacker.decompress(body, limit)
        except zlib.error as error:
            raise ValueError("damaged reply") from error
        if not unpacker.eof:
            raise ValueError("reply too large or cut off")
    return body


class RateLimiter:
    """Keeps one request of headroom under every limit, because the user's own trading shares them."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.rules = {k: self._parse(v) for k, v in DEFAULT_RULES.items()}
        self.sent = {k: [] for k in DEFAULT_RULES}
        self.blocked_until = {k: 0.0 for k in DEFAULT_RULES}

    @staticmethod
    def _parse(text):
        rules = []
        for part in text.split(","):
            numbers = part.strip().split(":")
            if len(numbers) == 3 and all(n.isdigit() for n in numbers):
                rules.append(tuple(int(n) for n in numbers))
        return rules

    def _wait(self, kind, now):
        wait = self.blocked_until[kind] - now
        for limit, period, _ in self.rules[kind]:
            allowed = max(1, limit - 1)
            recent = [t for t in self.sent[kind] if now - t < period]
            if len(recent) >= allowed:
                wait = max(wait, recent[-allowed] + period - now)
        return max(0.0, wait)

    def reserve(self, kind):
        """0 when the request may go now (and is counted), else seconds to wait."""
        with self.lock:
            now = self.clock()
            wait = self._wait(kind, now)
            if wait <= 0:
                self.sent[kind].append(now)
            return wait

    def update(self, kind, headers, status=200):
        headers = {k.lower(): v for k, v in headers.items()}
        with self.lock:
            now = self.clock()
            rules, states = [], []
            for name in headers.get("x-rate-limit-rules", "").split(","):
                name = name.strip().lower()
                if name:
                    rules += self._parse(headers.get("x-rate-limit-" + name, ""))
                    states += self._parse(headers.get("x-rate-limit-%s-state" % name, ""))
            if rules:
                self.rules[kind] = rules
            longest = max((p for _, p, _ in self.rules[kind]), default=60)
            sent = [t for t in self.sent[kind] if now - t < longest]
            for hits, period, penalty in sorted(states, key=lambda s: s[1]):
                known = sum(now - t < period for t in sent)
                # Requests made elsewhere on this connection: assume they were just sent.
                shorter = [p for _, p, _ in self.rules[kind] if p < period]
                sent += [now - max(shorter, default=0)] * max(0, hits - known)
                if penalty:
                    self.blocked_until[kind] = max(self.blocked_until[kind], now + penalty)
            self.sent[kind] = sorted(sent)
            retry = headers.get("retry-after", "")
            if status == 429:
                self.blocked_until[kind] = max(self.blocked_until[kind],
                                               now + (int(retry) if retry.isdigit() else 60))


class TradeClient:
    def __init__(self, cache_dir, opener=None, limiter=None, sleep=time.sleep):
        self.cache_dir = Path(cache_dir)
        self.limiter = limiter or RateLimiter()
        self.sleep = sleep
        self._opener = opener
        self._context = None

    def _open(self, request):
        if self._opener:
            return self._opener(request)
        if self._context is None:
            self._context = ssl_context()
        return urllib.request.urlopen(request, timeout=20, context=self._context)

    def _request(self, kind, path, body=None, on_wait=None, cancelled=None):
        request = urllib.request.Request(
            API + path, data=json.dumps(body).encode() if body is not None else None,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"})
        for attempt in (1, 2):
            while True:
                if cancelled and cancelled():
                    raise Cancelled()
                wait = self.limiter.reserve(kind)
                if wait <= 0:
                    break
                if wait > LONGEST_WAIT:
                    raise TradeError("The trade site's request limit is used up. Try again in about %d min."
                                     % max(1, round(wait / 60)))
                if on_wait:
                    on_wait(int(wait) + 1)
                self.sleep(min(wait, 0.5))
            try:
                with self._open(request) as response:
                    self.limiter.update(kind, response.headers)
                    return json.loads(read_reply(response))
            except urllib.error.HTTPError as error:
                self.limiter.update(kind, error.headers or {}, error.code)
                if error.code == 429 and attempt == 1:
                    continue
                raise TradeError(self._explain(error)) from error
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                raise TradeError("Couldn't reach the trade site: %s" % getattr(error, "reason", error)) from error
            except ValueError as error:
                raise TradeError("The trade site sent a reply this app can't read. It may be down for "
                                 "maintenance.") from error
        raise TradeError("The trade site is limiting requests. Try again in a minute.")

    @staticmethod
    def _explain(error):
        try:
            message = json.loads(error.read(100_000))["error"]["message"]
        except Exception:
            message = ""
        if error.code == 429:
            return "The trade site is limiting requests. Try again in a minute."
        if error.code in (401, 403):
            return "The trade site refused this request (%d). Use 'Open on trade site' instead." % error.code
        if error.code >= 500:
            return "The trade site is having problems (%d). Try again later." % error.code
        return "The trade site rejected the search: %s" % (message or "error %d" % error.code)

    def data(self, name, cancelled=None):
        """stats / items lists, cached for a day; an old copy is used if the site is down."""
        path = self.cache_dir / (name + ".json")
        cached = None
        try:
            cached = json.loads(path.read_text("utf-8"))["result"]
            if time.time() - path.stat().st_mtime < CACHE_SECONDS:
                return cached
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            fresh = self._request("data", "data/" + name, cancelled=cancelled)
            result = fresh["result"]
        except (TradeError, KeyError, TypeError) as error:
            if cached is not None:
                return cached
            raise error if isinstance(error, TradeError) else TradeError("The trade site's data has changed.")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(fresh), "utf-8")
        os.replace(temporary, path)
        return result

    def leagues(self, cancelled=None):
        names = [l["id"] for l in self._request("data", "data/leagues", cancelled=cancelled)["result"]
                 if l.get("realm", "poe2") == "poe2"]
        if not names:
            raise TradeError("The trade site lists no leagues right now.")
        return names

    def search(self, league, body, on_wait=None, cancelled=None):
        """-> {"id", "total", "listings"}; at most MAX_LISTINGS cheapest listings."""
        found = self._request("search", "search/poe2/" + urllib.parse.quote(league, safe=""), body,
                              on_wait, cancelled)
        hashes = (found.get("result") or [])[:MAX_LISTINGS]
        listings = []
        if hashes:
            fetched = self._request("fetch", "fetch/%s?query=%s" % (",".join(hashes), found["id"]),
                                    None, on_wait, cancelled)
            listings = [x for x in map(read_listing, fetched.get("result") or []) if x]
        return {"id": found.get("id"), "total": found.get("total", 0), "listings": listings}


def read_listing(raw):
    """Keeps only what is shown. Seller names are not read."""
    price = ((raw or {}).get("listing") or {}).get("price")
    if not price or price.get("amount") is None:
        return None
    item = raw.get("item") or {}
    return {"amount": price["amount"], "currency": price.get("currency", "?"),
            "indexed": raw["listing"].get("indexed"), "ilvl": item.get("ilvl") or None,
            "stack": item.get("stackSize"), "corrupted": bool(item.get("corrupted"))}


def age(indexed, now=None):
    try:
        then = datetime.fromisoformat(indexed.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return "?"
    minutes = max(0, int(((now or datetime.now(timezone.utc)) - then).total_seconds() // 60))
    if minutes < 60:
        return "%d min" % minutes
    return "%d h" % (minutes // 60) if minutes < 48 * 60 else "%d days" % (minutes // 1440)


def summarise(listings):
    """[(currency, count, low, median)], most listed currency first. Currencies are never converted."""
    groups = OrderedDict()
    for listing in listings:
        groups.setdefault(listing["currency"], []).append(listing["amount"])
    return sorted(((c, len(a), min(a), statistics.median(a)) for c, a in groups.items()), key=lambda g: -g[1])


def build_query(item, chosen=(), at_least=None, exact_base=True, match_corrupted=False, status="securable"):
    """`chosen` is [(Mod, minimum or None)]. at_least: how many of them a listing needs (default all)."""
    query = {"status": {"option": status}}
    types, misc, maps = {}, {}, {}
    if item.rarity == "Unique":
        types["rarity"] = {"option": "unique"}
        if item.identified:
            query["name"] = item.name
        query["type"] = item.base
    elif exact_base or not item.category:
        query["type"] = item.base
    else:
        types["category"] = {"option": item.category}
    if item.kind == "gear" and item.rarity in ("Normal", "Magic", "Rare"):
        types["rarity"] = {"option": item.rarity.lower() if item.rarity == "Normal" else "nonunique"}
    if item.kind == "gem":
        if item.gem_level:
            misc["gem_level"] = {"min": item.gem_level}
        if item.quality:
            types["quality"] = {"min": item.quality}
        if item.sockets:
            misc["gem_sockets"] = {"min": item.sockets}
    if item.kind == "waystone" and item.tier:
        maps["map_tier"] = {"min": item.tier, "max": item.tier}
        if "type" in query and not item.base_known:
            del query["type"]
            types["category"] = {"option": "map.waystone"}
    if not item.identified:
        misc["identified"] = {"option": "false"}
    if match_corrupted:
        misc["corrupted"] = {"option": "true" if item.corrupted else "false"}
    filters = {name: {"filters": content} for name, content in
               (("type_filters", types), ("misc_filters", misc), ("map_filters", maps)) if content}
    if filters:
        query["filters"] = filters

    stats, several = [], False
    always = [(mod, minimum) for mod, minimum in chosen if mod.uses_left]     # never the one that may miss
    chosen = [(mod, minimum) for mod, minimum in chosen if not mod.uses_left]
    for mod, minimum in chosen:
        several = several or len(mod.stat_ids) > 1
        for stat_id in mod.stat_ids:
            entry = {"id": stat_id}
            if minimum is not None:
                # "at least 27% reduced" is "increased, at most -27" to the trade site.
                entry["value"] = {"max": -minimum} if mod.inverted else {"min": minimum}
            stats.append(entry)
    needed = min(at_least or len(chosen), len(chosen))
    if several or needed < len(chosen):
        query["stats"] = [{"type": "count", "value": {"min": needed}, "filters": stats}]
    else:
        query["stats"] = [{"type": "and", "filters": stats}]
    if always:
        query["stats"].append({"type": "and", "filters": [
            dict({"id": mod.stat_ids[0]}, **({} if minimum is None else {"value": {"min": minimum}})) for mod, minimum in always]})
    return {"query": query, "sort": {"price": "asc"}}


def search_url(league, search_id=None):
    url = SITE + "/trade2/search/poe2/" + urllib.parse.quote(league, safe="")
    return url + "/" + search_id if search_id and re.fullmatch(r"[\w=-]+", search_id) else url


def exchange_url(league):
    return SITE + "/trade2/exchange/poe2/" + urllib.parse.quote(league, safe="")
