"""Key fight selection, attribution, hero facts and pack() output for post-match review. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/review.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import coach
import dota
import fight

orig_items = dota.items
orig_abilities = dota.abilities
orig_digest = fight.digest


def fake_tf(start, end, my_gold=0, enemy_gold=0, overrides=None):
    players = []
    for i in range(10):
        row = {
            "gold_delta": my_gold if i == 0 else (enemy_gold if i == 5 else 0),
            "damage": 1200 if i in (0, 5) else 0,
            "healing": 0,
            "deaths": 1 if i == 5 else 0,
            "buybacks": 0,
            "ability_uses": {},
            "item_uses": {},
        }
        if overrides and i in overrides:
            row.update(overrides[i])
        players.append(row)
    return {"start": start, "end": end, "players": players}


def fake_report(player=0, won=True, lead=None, deaths_by_slot=None):
    deaths_by_slot = deaths_by_slot or {}
    return {
        "id": 777,
        "player": player,
        "won": won,
        "duration": 2400,
        "score": [25, 20],
        "lead": lead if lead is not None else [i * 200 for i in range(41)],
        "swings": [],
        "fights": [],
        "players": [{"hero": f"Hero{i}", "dead": deaths_by_slot.get(i, [])} for i in range(10)],
    }


try:
    dota.items = lambda: {
        "boots": {"cost": 500, "dname": "Boots of Speed"},
        "blink": {"cost": 2250, "dname": "Blink Dagger"},
        "black_king_bar": {"cost": 4050, "dname": "Black King Bar"},
        "recipe_black_king_bar": {"cost": 2100, "dname": "Recipe"},
    }
    dota.abilities = lambda: {
        "big_ult": {"cd": [110, 90], "dname": "Big Ult"},
        "small_q": {"cd": 10, "dname": "Small Q"},
    }
    fight.digest = lambda k, s, e: f"log:{s}-{e}"

    # 1. Empty / missing teamfight data returns [] without error.
    assert coach._pick_key_fights(fake_report(), {}) == []
    assert coach._pick_key_fights(fake_report(), {"teamfights": []}) == []
    assert coach.key_fights("99999999-0") == []

    # 2. Attribution to LATEST fight in [start-15, end+90], loser's tier4 cut-off, winner's tier4 does NOT cut, max 4.
    # Player is slot 0 (Radiant / goodguys), Radiant wins -> loser is badguys.
    rep = fake_report(
        player=0,
        won=True,
        deaths_by_slot={5: [[610, "Hero0"]], 0: [[1215, "Hero5"]]},
    )
    meta = {
        "radiant_win": True,
        "teamfights": [
            fake_tf(300, 330, my_gold=3500),  # +3500
            fake_tf(600, 640, my_gold=1000, overrides={
                0: {"damage": 2500, "ability_uses": {"big_ult": 1, "small_q": 2}, "item_uses": {"black_king_bar": 1, "boots": 1}},
                1: {"damage": 100, "healing": 600, "deaths": 0},   # healing >= 500 -> NOT idle
                2: {"damage": 200, "healing": 100, "deaths": 0},   # idle
                3: {"damage": 0, "healing": 0, "deaths": 1},       # died -> NOT idle
                5: {"damage": 900, "buybacks": 1, "deaths": 1},    # buyback
            }),  # +1000 gold + tower2 (1200) + Roshan (1500) = +3700 (fight at 650 does NOT cover 660? Wait: test overlap below)
            fake_tf(660, 690, my_gold=3200),  # +3200; tower2 at 680 belongs ONLY to this LATEST fight (not 600), Roshan at 720 too!
            fake_tf(1200, 1240, enemy_gold=4200),  # -4200
            fake_tf(1500, 1530, my_gold=5000),  # +5000 (after WINNER's goodguys_tower4 at 1400 -> NOT cut!)
            fake_tf(1800, 1830, my_gold=6000),  # +6000
            fake_tf(2100, 2130, my_gold=9000),  # after LOSER's badguys_tower4 at 2000 -> MUST be cut!
        ],
        "objectives": [
            {"type": "building_kill", "time": 680, "key": "npc_dota_badguys_tower2_mid"},  # falls in both 600..730 and 660..780 -> goes to 660 only
            {"type": "CHAT_MESSAGE_ROSHAN_KILL", "time": 720, "team": 2},                  # goes to 660 only (+1500)
            {"type": "building_kill", "time": 1400, "key": "npc_dota_goodguys_tower4"},    # winner's t4: must NOT cut 1500/1800
            {"type": "building_kill", "time": 2000, "key": "npc_dota_badguys_tower4"},     # loser's t4: cuts 2100
        ],
    }
    picked = coach._pick_key_fights(rep, meta)
    starts = [f["start"] for f in picked]
    # Top 4 by abs(score) before 2000: 1800 (+6000), 660 (+3200+1200+1500=+5900), 1500 (+5000), 1200 (-4200).
    # Fight 600 only had +1000 (since 680 & 720 went to 660), fight 300 had +3500 (5th), fight 2100 cut by loser t4.
    assert starts == [660, 1200, 1500, 1800], f"unexpected starts: {[(f['start'], f['score']) for f in picked]}"
    f660 = picked[0]
    assert f660["score"] == 3200 + 1200 + 1500 and f660["roshan"] is True
    assert f660["fell"] == [[680, False, "npc_dota_badguys_tower2_mid"]]
    assert f660["lead"] == [rep["lead"][11], rep["lead"][13]], f660["lead"]

    # 3. Thresholds: none >= 3000 -> single biggest >= 1500; none >= 1500 -> [].
    small_meta = {
        "radiant_win": True,
        "teamfights": [fake_tf(400, 420, my_gold=1800), fake_tf(800, 820, enemy_gold=2200)],
        "objectives": [],
    }
    one = coach._pick_key_fights(rep, small_meta)
    assert len(one) == 1 and one[0]["start"] == 800 and one[0]["score"] == -2200, one
    tiny_meta = {"radiant_win": True, "teamfights": [fake_tf(400, 420, my_gold=1400)], "objectives": []}
    assert coach._pick_key_fights(rep, tiny_meta) == []

    # 4. Hero facts: idle, buyback, used (abilities >=30s cd, items >=2000g), plus constants failure safety.
    hero_meta = {
        "radiant_win": True,
        "teamfights": [
            fake_tf(600, 640, my_gold=4000, overrides={
                0: {"damage": 2500, "ability_uses": {"big_ult": 1, "small_q": 2}, "item_uses": {"black_king_bar": 1, "boots": 1}},
                1: {"damage": 0, "healing": 600, "deaths": 0},
                2: {"damage": 200, "healing": 100, "deaths": 0},
                3: {"damage": 0, "healing": 0, "deaths": 1},
                4: {"damage": 0, "healing": 100, "deaths": 0},
                5: {"damage": 900, "buybacks": 1, "deaths": 1},
            }),
        ],
        "objectives": [],
    }
    hf = coach._pick_key_fights(rep, hero_meta)[0]
    assert hf["heroes"][0]["used"] == ["Big Ult", "Black King Bar"] and not hf["heroes"][0]["idle"]
    assert hf["heroes"][1]["idle"] is False, "healing >= 500 is not idle"
    assert hf["heroes"][2]["idle"] is False, "non-zero damage means participated (not idle)"
    assert hf["heroes"][3]["idle"] is False, "dying is not idle"
    assert hf["heroes"][4]["idle"] is True, "no death, 0 dmg, <500 heal is idle"
    assert hf["heroes"][5]["buyback"] is True
    assert hf["deaths"] == [[610, 5, "Hero0"]]

    # Constants unavailable must not crash.
    dota.items = lambda: (_ for _ in ()).throw(RuntimeError("offline"))
    dota.abilities = lambda: (_ for _ in ()).throw(RuntimeError("offline"))
    assert coach._pick_key_fights(rep, hero_meta)[0]["heroes"][0]["used"] == []
    dota.items = lambda: {
        "boots": {"cost": 500, "dname": "Boots of Speed"},
        "blink": {"cost": 2250, "dname": "Blink Dagger"},
        "black_king_bar": {"cost": 4050, "dname": "Black King Bar"},
        "recipe_black_king_bar": {"cost": 2100, "dname": "Recipe"},
    }
    dota.abilities = lambda: {
        "big_ult": {"cd": [110, 90], "dname": "Big Ult"},
        "small_q": {"cd": 10, "dname": "Small Q"},
    }

    # 5. pack() output includes key_fights (with hero names), episodes from fight.digest, heroes and buildings.
    key = "777-0"
    rep_file = coach.DATA / f"{key}.report"
    meta_file = coach.DATA / "777.json"
    txt_file = coach.DATA / f"{key}.txt"
    try:
        rep_file.write_text(json.dumps(rep))
        meta_players = [
            {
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
            }
            for i in range(10)
        ]
        meta_file.write_text(json.dumps({
            "radiant_win": True,
            "players": meta_players,
            "teamfights": hero_meta["teamfights"],
            "objectives": [
                {"type": "building_kill", "time": 650, "key": "npc_dota_badguys_tower1_mid"},
                {"type": "CHAT_MESSAGE_ROSHAN_KILL", "time": 660, "team": 2},
            ],
        }))
        txt_file.write_text("stub\n")
        import mistakes

        orig_mof = mistakes.of
        try:
            mistakes.of = lambda k: {
                "available": True,
                "items": [
                    {
                        "t": 615,
                        "from": 605,
                        "until": 618,
                        "is_fight": False,
                        "scope": "micro",
                        "tags": ["save"],
                        "title": "Умер с BKB",
                        "facts": ["BKB готов"],
                        "cost": ["потеряли T1"],
                    },
                    {
                        "t": 900,
                        "from": 890,
                        "until": 903,
                        "is_fight": False,
                        "scope": "macro",
                        "tags": ["outnumbered"],
                        "title": "Поймали одного",
                        "facts": ["Один против 2"],
                        "cost": [],
                    },
                ],
            }
            packed = coach.pack(key)
        finally:
            mistakes.of = orig_mof
        assert len(packed["heroes"]) == 10
        assert packed["heroes"][0]["items"] == [[600, "blink"], [1200, "black_king_bar"]]
        assert packed["heroes"][5]["buybacks"] == [1500]
        assert packed["buildings"] == [[650, "враги", "npc_dota_badguys_tower1_mid"]]
        assert len(packed["key_fights"]) == 1
        pkf = packed["key_fights"][0]
        assert pkf["deaths"] == [[610, "Hero5", "Hero0"]], "hero names instead of slots"
        assert pkf["fell"] == [[650, "враги", "npc_dota_badguys_tower1_mid"]]
        assert pkf["roshan"] == "моя команда"
        assert pkf["heroes"][0]["hero"] == "Hero0" and pkf["heroes"][0]["team"] == "моя команда"
        assert pkf["heroes"][5]["hero"] == "Hero5" and pkf["heroes"][5]["team"] == "враги"
        assert len(packed["mistakes"]) == 2
        assert {m["scope"] for m in packed["mistakes"]} == {"macro", "micro"}
        assert any(m["t"] == 900 and m["scope"] == "macro" for m in packed["mistakes"])
        # 615 is already inside key_fight 600..640 so no duplicate episode; 900 adds 885..901.
        assert packed["episodes"] == [
            {"start": 600, "end": 640, "log": "log:600-641"},
            {"start": 885, "end": 901, "log": "log:885-901"},
        ], packed["episodes"]
    finally:
        rep_file.unlink(missing_ok=True)
        meta_file.unlink(missing_ok=True)
        txt_file.unlink(missing_ok=True)
finally:
    dota.items = orig_items
    dota.abilities = orig_abilities
    fight.digest = orig_digest

print("OK: review")
