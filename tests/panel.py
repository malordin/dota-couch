"""The hero panel read by icons, on a drawn panel: no network and no game art. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/panel.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image, ImageDraw

import panel

dice = np.random.default_rng(1)


def icon(width=88, height=64):
    """A picture unlike any other: a few random colour patches."""
    return Image.fromarray(dice.integers(0, 255, (6, 8, 3), np.uint8)).resize((width, height), Image.BICUBIC)


items = {name: icon() for name in ["blink", "manta", "bkb", "dust", "wand", "sword", "shield", "charm", "vial"] + [f"other{n}" for n in range(30)]}
kits = {hero: [icon(128, 128) for _ in range(4)] for hero in ("axe", "lion", "luna")}
icons = panel.Icons(items, {"charm", "vial"})


def draw(slots, round_item=None, hero=None, cooling=None):
    """A panel at 2560x1440: the abilities in the middle, six slots on the right and the neutral one beside them."""
    out = Image.new("RGB", (1248, 218), (38, 44, 48))
    for (column, row), name in slots.items():
        picture = items[name].resize((80, 58), Image.LANCZOS)
        if name == cooling:
            shade = picture.point(lambda v: v // 3)
            picture.paste(shade.crop((0, 0, 50, 58)), (0, 0))
            ImageDraw.Draw(picture).rectangle((30, 20, 50, 38), fill=(235, 235, 235))
        out.paste(picture, (900 + 88 * column, 38 + 64 * row))
    if round_item:
        face = items[round_item].crop((12, 0, 76, 64)).resize((56, 56), Image.LANCZOS)
        mask = Image.new("L", (56, 56))
        ImageDraw.Draw(mask).ellipse((0, 0, 55, 55), fill=255)
        out.paste(face, (900 + 298 - 28, 38 + 74 - 28), mask)
    for n, picture in enumerate(kits.get(hero, [])):
        # Grey, as the game draws the abilities of another side's hero and of a dead one.
        out.paste(picture.convert("L").resize((68, 68), Image.LANCZOS), (450 + 78 * n, 40))
    return out


full = {(0, 0): "blink", (1, 0): "manta", (2, 0): "bkb", (0, 1): "dust", (1, 1): "wand"}
shot = draw(full, "vial", "lion", cooling="manta")
found, scale = panel.inventory(shot, icons)
assert sorted(found) == sorted([*full.values(), "vial"]), found
assert scale == 1.0, scale
assert panel.owner(shot, panel.Abilities(kits), scale)[0] == "lion"

# The round slot looks like a square icon to the search: that must not throw the whole inventory away.
odd = draw(full, hero="lion")
odd.paste(items["other0"].resize((80, 58), Image.LANCZOS), (900 + 254, 38 + 44))
assert sorted(panel.inventory(odd, icons)[0] or []) == sorted(full.values()), panel.inventory(odd, icons)

# Nothing is made up: an empty slot, a grey neutral slot, a hero whose icons are not among those given.
assert panel.inventory(draw({(0, 0): "blink"}), icons)[0] == ["blink"]
assert panel.inventory(draw({}), icons) == (None, None)
assert panel.owner(draw(full), panel.Abilities(kits))[0] is None
assert panel.owner(shot, panel.Abilities({"axe": kits["axe"], "luna": kits["luna"]}))[0] is None
assert panel.owner(shot, panel.Abilities({}))[0] is None
# Many icons that fit the same spot are one ability on the panel, not three: such a hero doesn't win.
assert panel.owner(shot, panel.Abilities({"invoker": [kits["lion"][0]] * 5}))[0] is None

# Many heroes: a rough look picks who to compare properly.
crowd = {**kits, **{f"hero{n}": [icon(128, 128) for _ in range(4)] for n in range(panel.MANY)}}
assert panel.owner(shot, panel.Abilities(crowd))[0] == "lion"

# A panel seen before tells the hero again, dead or alive; another hero's doesn't, and nothing is made up from nothing.
rows = {hero: panel.look(draw(full, hero=hero)) for hero in ("lion", "axe")}
assert panel.recall(panel.look(shot.point(lambda v: v // 2)), rows) == "lion"
assert panel.recall(panel.look(draw(full, hero="luna")), rows) is None
assert panel.recall(panel.look(shot), {}) is None
print("OK: panel")
