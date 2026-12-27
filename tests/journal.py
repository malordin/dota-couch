"""The match journal: who held the ultimate when they died. Run in the app image:

docker run --rm -v ./tests:/app/tests:ro <image> python -B tests/journal.py
"""

import json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chat
import dota
import habits
import gsi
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
    gsi.journal.update(match="", events=[])
    old = None
    for tick in ticks:
        new = gsi.summarize(payload(**tick))
        gsi.track(old, new)
        old = new
    return [e for e in gsi.journal["events"] if e["kind"] != "score"]


assert play(*({"clock": c} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": ["beastmaster_primal_roar"]}
], "a ready button held for seconds is remembered"
assert play(*({"clock": c, "stunned": True} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": []}
], "no blame while stunned"
assert play({"clock": 10}, {"clock": 11, "cooldown": 80}, {"clock": 14, "cooldown": 77}, {"clock": 15, "alive": False})[
    0
] == {"clock": 11, "kind": "cast", "name": "beastmaster_primal_roar"}, "a cooldown starting is a cast"
assert "Primal Roar" in gsi.story()

# Blink pressed to jump in, death four seconds later: it was ready before that, but it was used.
ticks = [payload(c) for c in range(20, 26)] + [payload(26, alive=False)]
for tick, cooldown in zip(ticks, [0, 0, 0, 11, 10, 9, 8]):
    tick["items"] = {"slot0": {"name": "item_blink", "can_cast": tick["hero"]["alive"] and not cooldown, "cooldown": cooldown}}
    tick["abilities"] = {}
gsi.journal.update(match="", events=[])
old = None
for tick in ticks:
    new = gsi.summarize(tick)
    gsi.track(old, new)
    old = new
assert [e for e in gsi.journal["events"] if e["kind"] == "death"] == [{"clock": 26, "kind": "death", "ults": []}], "a used Blink is not a missed one"

live.dota.cooldown = lambda key: 5
assert play(*({"clock": c} for c in range(10, 15)), {"clock": 15, "alive": False}) == [
    {"clock": 15, "kind": "death", "ults": []}
], "a trap that is always ready is nobody's missed chance"

(live.DATA / "1.live").unlink(missing_ok=True)
gsi.archive("1", [{"role": "user", "text": "что дальше", "clock": 15}])
assert chat.during("1-0").count("0:15 Игрок: что дальше") == 1 and "умер" in chat.during("1-0"), "kept for the review"

# What the coach says unasked: a saving item left unused, with the habit behind it.
habits.FILE.write_text(json.dumps({"games": 3, "list": [
    {"id": "save:Black_King_Bar", "title": "BKB", "stat": "4 из 6 смертей", "remind": "жми раньше"}]}))
ticks = [payload(c) for c in range(200, 205)] + [payload(205, alive=False)]
for tick in ticks:
    tick["items"] = {"slot0": {"name": "item_black_king_bar", "can_cast": tick["hero"]["alive"], "cooldown": 0}}
    tick["abilities"] = {}
old = None
gsi.journal.update(match="", events=[])
for tick in ticks:
    new = gsi.summarize(tick)
    gsi.track(old, new)
    old = new
gsi.game.update(state=old, received=time.time())
assert "Black King Bar" in gsi.alert()["text"] and "4 из 6" in gsi.alert()["text"], "warned with the habit"
gsi.journal["events"] = []
gsi.game.update(state={**old, "clock": 10}, received=time.time())
assert gsi.alert()["text"] == "На эту катку: жми раньше", "reminded at the start"
habits.FILE.unlink()

# The minimap: gone buildings and where the enemies were.
assert gsi.area(6269, -2240, "dire") == "бот" and gsi.area(-6501, -872, "dire") == "топ"
assert gsi.area(832, 848, "dire") == "мид" and gsi.area(-2500, 500, "radiant") == "наш лес сверху"
dota.heroes = lambda: {"97": {"name": "npc_dota_hero_magnataur", "localized_name": "Magnus"}}
gsi.journal.update(match="8", events=[], seen=time.time(), side="dire", nick="", heroes={"npc_dota_hero_magnataur": 2})
icons = [{"unitname": f"npc_dota_{team}_{unit}"} for team in ("goodguys", "badguys")
         for unit, _, count in gsi.BUILDINGS for _ in range(count)
         if (team, unit) != ("badguys", "tower1_top")]
icons += [{"unitname": "npc_dota_goodguys_fort"}, {"unitname": "npc_dota_badguys_fort"},
          {"unitname": "npc_dota_hero_magnataur", "image": "minimap_enemyicon", "xpos": 6300, "ypos": 0}]
gsi.look_at_map({"map": {"clock_time": 100}, "minimap": {str(n): x for n, x in enumerate(icons)}}, "8")
gsi.game.update(state={"match": "8", "clock": 140}, received=time.time())
text = gsi.seen_on_map()
assert "у нас снесено: T1 топ. У врагов снесено: ничего." in text and "Magnus: бот, 40 с назад" in text, text
gsi.look_at_map({"map": {"clock_time": 141}}, "8")
assert "T1 топ" in gsi.seen_on_map(), "a packet without the minimap does not bring buildings down"
assert "СВЕЖИЕ УБИЙСТВА" not in gsi.seen_on_map()
for clock, kills in ((150, 3), (160, 6)):
    gsi.look_at_map({"map": {"clock_time": clock, "dire_score": kills}}, "8")
assert "наши убили врагов: 3" in gsi.seen_on_map(), "the last spot of a dead enemy is not where he is"
gsi.look_at_map({"map": {"clock_time": 300, "dire_score": 6}}, "8")
assert "СВЕЖИЕ УБИЙСТВА" not in gsi.seen_on_map(), "they have respawned"

# Who was around at the death, by the minimap: the answer to "why did I die".
dota.heroes = lambda: {"32": {"name": "npc_dota_hero_riki", "localized_name": "Riki"},
                       "7": {"name": "npc_dota_hero_earthshaker", "localized_name": "Earthshaker"},
                       "71": {"name": "npc_dota_hero_spirit_breaker", "localized_name": "Spirit Breaker"}}
icons = {"a": {"unitname": "npc_dota_hero_earthshaker", "image": "minimap_enemyicon", "xpos": 100, "ypos": 0},
         "b": {"unitname": "npc_dota_hero_spirit_breaker", "image": "minimap_enemyicon", "xpos": 0, "ypos": 200},
         "c": {"unitname": "npc_dota_hero_riki", "image": "minimap_herocircle_self", "xpos": 0, "ypos": 0},
         "d": {"unitname": "npc_dota_hero_mirana", "image": "minimap_herocircle", "xpos": 6000, "ypos": 0}}
gsi.journal.update(match="", events=[])
gsi.recent.clear()
old = None
for clock in range(30, 36):
    tick = payload(clock, alive=clock < 35)
    tick["hero"].update(name="npc_dota_hero_riki", xpos=0, ypos=0)
    tick["abilities"], tick["minimap"] = {}, icons
    new = gsi.summarize(tick)
    gsi.track(old, new)
    old = new
assert "враги Earthshaker, Spirit Breaker, свои никого" in gsi.story(), gsi.story()
gsi.game.update(state=old, received=time.time())
assert "в меньшинстве: врагов рядом 2, своих 0" in gsi.alert()["text"], gsi.alert()
assert len(json.loads(json.dumps(old))["near"][0]) == 2, "the page gets the state as JSON, with the heroes around"

# A demo hero reports match 0: the real match's journal survives it.
from starlette.applications import Starlette
from starlette.routing import Route
import httpx, asyncio

gsi.journal.update(match="555", events=[{"kind": "score", "score": [1, 0], "clock": 5}])
demo = payload(10)
demo["map"]["matchid"] = "0"
demo["auth"] = {"token": gsi.token()}


async def post():
    app = Starlette(routes=[Route("/gsi", live.receive, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/gsi", json=demo)).status_code == 200


asyncio.run(post())
assert gsi.journal["match"] == "555" and gsi.journal["events"], "a demo wipes nothing"

# A deploy waits while something is being answered or reviewed.
assert not live.busy()
chat.running["x"] = None
assert live.busy(), "an answer in flight"
chat.running.clear()
chat.store(live.DATA / "999-0.ai", {"state": "running"})
assert live.busy(), "a review in flight"
(live.DATA / "999-0.ai").unlink()
assert not live.busy()

# Sides come from the game, at the draft already; heroes from the minimap. Without them the coach guessed.
dota.heroes = lambda: {"35": {"name": "npc_dota_hero_sniper", "localized_name": "Sniper"},
                       "97": {"name": "npc_dota_hero_magnataur", "localized_name": "Magnus"}}
gsi.journal.update(match="7", events=[], seen=time.time(), side="", nick="", heroes={})
gsi.note({"player": {"team_name": "dire", "name": "me"}}, "7")
assert "он играет за Dire" in gsi.sides() and "СОСТАВ" not in gsi.sides(), "the side is known without a hero"
gsi.note({"player": {}, "minimap": {"o1": {"unitname": "npc_dota_hero_sniper", "team": 3},
                                     "o2": {"unitname": "npc_dota_hero_magnataur", "team": 2},
                                     "o3": {"unitname": "npc_dota_creep", "team": 2}}}, "7")
assert "союзники: Sniper. Враги: Magnus." in gsi.sides(), "an own mid is never an enemy"

# The screen before the map, as a real game sends it: ten heroes, all "team 2"; then the own five appear.
every = [f"npc_dota_hero_{n}" for n in range(10)]
gsi.journal.update(match="7", side="", heroes={}, picked=[])
gsi.note({"player": {"team_name": "radiant"},
          "minimap": {str(n): {"unitname": u, "team": 2, "image": "minimap_plaincircle"} for n, u in enumerate(every)}}, "7")
assert gsi.journal["heroes"] == {}, "the team numbers of that screen are not believed"
gsi.note({"player": {}, "minimap": {"h": {"unitname": "npc_dota_hero_axe", "team": 2, "image": "minimap_plaincircle",
                                           "xpos": 0, "ypos": 0}}}, "7")
assert "npc_dota_hero_axe" not in gsi.journal["picked"], "a hovered hero is not in the game"
gsi.note({"player": {"team_name": "radiant"},
          "minimap": {str(n): {"unitname": u, "team": 2, "image": "minimap_herocircle"} for n, u in enumerate(every[:5])}}, "7")
assert gsi.journal["heroes"] == {u: 2 if n < 5 else 3 for n, u in enumerate(every)}, "the other five are the enemies"

# One copy of the match data per question: the conversation is passed as words, not kept by pi.
chat.reset("live")
chat.store(chat.DATA / "live.chat", [{"role": "user", "text": "взял свена", "clock": -70},
                                     {"role": "coach", "text": "фарми"}] * (chat.PAST + 3))
assert chat.earlier("live").count("-1:10 Игрок: взял свена") == chat.PAST, "only the last exchanges"
assert "--no-session" in chat.command("x", "y", ()), "no session to pile up"
chat.reset("live")

# The model sees only the start of an item's description: what it dispels has to survive the cut.
manta = {"dname": "Manta Style", "cost": 4550, "abilities": [{"description": "x" * 200 + " Dispel Type: Basic Dispel"}]}
dota.items = lambda: {"manta": manta, "dust": {"dname": "Dust of Appearance", "cost": 80, "dispellable": "Yes"}}
dota.neutrals = lambda: []
assert "[даёт обычное развеивание]" in dota._build_catalog() and "[эффект снимается развеиванием]" in dota._build_catalog()
print("OK: journal")
