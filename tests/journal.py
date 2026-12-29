"""The match journal: deaths, casts and what the coach is told. Run in the app image:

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
    {"clock": 15, "kind": "death"}
], "a ready ultimate is no mistake: it may be kept for a better fight"
assert play({"clock": 10}, {"clock": 11, "cooldown": 80}, {"clock": 14, "cooldown": 77}, {"clock": 15, "alive": False})[
    0
] == {"clock": 11, "kind": "cast", "name": "beastmaster_primal_roar"}, "a cooldown starting is a cast"
assert "Primal Roar" in gsi.story()

# While a hero is being chosen the coach runs without tools and reads the screenshot itself.
asked, real_answer = {}, chat.answer
chat.answer = lambda *args, **options: asked.update(options)
for phase, quick in (("HERO_SELECTION", True), ("GAME_IN_PROGRESS", False)):
    gsi.game.update(state=None, received=time.time(), phase="DOTA_GAMERULES_STATE_" + phase)
    live.converse("Кого брать?", [], None)
    assert (asked["guide"] == live.PICK_GUIDE, asked["look"] is None, asked["tools"] == ()) == (quick, quick, quick), phase
gsi.game.clear()
chat.answer = real_answer
assert chat.CITED.sub(
    lambda found: found[1] or "", "Работает. ([liquipedia.net](https://liquipedia.net/dota2/Root?a=1)) Бери [Force Staff](https://x.y/z)."
) == "Работает. Бери Force Staff."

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
assert [e for e in gsi.journal["events"] if e["kind"] == "death"] == [{"clock": 26, "kind": "death"}], "a used Blink is not a missed one"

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
assert gsi.alert() is None, "no general advice at the start"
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
manta = {"dname": "Manta Style", "cost": 4550, "abilities": [{"description": "x" * 200 + " Dispel Type: Basic Dispel"}],
         "components": ["yasha", "dust"]}
dota.items = lambda: {"manta": manta, "dust": {"dname": "Dust of Appearance", "cost": 80, "dispellable": "Yes"},
                      "recipe_manta": {"cost": 100}}
dota.neutrals = lambda: []
assert "[даёт обычное развеивание]" in dota._build_catalog() and "[эффект снимается развеиванием]" in dota._build_catalog()
assert "(из yasha, Dust of Appearance, рецепт 100)" in dota._build_catalog(), "recipes come from the current patch"
assert "xxxx" not in dota._build_catalog(), "no effects in the list of every item: it drowned the match"
assert dota.describe({"Manta Style", "Blink Dagger"}).count("\n") == 1 and "Manta Style: x" in dota.describe({"Manta Style"})
assert dota.describe(set()) == ""

# Windrun went unnoticed until the player bought the answer himself: the facts name who makes attacks miss.
upgrade = {"hero_name": "npc_dota_hero_windrunner", "shard_new_skill": False, "shard_skill_name": "Windrun"}
kit = {"npc_dota_hero_windrunner": {"abilities": ["windrunner_windrun", "clinkz_strafe"]}}
dota.opendota = lambda name, *_: [upgrade] if name == "aghs_desc.json" else kit
dota.abilities = lambda: {
    "windrunner_windrun": {"dname": "Windrun", "attrib": [{"key": "evasion_pct_tooltip", "value": "100%"}]},
    "clinkz_strafe": {"dname": "Strafe", "attrib": [{"key": "blind_pct", "value": "0"}]},
}
dota.heroes = lambda: {"21": {"name": "npc_dota_hero_windrunner", "localized_name": "Windranger"}}
gsi.journal.update(match="7", seen=time.time(), side="dire",
                   heroes={"npc_dota_hero_windrunner": 2, "npc_dota_hero_sniper": 3})
assert live.evasive().endswith(": Windranger (Windrun)"), live.evasive()
# An ability the hero only gets from a Shard is not there to miss against: Ring Master's Spotlight.
upgrade["shard_new_skill"] = True
assert live.evasive() == "", live.evasive()
upgrade["shard_new_skill"] = False
# Phantom Lancer's evasion lasts for the dash only: the coach sent the player for Monkey King Bar all game.
dota.opendota = lambda name, *_: {"npc_dota_hero_windrunner": {"abilities": ["phantom_lancer_phantom_edge"]}}
dota.abilities = lambda: {"phantom_lancer_phantom_edge": {"dname": "Phantom Rush", "attrib": [{"key": "evasion", "value": ["20%"]}]}}
assert live.evasive() == "", live.evasive()
dota.opendota = lambda name, *_: [] if name == "aghs_desc.json" else {"npc_dota_hero_windrunner": {"abilities": ["windrunner_windrun"]}}
dota.abilities = lambda: {"windrunner_windrun": {"dname": "Windrun", "attrib": [{"key": "evasion_pct_tooltip", "value": "100%"}]}}
dota.items = lambda: {"radiance": {"dname": "Radiance", "cost": 4700, "attrib": [{"key": "evasion", "value": "25"}]}}
gsi.journal["gear"] = {"npc_dota_hero_windrunner": {"items": "Radiance, Phase Boots"}}
assert live.evasive().endswith(": Windranger (Windrun, Radiance)"), "an item makes attacks miss too"

# The game sends when the buyback returns, not how long is left: 88 minutes were told it was not there.
tick = payload(4678)
tick["map"]["game_time"], tick["hero"]["buyback_cooldown"] = 4908, 5387
assert gsi.summarize(tick)["buyback_cooldown"] == 479
tick["map"]["game_time"] = 5403
assert gsi.summarize(tick)["buyback_cooldown"] == 0, "it came back"
tick["items"] = {"slot0": {"name": "item_blink"}, "slot7": {"name": "item_dust"}}
assert (gsi.summarize(tick)["items"], gsi.summarize(tick)["backpack"]) == (["item_blink", "item_dust"], ["item_dust"])

# The Aegis brings the hero back: no death, and no question about one.
old = {**gsi.summarize(payload(100)), "items": ["item_aegis"]}
assert not gsi.died(old, {**old, "alive": False}), "the Aegis"
assert gsi.died(old, {**old, "alive": False, "deaths": 1}), "a real death with the Aegis still in the slot"

# One T4 of two is not an open throne, and an open one with three of them dead is where the game ends.
gsi.journal.update(match="8", events=[], seen=time.time(), side="dire", heroes={}, news=None)
base = [{"unitname": "npc_dota_goodguys_fort"}, {"unitname": "npc_dota_badguys_fort"}, {"unitname": "npc_dota_goodguys_tower4"}]
gsi.map_now.update(match="", kills=[])
gsi.look_at_map({"map": {"clock_time": 2400, "dire_score": 10}, "minimap": {str(n): x for n, x in enumerate(base)}}, "8")
gsi.game.update(state={"match": "8", "clock": 2400, "alive": True}, received=time.time())
text = gsi.seen_on_map()
assert "одна из двух T4" in text and "ОТКРЫТ" not in text.split("НАШ")[0] and "У нас мегакрипы" in text, text
gsi.look_at_map({"map": {"clock_time": 2420, "dire_score": 13}, "minimap": {str(n): x for n, x in enumerate(base[:2])}}, "8")
gsi.game.update(state={"match": "8", "clock": 2420, "alive": True, "gold": 9000, "buyback_cost": 3000, "buyback_cooldown": 0},
                received=time.time())
assert "ТРОН ВРАГОВ ОТКРЫТ" in gsi.seen_on_map(), gsi.seen_on_map()
assert "все бьют трон" in gsi.alert()["text"], gsi.alert()
gsi.map_now["kills"] = [(2400, 10, 5), (2420, 13, 8)]
assert "трон" not in gsi.alert()["text"], "three for three is no window"
gsi.map_now["kills"] = []
assert "лежит 6000 золота" in gsi.alert()["text"], gsi.alert()
gsi.game["state"]["alive"] = False
assert gsi.alert() is None, "nothing to buy a fight with while dead"

# The same purchase told for ten minutes is named to the model; a fresh one or a bought one is not.
told = lambda *ages: chat.store(chat.DATA / "live.chat", [
    {"role": "coach", "text": "КУПИТЬ: Radiance, не хватает 5", "at": int(time.time()) - age} for age in ages])
gsi.game.clear()
told(600, 300, 0)
assert "«Radiance»" in live.repeated(), live.repeated()
told(120, 60, 0)
assert live.repeated() == "", "saving up for two minutes is normal"
told(600, 300, 0)
gsi.game.update(state={"items": ["item_radiance"], "stash": []}, received=time.time())
assert live.repeated() == "", "bought"
chat.reset("live")

# After a late death there is time to read a plan; an early one stays short.
for respawn, thinking in ((20, "low"), (90, "medium")):
    gsi.game.update(state={"respawn": respawn}, received=time.time())
    assert live.death_question()[2] == thinking
gsi.game.clear()

# Roshan and the Aegis from the game's events: once each, the holder follows the killers unless it was snatched.
gsi.journal.update(match="9", events=[], seen=time.time(), side="dire", news=None)
happened = lambda *found: {"map": {"game_time": 1100, "clock_time": 1000}, "events": list(found)}
killed = {"event_type": "roshan_killed", "game_time": 1090, "killed_by_team": "radiant", "killer_player_id": 1}
picked = {"event_type": "aegis_picked_up", "game_time": 1095, "player_id": 0, "snatched": False}
for _ in range(2):
    gsi.objectives(happened(killed, picked, {"event_type": "tip", "game_time": 1096}), "9")
assert [(e["kind"], e["clock"], e["ours"]) for e in gsi.journal["events"]] == [("roshan", 990, False), ("aegis", 995, False)]
assert "Roshan убили враги" in gsi.story() and "Aegis взяли враги" in gsi.story(), gsi.story()
gsi.game.update(state={"match": "9", "clock": 1000, "alive": True}, received=time.time())
assert "у врагов: взят в 16:35, пропадёт в 21:35" in gsi.roshan() and "ROSHAN убит врагами в 16:30" in gsi.roshan(), gsi.roshan()
assert gsi.alert()["text"].startswith("Aegis у врагов до 21:35"), gsi.alert()
gsi.game["state"]["clock"] = 1300
assert "AEGIS" not in gsi.roshan() and "пять минут прошли" in gsi.alert()["text"], gsi.alert()
gsi.journal["events"] = []
gsi.objectives(happened(killed, {**picked, "snatched": True}), "9")
assert gsi.journal["events"][-1]["ours"], "snatched from the killers"
gsi.game.clear()

# A click in the main menu looked like a portrait and the program beeped: the game says there is no match on screen.
assert not gsi.out_of_match(), "a silent game says nothing"
for state, phase, out in ((None, "", True), ({"match": "9"}, "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS", False),
                          ({"match": "9"}, "DOTA_GAMERULES_STATE_PRE_GAME", False),
                          ({"match": "9"}, "DOTA_GAMERULES_STATE_POST_GAME", True)):
    gsi.game.update(state=state, received=time.time(), phase=phase)
    assert gsi.out_of_match() is out, (state, phase)
gsi.game.update(state=None, received=time.time() - 60, phase="")
assert not gsi.out_of_match(), "old news"
gsi.game.clear()

# A basic skill left out while the points go into another one.
dota.skill_kit = lambda unit: ["tiny_avalanche", "tiny_toss", "tiny_tree_grab"]
taken = lambda **levels: {"match": "9", "clock": 500, "level": 7, "alive": True, "hero": "npc_dota_hero_tiny",
                          "abilities": {f"tiny_{key}": {"level": value} for key, value in levels.items()}}
assert gsi.untaken(taken(avalanche=2, toss=0, tree_grab=4)) == "tiny_toss"
assert not gsi.untaken(taken(avalanche=2, toss=1, tree_grab=4)), "all three taken"
assert not gsi.untaken(taken(avalanche=1, toss=0)), "nothing is being maxed yet"
assert not gsi.untaken({**taken(avalanche=2, toss=0), "level": 4}), "too early to tell"
gsi.journal.update(match="9", events=[], news=None)
gsi.game.update(state=taken(avalanche=2, toss=0, tree_grab=4), received=time.time())
assert gsi.alert()["id"] == "9-skill-tiny_toss" and "уровень уже 7" in gsi.alert()["text"], gsi.alert()
gsi.game.clear()

# The plan given once is handed back to the coach; the one from the pick is for a hero that may not be taken.
said = lambda text: {"role": "coach", "text": text, "at": 1}
chat.history = lambda key: [
    said("КУПИТЬ: Blink Dagger.\n\nПЛАН НА ИГРУ: прокаст: Blink Dagger, Black King Bar.\n\nСЕЙЧАС: фарми."),
    said("БРАТЬ: Tiny.\nПЛАН НА ИГРУ: другое."),
    said("КУПИТЬ: Black King Bar."),
]
assert live.plan() == "ПЛАН НА КАТКУ (ты его уже дал): прокаст: Blink Dagger, Black King Bar.", live.plan()

# The abilities of the heroes reach the coach with what matters against a build.
dota.heroes = lambda: {"111": {"name": "npc_dota_hero_oracle", "localized_name": "Oracle"}}
dota.upgrades = lambda unit: {}
dota.opendota = lambda name, *_: {"npc_dota_hero_oracle": {"abilities": ["oracle_fates_edict", "generic_hidden"]}}
dota.abilities = lambda: {"oracle_fates_edict": {"dname": "Fate's Edict", "bkbpierce": "Yes", "desc": "magic immune"}}
assert dota.matchup(["npc_dota_hero_oracle"]) == "Oracle:\n- Fate's Edict (сквозь BKB): magic immune"
print("OK: journal")
