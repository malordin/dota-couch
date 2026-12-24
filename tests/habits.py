"""Habits: deaths read out of a replay log and counted across matches. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/habits.py
"""

import json, sys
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
print("OK: habits")
