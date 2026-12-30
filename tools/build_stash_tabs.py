"""Rebuilds app/stash_tabs.json (slot positions) and app/item_sizes.json. The positions come from the MIT
licensed poe2pricer project, which exports them from the game's own layout tables; the sizes from RePoE's base_items.json.
Usage: python tools/build_stash_tabs.py stash-tabs.json base_items.json
https://github.com/saxe78/poe2pricer/blob/HEAD/data/ui/stash-tabs.json, licence in app/licenses/poe2pricer.txt
"""
import json
import sys
from pathlib import Path

# id, title, colour, [(page title, kind in the source)]
TABS = [("currency", "Currency", "#4d6b2f", [("", "Orbs")]),
        ("essence", "Essence", "#6b3f86", [("", "Essence")]),
        ("fragments", "Fragments", "#8a7420", [("Fragments", "Tablets")]),
        ("augment", "Augment", "#5b4aa0", [("Runes", "Socketable Runen"), ("Runes 2", "Socketable Runen 2"),
                                           ("Soul Cores", "Socketable Soul Cores"), ("Idols", "Socketable Idole"),
                                           ("Other", "Socketable 5")]),
        ("breach", "Breach", "#7b2a6d", [("", "Breach")]),
        ("delirium", "Delirium", "#5d6672", [("", "Delirium")]),
        ("ritual", "Ritual", "#8c3a22", [("", "Ritual")]),
        ("abyss", "Abyss", "#2f6b4f", [("", "Abyss")]),
        ("expedition", "Expedition", "#2d5f80", [("", "Expedition")])]
ITEM_SLOTS = {"Orbs", "Essence"}       # tabs with a big slot in the middle for the item you craft on


def build(source):
    kinds, tabs = {t["kind"]: t for t in source["tabs"]}, []
    for ident, title, colour, pages in TABS:
        made = []
        for page, kind in pages:
            slots = [[s["x"], s["y"], s["w"], s["h"], s.get("name", ""), int(bool(s.get("hiddenEmpty")))] for s in kinds[kind]["slots"]]
            craft = None
            if kind in ITEM_SLOTS:
                m = kinds[kind]["masks"][0]          # the area around the slot; the slot itself is 114 x 220 in both tabs
                craft = [m["x"] + (m["width"] - 114) / 2, m["y"] + (m["height"] - 220) / 2, 114, 220]
            left, top = min(s[0] for s in slots), min(s[1] for s in slots)
            for box in [*slots, *([craft] if craft else [])]:
                box[0], box[1] = round(box[0] - left, 1), round(box[1] - top, 1)
            made.append({"title": page, "width": max(s[0] + s[2] for s in slots), "height": max(s[1] + s[3] for s in slots),
                         "slots": slots, "craft": craft,
                         "at": [round(left, 1), round(top, 1)]})      # the first slot's centre in a 1440 pixels high game
        tabs.append({"id": ident, "title": title, "colour": colour, "pages": made})
    return tabs


if __name__ == "__main__":
    made = build(json.loads(Path(sys.argv[1]).read_text("utf-8-sig")))
    path = Path(__file__).resolve().parent.parent / "app/stash_tabs.json"
    path.write_text(json.dumps(made, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print([(t["title"], [len(p["slots"]) for p in t["pages"]]) for t in made], path.stat().st_size // 1024, "KB")
    sizes = {}
    for item in json.loads(Path(sys.argv[2]).read_text("utf-8")).values():
        size = [item.get("inventory_width") or 1, item.get("inventory_height") or 1]
        if item.get("name") and size != [1, 1]:
            sizes.setdefault(item["name"], size)
    path.with_name("item_sizes.json").write_text(json.dumps(sizes, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(len(sizes), "sizes")
