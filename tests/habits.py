"""Habits: deaths read out of a replay log and counted across matches. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/habits.py
"""

import json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dota
import habits

dota.is_ultimate = lambda name: True


def tick(second, bkb_cooldown=0, state=0):
    hero = lambda n, side, x: f"Hero{n},{x},0,{side},1,1,0"
    # The player (slot 0) is alone; two enemies stand next to him.
    heroes = [hero(0, 3, 0), *(hero(n, 3, 9000) for n in range(1, 5)), hero(5, 2, 300), hero(6, 2, 400),
              *(hero(n, 2, 9000) for n in range(7, 10))]
    buttons = f"5,Test_Ult,0,0,1,1 7,Black_King_Bar,{bkb_cooldown},0,1,1"
    return f"T {second * 1000} {state} 500 500 0 {' '.join(heroes)} {buttons}\n"


def match(key, **each):
    report = {"player": 0, "parsed": True, "start": int(key[0]),
              "players": [{"dead": [[100, "x"], [150, "x"]]}]}
    (habits.DATA / (key + ".report")).write_text(json.dumps(report))
    (habits.DATA / (key + ".txt")).write_text("".join(tick(s, **each) for s in [*range(93, 101), *range(143, 151)]))
    (habits.DATA / (key + ".deaths")).unlink(missing_ok=True)
    return habits.facts_of(key)


first = match("1-0")
assert first[0]["allies"] == 0 and first[0]["enemies"] == 2, "who was around"
assert first[0]["ready"] == ["Black_King_Bar", "Test_Ult"] and first[1]["again"], "what was left unpressed"
assert match("2-0", bkb_cooldown=60000)[0]["ready"] == ["Test_Ult"], "a button on cooldown is no one's mistake"
assert match("3-0", state=1 << 5)[0]["ready"] == [], "nothing can be pressed in a stun"
found = {h["id"]: h for h in habits.count({k: habits.facts_of(k) for k in ("1-0", "2-0", "3-0")})}
assert found["outnumbered"]["count"] == 6 and found["again"]["count"] == 3, "counted across matches"
assert "save:Black_King_Bar" not in found, "one match is not a habit"

# /alone: per-slot outnumbered solo deaths, caching, and null without replay file.
def alone_tick(second, coords, dead_slots=()):
    heroes = [
        f"Hero{n},{coords[n][0]},{coords[n][1]},{2 if n < 5 else 3},1,1,{2 if n in dead_slots else 0}"
        for n in range(10)
    ]
    return f"T {second * 1000} 0 500 500 0 {' '.join(heroes)}\n"


# Slot 0 dies alone at t=200 (nearest ally at 1500 > 1200, 2 enemies at 600 & 1700 <= 1800).
# Slot 1 dies at t=250 with a living ally nearby (800 <= 1200) -> NOT alone.
# Slot 6 dies at t=300 alone against 2 Radiant heroes (slots 2 & 3 within 1800), with dead ally at 200 -> alone.
c200 = [(0, 0), (1500, 0), (8000, 0), (8000, 0), (8000, 0), (600, 0), (1700, 0), (9000, 0), (9000, 0), (9000, 0)]
c250 = [(800, 0), (0, 0), (8000, 0), (8000, 0), (8000, 0), (500, 0), (600, 0), (9000, 0), (9000, 0), (9000, 0)]
c300 = [(9000, 0), (9000, 0), (400, 0), (1200, 0), (9000, 0), (200, 0), (0, 0), (9000, 0), (9000, 0), (9000, 0)]
alone_report = {
    "player": 0,
    "parsed": True,
    "start": 100,
    "players": [
        {"dead": [[200, "Hero5"]]},
        {"dead": [[250, "Hero5"]]},
        {"dead": []},
        {"dead": []},
        {"dead": []},
        {"dead": []},
        {"dead": [[300, "Hero2"]]},
        {"dead": []},
        {"dead": []},
        {"dead": []},
    ],
}
(habits.DATA / "9-0.report").write_text(json.dumps(alone_report))
(habits.DATA / "9-0.txt").write_text(
    alone_tick(197, c200) + alone_tick(247, c250) + alone_tick(297, c300, dead_slots=(5,))
)
(habits.DATA / "9-0.alone").unlink(missing_ok=True)
res = habits.alone_of("9-0")
assert res["0"] == [200], res
assert res["1"] == [], "living ally within 1200 is not alone"
assert res["6"] == [300], "dead ally within 1200 does not count as living teammate"
assert (habits.DATA / "9-0.alone").exists(), "result is cached"
# A report rewritten by the parse makes an older cache worthless.
(habits.DATA / "9-0.alone").write_text("{}")
os.utime(habits.DATA / "9-0.alone", (1, 1))
assert habits.alone_of("9-0") == res, "stale cache is recomputed"
# No replay file -> None (never claims zero).
(habits.DATA / "10-0.report").write_text(json.dumps(alone_report))
(habits.DATA / "10-0.txt").unlink(missing_ok=True)
(habits.DATA / "10-0.alone").unlink(missing_ok=True)
assert habits.alone_of("10-0") is None, "missing replay file must return None"
for k in ("9-0", "10-0"):
    for f in habits.DATA.glob(k + ".*"):
        f.unlink(missing_ok=True)

