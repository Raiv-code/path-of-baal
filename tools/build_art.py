"""Rebuilds app/icon_art.json, the list of pictures for uniques and base items. Run after a new league adds items."""
import base64
import collections
import json
import sys
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from app import icons, ninja, trade  # noqa: E402

URL = "https://repoe-fork.github.io/poe2/%s.json"


def load(name):
    request = urllib.request.Request(URL % name, headers={"User-Agent": trade.USER_AGENT})
    with urllib.request.urlopen(request, timeout=60, context=trade.ssl_context()) as reply:
        return json.load(reply)


def pictures(items, wanted):
    """{name: picture}. Where versions of an item differ, the most common picture wins."""
    found = collections.defaultdict(collections.Counter)
    for item in items:
        art = (item.get("visual_identity") or {}).get("dds_file") or ""
        name = (item.get("name") or "").strip()
        if name and art.startswith("Art/2DItems/") and art.endswith(".dds") and wanted(item):
            found[name][art[len("Art/2DItems/"):-len(".dds")]] += 1
    return {name: arts.most_common(1)[0][0] for name, arts in sorted(found.items())}


def missing_uniques(known):
    """The export has no unique tablets or relics. poe.ninja's picture links name the same artwork."""
    client, found = ninja.NinjaClient(APP / "data/cache"), {}
    league = client.default_league()
    for kind in ninja.STASH:
        if kind == ninja.TABLETS:
            continue
        for line in client._get("economy/stash/current/item/overview", league=league, type=kind).get("lines") or []:
            name, link = line.get("name"), line.get("icon") or ""
            if name and name not in known and "/gen/image/" in link:
                part = link.split("/gen/image/")[1].split("/")[0]
                art = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))[2]["f"].removeprefix("2DItems/")
                try:
                    icons.decode(icons.download(icons.ART % art))
                    found[name] = art
                except (OSError, ValueError) as error:
                    print("no picture for", name, error)
    return found


if __name__ == "__main__":
    made = {"uniques": pictures(load("uniques").values(), lambda i: not i.get("is_alternate_art")),
            "bases": pictures(load("base_items").values(), lambda i: i.get("release_state") != "unreleased")}
    more = missing_uniques(made["uniques"])
    made["uniques"].update(more)
    print("added", sorted(more))
    path = APP / "app/icon_art.json"
    path.write_text(json.dumps(made, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print({k: len(v) for k, v in made.items()}, path.stat().st_size // 1024, "KB")
