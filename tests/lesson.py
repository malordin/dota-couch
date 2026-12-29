"""What the review is taught from: the lane, the draft, deaths and missed chances. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/lesson.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dota
import lesson

assert lesson.zone(-6000, -5000, True) == "своя база" and lesson.zone(-6000, -5000, False) == "чужая база"
assert lesson.zone(0, 0, True) == "мид" and lesson.zone(-6500, 1000, True) == "верхняя линия"
assert lesson.zone(-3000, 0, True) == "свой лес сверху" and lesson.zone(-3000, 0, False) == "чужой лес сверху"


def shot(dead=(), hp=1000, place=(0, 0), tp="possible"):
    units = [[f"h{n}", *(place if n == 0 else (0, 0)), 2 if n < 5 else 3, 1, 1, int(n in dead)] for n in range(10)]
    return dict(units=units, hp=hp, flags=[], buttons={"TeleportScroll": [tp, 0, 0]})


report = {"duration": 900, "lead": [0] * 20, "players": [
    {"hero": f"H{n}", "hero_id": n + 1, "ally": n < 5, "dead": [[300, "H5"], [340, "H5"]] if n == 0 else []}
    for n in range(10)
]}
player = {"lane": 2, "lh_t": list(range(20)), "dn_t": [0] * 20, "gold_t": [0] * 20, "xp_t": [0] * 20,
          "purchase_log": [{"time": 120, "key": "bottle"}], "runes_log": [{"time": 240, "key": "7"}], "buyback_log": []}
match = {"players": [dict(player, lane=2 if n in (0, 5) else 1) for n in range(10)], "objectives": []}

told = lesson.lane(report, match, 0)
assert told["по_минутам"][0].startswith("2:00. я: ластхиты 2") and "H5: ластхиты 2" in told["по_минутам"][0]
assert told["подробности"]["я"]["куплено"] == {"Bottle": "2:00"} and told["подробности"]["я"]["руны_до_20"] == ["4:00 воды"]
assert "H6" not in told["подробности"], "only whoever stood opposite"

# Back from the dead at 320 and dead again twenty seconds later.
seen = {s: shot(dead=(0,) if 300 <= s < 320 else ()) for s in range(290, 342, 2)}
first, second = lesson.deaths(report, match, 0, seen, True)
assert "через 40 с после прошлой смерти" in second and "через 20 с после возрождения" in second, second

# Three of them die one after another while the player walks away from the tower that is there to take.
seen = {s: shot(dead=(5, 6, 7) if s >= 704 else (5,) if s >= 700 else (), place=(0, 0) if s < 720 else (-3000, 0))
        for s in range(690, 760, 2)}
(chance,) = lesson.chances(report, match, 0, seen, True)
assert "мертвы 3 врагов и 0 своих" in chance and "за минуту взяли: ничего" in chance and "свой лес сверху" in chance, chance

seen = {s: shot(hp=200 if 100 <= s < 160 else 1000) for s in range(60, 200, 2)}
assert lesson.hurt(0, seen) == ["1:40-2:40 с малым HP (200 в начале), телепорт в начале был готов"]

lesson.opendota = lambda *args: {"5041": "lina_light_strike_array"}
dota.ability_name = lambda key: "Light Strike Array" if key == "lina_light_strike_array" else key
assert lesson.skills({"ability_upgrades_arr": [5041]}) == ["1 очко: Light Strike Array"]

import etalon

# The model must learn that a lead wins, and that the same lead is worth less late.
import random

random.seed(1)
games = []
for n in range(200):
    edge = random.uniform(-1, 1)
    gold = [int(edge * 400 * t + random.uniform(-1500, 1500)) for t in range(30)]
    games.append(dict(id=n, win=edge + random.uniform(-0.3, 0.3) > 0, gold=gold, xp=gold, buildings=[], aegis=[]))
weights = etalon.fit([(etalon.features(g, t), int(g["win"])) for g in games for t in range(1, 30)])
ahead, behind = (dict(gold=[sign * 5000] * 41, xp=[sign * 5000] * 41, buildings=[], aegis=[]) for sign in (1, -1))
assert etalon.chance(weights, etalon.features(ahead, 15)) > 0.7 > 0.3 > etalon.chance(weights, etalon.features(behind, 15))

data = dict(
    matches=200, weights=weights, heroes={"1:mid": {"10": dict(n=20, lh=[40, 55], dn=[3, 5], gold=[3000, 3500], xp=[4000, 4500])}},
    pro=dict(heroes={"1:mid": {"n": 15, "10": dict(lh=65)}}, positions={"mid": {"10": dict(lh=61)}}, items={"1": {"bottle": [82, 15]}}),
)
both = {"players": [dict(player, hero_id=n + 1, isRadiant=n < 5, lane_role=2 if n == 0 else 1, gold_t=[9000 - n] * 20) for n in range(10)],
        "radiant_gold_adv": [0] * 10 + [-8000] * 10, "radiant_xp_adv": [0] * 10 + [-8000] * 10, "objectives": []}
dota.items = lambda: {"bottle": {"dname": "Bottle"}}
told = lesson.compare(both, 0, data)
assert told["позиция"] == "мид" and told["предметы_на_этом_герое_у_про"] == ["Bottle: про берут к 1:22 (15 игр), я взял в 2:00"], told
assert "10:00 ластхиты: я 10, про на этом герое 65 (15 игр), про на этой позиции 61, лучшая четверть обычных игроков на этом герое от 55 (20 игр)" in told["цифры"], told["цифры"]
odds = lesson.odds(report, both, 0, data)
assert odds["где_упал_сильнее_всего"] and odds["где_упал_сильнее_всего"][0].startswith("9:00-10:00"), odds

shipped = lesson.references()
assert shipped["matches"] > 200, "the built numbers are shipped with the program"
for minute in (10, 25, 40):
    up, down = (etalon.chance(shipped["weights"], etalon.features(g, minute)) for g in (ahead, behind))
    assert up > down + 0.05, (minute, up, down)
assert shipped["pro"]["positions"]["mid"]["10"]["lh"] > shipped["pro"]["positions"]["support"]["10"]["lh"]

print("OK: lesson")