# match_data: keeps key intermediate power-spike slots (Diffusal, Maelstrom, Shadow Blade, Blink, Sange/Yasha, Crystalys)
# when owned before upgrading, while dropping instant assemblies and minor components.
orig_items = dota.items
dota.items = lambda: {
    "diffusal_blade": {"id": 174, "dname": "Diffusal Blade", "cost": 2500, "created": True, "components": []},
    "disperser": {"id": 1097, "dname": "Disperser", "cost": 6100, "created": True, "components": ["diffusal_blade"]},
    "maelstrom": {"id": 166, "dname": "Maelstrom", "cost": 2950, "created": True, "components": []},
    "mjollnir": {"id": 158, "dname": "Mjollnir", "cost": 5500, "created": True, "components": ["maelstrom"]},
    "invis_sword": {"id": 152, "dname": "Shadow Blade", "cost": 3000, "created": True, "components": []},
    "silver_edge": {"id": 249, "dname": "Silver Edge", "cost": 5450, "created": True, "components": ["invis_sword"]},
    "blink": {"id": 1, "dname": "Blink Dagger", "cost": 2250, "created": False, "components": []},
    "swift_blink": {"id": 603, "dname": "Swift Blink", "cost": 6800, "created": True, "components": ["blink"]},
    "lesser_crit": {"id": 149, "dname": "Crystalys", "cost": 2000, "created": True, "components": []},
    "greater_crit": {"id": 141, "dname": "Daedalus", "cost": 5100, "created": True, "components": ["lesser_crit"]},
    "sange": {"id": 162, "dname": "Sange", "cost": 2100, "created": True, "components": []},
    "yasha": {"id": 170, "dname": "Yasha", "cost": 2100, "created": True, "components": []},
    "sange_and_yasha": {"id": 154, "dname": "Sange and Yasha", "cost": 4200, "created": True, "components": ["sange", "yasha"]},
    "oblivion_staff": {"id": 67, "dname": "Oblivion Staff", "cost": 1625, "created": True, "components": []},
    "orchid": {"id": 98, "dname": "Orchid Malevolence", "cost": 3275, "created": True, "components": ["oblivion_staff"]},
}
try:
    sample_match = {
        "players": [
            {
                "purchase_log": [
                    {"key": "blink", "time": 700},
                    {"key": "oblivion_staff", "time": 750},
                    {"key": "maelstrom", "time": 800},
                    {"key": "sange", "time": 900},
                    {"key": "invis_sword", "time": 1000},
                    {"key": "lesser_crit", "time": 1100},
                    {"key": "diffusal_blade", "time": 1121},
                    {"key": "orchid", "time": 1200},
                    {"key": "yasha", "time": 1400},
                    {"key": "sange_and_yasha", "time": 1400},
                    {"key": "mjollnir", "time": 1800},
                    {"key": "silver_edge", "time": 1900},
                    {"key": "greater_crit", "time": 2000},
                    {"key": "disperser", "time": 2172},
                    {"key": "swift_blink", "time": 2400},
                ],
                "gold_t": [0, 500],
                "gold_reasons": {"11": 400, "12": 1000, "13": 2000, "14": 800, "1": -300},
            }
        ]
    }
    (habits.DATA / "999.json").write_text(json.dumps(sample_match))
    details = habits.match_data("999-0")
    keys = [x["key"] for x in details["players"][0]["timings"]]
    for expected in ("diffusal_blade", "disperser", "maelstrom", "mjollnir", "invis_sword", "silver_edge",
                     "blink", "swift_blink", "lesser_crit", "greater_crit", "sange", "sange_and_yasha", "orchid"):
        assert expected in keys, f"{expected} missing from {keys}"
    assert "yasha" not in keys, f"instant SnY assembly should not duplicate yasha: {keys}"
    assert "oblivion_staff" not in keys, f"minor component oblivion_staff should be dropped: {keys}"
finally:
    dota.items = orig_items
    (habits.DATA / "999.json").unlink(missing_ok=True)

print("OK: habits")
