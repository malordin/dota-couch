"""The fight written out for the coach, from a tiny replay log. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/fight.py
"""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dota
import fight
from replay import scene as window_scene

dota.items = lambda: {"blink": {"dname": "Blink Dagger", "cost": 2250}, "ward_observer": {"dname": "Ward"}}
dota.ability_name = lambda name: name.title()
dota.ability_key = lambda name: name
fight.habits.match_data = lambda key: {"available": False}


def tick(second, state=0):
    # The player (slot 0), one ally far away, one enemy close and unseen.
    spot = {1: (3000, 3), 5: (500, 2)}
    heroes = []
    for n in range(10):
        x, side = spot.get(n, (9000, 3 if n < 5 else 2))
        seen = "0,0" if n == 5 else "1,1"
        heroes.append(f"Hero{n},{x if n else 0},0,{side},{seen},0")
    return f"T {second * 1000} {state} 500 300 0 {' '.join(heroes)} 7,BlinkDagger,0,0,1,1\n"


report = {"player": 0, "lead": [0, -1200],
          "players": [{"hero": f"H{n}", "unit": f"npc_dota_hero_u{n}", "ally": n < 5,
                       "dead": [[105, "H5"]] if n == 0 else []} for n in range(10)]}
(fight.DATA / "1-0.report").write_text(json.dumps(report))
(fight.DATA / "1-0.txt").write_text("".join(tick(s, 1 << 5 if s == 103 else 0) for s in range(94, 112)))
(fight.DATA / "1.scene2").write_text(
    "C 101000 npc_dota_hero_u5 item_blink npc_dota_hero_u0\n"
    "C 102000 npc_dota_hero_u5 item_ward_observer -\n"
    "S 103000 0 32 100 900\n"
    "D 104000 npc_dota_hero_u5 npc_dota_hero_u0 120\n"
    "D 104100 npc_dota_creep_goodguys_melee npc_dota_hero_u5 30\n"
)

text = fight.digest("1-0", 100, 108)
assert "перед дракой: -1200" in text, text
assert "1:41 H5 (враг): жмёт Blink Dagger на Я" in text, text
assert "Ward" not in text and "ward" not in text, "noise stays out"
assert "1:43 Я: стан" in text and "1:45 Я: смерть, добил H5" in text, text
assert "враги до 900: H5 (не виден)" in text, text
assert "свои дальше: H1" in text, text
assert "готово: Blink Dagger" in text, text
hits = window_scene("1-0", 100, 108)["hits"]
assert hits == [[104.0, "u5", "u0", 120], [104.1, "npc_dota_creep_goodguys_melee", "u5", 30]], hits
print("OK: fight")
