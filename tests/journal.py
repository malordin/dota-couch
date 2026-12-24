"""The match journal: who held the ultimate when they died. Run in the app image:

docker run --rm -v ./tests:/app/tests:ro <image> python -B tests/journal.py
"""

import json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chat
import dota
import habits
import live

dota.ability_name = lambda key: "Primal Roar"
dota.cooldown = lambda key: 5 if "trap" in key else 90


def payload(clock, alive=True, cooldown=0, stunned=False):
    return {
        "map": {"matchid": "1", "clock_time": clock, "radiant_score": 0, "dire_score": 0},
        "player": {"team_name": "dire"},
        "hero": {"name": "npc_dota_hero_beastmaster", "alive": alive, "stunned": stunned},
        "abilities": {"ability3": {"name": "beastmaster_primal_roar", "level": 1, "cooldown": cooldown,
                                   "ultimate": True, "can_cast": not cooldown}},
    }


def play(*ticks):
    live.journal.update(match="", events=[])
    old = None
    for tick in ticks:
        new = live.summarize(payload(**tick))
        live.track(old, new)
        old = new
    return [e for e in live.journal["events"] if e["kind"] != "score"]


assert play(*({"clock": c} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": ["beastmaster_primal_roar"]}
], "a ready button held for seconds is remembered"
assert play(*({"clock": c, "stunned": True} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": []}
], "no blame while stunned"
assert play({"clock": 10}, {"clock": 11, "cooldown": 80}, {"clock": 14, "cooldown": 77}, {"clock": 15, "alive": False})[
    0
] == {"clock": 11, "kind": "cast", "name": "beastmaster_primal_roar"}, "a cooldown starting is a cast"
assert "Primal Roar" in live.story()

live.dota.cooldown = lambda key: 5
assert play(*({"clock": c} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": []}
], "a trap that is always ready is nobody's missed chance"

(live.DATA / "1.live").unlink(missing_ok=True)
live.archive("1", [{"role": "user", "text": "что дальше", "clock": 15}])
assert chat.during("1-0").count("0:15 Игрок: что дальше") == 1 and "умер" in chat.during("1-0"), "kept for the review"

# What the coach says unasked: a saving item left unused, with the habit behind it.
habits.FILE.write_text(json.dumps({"games": 3, "list": [
    {"id": "save:Black_King_Bar", "title": "BKB", "stat": "4 из 6 смертей", "remind": "жми раньше"}]}))
ticks = [payload(c) for c in range(200, 205)] + [payload(205, alive=False)]
for tick in ticks:
    tick["items"] = {"slot0": {"name": "item_black_king_bar", "can_cast": tick["hero"]["alive"], "cooldown": 0}}
    tick["abilities"] = {}
old = None
live.journal.update(match="", events=[])
for tick in ticks:
    new = live.summarize(tick)
    live.track(old, new)
    old = new
live.game.update(state=old, received=time.time())
assert "Black King Bar" in live.alert()["text"] and "4 из 6" in live.alert()["text"], "warned with the habit"
live.journal["events"] = []
live.game.update(state={**old, "clock": 10}, received=time.time())
assert live.alert()["text"] == "На эту катку: жми раньше", "reminded at the start"
habits.FILE.unlink()
print("OK: journal")
