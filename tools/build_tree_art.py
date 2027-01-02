"""Fetches the game's pictures for the trees on the Farm page: app/tree_art/*.png. Run after a new league changes the trees.

python tools/build_tree_art.py BrequelTree.min.json Atlas.min.json     (the same files as for build_farm.py)
"""
import json
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from app import icons, trade  # noqa: E402

URL = "https://cdn.poe2db.tw/image/%s.webp"
METHODS = ("Breach", "Delirium", "Ritual", "Abyss", "Expedition", "Incursion")
SCREEN = "Art/2DArt/UIImages/InGame/AtlasScreen/"
TO_PNG = """$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName PresentationCore,WindowsBase
Get-ChildItem -LiteralPath '%s' -Filter *.webp | ForEach-Object {
  $in = [IO.File]::OpenRead($_.FullName); $frame = [Windows.Media.Imaging.BitmapDecoder]::Create($in, 'PreservePixelFormat', 'OnLoad').Frames[0]; $in.Close()
  if ($frame.PixelWidth -gt 1000) { $part = 900 / $frame.PixelWidth; $frame = New-Object Windows.Media.Imaging.TransformedBitmap $frame, (New-Object Windows.Media.ScaleTransform $part, $part) }
  $png = New-Object Windows.Media.Imaging.PngBitmapEncoder
  $png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create((New-Object Windows.Media.Imaging.FormatConvertedBitmap $frame, ([Windows.Media.PixelFormats]::Bgra32), $null, 0)))
  $out = [IO.File]::Create(($_.FullName -replace 'webp$', 'png')); $png.Save($out); $out.Close() }"""


def wanted(genesis, atlas):
    """{file name: (game path, largest size or None)}"""
    found = {}
    for source in (genesis, atlas):
        for p in source["passives"].values():
            subtree = p.get("atlas_subtree") or {}
            if p.get("icon") and (source is genesis or subtree.get("id") in METHODS or source is atlas and not subtree):
                path = p["icon"].removesuffix(".dds")
                found[path.split("/")[-1]] = path, 96 if p["is_notable"] or p["is_keystone"] else 48
            if subtree.get("id") in METHODS:
                found["back_" + subtree["id"].lower()] = subtree["background"], None
                found["start_" + subtree["id"].lower()] = subtree["image"], None
        for kind in ("keystone", "notable", "passive"):
            for state in ("allocated", "unallocated"):
                if source is atlas or kind != "keystone":
                    found["_".join(("genesis" if source is genesis else "atlas", kind, state))] = source["art"][kind + "_frame"][state], None
    found["back_main"], found["start_main"] = (SCREEN + "AtlasPassiveBackground", None), (SCREEN + "AtlasPassiveSkillScreenStart", 600)
    return found


if __name__ == "__main__":
    pictures = wanted(*(json.loads(Path(p).read_text("utf-8")) for p in sys.argv[1:3]))
    with tempfile.TemporaryDirectory() as temp:
        def fetch(name):
            request = urllib.request.Request(URL % pictures[name][0], headers={"User-Agent": trade.USER_AGENT})
            with urllib.request.urlopen(request, timeout=30, context=context) as reply:
                (Path(temp) / (name + ".webp")).write_bytes(reply.read())
        context = trade.ssl_context()
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(fetch, pictures))
        subprocess.run(["powershell", "-NoProfile", "-Command", TO_PNG % temp], check=True)
        folder = APP / "app/tree_art"
        folder.mkdir(exist_ok=True)
        for name, (_path, size) in pictures.items():
            png = (Path(temp) / (name + ".png")).read_bytes()
            picture, file = icons.shrink(png, size) if size else icons.encode(*icons.decode(png)), folder / (name + ".png")
            if not file.is_file() or file.read_bytes() != picture:
                file.write_bytes(picture)
    print(len(pictures), "pictures,", sum(p.stat().st_size for p in folder.glob("*.png")) // 1024, "KB")
