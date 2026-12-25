"""Which stretches of a match and what hero/building progression go into the review. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/review.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import coach
import dota
import fight

# Lead by minute: a small gain at 2, a team wipe at 5 (the player away), the throw at 10, the lost base at 15.
lead = [0, 0, 0, 900, 900, 900, -1700, -1700, -1700, -1700, -1700, -8000, -8000, -8000, -8000, -8000, -20000, -20000]
report = {
    "player": 0,
    "lead": lead,
    "fights": [[130, 170], [300, 340], [600, 640], [900, 940]],
    "players": [{"dead": [[50, "x"], [620, "x"], [930, "x"]]}],
}
found = coach.key_moments(report, ended=910 - 20)
assert [m["start"] for m in found] == [38, 130, 300, 600], found
assert found[2]["gold_change"] == -2600 and not found[2]["i_died"], "a fight without the player counts"
assert found[3]["gold_change"] == -6300 and found[3]["i_died"], "the fight that lost the game"
assert all(m["start"] < 890 for m in found), "nothing after the game is decided"

# pack() includes per-hero 5m net worth, big items (>=2000), buybacks, building ownership, and episodes when .txt exists.
orig_items = dota.items
orig_digest = fight.digest
dota.items = lambda: {
    "boots": {"cost": 500},
    "blink": {"cost": 2250},
    "black_king_bar": {"cost": 4050},
    "recipe_black_king_bar": {"cost": 2100},
}
fight.digest = lambda k, s, e: f"log:{s}-{e}"
key = "777-0"
rep_file = coach.DATA / f"{key}.report"
meta_file = coach.DATA / "777.json"
txt_file = coach.DATA / f"{key}.txt"
try:
    heroes = [f"Hero{i}" for i in range(10)]
    rep_file.write_text(json.dumps({
        "id": 777,
        "player": 0,
        "won": False,
        "duration": 1800,
        "score": [20, 30],
        "lead": [0] * 30,
        "swings": [],
        "fights": [[800, 840], [1620, 1660]],
        "players": [{"hero": h, "dead": []} for h in heroes],
    }))
    txt_file.write_text("stub\n")
    meta_players = []
    for i in range(10):
        meta_players.append({
            "gold_t": [100 * m + i for m in range(11)],
            "purchase_log": (
                [
                    {"time": 120, "key": "boots"},
                    {"time": 600, "key": "blink"},
                    {"time": 1100, "key": "recipe_black_king_bar"},
                    {"time": 1200, "key": "black_king_bar"},
                ]
                if i in (0, 5)
                else []
            ),
            "buyback_log": [{"time": 1500}] if i == 5 else [],
        })
    meta_file.write_text(json.dumps({
        "players": meta_players,
        "objectives": [
            {"type": "building_kill", "time": 900, "key": "npc_dota_badguys_tower1_mid"},
            {"type": "building_kill", "time": 1600, "key": "npc_dota_goodguys_fort"},
        ],
    }))
    packed = coach.pack(key)
    assert len(packed["heroes"]) == 10
    assert packed["heroes"][0] == {
        "hero": "Hero0",
        "team": "моя команда",
        "networth_5m": [0, 500, 1000],
        "items": [[600, "blink"], [1200, "black_king_bar"]],
        "buybacks": [],
    }, packed["heroes"][0]
    assert packed["heroes"][5] == {
        "hero": "Hero5",
        "team": "враги",
        "networth_5m": [5, 505, 1005],
        "items": [[600, "blink"], [1200, "black_king_bar"]],
        "buybacks": [1500],
    }, packed["heroes"][5]
    assert packed["buildings"] == [
        [900, "враги", "npc_dota_badguys_tower1_mid"],
        [1600, "моя команда", "npc_dota_goodguys_fort"],
    ], packed["buildings"]
    assert len(packed["episodes"]) == 1 and packed["episodes"][0]["log"] == "log:800-841", packed["episodes"]
finally:
    dota.items = orig_items
    fight.digest = orig_digest
    rep_file.unlink(missing_ok=True)
    meta_file.unlink(missing_ok=True)
    txt_file.unlink(missing_ok=True)

print("OK: review")
